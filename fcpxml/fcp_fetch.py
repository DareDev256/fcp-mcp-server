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
- Two keystrokes only, Go to Folder and Return. The script that sends one first
  reads that Final Cut is in front and that its panel (for Return, the folder
  sheet holding the exact path) is open, and sends nothing if not. Everything
  else is set through Accessibility.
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
import threading
import time
import xml.etree.ElementTree as ET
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

PANEL_SECONDS = 30
SAVE_SECONDS = 180
_FIELD, _RECORD = "\x1f", "\x1e"
_GONE = "\x1egone"
_ONE_AT_A_TIME = threading.Lock()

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


def _find_item(menu: str, titles, name: str, then: str) -> str:
    """Script text: for each item of *menu* called one of *titles*, run *then*
    with *name* set to it. The names are read in one go: asking item by item
    took 10 s for Final Cut's menus."""
    return (f"set {name}Names to name of menu items of {menu}\n"
            f"repeat with {name}At from 1 to count of {name}Names\n"
            f"if (item {name}At of {name}Names) is in {_titles(titles)} then\n"
            f"set {name} to menu item {name}At of {menu}\n{then}\nend if\nend repeat\n")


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
      repeat with box in sheets of w
        if my ident(box) is "save-panel" then return contents of box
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
            if "-1743" in err:
                raise FetchRefusedError(permission_message("Automation", "turn on System Events under"))
            if "-25211" in err or "assistive" in err:
                raise FetchRefusedError(permission_message())
            raise FetchRefusedError(f"Final Cut Pro did not answer as expected: {err or 'no reason given'}")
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
        """The process id of the app in front, 0 when nothing is."""
        said = self._run('try\ntell application "System Events" to return unix id of '
                         "(first process whose frontmost is true)\nend try\nreturn 0")
        return int(said) if said.isdigit() else 0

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
        """Run *then* with ``i`` set to the menu item called one of *titles*."""
        return self._in_app(
            "repeat with b in menu bar items of menu bar 1\n"
            + _find_item("menu 1 of b", titles, "i", then) +
            'end repeat\nreturn "missing"')

    def export_item(self) -> str:
        """"enabled", "disabled" or "missing": File > Export XML right now."""
        return self._menu('if enabled of i then\nreturn "enabled"\nend if\nreturn "disabled"')

    def panel_open(self) -> bool:
        return self._run(f'if my savePanel({_quote(self.app)}) is missing value then return "no"\n'
                         'return "yes"') == "yes"

    def _panel(self, body: str) -> str:
        """Run *body* with ``p`` set to the open save panel."""
        said = self._run(f"set p to my savePanel({_quote(self.app)})\n"
                         f'if p is missing value then return "{_GONE}"\n'
                         f'tell application "System Events"\n{body}\nend tell')
        if said == _GONE:
            raise FetchRefusedError("The Export XML panel was closed, so nothing was saved. Try again.")
        return said

    def _in_folder_sheet(self, body: str) -> str:
        """Run *body* with ``box`` set to the panel's Go to Folder sheet, or return "no"."""
        return self._panel(f'repeat with box in sheets of p\nif my ident(box) is "GoToWindow" then\n{body}\n'
                           'end if\nend repeat\nreturn "no"')

    def _front_guard(self, keys: str) -> str:
        return (f"tell process {_quote(self.app)}\nif not frontmost then return \"behind\"\n{keys}\nend tell\n"
                'return "sent"')

    def panel_name(self) -> str:
        """The name Final Cut suggests: the project's own, for a project."""
        return self._panel('return value of my within(p, "saveAsNameTextField")')

    def folder_sheet_open(self) -> bool:
        return self._in_folder_sheet('return "yes"') == "yes"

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
        go = _find_item("menu 1 of i", TIMELINE_TITLES, "t",
                        'if not (enabled of t) then return "no"\nclick t\nreturn "yes"')
        return self._menu(f"if (count of menus of i) > 0 then\n{go}end if", GO_TO_TITLES) == "yes"

    def press_export(self) -> bool:
        return self._menu('click i\nreturn "clicked"') == "clicked"

    def open_folder_sheet(self) -> bool:
        """Shift-Cmd-G in the open save panel. False when another app is in front."""
        return self._panel(self._front_guard('keystroke "g" using {command down, shift down}')) == "sent"

    def set_folder(self, folder: str) -> None:
        self._in_folder_sheet(f'set value of my within(box, "PathTextField") to {_quote(folder)}\nreturn "ok"')

    def press_return(self, folder: str) -> bool:
        """Return in the folder sheet, only while it is open and holds *folder*."""
        return self._in_folder_sheet(
            f'if (value of my within(box, "PathTextField")) is not {_quote(folder)} then return "no"\n'
            + self._front_guard("key code 36")) == "sent"

    def shown_name(self, folder: Path) -> str:
        """The folder's name as macOS shows it: ~/Movies is "Filme" in German."""
        try:
            return self._shown_name(folder) or folder.name
        except subprocess.TimeoutExpired:
            return folder.name

    def _shown_name(self, folder: Path) -> str:
        proc = subprocess.run(
            ["osascript", "-l", "JavaScript", "-e", "function run(a) { ObjC.import('Foundation'); "
             "return $.NSFileManager.defaultManager.displayNameAtPath(a[0]).js }", str(folder)],
            capture_output=True, text=True, timeout=20)
        return proc.stdout.rstrip("\n")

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
        _quietly(lambda: self._in_folder_sheet('click my within(box, "CloseButton")\ndelay 0.4\nreturn "ok"'))
        self._panel('click my within(p, "CancelButton")\nreturn "ok"')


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


def permission_message(pane: str = "Accessibility", switch_on: str = "switch on") -> str:
    app = host_app() or "the app you run this server from"
    return ("macOS does not let this server press Final Cut's menus yet. Open System Settings > Privacy & Security > "
            f"{pane} and {switch_on} {app}, then try again. Nothing was changed.")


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
    # A file name holds 255 bytes, and one character can take four.
    stem = stem.encode("utf-8")[:140].decode("utf-8", "ignore").strip()
    stem = f"{stem} {now:%Y-%m-%d %H.%M.%S}"
    path, count = folder / f"{stem}.fcpxmld", 2
    while path.exists() or path.with_suffix(".fcpxml").exists():
        path, count = folder / f"{stem} {count}.fcpxmld", count + 1
    return path


def read_back(path: Path) -> tuple:
    """(project name, FCPXML version) of an export that is one project and nothing else."""
    root = _document(path)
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
    if not _ONE_AT_A_TIME.acquire(blocking=False):
        raise FetchRefusedError("Another fetch is using Final Cut Pro right now. Wait for it to finish.")
    try:
        return _fetch(folder, project, desktop or Desktop(), sleep, now or datetime.now().astimezone())
    finally:
        _ONE_AT_A_TIME.release()


def _fetch(folder: Path, project: Optional[str], mac: Desktop, sleep: Callable[[float], None],
           now: datetime) -> Fetched:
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
        if not mac.press_export():
            raise FetchRefusedError("File > Export XML was not found in the menus. Try again.")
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
    except Exception as problem:
        if pressed and not _close_panel(mac, sleep):
            raise FetchRefusedError(f"{problem} Final Cut's Export XML panel may still be open: close it there.") from problem
        raise
    finally:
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


def _close_panel(mac: Desktop, sleep: Callable[[float], None]) -> bool:
    """Close the save panel, also one that opens late or needs asking twice.
    False when it is still there, or nobody could tell."""
    try:
        for _ in range(3):
            if not _wait(mac.panel_open, 2, sleep):
                return True
            _quietly(mac.cancel)
            if _wait(lambda: not mac.panel_open(), 2, sleep):
                return True
    except Exception:
        pass
    return False


def _go_to_folder(mac: Desktop, folder: Path, sleep: Callable[[float], None]) -> None:
    behind = "Another app came to the front, so the export was cancelled. Try again."
    if not mac.open_folder_sheet():
        raise FetchRefusedError(behind)
    if not _wait(mac.folder_sheet_open, 5, sleep):
        raise FetchRefusedError("The Export XML panel did not open Go to Folder.")
    mac.set_folder(str(folder))
    sleep(0.7)
    if not mac.press_return(str(folder)):
        raise FetchRefusedError(behind if not mac.is_front() else
                                "The Export XML panel did not take the folder, so nothing was saved.")
    if not _wait(lambda: not mac.folder_sheet_open(), 5, sleep):
        raise FetchRefusedError(f"Final Cut could not go to {folder}.")
    if mac.panel_folder() not in (folder.name, mac.shown_name(folder)):
        raise FetchRefusedError(f"The Export XML panel did not switch to {folder}.")


def _wait_for_file(mac: Desktop, target: Path, sleep: Callable[[float], None]) -> Path:
    """The finished export: it reads as XML and held one size for a second."""
    options = (target, target.with_suffix(".fcpxml"))
    last, held = None, 0
    for turn in range(int(SAVE_SECONDS / 0.5)):
        if last is None and turn >= 60 and mac.panel_open():
            raise FetchRefusedError("Final Cut Pro is asking something in its Export XML panel, so nothing was "
                                    "saved. Is the disk full, or the folder read-only?")
        for path in options:
            size = _written(path)
            if size is None:
                continue
            held = held + 1 if size == last else 0
            last = size
            if held >= 2 and _reads_as_xml(path):
                return path
        sleep(0.5)
    raise FetchRefusedError(f"Final Cut Pro did not finish writing {target.name} in {plural(SAVE_SECONDS, 'second')}. "
                            "Look for a message in Final Cut Pro.")


def _reads_as_xml(path: Path) -> bool:
    try:
        _document(path)
        return True
    except (ET.ParseError, OSError):
        return False


def _document(path: Path) -> ET.Element:
    from .safe_xml import safe_parse

    return safe_parse(str(path / "Info.fcpxml" if path.is_dir() else path)).getroot()


def _quietly(action: Callable[[], None]) -> None:
    try:
        action()
    except RuntimeError:
        pass
