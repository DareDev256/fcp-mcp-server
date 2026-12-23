"""Fetching the open project: the order of events and every refusal.

A stand-in Mac plays Final Cut, so the real one is never driven from a test.
What only the real app can show (its menus, its panel) was checked by hand;
docs/fetch-validation.md has the run.
"""

import asyncio
import shutil
import sqlite3
import subprocess
from datetime import datetime
from pathlib import Path

import pytest

import server
import tools.watch as watch_mod
from fcpxml import fcp_fetch, fcp_library, live
from fcpxml.fcp_fetch import FetchRefusedError, Window, fetch

REAL_TOOL = fcp_library.tool_path()  # read before conftest hides the installed app
NOW = datetime(2026, 12, 23, 9, 30, 5)
PROJECT = '<project name="{name}"><sequence format="r1" duration="4s"><spine><gap duration="4s"/></spine></sequence></project>'
DOC = ('<?xml version="1.0" encoding="UTF-8"?><!DOCTYPE fcpxml><fcpxml version="1.15"><resources>'
       '<format id="r1" frameDuration="1/30s" width="640" height="360"/></resources>'
       '<library location="file:///L.fcpbundle/"><event name="E">{body}</event></library></fcpxml>')
CLIP = '<asset-clip name="Loose" ref="r9" duration="1s"/>'


class Mac:
    """Final Cut, as far as fetch can tell. Records every press in order."""

    def __init__(self, **over):
        self.log, self.panel, self.sheet, self.name, self.where = [], False, False, "My Cut", "Documents"
        self.typed, self.fronted, self.saved_to = None, 777, None
        self.state = {"running": True, "allowed": True, "windows": [Window("Final Cut Pro", "AXStandardWindow", False, 0)],
                      "timeline": True, "item": "enabled", "shows_panel": True, "body": PROJECT.format(name="My Cut"),
                      "steal_at": None, "flat": False, "takes_folder": True, "late": 0,
                      "gone_at": None, "stuck": 0, "shown": None, "drops_item": False, "save_asks": False}
        self.state.update(over)

    def _do(self, what):
        self.log.append(what)
        if self.state["steal_at"] == what:
            self.fronted = 555
        if self.state["gone_at"] == what:
            self.panel = self.sheet = False

    def _need_panel(self):
        if not self.panel:
            raise FetchRefusedError("The Export XML panel was closed")

    def running(self): return self.state["running"]
    def allowed(self): return self.state["allowed"]
    def windows(self): return self.state["windows"]
    def front(self): return self.fronted
    def is_front(self): return self.fronted == 1
    def export_item(self): return self.state["item"]
    def shown_name(self, folder): return self.state["shown"] or folder.name

    def panel_open(self):
        if self.state["late"] and "export" in self.log:  # a busy library: the panel comes later
            self.state["late"] -= 1
            self.panel = self.state["late"] == 0
        return self.panel

    def panel_name(self):
        self._need_panel()
        return self.name

    def folder_sheet_open(self):
        self._need_panel()
        return self.sheet

    def panel_folder(self):
        self._need_panel()
        return self.where

    def bring_forward(self):
        self.fronted = 1
        self._do("forward")

    def give_back(self, pid):
        self.fronted = pid
        self._do("give back")

    def focus_timeline(self):
        self._do("timeline")
        return self.state["timeline"]

    def press_export(self):
        if self.state["drops_item"]:
            return False
        self.panel = self.state["shows_panel"] and not self.state["late"]
        self._do("export")
        return True

    def open_folder_sheet(self):
        self._need_panel()
        if not self.is_front():
            return False
        self.sheet = True
        self._do("folder sheet")
        return True

    def set_folder(self, folder):
        self.typed = Path(folder)
        self._do("folder")

    def press_return(self, folder):
        self._need_panel()
        if not self.is_front() or not self.sheet or str(self.typed) != folder:
            return False
        self.sheet = False
        if self.state["takes_folder"]:
            self.where = self.shown_name(self.typed)
        self._do("return")
        return True

    def set_name(self, name):
        self.name = name
        self._do("name")
        return name

    def press_save(self):
        if self.state["save_asks"]:  # an alert over the panel: disk full, no permission
            return
        self.panel = False
        path = self.typed / f"{self.name}.fcpxml{'' if self.state['flat'] else 'd'}"
        assert not path.exists(), "saved over an existing file"
        if self.state["flat"]:
            path.write_text(DOC.format(body=self.state["body"]))
        else:
            path.mkdir()
            (path / "Info.fcpxml").write_text(DOC.format(body=self.state["body"]))
        self._do("save")

    def cancel(self):
        self._do("cancel")
        if self.state["stuck"]:
            self.state["stuck"] -= 1
            raise RuntimeError("no such button")
        self.panel = self.sheet = False


def _fetch(mac, folder, project=None):
    return fetch(folder, project, desktop=mac, sleep=lambda s: None, now=NOW)


@pytest.mark.parametrize("flat", [False, True])
def test_the_open_project_is_saved_named_and_timed(tmp_path, flat):
    mac = Mac(flat=flat)
    got = _fetch(mac, tmp_path)
    assert (got.project, got.exported_at, got.fcpxml_version) == ("My Cut", NOW, "1.15")
    assert Path(got.path).name == "My Cut 2026-12-23 09.30.05.fcpxml" + ("" if flat else "d")
    assert mac.log == ["forward", "timeline", "export", "folder sheet", "folder", "return", "name", "save", "give back"]
    assert mac.fronted == 777  # whatever the person was using is back in front


@pytest.mark.parametrize("over, says", [
    ({"running": False}, "not running"),
    ({"allowed": False}, "Accessibility"),
    ({"windows": [Window("Share", "AXDialog", True, 0)]}, "dialog is open in Final Cut Pro (Share)"),
    ({"windows": [Window("Main", "AXStandardWindow", False, 1)]}, "dialog is open"),
    ({"windows": [Window("", "AXStandardWindow", True, 0)]}, "dialog is open"),
])
def test_refused_before_anything_is_touched(tmp_path, over, says):
    mac = Mac(**over)
    with pytest.raises(FetchRefusedError, match=".*") as refusal:
        _fetch(mac, tmp_path)
    assert says in str(refusal.value)
    assert mac.log == [] and list(tmp_path.iterdir()) == []


def test_a_plain_window_that_reads_as_a_dialog_in_the_background_is_not_one(tmp_path):
    class Background(Mac):
        def windows(self):
            return [Window("Final Cut Pro", "AXStandardWindow" if self.is_front() else "AXDialog", False, 0)]
    assert _fetch(Background(), tmp_path).project == "My Cut"


@pytest.mark.parametrize("over, project, says", [
    ({"windows": [Window("Share", "AXDialog", False, 0)]}, None, "dialog is open in Final Cut Pro (Share)"),
    ({"timeline": False}, None, "no timeline"),
    ({"item": "disabled"}, None, "greyed out"),
    ({"item": "missing"}, None, "not found"),
    ({"shows_panel": False}, None, "did not show"),
    ({"late": 126}, None, "did not show"),  # it opens just after the wait ended
    ({"save_asks": True}, None, "asking something"),
    ({"drops_item": True}, None, "not found"),
    ({"stuck": 1, "takes_folder": False}, None, "did not switch"),  # Cancel fails once
    ({"gone_at": "folder sheet"}, None, "panel was closed"),
    ({"gone_at": "folder"}, None, "panel was closed"),
    ({}, "Other Cut", 'would export "My Cut", not "Other Cut"'),
    ({"takes_folder": False}, None, "did not switch"),
    ({"steal_at": "export"}, None, "Another app came to the front"),
    ({"steal_at": "folder"}, None, "Another app came to the front"),
])
def test_refused_on_the_way_closes_the_panel_and_saves_nothing(tmp_path, over, project, says):
    mac = Mac(**over)
    with pytest.raises(FetchRefusedError) as refusal:
        _fetch(mac, tmp_path, project)
    assert says in str(refusal.value)
    late = [mac.panel_open() for _ in range(9)]  # nothing appears once it has let go
    assert "save" not in mac.log and not any(late) and not mac.sheet
    assert mac.log[-1] == "give back" and list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("body", [
    PROJECT.format(name="A") + PROJECT.format(name="B"),  # an event was selected
    CLIP,  # a browser clip was selected
    PROJECT.format(name="A") + CLIP,
    "",
])
def test_an_export_that_is_not_one_project_is_refused_and_not_left_behind(tmp_path, body):
    with pytest.raises(FetchRefusedError, match="something else was selected"):
        _fetch(Mac(body=body), tmp_path)
    assert list(tmp_path.iterdir()) == []


def test_an_existing_file_is_never_reused(tmp_path):
    first = _fetch(Mac(), tmp_path)
    before = (Path(first.path) / "Info.fcpxml").read_bytes()
    second = _fetch(Mac(), tmp_path)
    assert Path(second.path).name == "My Cut 2026-12-23 09.30.05 2.fcpxmld"
    assert (Path(first.path) / "Info.fcpxml").read_bytes() == before


@pytest.mark.parametrize("name", ["../../etc/x:y", "あ" * 200, "é" * 200, "🎬" * 200, "...", ""])
def test_any_project_name_becomes_a_file_in_the_folder(tmp_path, name):
    path = fcp_fetch.free_path(tmp_path, name, NOW)
    path.mkdir()
    assert path.parent == tmp_path and path.is_dir() and path.name.endswith(".fcpxmld")


def test_a_folder_macos_shows_under_another_name_is_accepted(tmp_path):
    assert _fetch(Mac(shown="Filme"), tmp_path).project == "My Cut"


def test_a_half_written_export_is_waited_for(tmp_path):
    class Slow(Mac):
        def press_save(self):
            super().press_save()
            self.document = self.typed / f"{self.name}.fcpxmld" / "Info.fcpxml"
            self.whole = self.document.read_text()
            self.document.write_text(self.whole[:200])

    mac, naps = Slow(), []

    def nap(seconds):
        naps.append(seconds)
        if hasattr(mac, "whole") and len(naps) > 12:  # long after the size stopped moving
            mac.document.write_text(mac.whole)
    assert fetch(tmp_path, None, desktop=mac, sleep=nap, now=NOW).project == "My Cut"


def test_two_fetches_never_share_final_cut(tmp_path):
    class Busy(Mac):
        def focus_timeline(self):
            with pytest.raises(FetchRefusedError, match="Another fetch"):
                _fetch(Mac(), tmp_path)
            return super().focus_timeline()
    assert _fetch(Busy(), tmp_path).project == "My Cut"
    assert _fetch(Mac(), tmp_path).project == "My Cut"  # and it is free again


def test_the_two_macos_permissions_are_told_apart(monkeypatch):
    for code, pane in (("(-1743)", "Automation"), ("(-25211)", "Accessibility")):
        monkeypatch.setattr(fcp_fetch.subprocess, "run", lambda *a, _c=code, **k: subprocess.CompletedProcess(a, 1, "", _c))
        with pytest.raises(FetchRefusedError, match=f"Security > {pane}"):
            fcp_fetch.Desktop()._run("x")


def test_a_failed_name_lookup_falls_back_to_the_folders_own(monkeypatch, tmp_path):
    def slow(*a, **k):
        raise subprocess.TimeoutExpired("osascript", 20)
    for fake in (slow, lambda *a, **k: subprocess.CompletedProcess(a, 1, "", "broken")):
        monkeypatch.setattr(fcp_fetch.subprocess, "run", fake)
        assert fcp_fetch.Desktop().shown_name(tmp_path / "Movies") == "Movies"
    with pytest.raises(FetchRefusedError, match="did not answer as expected: broken"):
        fcp_fetch.Desktop()._run("x")


def test_no_key_is_sent_without_its_guards(monkeypatch):
    """The checks and the key are one script: Final Cut in front, its panel
    open and, for Return, the folder sheet holding the exact path."""
    sent = []
    monkeypatch.setattr(fcp_fetch.Desktop, "_run", lambda self, body, timeout=20: sent.append(body) or "sent")
    mac = fcp_fetch.Desktop()
    assert mac.open_folder_sheet() and mac.press_return("/a b")
    for script, key in zip(sent, ("keystroke", "key code 36")):
        before = script[:script.index(key)]
        assert "if p is missing value then return" in before and "if not frontmost then return" in before
    assert '"GoToWindow" then' in sent[1] and 'is not "/a b" then return "no"' in sent[1]
    monkeypatch.setattr(fcp_fetch.Desktop, "_run", lambda self, body, timeout=20: fcp_fetch._GONE)
    with pytest.raises(FetchRefusedError, match="panel was closed"):
        mac.panel_name()


def test_text_from_outside_cannot_break_out_of_the_script(monkeypatch):
    sent = []
    monkeypatch.setattr(fcp_fetch.Desktop, "_run", lambda self, body, timeout=20: sent.append(body) or "ok")
    fcp_fetch.Desktop().set_name('x" & (do shell script "id") & "')
    assert '\\" & (do shell script \\"id\\") & \\"' in sent[0]


@pytest.mark.skipif(shutil.which("osacompile") is None, reason="macOS only")
def test_every_script_compiles(monkeypatch, tmp_path):
    """osacompile reads the script and runs nothing."""
    sent = []
    monkeypatch.setattr(fcp_fetch.Desktop, "_run", lambda self, body, timeout=20: sent.append(body) or "1")
    monkeypatch.setattr(live, "fcp_app_name", lambda: "Finder")  # any app that is always there
    mac = fcp_fetch.Desktop()
    for call in (mac.allowed, mac.front, mac.is_front, mac.windows, mac.export_item, mac.panel_open, mac.panel_name,
                 mac.folder_sheet_open, mac.bring_forward, mac.focus_timeline, mac.press_export, mac.open_folder_sheet,
                 mac.panel_folder, mac.press_save, mac.cancel):
        call()
    mac.give_back(1)
    mac.set_folder('/tmp/a "b"')
    mac.press_return('/tmp/a "b"')
    mac.set_name("x")
    script = "\n".join(f"on step{i}()\n{body}\nend step{i}" for i, body in enumerate(sent))
    done = subprocess.run(["osacompile", "-o", str(tmp_path / "x.scpt"), "-e", fcp_fetch._HANDLERS + script],
                          capture_output=True, text=True, timeout=60)
    assert len(sent) == 20 and done.returncode == 0, done.stderr


# -- the tool ------------------------------------------------------------------

def _call(action, args):
    return asyncio.run(server.call_tool("watch", {"action": action, "args": args}))[0].text


@pytest.fixture
def tool(monkeypatch, tmp_path):
    monkeypatch.setattr(server, "LIST_ROOTS", [])
    watch_mod._SCREEN.clear()
    yield tmp_path
    watch_mod._SCREEN.clear()


def test_the_reply_names_the_project_the_time_and_the_file(tool, monkeypatch):
    monkeypatch.setattr(fcp_fetch, "fetch", lambda folder, project: _fetch(Mac(), folder, project))
    pushed = []
    monkeypatch.setattr(server, "_autopush_enabled", lambda: True)
    monkeypatch.setattr(server, "_maybe_autopush", lambda path: pushed.append(path) or "")
    reply = _call("fetch_open_project", {"directory": str(tool)})
    assert "Project: My Cut" in reply and "Fetched: 2026-12-23 09:30:05" in reply
    assert str(tool / "My Cut 2026-12-23 09.30.05.fcpxmld") in reply and "sha256" in reply
    assert pushed == []  # what came from Final Cut is not sent straight back


def test_a_no_in_the_dialog_opens_nothing(tool, monkeypatch):
    async def says_no(*_):
        return watch_mod.interactive.Answer("accept", {"screen": "no"})
    monkeypatch.setattr(watch_mod.interactive, "can_ask", lambda: True)
    monkeypatch.setattr(watch_mod.interactive, "ask", says_no)
    monkeypatch.setattr(fcp_fetch, "fetch", lambda *a: pytest.fail("fetched after a no"))
    assert "you said no" in _call("fetch_open_project", {"directory": str(tool)})


# -- a saved project, without Final Cut -----------------------------------------

@pytest.fixture
def library(tmp_path, monkeypatch):
    """A library with media inside it, and a stand-in fcptool that rewrites
    what it opens (the real one does) and lists the media as inside its copy."""
    lib = tmp_path / "Mine.fcpbundle"
    for path in ("CurrentVersion.flexolibrary", "E/CurrentVersion.fcpevent", "E/One/CurrentVersion.fcpevent"):
        (lib / path).parent.mkdir(parents=True, exist_ok=True)
        base = sqlite3.connect(lib / path)
        base.execute("create table t (x)")
        base.commit()
        base.close()
    (lib / "E/Original Media").mkdir()
    (lib / "E/Original Media/in.mov").write_bytes(b"movie")
    (tmp_path / "far.mov").write_bytes(b"movie")
    (lib / "E/Original Media/link.mov").symlink_to(tmp_path / "far.mov")
    doc = DOC.format(body='<asset-clip ref="r3" duration="1s"/>' + PROJECT.format(name="One").replace(
        "<gap", '<asset-clip ref="r2" duration="1s"/><asset-clip ref="r3" duration="1s"/><gap')
        + PROJECT.format(name="Two") + '</event><event name="F">' + PROJECT.format(name="Two"))
    assets = "".join(f'<asset id="{i}" name="r4" format="r1"><media-rep kind="original-media" '
                     f'src="@@/E/Original%20Media/{f}"><bookmark>Q09QWQ==</bookmark></media-rep></asset>'
                     for i, f in (("r2", "in.mov"), ("r3", "link.mov"), ("r4", "unused.mov")))
    (tmp_path / "doc.xml").write_text(doc.replace("</resources>", assets + "</resources>"))
    tool = tmp_path / "fcptool"
    tool.write_text(f"""#!/bin/sh
[ -e "$3/E/Original Media" ] && exit 9
echo touched > "$3/CurrentVersion.flexolibrary"
mkdir "$5"; sed "s|@@|file://$3|g" "{tmp_path}/doc.xml" > "$5/Info.fcpxml"
""")
    tool.chmod(0o755)
    monkeypatch.setattr(fcp_library, "tool_path", lambda: tool)
    return lib


def _bytes(folder):
    return {p: p.read_bytes() for p in sorted(folder.rglob("*")) if p.is_file()}


def test_a_saved_project_is_read_and_the_library_is_untouched(library, tool):
    before = _bytes(library)
    reply = _call("fetch_project", {"library": str(library), "project": "One", "directory": str(tool)})
    assert "Project: One" in reply and "From event E in Mine.fcpbundle" in reply and "saved" in reply
    assert _bytes(library) == before
    (saved,) = tool.glob("One *.fcpxmld")
    xml = (saved / "Info.fcpxml").read_text()
    assert xml.count("<project") == 1 and 'name="One"' in xml and xml.count("<event") == 1
    assert "unused.mov" not in xml  # only the media this project uses, whatever else is called r4
    assert "bookmark" not in xml  # it would lead back to the copy
    assert f"file://{str(library.resolve()).replace(' ', '%20')}/E/Original%20Media/in.mov" in xml
    assert (tool / "far.mov").resolve().as_uri() in xml  # a linked file reads as the file it links to
    assert "fcp-mcp-library-" not in xml  # nothing points into the copy that is gone


def test_a_library_with_a_write_ahead_log_is_read_without_a_trace(library, tool):
    """SQLite writes a -shm beside a database in that mode, even to read it."""
    live_db = tool / "live.db"
    writer = sqlite3.connect(live_db)
    writer.execute("create table t (x)")
    writer.execute("pragma journal_mode=wal")
    writer.execute("insert into t values (42)")
    writer.commit()  # stays in the -wal while this connection is open: copied now, it is a library after a crash
    shutil.copy(live_db, library / "E/CurrentVersion.fcpevent")
    shutil.copy(f"{live_db}-wal", library / "E/CurrentVersion.fcpevent-wal")
    before = _bytes(library)
    dest = tool / "copy"
    assert fcp_library.copy_databases(library, dest) == 3
    assert _bytes(library) == before
    assert sqlite3.connect(dest / "E/CurrentVersion.fcpevent").execute("select x from t").fetchall() == [(42,)]


def test_media_folders_are_not_walked(library, tool):
    (library / "E/Render Files").mkdir()
    (library / "E/Render Files/CurrentVersion.fcpevent").write_bytes(b"x")
    fcp_library.copy_databases(library, tool / "copy")
    assert not (tool / "copy/E/Render Files").exists()


def test_accents_spelled_two_ways_are_one_path(tmp_path):
    import unicodedata
    copy, real = tmp_path / unicodedata.normalize("NFD", "Café"), tmp_path / "Real"
    src = "file://" + str(tmp_path / unicodedata.normalize("NFC", "Café") / "a.mov").replace("é", "%C3%A9")
    assert fcp_library._real_media(src, copy, real) == f"file://{real}/a.mov"


def test_a_library_outside_the_allowed_folders_is_refused(library, tool, monkeypatch):
    (tool / "allowed").mkdir()
    monkeypatch.setattr(server, "LIST_ROOTS", [str(tool / "allowed")])
    reply = _call("fetch_project", {"library": str(library), "project": "One"})
    assert "Project: One" not in reply and list((tool / "allowed").iterdir()) == []


def test_a_repeated_name_is_never_guessed(library, tool):
    reply = _call("fetch_project", {"library": str(library), "project": "Two", "directory": str(tool)})
    assert "More than one project" in reply and "event E" in reply and "event F" in reply
    assert "Project: Two" in _call("fetch_project", {
        "library": str(library), "project": "Two", "event": "F", "directory": str(tool)})
    assert "No project matches" in _call("fetch_project", {
        "library": str(library), "project": "Nope", "directory": str(tool)})


def test_no_fcptool_and_not_a_library_say_so(library, tool, monkeypatch):
    (tool / "x.fcpbundle").mkdir()
    assert "Not a Final Cut Pro library" in _call("fetch_project", {"library": str(tool / "x.fcpbundle")})
    monkeypatch.setattr(fcp_library, "tool_path", lambda: None)
    assert "13.0 or later" in _call("fetch_project", {"library": str(library)})


@pytest.mark.skipif(REAL_TOOL is None,
                    reason="Final Cut Pro 13 is not installed")
def test_apples_own_tool_still_reads_a_copy_of_the_databases_alone(tmp_path, monkeypatch):
    """The real fcptool on a library it makes itself, in this test's folder."""
    monkeypatch.setattr(fcp_library, "tool_path", lambda: REAL_TOOL)
    document = tmp_path / "in.fcpxml"
    document.write_text(DOC.format(body=PROJECT.format(name="Real").replace("<gap", '<gap offset="0s" name="Gap"'))
                        .replace('<library location="file:///L.fcpbundle/">', "<library>"))
    library = tmp_path / "Real.fcpbundle"
    made = subprocess.run([str(REAL_TOOL), "xml", "import", str(document), "--new", str(library)],
                          capture_output=True, text=True, timeout=120)
    assert library.is_dir(), made.stderr
    before = _bytes(library)
    project, path = fcp_library.export_project(str(library), tmp_path / "out")
    assert project.name == "Real" and _bytes(library) == before
    assert fcp_fetch.read_back(path)[0] == "Real"


def test_a_closed_library_in_write_ahead_mode_gets_no_file_beside_it(library, tool):
    """No -wal on disk, yet the header says write-ahead: SQLite would still write a -shm to read it."""
    db = library / "E/CurrentVersion.fcpevent"
    db.unlink()
    writer = sqlite3.connect(db)
    writer.execute("pragma journal_mode=wal")
    writer.execute("create table t (x)")
    writer.execute("insert into t values (7)")
    writer.commit()
    writer.close()  # folds the log back in and removes it
    assert not db.with_name(db.name + "-wal").exists()
    before, seen = _bytes(library), []
    real = sqlite3.connect

    def connect(target, *args, **kwargs):
        seen.append(str(target))
        return real(target, *args, **kwargs)

    fcp_library.sqlite3 = type("Sqlite", (), {"connect": staticmethod(connect)})
    try:
        fcp_library.copy_databases(library, tool / "copy")
    finally:
        fcp_library.sqlite3 = sqlite3
    assert not any("E/CurrentVersion.fcpevent" in target and "copy" not in target for target in seen)
    assert _bytes(library) == before
    assert real(tool / "copy/E/CurrentVersion.fcpevent").execute("select x from t").fetchall() == [(7,)]


def test_a_library_that_changes_under_the_copy_is_read_again_or_refused(tool, monkeypatch):
    source, log, target = tool / "a.db", tool / "a.db-wal", tool / "copy.db"
    source.write_bytes(b"one")
    log.write_bytes(b"log one")
    monkeypatch.setattr(fcp_library.time, "sleep", lambda s: None)
    real, changes = shutil.copyfile, [1]

    def copyfile(src, dst):
        real(src, dst)
        if src == source and changes and changes[0]:
            changes[0] -= 1
            source.write_bytes(source.read_bytes() + b" more")  # a checkpoint between the two copies

    monkeypatch.setattr(fcp_library.shutil, "copyfile", copyfile)
    fcp_library._copy_pair(source, log, target)
    assert target.read_bytes() == source.read_bytes() == b"one more"
    changes[0] = 99
    with pytest.raises(fcp_library.LibraryReadError, match="kept changing"):
        fcp_library._copy_pair(source, log, target)


def test_a_panel_that_will_not_close_is_said(tmp_path):
    class Stuck(Mac):
        def cancel(self):
            self._do("cancel")

    with pytest.raises(FetchRefusedError, match=r"not \"Other\".*panel may still be open: close it there"):
        _fetch(Stuck(), tmp_path, project="Other")
    with pytest.raises(FetchRefusedError) as closed:
        _fetch(Mac(), tmp_path, project="Other")
    assert "still open" not in str(closed.value)
