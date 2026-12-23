"""Read a project out of a Final Cut Pro library with Apple's own ``fcptool``.

Final Cut Pro 13 ships a command-line tool inside the app
(``Contents/MacOS/fcptool``) whose ``xml export`` writes a library's FCPXML
with Final Cut closed, no window and no permission. Two measured facts
(13.0.1, 2026-12-23) shape this module:

1. ``fcptool xml export`` OPENS the library and rewrites its databases, even
   for an export. So it is never pointed at the editor's library: it gets a
   copy of the databases alone (``CurrentVersion.*`` and ``Settings.plist``;
   no media, no render files), taken with SQLite's own online backup, which
   reads a consistent state while Final Cut has the file open.
2. Media kept inside the library then reads as inside the COPY. Those paths
   are written back to the real library, and a linked file (a symlink under
   ``Original Media``) to what it points at.

It reads what Final Cut has SAVED. An edit made a moment ago can be missing;
``fcp_fetch`` presses Export XML in the running app instead and has no such gap.
"""

from __future__ import annotations

import shutil
import sqlite3
import subprocess
import tempfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import List, Optional, Tuple
from urllib.parse import quote, unquote, urlsplit

from . import live
from .fcp_fetch import free_path
from .safe_xml import safe_parse, serialize_xml

EXPORT_SECONDS = 180


class LibraryReadError(RuntimeError):
    """The library was not read; the message says why and what to do."""


@dataclass(frozen=True)
class LibraryProject:
    name: str
    event: str
    modified: str
    element: ET.Element


def tool_path() -> Optional[Path]:
    """Apple's fcptool inside the installed Final Cut Pro (13.0 or later), or None."""
    path = live._APPLICATIONS / f"{live.fcp_app_name()}.app" / "Contents" / "MacOS" / "fcptool"
    return path if path.is_file() else None


def copy_databases(library: Path, dest: Path) -> int:
    """Copy *library*'s databases, and nothing else, into *dest*; return how many."""
    copied = 0
    for source in sorted(library.rglob("CurrentVersion.*")) + [library / "Settings.plist"]:
        if source.is_symlink() or not source.is_file() or source.name.endswith(("-wal", "-shm", "-journal")):
            continue
        target = dest / source.relative_to(library)
        target.parent.mkdir(parents=True, exist_ok=True)
        with open(source, "rb") as handle:
            is_database = handle.read(16) == b"SQLite format 3\x00"
        if not is_database:
            shutil.copyfile(source, target)
            continue
        # mode=ro: never creates, never writes, never takes a write lock.
        origin = sqlite3.connect(f"file:{quote(str(source))}?mode=ro", uri=True, timeout=10)
        try:
            copy = sqlite3.connect(target)
            try:
                origin.backup(copy)
            finally:
                copy.close()
        finally:
            origin.close()
        copied += 1
    return copied


def _real_media(src: str, copy: Path, library: Path) -> str:
    """A media URL inside the copy, as the same file in the real library."""
    parts = urlsplit(src)
    if parts.scheme != "file":
        return src
    path = Path(unquote(parts.path))
    for root in (copy, copy.resolve()):
        if path.is_relative_to(root):
            real = library / path.relative_to(root)
            if real.is_symlink():
                real = real.resolve()
            return "file://" + quote(str(real))
    return src


def list_projects(root: ET.Element) -> List[LibraryProject]:
    """Every project in a library export, in the library's own order."""
    return [
        LibraryProject(project.get("name", ""), event.get("name", ""), project.get("modDate", ""), project)
        for event in root.iter("event") for project in event.iter("project")
    ]


def choose(projects: List[LibraryProject], name: Optional[str], event: Optional[str]) -> LibraryProject:
    """The one project asked for. Never a guess: two candidates are named, not picked from."""
    found = [p for p in projects if (name is None or p.name == name) and (event is None or p.event == event)]
    if len(found) == 1:
        return found[0]
    listing = "\n".join(f"  - {p.name} (event {p.event}, changed {p.modified or 'unknown'})"
                        for p in (found or projects)[:40])
    if not projects:
        raise LibraryReadError("That library holds no projects.")
    if not found:
        raise LibraryReadError(f"No project matches. That library holds:\n{listing}")
    raise LibraryReadError(f"More than one project matches. Pass project, and event if the name repeats:\n{listing}")


def _keep_only(root: ET.Element, keep: ET.Element) -> None:
    """Cut a library export down to one project and the resources it uses."""
    library = root.find("library")
    if library is None:
        raise LibraryReadError("The export holds no library.")
    for child in list(library):
        if child.tag != "event" or not any(p is keep for p in child.iter("project")):
            library.remove(child)
            continue
        for item in list(child):
            if item is not keep:
                child.remove(item)
    resources = root.find("resources")
    if resources is None:
        return
    by_id = {item.get("id"): item for item in resources if item.get("id")}
    used: set = set()
    queue = [keep]
    while queue:
        for element in queue.pop().iter():
            for value in element.attrib.values():
                if value in by_id and value not in used:
                    used.add(value)
                    queue.append(by_id[value])
    for item in list(resources):
        if item.get("id") and item.get("id") not in used:
            resources.remove(item)


def export_project(library: str, folder: Path, project: Optional[str] = None, event: Optional[str] = None,
                   now: Optional[datetime] = None) -> Tuple[LibraryProject, Path]:
    """Write one project of *library* into *folder*, as a new ``.fcpxmld``.

    The library is only ever read, and nothing in *folder* is overwritten.
    """
    tool = tool_path()
    if tool is None:
        raise LibraryReadError("This needs Final Cut Pro 13.0 or later in /Applications: its fcptool does the export.")
    source = Path(library).expanduser().resolve()
    if source.suffix != ".fcpbundle" or not (source / "CurrentVersion.flexolibrary").is_file():
        raise LibraryReadError(f"Not a Final Cut Pro library: {source}")
    with tempfile.TemporaryDirectory(prefix="fcp-mcp-library-") as scratch:
        work = Path(scratch).resolve()
        copy = work / source.name
        copy.mkdir()
        try:
            copy_databases(source, copy)
        except (OSError, sqlite3.Error) as exc:
            raise LibraryReadError(f"Could not read {source.name}: {exc}. If Final Cut is saving, try again.") from exc
        exported = work / "export.fcpxmld"
        try:
            proc = subprocess.run([str(tool), "xml", "export", str(copy), "--output", str(exported)],
                                  capture_output=True, text=True, timeout=EXPORT_SECONDS)
        except subprocess.TimeoutExpired:
            raise LibraryReadError(f"fcptool did not finish in {EXPORT_SECONDS}s.") from None
        document = exported / "Info.fcpxml"
        if proc.returncode != 0 or not document.is_file():
            said = (proc.stderr or proc.stdout or "").strip().splitlines()
            raise LibraryReadError(f"fcptool could not export {source.name}: {said[-1] if said else 'no reason given'}")
        root = safe_parse(str(document)).getroot()
        chosen = choose(list_projects(root), project, event)
        _keep_only(root, chosen.element)
        for element in root.iter():
            for key in ("src", "location"):
                if element.get(key):
                    element.set(key, _real_media(element.get(key), copy, source))
        serialize_xml(root, str(document), "<!DOCTYPE fcpxml>")
        folder.mkdir(parents=True, exist_ok=True)
        output = free_path(folder, chosen.name, now or datetime.now().astimezone())
        # mkdir refuses an existing folder, so nothing can be overwritten.
        output.mkdir()
        shutil.copytree(exported, output, dirs_exist_ok=True)
    return chosen, output
