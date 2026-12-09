"""`find_footage` (0.40): what is on this drive, by shoot day, newest first.

A read-only walk of a folder or drive for video and photos, ported from
work-timeline's drive view (~/Projects/tools/work-timeline/drive.py, the
"visualogical" picture walls) with its safety rules: only a drive under
/Volumes or a folder in the home folder; never a private folder (the DENY
list, case-blind, on the folder asked for and on every folder walked);
bundles, proxy folders, hidden folders and symlinks are not entered; a file
under 30 KB is a thumbnail, not footage. Nothing is written to the folder.

The home folder is the environment's: each test points HOME at its own
temporary folder, so the real home is never walked.
"""

import asyncio
import datetime as dt
import os
import shutil
import subprocess
from pathlib import Path

import pytest

import server
from fcpxml import footage

FFMPEG = shutil.which("ffmpeg") is not None and shutil.which("ffprobe") is not None
needs_ffmpeg = pytest.mark.skipif(not FFMPEG, reason="ffmpeg/ffprobe not installed")


def _call(args):
    return asyncio.run(server.call_tool("find", {"action": "find_footage", "args": args}))[0].text


@pytest.fixture(scope="module")
def clip(tmp_path_factory):
    """One 2s video over 30 KB, made with lavfi."""
    d = tmp_path_factory.mktemp("footage-media")
    path = d / "clip.mp4"
    if FFMPEG:
        subprocess.run(["ffmpeg", "-hide_banner", "-nostdin", "-y", "-loglevel", "error", "-f", "lavfi", "-i",
                        "testsrc2=s=640x360:r=24:d=2", "-c:v", "libx264", "-crf", "12", "-pix_fmt", "yuv420p",
                        str(path)], capture_output=True, timeout=120, check=True)
    else:
        path.write_bytes(os.urandom(60_000))
    assert path.stat().st_size > footage.MIN_BYTES
    return path


def _at(path: Path, when: dt.datetime):
    ts = when.timestamp()
    os.utime(path, (ts, ts))


DEC5 = dt.datetime(2026, 12, 5, 10, 0)
DEC7 = dt.datetime(2026, 12, 7, 14, 0)


@pytest.fixture
def drive(tmp_path, monkeypatch, clip):
    """A home folder with a shoot in it and everything find_footage must not read."""
    home = (tmp_path / "home").resolve()
    shoot = home / "Shoot"
    for d in ("day2", "Proxy", "Edit.fcpbundle/Original Media", ".hidden", "library", "Keychains"):
        (shoot / d).mkdir(parents=True)
    for d in ("Library", ".ssh", ".secrets"):
        (home / d).mkdir(parents=True)
    # A long s: APFS takes ".ſsh" for ".ssh" (the same folder); elsewhere a folder of its own.
    for d in (home / ".ſsh", shoot / "Keychainſ"):
        d.mkdir(exist_ok=True)
    elsewhere = tmp_path / "elsewhere"  # outside home: reachable only through a link
    elsewhere.mkdir()
    shutil.copy(clip, shoot / "A001.mp4")
    _at(shoot / "A001.mp4", DEC5)
    shutil.copy(clip, shoot / "day2" / "B001.MOV")
    _at(shoot / "day2" / "B001.MOV", DEC7)
    (shoot / "day2" / "IMG_0001.HEIC").write_bytes(os.urandom(40_000))
    _at(shoot / "day2" / "IMG_0001.HEIC", DEC7 + dt.timedelta(hours=1))
    (shoot / "tiny.mp4").write_bytes(os.urandom(1_000))                     # a thumbnail, not footage
    (shoot / "notes.txt").write_bytes(os.urandom(40_000))                   # not media
    for private in (shoot / "Proxy" / "A001.mov", shoot / "Edit.fcpbundle" / "Original Media" / "C001.mov",
                    shoot / ".hidden" / "D001.mp4", shoot / "library" / "E001.mp4",
                    shoot / "Keychains" / "K001.mp4", home / "Library" / "F001.mp4",
                    home / ".ssh" / "G001.mp4", home / ".secrets" / "S001.mp4", elsewhere / "H001.mp4"):
        shutil.copy(clip, private)
    (shoot / "link.mp4").symlink_to(elsewhere / "H001.mp4")                 # a link is not followed
    (home / "escape").symlink_to(tmp_path)                                  # a folder link out of home
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setattr(server, "_SANDBOX_ENABLED", False)
    return home


SKIPPED = ("tiny.mp4", "notes.txt", "Proxy", "fcpbundle", ".hidden", "E001", "K001", "F001", "G001", "S001",
           "H001", "link.mp4")


# ---- the listing ---------------------------------------------------------------------------

def test_lists_footage_by_shoot_day_newest_first(drive):
    text = _call({"directory": str(drive / "Shoot")})
    assert text.index("2026-12-07") < text.index("2026-12-05")
    day7, day5 = text.split("2026-12-05")
    assert "B001.MOV" in day7 and "IMG_0001.HEIC" in day7 and "A001.mp4" in day5
    # newest first inside a day: the 15:00 photo before the 14:00 clip
    assert day7.index("IMG_0001.HEIC") < day7.index("B001.MOV")
    assert "2 videos and 1 photo" in text


@needs_ffmpeg
def test_a_video_line_has_its_duration_and_size(drive):
    text = _call({"directory": str(drive / "Shoot")})
    line = next(line for line in text.splitlines() if line.endswith("A001.mp4"))
    assert line.split()[0] == "video"
    assert "2.0s" in line
    assert footage.size_label((drive / "Shoot" / "A001.mp4").stat().st_size) in line
    photo = next(line for line in text.splitlines() if line.endswith("IMG_0001.HEIC"))
    assert photo.split()[0] == "photo" and "s " not in photo.split("KB")[0]


def test_private_proxy_bundle_hidden_and_linked_files_are_not_listed(drive):
    text = _call({"directory": str(drive)})
    assert "A001.mp4" in text and "B001.MOV" in text
    for name in SKIPPED:
        assert name not in text, name


def test_filters_by_kind_name_and_day(drive):
    shoot = str(drive / "Shoot")
    photos = _call({"directory": shoot, "kind": "photo"})
    assert "IMG_0001.HEIC" in photos and "B001" not in photos and "A001" not in photos
    named = _call({"directory": shoot, "name": "b001"})  # case-blind
    assert "B001.MOV" in named and "A001" not in named and "IMG_0001" not in named
    one_day = _call({"directory": shoot, "date": "2026-12-05"})
    assert "A001.mp4" in one_day and "B001" not in one_day
    since = _call({"directory": shoot, "since": "2026-12-06"})
    assert "B001.MOV" in since and "A001" not in since
    until = _call({"directory": shoot, "until": "2026-12-06"})
    assert "A001.mp4" in until and "B001" not in until


def test_bad_filters_are_refused(drive):
    shoot = str(drive / "Shoot")
    assert "YYYY-MM-DD" in _call({"directory": shoot, "date": "Dec 7"})
    assert "kind must be" in _call({"directory": shoot, "kind": "audio"})
    assert "limit must be" in _call({"directory": shoot, "limit": 0})


def test_nothing_found_is_said(drive):
    text = _call({"directory": str(drive / "Shoot"), "name": "nothing-like-this"})
    assert text.startswith("No video or photos")


def test_limit_says_what_it_left_out(drive):
    text = _call({"directory": str(drive / "Shoot"), "limit": 1})
    assert "showing 1 of 3" in text
    assert sum(1 for line in text.splitlines() if line.startswith(("  video", "  photo"))) == 1
    assert "1 more that day" in text


def test_the_walk_cap_is_reported(drive, monkeypatch):
    monkeypatch.setattr(server, "MAX_DISCOVERY_FILES", 2)
    text = _call({"directory": str(drive / "Shoot")})
    assert "TRUNCATED: the walk stopped at 2 files found" in text
    assert "newest among the files it reached" in text


def test_a_folder_of_many_small_files_stops_at_the_visit_cap(drive, monkeypatch):
    """Names that are not media still cost a look: the walk stops at the
    visit cap and says so, instead of walking a drive of small files for an hour."""
    junk = drive / "Junk"
    junk.mkdir()
    for i in range(50):
        (junk / f"note{i:02d}.txt").write_bytes(b"x")
    monkeypatch.setattr(server, "MAX_FOOTAGE_VISITS", 10)
    text = _call({"directory": str(junk)})
    assert "stopped after 10 names looked at" in text


def test_the_walk_stops_at_its_deadline(drive, monkeypatch):
    monkeypatch.setattr(footage, "WALK_SECONDS", 0)
    text = _call({"directory": str(drive / "Shoot")})
    assert "stopped after 0s" in text


def test_the_probes_stop_at_their_budget(drive, monkeypatch):
    """A slow drive: after PROBE_SECONDS of probing every length left is ?
    and the reply says durations stopped; the walk is not held up by it."""
    import time as _time

    def slow(path):
        _time.sleep(0.2)
        return footage.Fraction(2)

    monkeypatch.setattr(footage, "probe_duration", slow)
    monkeypatch.setattr(footage, "PROBE_SECONDS", 0.1)
    real = shutil.which
    monkeypatch.setattr(footage.shutil, "which", lambda name: "/usr/bin/ffprobe" if name == "ffprobe" else real(name))
    text = _call({"directory": str(drive / "Shoot")})
    newest = next(line for line in text.splitlines() if line.endswith("B001.MOV"))
    oldest = next(line for line in text.splitlines() if line.endswith("A001.mp4"))
    assert "2.0s" in newest and " ? " in oldest
    assert "Durations stopped after 0.1s" in text


@pytest.mark.skipif(not hasattr(os, "chflags"), reason="st_flags is a BSD/macOS stat field")
def test_a_file_in_icloud_is_listed_and_never_probed(drive, monkeypatch):
    """A dataless file (iCloud holds it, not the disk) would be downloaded by
    a probe: it is listed "in iCloud" and ffprobe never opens it. The test
    marks its own file with UF_NODUMP and points DATALESS at that flag."""
    import stat as _stat

    target = drive / "Shoot" / "A001.mp4"
    os.chflags(target, _stat.UF_NODUMP)
    monkeypatch.setattr(footage, "DATALESS", _stat.UF_NODUMP)
    real_probe = footage.probe_duration
    monkeypatch.setattr(footage, "probe_duration",
                        lambda path: pytest.fail("probed a file in iCloud") if path.endswith("A001.mp4")
                        else real_probe(path))
    text = _call({"directory": str(drive / "Shoot")})
    line = next(line for line in text.splitlines() if line.endswith("A001.mp4"))
    assert "in iCloud" in line
    assert "not on this disk, so not probed" in text


def test_without_ffprobe_the_durations_are_unknown_and_said(drive, monkeypatch):
    real = shutil.which
    monkeypatch.setattr(footage.shutil, "which", lambda name: None if name == "ffprobe" else real(name))
    text = _call({"directory": str(drive / "Shoot")})
    assert "ffprobe is not on PATH" in text
    assert "A001.mp4" in text


# ---- the refusals --------------------------------------------------------------------------

@pytest.mark.parametrize("where", [".ssh", ".secrets", "Library", "Shoot/library", "Shoot/Keychains",
                                   ".ſsh", "Shoot/Keychainſ"])
def test_a_private_folder_is_refused(drive, where):
    """".ſsh" (U+017F, a long s) is the folder .ssh on the Mac's disk: the
    DENY list is compared the way the disk compares names, not with lower()."""
    text = _call({"directory": str(drive / where)})
    assert text.startswith("Refused"), text
    assert "is a private folder" in text, text  # not just "private": the temp folder is under /private/var
    assert "G001" not in text and "F001" not in text and "S001" not in text


def test_a_private_folder_is_refused_whatever_its_case(drive):
    assert footage.admit(str(drive / "Shoot" / "library"))[1] is not None
    assert footage.admit(str(drive / "Library"))[1] is not None
    assert footage.admit(str(drive / ".ſsh"))[1] is not None


@pytest.mark.parametrize("where,what", [("Shoot/Edit.fcpbundle/Original Media", "a bundle"),
                                        ("Shoot/.hidden", "a hidden folder")])
def test_a_folder_inside_a_bundle_or_a_hidden_folder_is_refused(drive, where, what):
    """The walk never enters these, so asking for one by name is refused too."""
    text = _call({"directory": str(drive / where)})
    assert text.startswith("Refused") and what in text, text
    assert "C001" not in text and "D001" not in text


def test_the_path_is_resolved_once_and_that_string_is_walked(drive):
    real, why = footage.admit(str(drive / "Shoot" / ".." / "Shoot"))
    assert why is None and real == os.path.realpath(drive / "Shoot")
    assert {Path(i.path).name for i in footage.scan(real)["items"]} == {"A001.mp4", "B001.MOV", "IMG_0001.HEIC"}


def test_outside_home_and_volumes_is_refused(drive, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    for where in ("/etc", "/", "/Volumes", str(outside), str(drive / "escape")):
        text = _call({"directory": where})
        assert text.startswith("Refused"), (where, text)


def test_a_file_is_not_a_folder(drive):
    assert _call({"directory": str(drive / "Shoot" / "A001.mp4")}).startswith("Refused")


def test_without_a_directory_says_so(drive):
    assert "directory" in _call({})


def test_the_server_sandbox_still_applies(drive, monkeypatch, tmp_path):
    other = tmp_path / "projects"
    other.mkdir()
    monkeypatch.setattr(server, "LIST_ROOTS", [str(other)])
    monkeypatch.setattr(server, "_SANDBOX_ENABLED", True)
    text = _call({"directory": str(drive / "Shoot")})
    assert "escapes allowed root" in text
    assert "A001" not in text


def test_the_deny_list_is_what_keeps_private_media_out(drive, monkeypatch):
    """Mutation check: with the DENY list emptied, the same walk lists the
    media in Library and library, and the private folder is no longer
    refused. The refusal and skip tests above go red on exactly this."""
    monkeypatch.setattr(footage, "DENY_FOLDED", frozenset())
    text = _call({"directory": str(drive)})
    assert "F001.mp4" in text and "E001.mp4" in text
    assert footage.admit(str(drive / "Library"))[1] is None


# ---- read only -----------------------------------------------------------------------------

def _snapshot(root: Path) -> dict:
    out = {}
    for dirpath, dirnames, filenames in os.walk(root):
        for name in dirnames + filenames:
            p = Path(dirpath) / name
            st = p.lstat()
            out[str(p.relative_to(root))] = (st.st_size, st.st_mtime_ns, st.st_mode)
        out[str(Path(dirpath).relative_to(root))] = Path(dirpath).lstat().st_mtime_ns
    return out


def test_nothing_is_written_to_the_scanned_folder(drive):
    before = _snapshot(drive)
    _call({"directory": str(drive)})
    _call({"directory": str(drive / "Shoot"), "kind": "video"})
    assert _snapshot(drive) == before


# ---- wiring --------------------------------------------------------------------------------

def test_find_footage_is_a_find_action():
    assert "find_footage" in server.TOOL_GROUPS["find"]["actions"]
    assert "find_footage" in server.TOOL_HANDLERS
