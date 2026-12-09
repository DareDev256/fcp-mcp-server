"""What footage is on a drive: every video and photo, by shoot day. Read only.

Ported (0.40) from work-timeline's drive view (``work-timeline/drive.py``,
the picture walls built with visualogical), with its safety rules:

- only a drive under ``/Volumes`` or a folder in the home folder, judged on
  the REAL path, so a link out of home is judged where it lands;
- never a private folder: a name on the DENY list, compared case-blind (the
  Mac's disk is case-insensitive, so ``library`` IS ``Library``), anywhere in
  the folder asked for or in any folder the walk reaches;
- bundles (an ``.fcpbundle``, an ``.app``, a Photos library), proxy folders,
  hidden folders and symlinks are not entered;
- a file under ``MIN_BYTES`` is a thumbnail or a sidecar, not footage.

Nothing here writes: no cache, no sidecar, no index row. The only process it
starts is ffprobe, for a listed video's length. stdlib and ffprobe only.
"""

from __future__ import annotations

import datetime as dt
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from fractions import Fraction
from typing import Optional

VIDEO = (".mp4", ".mov", ".m4v", ".mxf", ".mts", ".m2ts", ".avi", ".mkv", ".webm", ".mpg", ".mpeg")
PHOTO = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".heic", ".tif", ".tiff", ".dng", ".arw", ".cr2", ".cr3",
         ".nef", ".raf")
MEDIA = VIDEO + PHOTO
BUNDLES = (".app", ".photoslibrary", ".fcpbundle", ".imovielibrary", ".lrdata", ".lrcat", ".xcodeproj",
           ".framework", ".bundle")
NOT_THESE = frozenset({"$RECYCLE.BIN", "System Volume Information", "node_modules", "Backups.backupdb"})
DENY = (".ssh", ".secrets", ".gnupg", ".aws", ".config", "Library", "Keychains")
DENY_LOW = frozenset({x.lower() for x in DENY} | {".kube", ".docker", ".netrc", ".gitconfig"})
PROXY_DIRS = frozenset({"proxy", "proxies", "proxy media", "transcoded media"})
MIN_BYTES = 30_000
PROBE_TIMEOUT_SECONDS = 10
KINDS = ("video", "photo")


@dataclass(frozen=True)
class Item:
    path: str
    kind: str           # "video" | "photo"
    size: int           # bytes
    mtime: float        # the file's modified time: its shoot day as Finder shows it


def _folded(path: str) -> str:
    """A path as the disk compares it: case-blind on the Mac."""
    return path.lower() if sys.platform == "darwin" else path


def _inside(path: str, root: str) -> bool:
    path, root = _folded(path), _folded(root.rstrip(os.sep))
    return path == root or path.startswith(root + os.sep)


def refusal(directory: str) -> Optional[str]:
    """Why ``directory`` may not be read, or None when it may."""
    if not directory or "\x00" in str(directory):
        return "Refused: find_footage needs a folder path."
    real = os.path.realpath(os.path.expanduser(str(directory)))
    if not os.path.isdir(real):
        return f"Refused: {real} is not a folder."
    private = next((part for part in real.split(os.sep) if part.lower() in DENY_LOW), None)
    if private is not None:
        return f"Refused: {real} is a private folder ({private}); find_footage never reads one."
    home = os.path.realpath(os.path.expanduser("~"))
    if not (_folded(real).startswith("/volumes/" if sys.platform == "darwin" else "/Volumes/")
            or _inside(real, home)):
        return (f"Refused: find_footage reads a drive under /Volumes or a folder in your home folder; "
                f"{real} is neither.")
    return None


def kind_of(name: str) -> Optional[str]:
    low = name.lower()
    if low.endswith(VIDEO):
        return "video"
    if low.endswith(PHOTO):
        return "photo"
    return None


def scan(root: str, *, kinds: tuple = KINDS, name: Optional[str] = None, first: Optional[dt.date] = None,
         last: Optional[dt.date] = None, cap: int = 10_000) -> dict:
    """Walk ``root`` (already passed by :func:`refusal`) and return
    {"items": [Item], "truncated": bool}: every video and photo that passes
    the filters, stopping at ``cap`` found."""
    want = name.lower() if name else None
    items, stack, truncated = [], [os.path.realpath(root)], False
    while stack and not truncated:
        folder = stack.pop()
        try:
            entries = list(os.scandir(folder))
        except OSError:
            continue
        for e in entries:
            n = e.name
            if n.startswith(".") or n in NOT_THESE or n.lower() in DENY_LOW:
                continue
            try:
                if e.is_dir(follow_symlinks=False):
                    if not n.lower().endswith(BUNDLES) and n.lower() not in PROXY_DIRS:
                        stack.append(e.path)
                    continue
                kind = kind_of(n)
                if kind is None or kind not in kinds or not e.is_file(follow_symlinks=False):
                    continue
                if want is not None and want not in n.lower():
                    continue
                st = e.stat(follow_symlinks=False)
            except OSError:
                continue
            if st.st_size < MIN_BYTES:
                continue
            day = dt.date.fromtimestamp(st.st_mtime)
            if (first is not None and day < first) or (last is not None and day > last):
                continue
            items.append(Item(e.path, kind, st.st_size, st.st_mtime))
            if len(items) >= cap:
                truncated = True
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
    try:
        result = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration",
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
