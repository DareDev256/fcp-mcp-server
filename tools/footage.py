"""find_footage (0.40): what is on this drive, by shoot day, newest first.

An action of the ``find`` group. The walk and its safety rules live in
fcpxml/footage.py; this is the reply. The server's own listing sandbox
(``FCP_PROJECTS_DIR(S)``, the one ``list_projects`` keeps) applies on top of
footage's rules, and the walk stops at the server's discovery cap.
"""

from __future__ import annotations

import datetime as dt
import os

import tools
from fcpxml import footage
from fcpxml.words import plural
from tools._common import text_result

LIMIT = 200          # files listed by default
LIMIT_MAX = 2000


def _day(value, field: str):
    if value is None or value == "":
        return None
    try:
        return dt.date.fromisoformat(str(value))
    except ValueError:
        raise ValueError(f"{field} must be a day written YYYY-MM-DD, got {value!r}") from None


def _counts(items: list) -> str:
    videos = sum(1 for i in items if i.kind == "video")
    photos = len(items) - videos
    parts = [plural(videos, "video")] if videos else []
    parts += [plural(photos, "photo")] if photos else []
    return " and ".join(parts)


async def handle_find_footage(args: dict):
    directory = args.get("directory")
    if not directory:
        return text_result("find_footage requires 'directory': a drive under /Volumes or a folder in your home folder.")
    kind = args.get("kind") or "all"
    if kind not in ("video", "photo", "all"):
        return text_result(f"kind must be video, photo or all, got {kind!r}")
    try:
        limit = int(args.get("limit", LIMIT))
    except (TypeError, ValueError):
        limit = 0
    if not 1 <= limit <= LIMIT_MAX:
        return text_result(f"limit must be a whole number from 1 to {LIMIT_MAX}, got {args.get('limit')!r}")
    try:
        date = _day(args.get("date"), "date")
        since, until = _day(args.get("since"), "since"), _day(args.get("until"), "until")
    except ValueError as exc:
        return text_result(str(exc))
    first, last = (date, date) if date else (since, until)

    refused = footage.refusal(str(directory))
    if refused:
        return text_result(refused)
    srv = tools.server_module()
    root = srv._validate_directory(
        os.path.realpath(os.path.expanduser(str(directory))),
        allowed_roots=srv.LIST_ROOTS if srv._SANDBOX_ENABLED else None,
    )

    kinds = footage.KINDS if kind == "all" else (kind,)
    found = footage.scan(root, kinds=kinds, name=args.get("name") or None, first=first, last=last,
                         cap=srv.MAX_DISCOVERY_FILES)
    items = found["items"]
    if not items:
        return text_result(f"No video or photos in {root} that match. Read only: nothing was written there.")
    days = footage.by_day(items)
    shown = [(day, files) for day, files in days]
    # newest first, cut at `limit` files
    budget, listed = limit, []
    for day, files in shown:
        if budget <= 0:
            break
        listed.append((day, files[:budget], len(files)))
        budget -= len(files[:budget])
    can_probe = footage.shutil.which("ffprobe") is not None

    lines = [f"find_footage: {_counts(items)} in {root} on {plural(len(days), 'shoot day')}, newest first "
             "(day = the file's modified date). Read only: nothing was written there."]
    count = sum(len(files) for _day_, files, _n in listed)
    if count < len(items):
        lines.append(f"showing {count} of {len(items)}: narrow it with date, since, until, kind or name, "
                     "or raise limit.")
    if found["truncated"]:
        lines.append(f"TRUNCATED: the walk stopped at {plural(srv.MAX_DISCOVERY_FILES, 'file')}; the list is incomplete. "
                     "Point it at a smaller folder.")
    if not can_probe:
        lines.append("No durations: ffprobe is not on PATH.")
    for day, files, total in listed:
        lines.append(f"{day.isoformat()} {day:%A}: {_counts([i for i in items if dt.date.fromtimestamp(i.mtime) == day])}")
        for item in files:
            length = ""
            if item.kind == "video" and can_probe:
                seconds = footage.probe_duration(item.path)
                length = footage.duration_label(seconds) if seconds is not None else "?"
            when = dt.datetime.fromtimestamp(item.mtime).strftime("%H:%M")
            lines.append(f"  {item.kind:<5} {length:>10} {footage.size_label(item.size):>9}  {when}  {item.path}")
        if len(files) < total:
            lines.append(f"  ... {total - len(files)} more that day")
    return text_result("\n".join(lines))
