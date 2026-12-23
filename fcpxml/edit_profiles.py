"""Named silence settings, one private file each, under ``~/.fcp-mcp/profiles/``.

A profile holds three numbers the silence actions accept, and is only ever
used by a call that names it. Set ``FCP_MCP_PROFILES`` to a directory to keep
them elsewhere, or to ``off`` for none. A folder made here is mode 700
(one that was already there keeps its own) and every file is 600. Deleting or
replacing one moves it to ``deleted/`` beside the others; nothing here erases
anything, and nothing is sent anywhere.
"""

from __future__ import annotations

import json
import math
import os
import re
import time
from pathlib import Path
from typing import Any, Optional

from .words import plural

_OFF = {"off", "0", "false", "no"}
_NAME = re.compile(r"[a-z0-9][a-z0-9_-]{0,39}\Z")
MAX_NOTE = 500

# What detect_media_silence and remove_media_silence accept, and what they
# use when nothing is given.
DEFAULTS = {"noise_db": -30.0, "min_silence": 0.5, "padding": 0.05}


def checked(key: str, value: Any) -> float:
    """One setting as a number inside the silence actions' own limits."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        number = math.nan
    if isinstance(value, bool) or not math.isfinite(number):
        raise ValueError(f"{key} must be a number, got {value!r}")
    return _in_limits(key, number)


def _in_limits(key: str, number: float) -> float:
    if key == "noise_db" and not (-120.0 <= number <= 0.0):
        raise ValueError(f"noise_db must be between -120 and 0 dB, got {number}")
    if key == "min_silence" and not (0 < number <= 3600):
        raise ValueError(f"min_silence must be between 0 and 3600 seconds, got {number}")
    if key == "padding" and not (0 <= number <= 5):
        raise ValueError(f"padding must be between 0 and 5 seconds, got {number}")
    return number


def folder(create: bool = False) -> Optional[Path]:
    """Where profiles live, or None when they are off."""
    raw = os.environ.get("FCP_MCP_PROFILES", "").strip()
    if raw.lower() in _OFF:
        return None
    path = Path(raw).expanduser() if raw else Path.home() / ".fcp-mcp" / "profiles"
    if create:
        _make_private(path)
    return path


def _make_private(path: Path) -> None:
    """Create a folder at mode 700. One that is already there keeps the mode
    its owner gave it: FCP_MCP_PROFILES may point at a shared folder."""
    new = [p for p in (path, *path.parents) if not p.exists()]
    for p in reversed(new):
        p.mkdir(mode=0o700, exist_ok=True)      # never open to others, not even for a moment


def _file(name: Any, create: bool = False) -> Path:
    if not isinstance(name, str) or not _NAME.match(name.strip().lower()):
        raise ValueError("a profile name is up to 40 letters, digits, hyphens or underscores, "
                         f"starting with a letter or digit; got {name!r}")
    where = folder(create)
    if where is None:
        raise ValueError("Profiles are off (FCP_MCP_PROFILES). Unset it, or point it at a folder, to use them.")
    return where / f"{name.strip().lower()}.json"


def _read(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        settings = {k: checked(k, data["settings"][k]) for k in DEFAULTS if k in data["settings"]}
    except (OSError, ValueError, TypeError, KeyError) as exc:
        raise ValueError(f"the profile file {path} cannot be read: {exc}") from None
    if not settings:
        raise ValueError(f"no silence settings in the profile file {path}")
    return {"name": path.stem, "settings": settings, "note": str(data.get("note") or ""),
            "saved": str(data.get("saved") or ""), "path": str(path)}


def load(name: Any) -> dict:
    path = _file(name)
    if not path.is_file():
        known = ", ".join(p["name"] for p in list_all()[0]) or "none saved"
        raise ValueError(f"no profile named {name!r}. Saved profiles: {known}")
    return _read(path)


def list_all() -> tuple[list[dict], list[str]]:
    """Every profile, and what is wrong with each file that is not one."""
    where = folder()
    good, bad = [], []
    if where is not None and where.is_dir():
        for path in sorted(where.glob("*.json")):
            try:
                good.append(_read(path))
            except ValueError as exc:
                bad.append(str(exc))
    return good, bad


def save(name: Any, settings: dict, note: str = "", replace: bool = False) -> tuple[dict, Optional[Path]]:
    """Write a profile; returns it and where a replaced one was moved."""
    settings = {k: checked(k, v) for k, v in settings.items()}
    if not settings:
        raise ValueError("give at least one of noise_db, min_silence and padding")
    if not isinstance(note, str) or len(note) > MAX_NOTE:
        raise ValueError(f"note must be text of at most {plural(MAX_NOTE, 'character')}")
    path = _file(name, create=True)
    if path.exists() and not replace:
        raise ValueError(f"there is already a profile named {path.stem!r}. Pass replace=true to replace it; "
                         "the old one is moved aside, not erased.")
    body = json.dumps({"settings": settings, "note": note, "saved": time.strftime("%Y-%m-%d %H:%M")}, indent=2)
    draft = path.with_name(f".{path.stem}.{os.getpid()}.{time.time_ns()}")
    _write_private(draft, (body + "\n").encode())
    aside = None
    if path.exists():
        # A copy goes aside first and the new one lands on top, so the name always has a whole profile.
        aside = _aside(path)
        _write_private(aside, path.read_bytes())
    os.replace(draft, path)
    return _read(path), aside


def _write_private(path: Path, data: bytes) -> None:
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as fh:
        fh.write(data)


def _aside(path: Path) -> Path:
    """A free name for this profile in ``deleted/``."""
    _make_private(path.parent / "deleted")
    stamp = f"{time.strftime('%Y%m%d-%H%M%S')}-{time.time_ns() % 10**9:09d}"
    return path.parent / "deleted" / f"{path.stem}-{stamp}.json"


def delete(name: Any) -> Path:
    """Move a profile to ``deleted/``; returns where it went."""
    path = _file(name)
    if not path.is_file():
        load(name)  # raises, naming the ones there are
    target = _aside(path)
    os.rename(path, target)
    return target


def settings_for(arguments: dict, keys: tuple[str, ...]) -> tuple[dict[str, float], str]:
    """The values a silence action runs with, and the line that says where
    they came from ("" when no profile was named). A value in the call wins
    over the profile, and the profile over the default."""
    name = arguments.get("profile")
    if name is None:
        # Exactly what these actions did before there were profiles.
        plain = {key: float(arguments.get(key, DEFAULTS[key])) for key in keys}
        return {key: _in_limits(key, number) for key, number in plain.items()}, ""
    stored = load(name)
    values, said = {}, []
    for key in keys:
        if arguments.get(key) is not None:
            values[key], source = checked(key, arguments[key]), "from this call"
        elif key in stored["settings"]:
            values[key], source = stored["settings"][key], "from the profile"
        else:
            values[key], source = DEFAULTS[key], "default"
        said.append(f"{key} {values[key]:g} ({source})")
    return values, f"- **Profile**: {stored['name']}: {', '.join(said)}\n"
