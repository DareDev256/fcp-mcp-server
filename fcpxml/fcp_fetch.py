"""Fetch the project open in Final Cut Pro's timeline as FCPXML.

Apple offers no programmatic export, so this presses File > Export XML for
the editor, through macOS Accessibility: no patching, no private API. The
approach (the menu, the save panel, "Go to Folder") was studied in Edit Twin
by Alyssa's World (https://github.com/alyssasworld/edit-twin-mcp, MIT). This
is a separate implementation, and it differs where a wrong export would do
harm:

- It never launches Final Cut, and it refuses before touching anything when a
  dialog is open, when Accessibility is off, or when Export XML is greyed out.
- Controls are found by AppKit's identifiers ("save-panel", "OKButton"), and
  the menu item by Final Cut's own title in each language it ships, so it does
  not depend on the Mac being in English.
- Two keystrokes only, Go to Folder and Return, and each one is sent only
  after reading that Final Cut is still in front. Everything else is set
  through Accessibility.
- It saves under a name that does not exist yet and never presses Replace.
- What was saved is read back: one project and nothing else, or it is refused.
  Export XML follows the selection, so a clip selected in the browser would
  otherwise come back as if it were the timeline.
- The app that was in front is put back in front.

:func:`fetch` holds the order of events and every refusal; :class:`Desktop`
holds the AppleScript. Tests run the first against a stand-in for the second.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable, List, Optional

from . import live
from .words import plural

# File > Export XML... in every language Final Cut Pro ships, read from the
# app's own MainMenu.strings (13.0.1, 2026-12-23).
EXPORT_TITLES = (
    "Export XML…", "XML exportieren ...", "Exportar XML…", "Exporter le fichier XML…",
    "Esporta XML…", "XMLを書き出す…", "XML 내보내기…", "导出 XML…", "輸出 XML⋯",
)

# Window > Go To > Timeline, the same way. English is in the menu's own file.
GO_TO_TITLES = ("Go To", "Gehe zu", "Ir a", "Aller à", "Vai a", "移動", "이동", "Ir Para", "前往")
TIMELINE_TITLES = ("Timeline", "Línea de tiempo", "タイムライン", "타임라인", "Linha do tempo", "时间线", "時間列")

PANEL_SECONDS = 10
SAVE_SECONDS = 180
_FIELD, _RECORD = "\x1f", "\x1e"

# A direct child of an <event>, or of the document, that is footage and not a project.
_CLIP_TAGS = {"asset-clip", "clip", "ref-clip", "sync-clip", "mc-clip", "audition", "title", "video", "audio"}


class FetchRefusedError(RuntimeError):
    """Nothing was fetched; the message says why and what to do."""


@dataclass(frozen=True)
class Window:
    """One Final Cut window, as Accessibility describes it."""

    title: str
    subrole: str
    modal: bool
    sheets: int


@dataclass(frozen=True)
class Fetched:
    path: str
    project: str
    exported_at: datetime
    fcpxml_version: str


def _quote(value: str) -> str:
    return '"' + live._applescript_quote(value) + '"'


def _titles(titles) -> str:
    return "{" + ", ".join(_quote(t) for t in titles) + "}"


# AppleScript handlers every script starts with. AppKit gives the save panel,
# its fields and its buttons fixed identifiers in every language.
_HANDLERS = """on ident(e)
  tell application "System Events"
    try
      return (value of attribute "AXIdentifier" of e) as text
    end try
    return ""
  end tell
end ident
on savePanel(appName)
  tell application "System Events" to tell process appName
    repeat with w in windows
      if my ident(w) is "save-panel" then return contents of w
      repeat with s in sheets of w
        if my ident(s) is "save-panel" then return contents of s
      end repeat
    end repeat
  end tell
  return missing value
end savePanel
on within(p, wanted)
  tell application "System Events"
    set boxes to {p}
    try
      set boxes to boxes & (splitter groups of p)
    end try
    repeat with b in boxes
      repeat with e in UI elements of b
        if my ident(e) is wanted then return contents of e
      end repeat
    end repeat
  end tell
  return missing value
end within
"""


class Desktop:
    """The Mac, as far as this needs it. Every method is one AppleScript."""

    def __init__(self) -> None:
        self.app = live.fcp_app_name()

    def _run(self, body: str, timeout: float = 20) -> str:
        try:
            proc = subprocess.run(["osascript", "-e", _HANDLERS + body],
                                  capture_output=True, text=True, timeout=timeout)
        except subprocess.TimeoutExpired:
            raise FetchRefusedError("Final Cut Pro did not answer in time. Look for a permission question from macOS "
                               "or a library that is still opening, then try again.") from None
        if proc.returncode != 0:
            err = (proc.stderr or "").strip()
            if any(code in err for code in ("-25211", "-1743", "assistive")):
                raise FetchRefusedError(permission_message())
            raise RuntimeError(err or "AppleScript failed")
        return proc.stdout.rstrip("\n")

    def _in_app(self, body: str, timeout: float = 20) -> str:
        return self._run(f'tell application "System Events" to tell process {_quote(self.app)}\n{body}\nend tell',
                         timeout)

    # -- reading ---------------------------------------------------------------

    def running(self) -> bool:
        return live.fcp_is_running()

    def allowed(self) -> bool:
        return self._run('tell application "System Events" to return UI elements enabled') == "true"

    def front(self) -> int:
        """The process id of the app in front."""
        return int(self._run('tell application "System Events" to return unix id of '
                             "(first process whose frontmost is true)"))

    def is_front(self) -> bool:
        return self._in_app("return frontmost") == "true"

    def windows(self) -> List[Window]:
        raw = self._in_app(
            'set out to ""\nrepeat with w in windows\n'
            'set t to ""\nset r to ""\nset m to "false"\nset n to 0\n'
            "try\nset t to name of w as text\nend try\n"
            "try\nset r to subrole of w as text\nend try\n"
            'try\nset m to (value of attribute "AXModal" of w) as text\nend try\n'
            "try\nset n to count of sheets of w\nend try\n"
            f'set out to out & t & "{_FIELD}" & r & "{_FIELD}" & m & "{_FIELD}" & n & "{_RECORD}"\n'
            "end repeat\nreturn out")
        found = []
        for record in raw.split(_RECORD):
            parts = record.split(_FIELD)
            if len(parts) == 4:
                found.append(Window(parts[0], parts[1], parts[2] == "true", int(parts[3])))
        return found

    def _menu(self, then: str, titles=EXPORT_TITLES) -> str:
        """Run *then* with ``i`` set to the File menu's Export XML item."""
        return self._in_app(
            "repeat with b in menu bar items of menu bar 1\n"
            "repeat with i in menu items of menu 1 of b\n"
            f"if (name of i as text) is in {_titles(titles)} then\n{then}\nend if\n"
            'end repeat\nend repeat\nreturn "missing"')

    def export_item(self) -> str:
        """"enabled", "disabled" or "missing": File > Export XML right now."""
        return self._menu('if enabled of i then\nreturn "enabled"\nend if\nreturn "disabled"')

    def panel_open(self) -> bool:
        return self._run(f'if my savePanel({_quote(self.app)}) is missing value then return "no"\n'
                         'return "yes"') == "yes"

    def _panel(self, body: str) -> str:
        return self._run(f"set p to my savePanel({_quote(self.app)})\n"
                         'if p is missing value then return "gone"\n'
                         f'tell application "System Events"\n{body}\nend tell')

    def panel_name(self) -> str:
        """The name Final Cut suggests: the project's own, for a project."""
        return self._panel('return value of my within(p, "saveAsNameTextField")')

    def folder_sheet_open(self) -> bool:
        return self._panel('repeat with s in sheets of p\nif my ident(s) is "GoToWindow" then return "yes"\n'
                           'end repeat\nreturn "no"') == "yes"

    # -- acting ----------------------------------------------------------------

    def bring_forward(self) -> None:
        self._in_app("set frontmost to true")

    def give_back(self, pid: int) -> None:
        self._run('tell application "System Events" to set frontmost of '
                  f"(first process whose unix id is {int(pid)}) to true")

    def focus_timeline(self) -> bool:
        """Window > Go To > Timeline. It moves the focus and nothing else.
        "Timeline" also names a show/hide item in another submenu, so the
        parent's title is matched too."""
        return self._in_app(
            "repeat with b in menu bar items of menu bar 1\n"
            "repeat with i in menu items of menu 1 of b\n"
            f"if (name of i as text) is in {_titles(GO_TO_TITLES)} then\n"
            "repeat with t in menu items of menu 1 of i\n"
            f"if (name of t as text) is in {_titles(TIMELINE_TITLES)} then\n"
            'if not (enabled of t) then return "no"\nclick t\nreturn "yes"\nend if\n'
            'end repeat\nend if\nend repeat\nend repeat\nreturn "no"') == "yes"

    def press_export(self) -> None:
        self._menu('click i\nreturn "clicked"')

    def open_folder_sheet(self) -> None:
        self._in_app('if frontmost then keystroke "g" using {command down, shift down}')

    def set_folder(self, folder: str) -> None:
        self._panel('repeat with s in sheets of p\nif my ident(s) is "GoToWindow" then\n'
                    f'set value of my within(s, "PathTextField") to {_quote(folder)}\n'
                    'end if\nend repeat\nreturn "ok"')

    def press_return(self) -> None:
        self._in_app("if frontmost then key code 36")

    def set_name(self, name: str) -> str:
        """Set the file name and return what the field then holds."""
        return self._panel(f'set f to my within(p, "saveAsNameTextField")\nset value of f to {_quote(name)}\n'
                           "return value of f")

    def panel_folder(self) -> str:
        return self._panel('return value of my within(p, "where popup")')

    def press_save(self) -> None:
        self._panel('click my within(p, "OKButton")\nreturn "ok"')

    def cancel(self) -> None:
        """Close the folder sheet if it is open, then the save panel."""
        self._panel('repeat with s in sheets of p\nif my ident(s) is "GoToWindow" then '
                    'click my within(s, "CloseButton")\nend repeat\ndelay 0.4\n'
                    'click my within(p, "CancelButton")\nreturn "ok"')


def host_app() -> str:
    """The app macOS holds responsible for this server: the one to switch on."""
    pid = os.getpid()
    name = ""
    for _ in range(12):
        try:
            row = subprocess.run(["ps", "-o", "ppid=,comm=", "-p", str(pid)],
                                 capture_output=True, text=True, timeout=5).stdout.strip()
        except (OSError, subprocess.TimeoutExpired):
            break
        if not row:
            break
        parent, _, command = row.partition(" ")
        found = re.search(r"/([^/]+)\.app/", command)
        if found and not found.group(1).startswith("Python"):  # Homebrew's python is a Python.app
            name = found.group(1)
        if not parent.isdigit() or int(parent) <= 1:
            break
        pid = int(parent)
    return name


def permission_message() -> str:
    app = host_app() or "the app you run this server from"
    return ("macOS does not let this server press Final Cut's menus yet. Open System Settings > Privacy & Security > "
            f"Accessibility and switch on {app}, then try again. Nothing was changed.")


def _refuse_if_dialog(windows: List[Window], in_front: bool) -> None:
    """Refuse while a dialog or sheet waits for an answer.

    A plain window of an app in the background can report the subrole
    AXDialog too (macOS 26.7, seen in TextEdit 2026-12-23), so the subrole
    counts only once the app is in front.
    """
    for window in windows:
        if window.modal or window.sheets or (in_front and window.subrole in ("AXDialog", "AXSystemDialog")):
            raise FetchRefusedError(f"A dialog is open in Final Cut Pro ({window.title or 'untitled'}). "
                                    "Answer or close it, then try again.")


def free_path(folder: Path, project: str, now: datetime) -> Path:
    """``<project> <date> <time>.fcpxmld`` in *folder*, under a name nothing there has."""
    stem = re.sub(r"[/:\\\x00-\x1f]", "-", project).strip(" .") or "Untitled"
    stem = f"{stem[:120]} {now:%Y-%m-%d %H.%M.%S}"
    path, count = folder / f"{stem}.fcpxmld", 2
    while path.exists() or path.with_suffix(".fcpxml").exists():
        path, count = folder / f"{stem} {count}.fcpxmld", count + 1
    return path


def read_back(path: Path) -> tuple:
    """(project name, FCPXML version) of an export that is one project and nothing else."""
    from .safe_xml import safe_parse

    root = safe_parse(str(path / "Info.fcpxml" if path.is_dir() else path)).getroot()
    projects = list(root.iter("project"))
    holders = [root] + list(root.iter("event"))
    clips = [child for holder in holders for child in holder if child.tag in _CLIP_TAGS]
    if len(projects) != 1 or clips:
        what = f"{plural(len(projects), 'project')} and {plural(len(clips), 'browser clip')}"
        raise FetchRefusedError(f"Final Cut exported {what}, not the one open project, so something else was selected. "
                           "Click in the timeline of the project you want, then try again.")
    return projects[0].get("name", ""), root.get("version", "")


def _wait(check: Callable[[], object], seconds: float, sleep: Callable[[float], None], step: float = 0.25):
    """*check*'s first true answer within *seconds*, else its last one."""
    answer = check()
    for _ in range(int(seconds / step)):
        if answer:
            break
        sleep(step)
        answer = check()
    return answer


def _written(path: Path) -> Optional[tuple]:
    """Size of everything saved so far, or None while the document is not there."""
    document = path / "Info.fcpxml" if path.suffix == ".fcpxmld" else path
    if not document.is_file():
        return None
    files = [p for p in path.rglob("*") if p.is_file()] if path.is_dir() else [path]
    return len(files), sum(p.stat().st_size for p in files)


def fetch(folder: Path, project: Optional[str] = None, desktop: Optional[Desktop] = None,
          sleep: Callable[[float], None] = time.sleep, now: Optional[datetime] = None) -> Fetched:
    """Export the open project into *folder* and return what was saved.

    *project*, when given, must be the open project's name. Raises
    :class:`FetchRefusedError`; whatever it opened by then has been closed again.
    """
    mac = desktop or Desktop()
    now = now or datetime.now().astimezone()
    if not mac.running():
        raise FetchRefusedError("Final Cut Pro is not running. Open your project there first; this never starts it.")
    if not mac.allowed():
        raise FetchRefusedError(permission_message())
    _refuse_if_dialog(mac.windows(), in_front=False)

    before = mac.front()
    pressed = False
    try:
        mac.bring_forward()
        if not _wait(mac.is_front, 3, sleep):
            raise FetchRefusedError("Final Cut Pro would not come to the front. Nothing was changed.")
        _refuse_if_dialog(mac.windows(), in_front=True)
        if not mac.focus_timeline():
            raise FetchRefusedError("Final Cut Pro has no timeline to go to. Open the project in the timeline first.")
        sleep(0.3)
        state = mac.export_item()
        if state != "enabled":
            why = "is greyed out" if state == "disabled" else "was not found in the menus"
            raise FetchRefusedError(f"File > Export XML {why}. Open the project in the timeline first.")
        pressed = True
        mac.press_export()
        if not _wait(mac.panel_open, PANEL_SECONDS, sleep):
            raise FetchRefusedError("Final Cut Pro did not show its Export XML panel.")
        suggested = mac.panel_name()
        if project and suggested != project:
            raise FetchRefusedError(f"Final Cut would export \"{suggested}\", not \"{project}\". Open that project "
                               "in the timeline, or leave the name out.")
        folder.mkdir(parents=True, exist_ok=True)
        target = free_path(folder, suggested, now)
        _go_to_folder(mac, folder, sleep)
        if mac.set_name(target.stem) != target.stem:
            raise FetchRefusedError("The Export XML panel did not take the file name.")
        mac.press_save()
        saved = _wait_for_file(mac, target, sleep)
        pressed = False
    finally:
        if pressed and mac.panel_open():
            mac.cancel()
        if before:
            _quietly(lambda: mac.give_back(before))
    try:
        name, version = read_back(saved)
        if project and name != project:
            raise FetchRefusedError(f"Final Cut exported \"{name}\", not \"{project}\".")
    except Exception:
        # Written by this call, under a name that did not exist: moved out of
        # the editor's folder, not deleted.
        shutil.move(str(saved), tempfile.mkdtemp(prefix="fcp-mcp-wrong-export-"))
        raise
    return Fetched(str(saved), name, now, version)


def _go_to_folder(mac: Desktop, folder: Path, sleep: Callable[[float], None]) -> None:
    if not mac.is_front():
        raise FetchRefusedError("Another app came to the front, so the export was cancelled. Try again.")
    mac.open_folder_sheet()
    if not _wait(mac.folder_sheet_open, 5, sleep):
        raise FetchRefusedError("The Export XML panel did not open Go to Folder.")
    mac.set_folder(str(folder))
    sleep(0.7)
    if not mac.is_front():
        raise FetchRefusedError("Another app came to the front, so the export was cancelled. Try again.")
    mac.press_return()
    if not _wait(lambda: not mac.folder_sheet_open(), 5, sleep):
        raise FetchRefusedError(f"Final Cut could not go to {folder}.")
    if mac.panel_folder() != folder.name:
        raise FetchRefusedError(f"The Export XML panel did not switch to {folder}.")


def _wait_for_file(mac: Desktop, target: Path, sleep: Callable[[float], None]) -> Path:
    """The finished export: present, and the same size twice, half a second apart."""
    options = (target, target.with_suffix(".fcpxml"))
    last = None
    for _ in range(int(SAVE_SECONDS / 0.5)):
        for path in options:
            size = _written(path)
            if size is not None and size == last:
                return path
            if size is not None:
                last = size
        sleep(0.5)
    raise FetchRefusedError(f"Final Cut Pro did not finish writing {target.name} in {SAVE_SECONDS} seconds.")


def _quietly(action: Callable[[], None]) -> None:
    try:
        action()
    except RuntimeError:
        pass
