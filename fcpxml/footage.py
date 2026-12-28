"""What footage is on a drive: every video and photo, by shoot day. Read only.

Ported (0.40) from work-timeline's drive view (``work-timeline/drive.py``,
the picture walls built with visualogical), with its safety rules:

- only a drive under ``/Volumes`` or a folder in the home folder, judged on
  the REAL path (resolved once, in :func:`admit`, and that string is what is
  walked), so a link out of home is judged where it lands;
- never a private folder: a name on the DENY list, compared the way the
  Mac's disk compares names (:func:`_fold`: ``library`` IS ``Library``, and
  ``.ſsh`` with a long s IS ``.ssh``), anywhere in the folder asked for or in
  any folder the walk reaches;
- bundles (an ``.fcpbundle``, an ``.app``, a Photos library), proxy folders,
  hidden folders and symlinks are not entered, and a folder asked for inside
  a bundle or a hidden folder is refused;
- a file under ``MIN_BYTES`` is a thumbnail or a sidecar, not footage;
- bounded: the walk stops at a number of files found, a number of names
  looked at and ``WALK_SECONDS``, and says which; a file iCloud has not
  downloaded is listed "in iCloud" and never probed (reading it downloads it).

Nothing here writes: no cache, no sidecar, no index row. The only process it
starts is ffprobe, for a listed video's length. stdlib and ffprobe only.
"""

from __future__ import annotations

import datetime as dt
import os
import shutil
import subprocess
import sys
import time
import unicodedata
from dataclasses import dataclass
from fractions import Fraction
from typing import Optional

from fcpxml import media_input

from .words import plural

VIDEO =(".mp4", ".mov", ".m4v", ".mxf", ".mts", ".m2ts", ".avi", ".mkv", ".webm", ".mpg", ".mpeg")
PHOTO = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".heic", ".tif", ".tiff", ".dng", ".arw", ".cr2", ".cr3",
         ".nef", ".raf")
MEDIA = VIDEO + PHOTO
BUNDLES = (".app", ".photoslibrary", ".fcpbundle", ".imovielibrary", ".lrdata", ".lrcat", ".xcodeproj",
           ".framework", ".bundle")
NOT_THESE = frozenset({"$RECYCLE.BIN", "System Volume Information", "node_modules", "Backups.backupdb"})
DENY = (".ssh", ".secrets", ".gnupg", ".aws", ".config", "Library", "Keychains")
PROXY_DIRS = ("proxy", "proxies", "proxy media", "transcoded media")
MIN_BYTES = 30_000
PROBE_TIMEOUT_SECONDS = 10   # one ffprobe
PROBE_SECONDS = 20           # every ffprobe of one listing, together; past it a length is "?"
WALK_SECONDS = 25            # the walk stops here and says so
VISIT_CAP = 200_000          # names looked at (files and folders) before the walk stops; the server sets its own
DATALESS = 0x40000000        # st_flags SF_DATALESS: in iCloud, not on this disk; reading it downloads it
KINDS = ("video", "photo")


def _fold(name: str) -> str:
    """A name as the Mac's disk compares it, or wider: case folded and
    compatibility-normalised, so ``LIBRARY``, ``library`` and ``.ſsh`` (a
    long s, which APFS takes for ``.ssh``) all meet their DENY entry."""
    return unicodedata.normalize("NFKC", name).casefold()


DENY_FOLDED = frozenset({_fold(x) for x in DENY} | {".kube", ".docker", ".netrc", ".gitconfig"})
PROXY_FOLDED = frozenset(_fold(x) for x in PROXY_DIRS)


@dataclass(frozen=True)
class Item:
    path: str
    kind: str           # "video" | "photo"
    size: int           # bytes
    mtime: float        # the file's modified time: its shoot day as Finder shows it
    flags: int = 0      # st_flags (macOS): DATALESS means iCloud holds it, not this disk

    @property
    def in_icloud(self) -> bool:
        return bool(self.flags & DATALESS)


def _folded(path: str) -> str:
    """A path as the disk compares it: case-blind on the Mac."""
    return path.lower() if sys.platform == "darwin" else path


def _inside(path: str, root: str) -> bool:
    path, root = _folded(path), _folded(root.rstrip(os.sep))
    return path == root or path.startswith(root + os.sep)


def _below(real: str, home: str) -> Optional[list]:
    """The parts of ``real`` below the home folder or below the volume
    (``/Volumes/<drive>``) it is on; None when it is on neither."""
    if _folded(real).startswith("/volumes/" if sys.platform == "darwin" else "/Volumes/"):
        return real.split(os.sep)[3:]
    if _inside(real, home):
        rest = real[len(home.rstrip(os.sep)):].strip(os.sep)
        return rest.split(os.sep) if rest else []
    return None


def admit(directory: str) -> tuple:
    """(the real path to walk, None) when ``directory`` may be read, else
    (None, why not). The path is resolved here, once; the caller walks the
    string this returns."""
    if not directory or "\x00" in str(directory):
        return None, "Refused: find_footage needs a folder path."
    real = os.path.realpath(os.path.expanduser(str(directory)))
    if not os.path.isdir(real):
        return None, f"Refused: {real} is not a folder."
    private = next((part for part in real.split(os.sep) if _fold(part) in DENY_FOLDED), None)
    if private is not None:
        return None, f"Refused: {real} is a private folder ({private}); find_footage never reads one."
    below = _below(real, os.path.realpath(os.path.expanduser("~")))
    if below is None:
        return None, (f"Refused: find_footage reads a drive under /Volumes or a folder in your home folder; "
                      f"{real} is neither.")
    closed = next((part for part in below if _fold(part).startswith(".") or _fold(part).endswith(BUNDLES)), None)
    if closed is not None:
        what = "a hidden folder" if _fold(closed).startswith(".") else "a bundle"
        return None, f"Refused: {real} is inside {what} ({closed}); find_footage does not read inside one."
    return real, None


def kind_of(name: str) -> Optional[str]:
    low = name.lower()
    if low.endswith(VIDEO):
        return "video"
    if low.endswith(PHOTO):
        return "photo"
    return None


def scan(root: str, *, kinds: tuple = KINDS, name: Optional[str] = None, first: Optional[dt.date] = None,
         last: Optional[dt.date] = None, cap: int = 10_000, visit_cap: int = VISIT_CAP,
         seconds: Optional[float] = None) -> dict:
    """Walk ``root``, the real path :func:`admit` returned, and return
    {"items": [Item], "truncated": why}: every video and photo that passes
    the filters. ``truncated`` is "" when the walk finished, else why it
    stopped: ``cap`` files found, ``visit_cap`` names looked at, or
    ``seconds`` (``WALK_SECONDS``) gone."""
    want = _fold(name) if name else None
    deadline = time.monotonic() + (WALK_SECONDS if seconds is None else seconds)
    items, stack, truncated, visited = [], [root], "", 0
    while stack and not truncated:
        folder = stack.pop()
        try:
            entries = list(os.scandir(folder))
        except OSError:
            continue
        for e in entries:
            visited += 1
            if visited > visit_cap:
                truncated = f"after {plural(visit_cap, 'name')} looked at"
                break
            if time.monotonic() > deadline:
                truncated = f"after {WALK_SECONDS if seconds is None else seconds:g}s"
                break
            n = e.name
            low = _fold(n)
            if low.startswith(".") or n in NOT_THESE or low in DENY_FOLDED:
                continue
            try:
                if e.is_dir(follow_symlinks=False):
                    if not low.endswith(BUNDLES) and low not in PROXY_FOLDED:
                        stack.append(e.path)
                    continue
                kind = kind_of(n)
                if kind is None or kind not in kinds or not e.is_file(follow_symlinks=False):
                    continue
                if want is not None and want not in low:
                    continue
                st = e.stat(follow_symlinks=False)
            except OSError:
                continue
            if st.st_size < MIN_BYTES:
                continue
            day = dt.date.fromtimestamp(st.st_mtime)
            if (first is not None and day < first) or (last is not None and day > last):
                continue
            items.append(Item(e.path, kind, st.st_size, st.st_mtime, getattr(st, "st_flags", 0)))
            if len(items) >= cap:
                truncated = f"at {plural(cap, 'file')} found"
                break
    return {"items": items, "truncated": truncated}


def by_day(items: list) -> list:
    """[(day, [Item])], newest day first, newest file first within a day."""
    days: dict = {}
    for item in items:
        days.setdefault(dt.date.fromtimestamp(item.mtime), []).append(item)
    return [(day, sorted(days[day], key=lambda i: (-i.mtime, i.path))) for day in sorted(days, reverse=True)]


def probe_duration(path: str) -> Optional[Fraction]:
    """A video's length from ffprobe, or None (no ffprobe, unreadable)."""
    if shutil.which("ffprobe") is None:
        return None
    protocols = [] if media_input.read_roots() else ["-protocol_whitelist", "file"]
    try:
        result = media_input.run(
            ["ffprobe", "-v", "error", *protocols, "-show_entries", "format=duration",
             "-of", "default=noprint_wrappers=1:nokey=1", str(path)],
            capture_output=True, text=True, timeout=PROBE_TIMEOUT_SECONDS, stdin=subprocess.DEVNULL,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    try:
        return Fraction((result.stdout or "").strip()).limit_denominator(1000) if result.returncode == 0 else None
    except (ValueError, ZeroDivisionError):
        return None  # "N/A": opened but not measurable


def size_label(size: int) -> str:
    """Bytes as Finder counts them (1 KB = 1000 bytes)."""
    for unit, scale in (("GB", 10 ** 9), ("MB", 10 ** 6), ("KB", 10 ** 3)):
        if size >= scale:
            value = size / scale
            return f"{value:.0f} {unit}" if unit == "KB" else f"{value:.1f} {unit}"
    return f"{size} B"


def duration_label(seconds: Fraction) -> str:
    """Seconds to a tenth, half up: "2.0s", "1m12.4s", "1h02m03.0s"."""
    tenths = int(Fraction(seconds) * 10 + Fraction(1, 2))
    whole, tenth = divmod(tenths, 10)
    if whole < 60:
        return f"{whole}.{tenth}s"
    if whole < 3600:
        return f"{whole // 60}m{whole % 60:02d}.{tenth}s"
    return f"{whole // 3600}h{whole // 60 % 60:02d}m{whole % 60:02d}.{tenth}s"
