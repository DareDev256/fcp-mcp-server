"""`look` (0.40): the agent looks at its own cuts before it says done.

One filmstrip per cut: the frames before the cut and the frames after it,
each read from the SOURCE MEDIA at the file time the edit plays there, with
its record and source timecode. ``before`` narrows it to the cuts whose join
changed against an earlier version, so a fix is looked at, not the whole cut.

The truth here is computed in the test: the media are flat colours made with
ffmpeg lavfi, so a pixel says which file and which part of it was read; the
file times are worked out from the XML by hand, not by the code under test.
"""

import asyncio
import json
import shutil
import subprocess
from fractions import Fraction
from pathlib import Path

import pytest

import server
import tools
import tools.preview as preview_mod
from fcpxml import filtergraph, proofs, render
from fcpxml import raster as rs
from fcpxml.parser import FCPXMLParser

FFMPEG = shutil.which("ffmpeg") is not None and shutil.which("ffprobe") is not None
needs_ffmpeg = pytest.mark.skipif(not FFMPEG, reason="ffmpeg/ffprobe not installed")


def _ff(*args):
    subprocess.run(["ffmpeg", "-hide_banner", "-nostdin", "-y", "-loglevel", "error", *args],
                   capture_output=True, timeout=120, check=True)


@pytest.fixture(scope="module")
def media(tmp_path_factory):
    """red.mp4: red throughout. two.mp4: green for 2s, then blue for 4s, so
    a frame read at the wrong file time (the in-point ignored) is green, not
    blue. white.mp4: white throughout."""
    d = tmp_path_factory.mktemp("look-media")
    if not FFMPEG:
        return d
    _ff("-f", "lavfi", "-i", "color=c=red:s=320x180:r=24:d=6", "-c:v", "libx264", "-pix_fmt", "yuv420p",
        str(d / "red.mp4"))
    _ff("-f", "lavfi", "-i", "color=c=green:s=320x180:r=24:d=2", "-f", "lavfi", "-i",
        "color=c=blue:s=320x180:r=24:d=4", "-filter_complex", "[0][1]concat=n=2:v=1:a=0",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", str(d / "two.mp4"))
    _ff("-f", "lavfi", "-i", "color=c=white:s=320x180:r=24:d=6", "-c:v", "libx264", "-pix_fmt", "yuv420p",
        str(d / "white.mp4"))
    return d


def _project(tmp_path, media, name, spine, duration="144/24s"):
    """A 24 fps sequence over the three files (A red, B two-tone, C white)."""
    m = str(media)
    text = f'''<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE fcpxml>
<fcpxml version="1.13">
    <resources>
        <format id="r1" name="FFVideoFormat1080p24" frameDuration="100/2400s" width="1920" height="1080"/>
        <asset id="a1" name="Red" start="0s" duration="6s" hasVideo="1" format="r1"><media-rep kind="original-media" src="file://{m}/red.mp4"/></asset>
        <asset id="a2" name="Two" start="0s" duration="6s" hasVideo="1" format="r1"><media-rep kind="original-media" src="file://{m}/two.mp4"/></asset>
        <asset id="a3" name="White" start="0s" duration="6s" hasVideo="1" format="r1"><media-rep kind="original-media" src="file://{m}/white.mp4"/></asset>
    </resources>
    <library><event name="E"><project name="{name}">
        <sequence format="r1" duration="{duration}" tcStart="0s" tcFormat="NDF"><spine>
{spine}
        </spine></sequence>
    </project></event></library>
</fcpxml>'''
    path = Path(tmp_path) / f"{name}.fcpxml"
    path.write_text(text)
    return str(path)


# A 2s, B 2s (from 2s into two.mp4: the blue part), C 2s.
THREE = '''
            <asset-clip ref="a1" offset="0s" name="A" start="0s" duration="48/24s" format="r1"/>
            <asset-clip ref="a2" offset="48/24s" name="B" start="48/24s" duration="48/24s" format="r1"/>
            <asset-clip ref="a3" offset="96/24s" name="C" start="0s" duration="48/24s" format="r1"/>
'''
# C's in-point moved to 1s: only the B|C join changed.
C_TRIMMED = THREE.replace('name="C" start="0s"', 'name="C" start="24/24s"')
# A shortened to 1.5s and everything after it rippled up: the A|B join
# changed, the B|C join did not (it only moved).
A_RIPPLED = '''
            <asset-clip ref="a1" offset="0s" name="A" start="0s" duration="36/24s" format="r1"/>
            <asset-clip ref="a2" offset="36/24s" name="B" start="48/24s" duration="48/24s" format="r1"/>
            <asset-clip ref="a3" offset="84/24s" name="C" start="0s" duration="48/24s" format="r1"/>
'''


def _graph(path):
    timeline = FCPXMLParser().parse_file(path).timelines[0]
    return timeline, filtergraph.compile_timeline(timeline)


def _call(args):
    return asyncio.run(server.call_tool("preview", {"action": "look", "args": args}))


@pytest.fixture(autouse=True)
def never_open_a_pane(monkeypatch):
    monkeypatch.setattr(preview_mod, "_open_beside_terminal", lambda paths: None)


# ---- which cuts ---------------------------------------------------------------------------

def test_the_cuts_are_where_the_picture_changes(tmp_path, media):
    _tl, graph = _graph(_project(tmp_path, media, "three", THREE))
    cuts = proofs.cut_points(graph)
    assert [c.number for c in cuts] == [1, 2]
    assert [c.frame for c in cuts] == [48, 96]
    assert [(c.before[0].label, c.after[0].label) for c in cuts] == [("A", "B"), ("B", "C")]


def test_a_changed_in_point_changes_only_its_own_join(tmp_path, media):
    _tl, earlier = _graph(_project(tmp_path, media, "three", THREE))
    _tl, now = _graph(_project(tmp_path, media, "trimmed", C_TRIMMED))
    assert [c.number for c in proofs.changed_cuts(now, earlier)] == [2]


def test_a_ripple_moves_a_join_without_changing_it(tmp_path, media):
    """A shorter A changes the A|B join; B|C only moved down the timeline."""
    _tl, earlier = _graph(_project(tmp_path, media, "three", THREE))
    _tl, now = _graph(_project(tmp_path, media, "rippled", A_RIPPLED, "132/24s"))
    changed = proofs.changed_cuts(now, earlier)
    assert [(c.number, c.frame) for c in changed] == [(1, 36)]


def test_an_unchanged_timeline_has_no_changed_cuts(tmp_path, media):
    _tl, earlier = _graph(_project(tmp_path, media, "three", THREE))
    _tl, now = _graph(_project(tmp_path, media, "same", THREE))
    assert proofs.changed_cuts(now, earlier) == []


def test_the_strip_frames_sit_either_side_of_the_cut(tmp_path, media):
    """3 a side, 6f apart: the last frame before the cut and the first after
    it are adjacent; each is read at the file time worked out by hand."""
    _tl, graph = _graph(_project(tmp_path, media, "three", THREE))
    cut = proofs.cut_points(graph)[0]
    frames = proofs.strip_frames(graph, cut, per_side=3, step=6)
    assert [f["frame"] for f in frames] == [35, 41, 47, 48, 54, 60]
    assert [f["side"] for f in frames] == ["before"] * 3 + ["after"] * 3
    # A plays red.mp4 from 0s: record frame k is file time k/24.
    assert [f["file_t"] for f in frames[:3]] == [Fraction(35, 24), Fraction(41, 24), Fraction(47, 24)]
    # B starts at record 2s and plays two.mp4 from 2s: file time = 2 + (k - 48)/24.
    assert [f["file_t"] for f in frames[3:]] == [Fraction(2), Fraction(2) + Fraction(6, 24), Fraction(2) + Fraction(12, 24)]


# ---- the picture ---------------------------------------------------------------------------

def _rgb_at(raster, x, y):
    i = (y * raster.width + x) * raster.channels
    return tuple(raster.px[i:i + 3])


def _ink(raster, run):
    """The colour a text run was drawn in, read off the picture: its box holds
    the ground and the ink, nothing else."""
    x0, y0, x1, y1 = run.box()
    seen = {}
    for y in range(max(0, y0), min(raster.height, y1)):
        for x in range(max(0, x0), min(raster.width, x1)):
            rgb = _rgb_at(raster, x, y)
            if rgb != tuple(proofs.GROUND):
                seen[rgb] = seen.get(rgb, 0) + 1
    return max(seen, key=seen.get) if seen else None


def _texts_in(raster, colour):
    return [run.text for run in raster.runs if _ink(raster, run) == tuple(colour)]


def _is(rgb, colour):
    r, g, b = rgb
    return {
        "red": r > 150 and g < 90 and b < 90,
        "green": g > 90 and r < 60 and b < 60,
        "blue": b > 150 and r < 60 and g < 60,
        "white": r > 200 and g > 200 and b > 200,
    }[colour]


@needs_ffmpeg
def test_the_strip_reads_the_source_media(tmp_path, media):
    """Before the A|B cut: red (A). After it: blue, the part of two.mp4 B
    plays; green would mean the in-point was ignored and the file read from 0."""
    tl, graph = _graph(_project(tmp_path, media, "three", THREE))
    cut = proofs.cut_points(graph)[0]
    out = proofs.cut_strip(graph, cut, str(tmp_path / "strip.png"), fps=24, total=2, project="three")
    assert out["path"] and Path(out["path"]).is_file()
    seen = []
    for f in out["frames"]:
        seen.append(next(c for c in ("red", "green", "blue", "white")
                         if _is(_rgb_at(out["raster"], f["x"] + f["w"] // 2, f["y"] + f["h"] // 2), c)))
    assert seen == ["red"] * 3 + ["blue"] * 3


@needs_ffmpeg
def test_the_strip_keeps_the_legibility_rule(tmp_path, media):
    _tl, graph = _graph(_project(tmp_path, media, "three", THREE))
    cut = proofs.cut_points(graph)[1]
    out = proofs.cut_strip(graph, cut, str(tmp_path / "strip.png"), fps=24, total=2, project="three")
    assert out["problems"] == []
    r = out["raster"]
    assert max(r.width, r.height) <= rs.LONG_EDGE_MAX
    assert rs.visual_tokens(r.width, r.height) <= rs.VISUAL_TOKENS_MAX


@needs_ffmpeg
def test_cyan_text_on_the_strip_is_a_record_time_and_nothing_else(tmp_path, media):
    _tl, graph = _graph(_project(tmp_path, media, "three", THREE))
    cut = proofs.cut_points(graph)[0]
    out = proofs.cut_strip(graph, cut, str(tmp_path / "strip.png"), fps=24, total=2, project="three")
    cyan = _texts_in(out["raster"], proofs.ACCENT)
    assert cyan, "the record times are drawn"
    assert all(t.startswith("rec ") for t in cyan), cyan
    assert "rec 00:00:01:23" in cyan and "rec 00:00:02:00" in cyan  # the last frame before, the first after


@needs_ffmpeg
def test_neighbouring_labels_keep_apart(tmp_path, media):
    """A long name under two neighbouring frames must not run into itself
    ("Bench press wideBench press wide", seen 2026-12-09): two runs on one
    row keep at least MARK_CLEAR px between them."""
    long_names = '''
            <asset-clip ref="a1" offset="0s" name="Bench press wide angle" start="0s" duration="48/24s" format="r1"/>
            <asset-clip ref="a2" offset="48/24s" name="B" start="48/24s" duration="4/24s" format="r1"/>
            <asset-clip ref="a3" offset="52/24s" name="C" start="0s" duration="48/24s" format="r1"/>
'''
    _tl, graph = _graph(_project(tmp_path, media, "names", long_names, "100/24s"))
    cut = proofs.cut_points(graph)[-1]  # B|C: two before-frames reach back into the long-named clip
    out = proofs.cut_strip(graph, cut, str(tmp_path / "strip.png"), fps=24, total=2, project="names")
    # the labels under the frames (the header's two-colour line joins on purpose)
    runs = sorted([r for r in out["raster"].runs if r.y > out["frames"][0]["y"]], key=lambda r: (r.y, r.x))
    assert sum("Bench" in r.text for r in runs) >= 2
    for a, b in zip(runs, runs[1:]):
        if a.y == b.y:
            assert b.x - (a.x + a.width) >= proofs.MARK_CLEAR, (a.text, b.text)


@needs_ffmpeg
def test_a_flash_is_said_in_red(tmp_path, media):
    """B holding 3 frames between A and C is a flash: the strip says so."""
    flash = '''
            <asset-clip ref="a1" offset="0s" name="A" start="0s" duration="48/24s" format="r1"/>
            <asset-clip ref="a2" offset="48/24s" name="B" start="48/24s" duration="3/24s" format="r1"/>
            <asset-clip ref="a3" offset="51/24s" name="C" start="0s" duration="48/24s" format="r1"/>
'''
    _tl, graph = _graph(_project(tmp_path, media, "flash", flash, "99/24s"))
    cut = proofs.cut_points(graph)[0]
    out = proofs.cut_strip(graph, cut, str(tmp_path / "strip.png"), fps=24, total=2, project="flash")
    red = _texts_in(out["raster"], proofs.DANGER)
    assert any("flash" in t and "3f" in t for t in red), red


# ---- the tool ------------------------------------------------------------------------------

def test_look_is_a_preview_action():
    assert "look" in tools.EXTRA_GROUPS["preview"]["actions"]
    assert "look" in server.TOOL_HANDLERS


def test_look_without_filepath_says_so():
    assert "filepath" in _call({})[0].text


@needs_ffmpeg
def test_look_returns_one_image_block_and_path_per_cut(tmp_path, media):
    path = _project(tmp_path, media, "three", THREE)
    result = _call({"filepath": path})
    text = result[0].text
    images = [b for b in result if getattr(b, "type", "") == "image"]
    assert len(images) == 2
    pngs = [line.rsplit(" ", 1)[-1] for line in text.splitlines() if line.startswith("#")]
    assert len(pngs) == 2 and all(Path(p).is_file() and p.endswith(".png") for p in pngs)
    # the pictures land in the private preview cache, never beside the project
    assert all(Path(p).resolve().parent == render.cache_dir().resolve() for p in pngs)
    assert "source media" in text


@needs_ffmpeg
def test_look_at_a_named_cut(tmp_path, media):
    path = _project(tmp_path, media, "three", THREE)
    result = _call({"filepath": path, "cuts": [2]})
    assert len([b for b in result if getattr(b, "type", "") == "image"]) == 1
    assert "#2 rec 00:00:04:00 B -> C" in result[0].text


def test_look_refuses_a_cut_that_is_not_there(tmp_path, media):
    path = _project(tmp_path, media, "three", THREE)
    text = _call({"filepath": path, "cuts": [9]})[0].text
    assert "cuts must be numbers from 1 to 2" in text


@needs_ffmpeg
def test_look_against_an_earlier_version_looks_at_the_changed_cut_only(tmp_path, media):
    earlier = _project(tmp_path, media, "three", THREE)
    now = _project(tmp_path, media, "trimmed", C_TRIMMED)
    result = _call({"filepath": now, "before": earlier})
    text = result[0].text
    assert len([b for b in result if getattr(b, "type", "") == "image"]) == 1
    assert "#2 rec 00:00:04:00 B -> C" in text and "#1 " not in text
    assert "changed against" in text


def test_look_says_when_nothing_changed(tmp_path, media):
    earlier = _project(tmp_path, media, "three", THREE)
    now = _project(tmp_path, media, "same", THREE)
    text = _call({"filepath": now, "before": earlier})[0].text
    assert "No cut changed" in text


def test_look_refuses_a_before_that_is_not_a_timeline(tmp_path, media):
    """``before`` is a path from the model: it goes through the same
    validator as filepath (extension whitelist, sandbox roots)."""
    path = _project(tmp_path, media, "three", THREE)
    secret = tmp_path / "id_rsa"
    secret.write_text("not a timeline")
    text = _call({"filepath": path, "before": str(secret)})[0].text
    assert "Invalid file type" in text or "Could not read" in text
    assert "not a timeline" not in text


def test_look_refuses_a_timeline_outside_the_read_roots(tmp_path, media, monkeypatch):
    path = _project(tmp_path, media, "three", THREE)
    allowed = tmp_path / "allowed"
    allowed.mkdir()
    monkeypatch.setattr(server, "READ_ROOTS", [str(allowed)])
    result = _call({"filepath": path})
    assert "escapes the allowed roots" in result[0].text
    assert not [b for b in result if getattr(b, "type", "") == "image"]


@needs_ffmpeg
def test_the_look_reply_text_stays_small(tmp_path, media):
    """The pictures ride as image blocks; the text is a list of cuts and paths."""
    path = _project(tmp_path, media, "three", THREE)
    result = _call({"filepath": path})
    assert len([b for b in result if getattr(b, "type", "") == "image"]) == 2
    assert len(result[0].text) < 1500, len(result[0].text)


def test_look_caps_the_cuts_per_call(tmp_path, media, monkeypatch):
    """More cuts than LOOK_MAX: the first LOOK_MAX are looked at and the rest
    are named for the next call, never dropped in silence."""
    many = "".join(
        f'            <asset-clip ref="a{1 + i % 3}" offset="{12 * i}/24s" name="S{i + 1}" '
        f'start="0s" duration="12/24s" format="r1"/>\n' for i in range(8))
    path = _project(tmp_path, media, "many", many, "96/24s")
    monkeypatch.setattr(proofs, "cut_strip", lambda *a, **k: {"path": None, "raster": None, "frames": [],
                                                              "problems": []})
    text = _call({"filepath": path})[0].text
    rest = list(range(preview_mod.LOOK_MAX + 1, 8))
    assert f"{len(rest)} more cuts not looked at" in text
    assert f"cuts={json.dumps(rest)}" in text
