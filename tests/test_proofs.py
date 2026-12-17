"""Proof you can read (0.32): the gates on every picture and report the server makes.

Each gate reads the OUTPUT (the PNG written, every frame of the MP4 burned,
the MCP reply on the wire, the text a model reads) and compares it with a
truth computed HERE from the parsed timeline, with this file's own timecode
arithmetic: a cell's record timecode from the clip's start, a burned chip
from the clips present at that frame, a thumbnail's time from the ruler it
sits on, a picture flash from the clips' own frame ranges. Each was broken
once in the real code and seen red (the list is in the 0.32 CHANGELOG entry).

The real-footage fixture (demo/fixtures/gym_session.py: the author's own gym
session, silent proxies plus a synthesised tone) is built once per module.
Its connected Bench clip ends one frame before Press: frame 00:00:20:03
shows one frame of Squat, the picture flash the QC must find.
"""

import asyncio
import base64
import contextlib
import dataclasses
import hashlib
import importlib.util
import os
import re
import shutil
import subprocess
from fractions import Fraction
from pathlib import Path

import pytest

from fcpxml import filtergraph, palette, proofs, render
from fcpxml import raster as rs
from fcpxml.parser import FCPXMLParser

REPO = Path(__file__).resolve().parent.parent
FFMPEG = shutil.which("ffmpeg") is not None and shutil.which("ffprobe") is not None
needs_ffmpeg = pytest.mark.skipif(not FFMPEG, reason="ffmpeg/ffprobe not installed")
TC = re.compile(r"\d\d:\d\d:\d\d:\d\d")
DIGITS = "0123456789:"


def tcf(frames: int, fps: int = 24) -> str:
    """A frame count as non-drop timecode: this file's own arithmetic, so the
    truth never shares code with what drew the picture."""
    s, f = divmod(int(frames), fps)
    return f"{s // 3600:02d}:{s // 60 % 60:02d}:{s % 60:02d}:{f:02d}"


def tc(seconds, fps: int = 24) -> str:
    return tcf(int(Fraction(seconds) * fps + Fraction(1, 2)), fps)


def seconds_of(text: str, fps: int = 24) -> Fraction:
    h, m, s, f = (int(v) for v in text.split(":"))
    return Fraction((h * 3600 + m * 60 + s) * fps + f, fps)


def frames_of(timecode_obj) -> int:
    return int(timecode_obj.frames)


@contextlib.contextmanager
def _offline():
    """The fixture builds run outside any test's autouse isolation: keep the
    journal and the index off, and put the environment back after."""
    saved = {k: os.environ.get(k) for k in ("FCP_MCP_JOURNAL", "FCP_MCP_INDEX")}
    os.environ.update({"FCP_MCP_JOURNAL": "off", "FCP_MCP_INDEX": "off"})
    try:
        yield
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def _ff(*args):
    subprocess.run(["ffmpeg", "-hide_banner", "-nostdin", "-y", "-loglevel", "error", *args],
                   capture_output=True, timeout=120, check=True)


@pytest.fixture(autouse=True)
def _private_cache(tmp_path, monkeypatch):
    """Tool calls write their pictures here, never into ~/.fcp-mcp."""
    cache = tmp_path / "cache"
    cache.mkdir()
    monkeypatch.setattr(render, "cache_dir", lambda: cache)


@pytest.fixture(scope="module")
def gym(tmp_path_factory):
    if not FFMPEG:
        pytest.skip("ffmpeg/ffprobe not installed")
    spec = importlib.util.spec_from_file_location("gym_session", REPO / "demo" / "fixtures" / "gym_session.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    with _offline():
        built = module.build(tmp_path_factory.mktemp("gym"))
    tl = FCPXMLParser().parse_file(str(built["edited"])).timelines[0]
    return {**built, "timeline": tl}


@pytest.fixture(scope="module")
def burned(gym, tmp_path_factory):
    """The gym edit rendered at the default size with burn-in."""
    out = tmp_path_factory.mktemp("burn") / "gym_proxy.mp4"
    with _offline():
        return render.render_proxy(gym["timeline"], out_path=str(out), burn_in=True)


def _xml(path: Path, spine: str, assets: str, duration: str, name: str = "T") -> object:
    path.write_text(f'''<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE fcpxml>
<fcpxml version="1.13">
    <resources>
        <format id="r1" name="FFVideoFormat1080p24" frameDuration="100/2400s" width="1920" height="1080"/>
{assets}
    </resources>
    <library><event name="E"><project name="{name}">
        <sequence format="r1" duration="{duration}" tcStart="0s" tcFormat="NDF"><spine>
{spine}
        </spine></sequence>
    </project></event></library>
</fcpxml>''')
    return FCPXMLParser().parse_file(str(path)).timelines[0]


@pytest.fixture(scope="module")
def synth(tmp_path_factory):
    """testsrc, flat white, flat dark, and a loud tone under testsrc."""
    if not FFMPEG:
        pytest.skip("ffmpeg/ffprobe not installed")
    d = tmp_path_factory.mktemp("synth")
    _ff("-f", "lavfi", "-i", "testsrc2=size=1920x1080:rate=24:duration=30",
        "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", str(d / "bars.mp4"))
    _ff("-f", "lavfi", "-i", "color=c=white:size=1920x1080:rate=24:duration=4",
        "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", str(d / "white.mp4"))
    _ff("-f", "lavfi", "-i", "color=c=0x202020:size=1920x1080:rate=24:duration=4",
        "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", str(d / "dark.mp4"))
    _ff("-f", "lavfi", "-i", "testsrc=size=320x240:rate=24:duration=4",
        "-f", "lavfi", "-i", "aevalsrc='0.5*sin(2*PI*440*t)':s=48000:d=4",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "pcm_s16le", "-shortest", str(d / "tone.mov"))
    _ff("-f", "lavfi", "-i", "testsrc=size=320x240:rate=24:duration=4",
        "-f", "lavfi", "-i", "aevalsrc='if(between(t,1.5,2.5),0,0.5*sin(2*PI*440*t))':s=48000:d=4",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "pcm_s16le", "-shortest", str(d / "gap.mov"))
    # 1.5-2.5 s at -48 dBFS RMS: silence to a -40 dB detector, sound to a -50 dB one
    _ff("-f", "lavfi", "-i", "testsrc=size=320x240:rate=24:duration=4",
        "-f", "lavfi", "-i", "aevalsrc='if(between(t,1.5,2.5),0.00562,0.5)*sin(2*PI*440*t)':s=48000:d=4",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "pcm_s16le", "-shortest", str(d / "quiet.mov"))
    return d


def _assets(d: Path) -> str:
    return "\n".join(
        f'        <asset id="a{i}" name="{n}" start="0s" duration="{s}s" hasVideo="1" format="r1">'
        f'<media-rep kind="original-media" src="file://{d}/{f}"/></asset>'
        for i, (n, f, s) in enumerate((("Bars", "bars.mp4", 30), ("White", "white.mp4", 4),
                                       ("Dark", "dark.mp4", 4)), start=1))


def _sheet(timeline, out: Path, layout: str, filepath: str = ""):
    graph = filtergraph.compile_timeline(timeline)
    return proofs.contact_sheet(timeline, graph, out, layout=layout, filepath=filepath, today="2026-11-13")


def _runs(raster, pattern, below: int = 0) -> list:
    rx = re.compile(pattern)
    return sorted((r for r in raster.runs if rx.fullmatch(r.text) and r.y >= below), key=lambda r: (r.y, r.x))


def _read(png, run, n=None, alphabet=rs.READABLE) -> str:
    return rs.read_text(png, run.face, run.x, run.y, n or len(run.text), alphabet=alphabet)


def _record_truth(tl) -> list:
    """(name, lane, start frame, length frames, source in frames, file) for
    every video clip, in record order (spine first at a tie), from the
    PARSED timeline."""
    rows = [(c.name, 0, frames_of(c.start), frames_of(c.duration), frames_of(c.source_start),
             Path(c.media_path or "").name) for c in tl.clips]
    rows += [(c.name, c.lane, frames_of(c.timeline_start), frames_of(c.duration), frames_of(c.source_start),
              Path(c.media_path or "").name) for c in tl.connected_clips]
    return sorted(rows, key=lambda r: (r[2], r[1] != 0, r[1]))


def _frame_by_index(source: str, k: int, w: int, h: int) -> rs.Raster:
    """Frame number ``k`` of a file, decoded by its index, fitted as raster.frame fits it."""
    vf = (f"select=eq(n\\,{k}),scale={w}:{h}:force_original_aspect_ratio=decrease,"
          f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:color=black,setsar=1,format=rgb24")
    out = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-i", str(source),
                          "-vf", vf, "-frames:v", "1", "-f", "rawvideo", "pipe:1"],
                         capture_output=True, timeout=120, check=True).stdout
    return rs.Raster(w, h, 3, bytearray(out[: w * h * 3]))


def _diff(a: rs.Raster, ax: int, ay: int, b: rs.Raster, w: int, h: int) -> float:
    """Mean absolute RGB difference of a w x h box of ``a`` at (ax, ay) and the top-left of ``b``."""
    total = 0
    for y in range(0, h, 3):
        for x in range(0, w, 3):
            pa, pb = a.get(ax + x, ay + y), b.get(x, y)
            total += sum(abs(int(p) - int(q)) for p, q in zip(pa[:3], pb[:3]))
    count = len(range(0, h, 3)) * len(range(0, w, 3)) * 3
    return total / count


# ---- 1. the contact sheet ------------------------------------------------------------

@needs_ffmpeg
@pytest.mark.parametrize("layout", ["desktop", "phone"])
def test_every_record_timecode_read_off_the_sheet_is_the_timelines(gym, tmp_path, layout):
    """Every video clip is a cell, connected ones too, in record order; each
    cell's "rec" timecode read back off the PNG is the parsed clip's start.
    The phone page is also read at the size it is delivered (390 px)."""
    tl = gym["timeline"]
    sheet = _sheet(tl, tmp_path, layout, str(gym["edited"]))
    truth = [f"rec {tcf(r[2])}" for r in _record_truth(tl)]
    lay = sheet["layout"]
    read = []
    for path, raster in zip(sheet["pages"], sheet["rasters"]):
        png = rs.load(path)
        runs = _runs(raster, r"rec \d\d:\d\d:\d\d:\d\d")
        page = [_read(png, run) for run in runs]
        read += page
        if lay.delivered != 1:
            small = rs.resize(png, int(png.width * lay.delivered), int(png.height * lay.delivered))
            base = rs.face(24)
            for run, want in zip(runs, page):
                at = rs.read_text(small, base, int(run.x * lay.delivered), int(run.y * lay.delivered), len(want))
                assert at == want, f"unreadable at the delivered size: {at!r}"
    assert read == truth


@needs_ffmpeg
def test_the_connected_clip_has_its_own_cell_with_its_lane(gym, tmp_path):
    tl = gym["timeline"]
    sheet = _sheet(tl, tmp_path, "desktop", str(gym["edited"]))
    png, raster = rs.load(sheet["pages"][0]), sheet["rasters"][0]
    chips = [_read(png, run) for run in _runs(raster, r"#\d+( L\d+)?")]
    truth = [f"#{i}" + (f" L{r[1]}" if r[1] else "") for i, r in enumerate(_record_truth(tl), 1)]
    assert chips == truth
    assert "#5 L1" in chips


@needs_ffmpeg
def test_three_takes_of_one_clip_are_told_apart_by_their_source_range(gym, tmp_path):
    tl = gym["timeline"]
    sheet = _sheet(tl, tmp_path, "desktop", str(gym["edited"]))
    png, raster = rs.load(sheet["pages"][0]), sheet["rasters"][0]
    src = [_read(png, run) for run in _runs(raster, r"src \d\d:\d\d:\d\d:\d\d")]
    truth = _record_truth(tl)
    assert src == [f"src {tcf(r[4])}" for r in truth]
    squats = [s for s, r in zip(src, truth) if r[0] == "Squat"]
    assert len(squats) == 3 and len(set(squats)) == 3
    # an in-point and a length make a range: no out-point is printed, so no
    # "to" is left to be read as inclusive or exclusive
    assert not [r.text for r in raster.runs if r.text.startswith("to ")]


@needs_ffmpeg
@pytest.mark.parametrize("layout", ["desktop", "phone"])
def test_lengths_on_the_sheet_add_up_to_the_next_cut(gym, tmp_path, layout):
    """One rule: lengths are whole frames, so a spine cell's start plus its
    length is the next spine cell's start (5.0s hid 121f)."""
    tl = gym["timeline"]
    sheet = _sheet(tl, tmp_path, layout, str(gym["edited"]))
    starts, lengths = [], []
    lay, geo = sheet["layout"], sheet["geometry"]
    rights = {lay.margin + col * (geo["cell_w"] + lay.gutter) + geo["cell_w"] for col in range(lay.columns)}
    for path, raster in zip(sheet["pages"], sheet["rasters"]):
        png = rs.load(path)
        starts += [seconds_of(_read(png, r)[4:]) for r in _runs(raster, r"rec \d\d:\d\d:\d\d:\d\d")]
        # the length sits at the right edge of its cell's name line
        lengths += [int(_read(png, r)[:-1]) for r in _runs(raster, r"\d+f") if r.x + r.width in rights]
    truth = _record_truth(tl)
    spine = [(s, n) for (s, n), r in zip(zip(starts, lengths), truth) if r[1] == 0]
    for (a, n), (b, _) in zip(spine, spine[1:]):
        assert a + Fraction(n, 24) == b, (a, n, b)
    assert lengths == [r[3] for r in truth]


@needs_ffmpeg
def test_the_header_names_the_hash_and_the_counts(gym, tmp_path):
    tl = gym["timeline"]
    sheet = _sheet(tl, tmp_path, "desktop", str(gym["edited"]))
    png, raster = rs.load(sheet["pages"][0]), sheet["rasters"][0]
    header = [r for r in raster.runs if r.y < sheet["geometry"]["head_h"]]
    text = " ".join(_read(png, r) for r in header)
    sha = hashlib.sha256(Path(gym["edited"]).read_bytes()).hexdigest()
    assert f"sha256 {sha[:7]}" in text
    assert f"{len(tl.clips)} clips + {len(tl.connected_clips)} connected" in text


@needs_ffmpeg
def test_the_dissolve_shows_its_glyph_and_length(gym, tmp_path):
    tl = gym["timeline"]
    sheet = _sheet(tl, tmp_path, "desktop", str(gym["edited"]))
    (g,) = sheet["glyphs"]
    truth = _record_truth(tl)
    assert truth[g["into"] - 1][0] == "Finish"
    png = rs.load(sheet["pages"][0])
    want = f"dissolve {frames_of(tl.transitions[0].duration)}f in"
    run = next(r for r in sheet["rasters"][0].runs if r.text == want)
    assert _read(png, run) == want
    assert png.get(g["x"] - g["size"] // 2 + 1, g["y"])[:3] == pytest.approx(proofs.ACCENT, abs=24)
    # the bowtie sits in the gutter, centred, and covers neither picture
    lay, geo = sheet["layout"], sheet["geometry"]
    lefts = [lay.margin + c * (geo["cell_w"] + lay.gutter) for c in range(lay.columns)]
    gutters = [(a + geo["cell_w"], b) for a, b in zip(lefts, lefts[1:])]
    gutter = next((a, b) for a, b in gutters if a <= g["x"] < b)
    assert abs(g["x"] - (gutter[0] + gutter[1]) / 2) <= 1
    assert gutter[0] <= g["x"] - g["size"] // 2 and g["x"] + g["size"] // 2 < gutter[1]


@needs_ffmpeg
def test_a_connected_card_says_what_it_plays_over(gym, tmp_path):
    tl = gym["timeline"]
    truth = _record_truth(tl)
    lane = next(i for i, r in enumerate(truth, 1) if r[1])
    host = next(i for i, r in enumerate(truth, 1) if r[1] == 0 and r[2] <= truth[lane - 1][2] < r[2] + r[3])
    sheet = _sheet(tl, tmp_path, "desktop", str(gym["edited"]))
    png = rs.load(sheet["pages"][0])
    overs = [_read(png, r) for r in _runs(sheet["rasters"][0], r"over #\d+")]
    assert overs == [f"over #{host}"] and (lane, host) == (5, 4)


def _verdict_counts(text: str) -> dict:
    m = re.search(r"## Verdict: (\w+) · (\d+) FAIL, (\d+) WARN, (\d+) INFO", text)
    assert m, text[:300]
    return {"verdict": m.group(1), "FAIL": int(m.group(2)), "WARN": int(m.group(3)), "INFO": int(m.group(4))}


def _card_texts(sheet, index: int, red: bool) -> str:
    """The lines read back off the PNG inside card ``index``, red ones or the rest."""
    box = next(b for b in sheet["boxes"] if b["index"] == index)
    raster, path = sheet["rasters"][box["page"] - 1], sheet["pages"][box["page"] - 1]
    png = rs.load(path)
    out = []
    for r in sorted(raster.runs, key=lambda r: (r.y, r.x)):
        if not (box["x"] <= r.x < box["x"] + box["w"] and box["y"] <= r.y < box["y"] + box["h"]):
            continue
        is_red = any(png.get(x, r.y + r.height // 2)[:3] == pytest.approx(proofs.DANGER, abs=40)
                     for x in range(r.x, r.x + r.width))
        if is_red == red:
            out.append(rs.read_text(png, r.face, r.x, r.y, len(r.text), threshold=60 if red else 128))
    return " ".join(out)


def flash_lines(sheet, index: int) -> list[str]:
    """The red lines drawn under card ``index``, top to bottom, as drawn."""
    box = next(b for b in sheet["boxes"] if b["index"] == index)
    raster, path = sheet["rasters"][box["page"] - 1], sheet["pages"][box["page"] - 1]
    png = rs.load(path)
    runs = [r for r in raster.runs if box["x"] <= r.x < box["x"] + box["w"] and box["y"] <= r.y < box["y"] + box["h"]]
    red = [r for r in runs if any(png.get(x, r.y + r.height // 2)[:3] == pytest.approx(proofs.DANGER, abs=40)
                                  for x in range(r.x, r.x + r.width))]
    return [r.text for r in sorted(red, key=lambda r: r.y)]


@needs_ffmpeg
@pytest.mark.parametrize("layout,want", [("desktop", 2), ("phone", 3)])
def test_the_flash_badge_breaks_between_items_never_on_a_dot(gym, tmp_path, layout, want):
    """0.32 residue: on the phone the badge wrapped to four lines and one
    began with a lone "· src". Now "flash 1f" and its time break between
    them, and the src line keeps its "· " only where it fits whole."""
    sheet = _sheet(gym["timeline"], tmp_path, layout, str(gym["edited"]))
    lines = flash_lines(sheet, 4)
    assert len(lines) == want, lines
    assert not any(line.startswith("·") and not line.startswith("· src") for line in lines), lines
    assert lines[0].startswith("flash 1f") and lines[-1].endswith("00:00:17:23"), lines
    assert all(re.fullmatch(r"(flash 1f( \d\d:\d\d:\d\d:\d\d)?|\d\d:\d\d:\d\d:\d\d|(· )?src \d\d:\d\d:\d\d:\d\d)", ln)
               for ln in lines), lines


@needs_ffmpeg
def test_the_flash_badge_check_goes_red(gym, tmp_path, monkeypatch):
    """Mutation check: 0.32's wrap (each item cut to the card's width, the
    dot glued on) gives the phone card four lines, one a lone dot's "· src"."""
    real = proofs._cell_text

    def old_text(cell, f, width, nominal):
        lines = [x for x in real(cell, f, width, nominal) if x[1] != proofs.DANGER]
        for i, item in enumerate(cell.flash):
            text = item if i == 0 else "· " + item
            lines += [(t, proofs.DANGER, "") for t in rs.fit(text, f, width)]
        return lines

    monkeypatch.setattr(proofs, "_cell_text", old_text)
    lines = flash_lines(_sheet(gym["timeline"], tmp_path, "phone", str(gym["edited"])), 4)
    assert len(lines) == 4 and lines[2].strip() in ("·", "· src"), lines


@needs_ffmpeg
@pytest.mark.parametrize("layout", ["desktop", "phone"])
def test_one_flash_is_one_red_badge_on_the_card_that_flashes(gym, tmp_path, layout):
    """Diagnose counts one FAIL; the sheet draws one red badge, on the card
    whose picture flashes (Squat #4, shown for 1f when Bench (L1) ends a frame
    before Press), naming the frame and its source. The lane card says, in
    grey, that it ends early; both Bench cards say they share frames (the
    WARN). Every card is read back off the PNG; the truth is the parsed clips."""
    tl = gym["timeline"]
    lane = tl.connected_clips[0]
    at = frames_of(lane.timeline_start) + frames_of(lane.duration)
    truth = _record_truth(tl)
    under = next(i for i, r in enumerate(truth, 1) if r[1] == 0 and r[2] <= at < r[2] + r[3])
    nxt = next(i for i, r in enumerate(truth, 1) if r[1] == 0 and r[2] == at + 1)
    lane_i = next(i for i, r in enumerate(truth, 1) if r[1])
    src = truth[under - 1][4] + (at - truth[under - 1][2])
    fails = _verdict_counts(_validate(gym))["FAIL"]
    sheet = _sheet(tl, tmp_path, layout, str(gym["edited"]))
    red_cards = []
    for box in sheet["boxes"]:
        png = rs.load(sheet["pages"][box["page"] - 1])
        if any(png.get(x, y)[:3] == pytest.approx(proofs.DANGER, abs=40)
               for y in range(box["y"], box["y"] + box["h"], 2) for x in range(box["x"], box["x"] + box["w"], 2)):
            red_cards.append(box["index"])
    assert len(red_cards) == fails == 1 and red_cards == [under], (red_cards, fails)
    # the badge frames the picture that flashes: its edge is red, top to bottom
    box = next(b for b in sheet["boxes"] if b["index"] == under)
    png = rs.load(sheet["pages"][box["page"] - 1])
    cell_h = sheet["geometry"]["cell_h"]
    for y in range(box["y"] + 4, box["y"] + cell_h - 4, 8):
        assert png.get(box["x"], y)[:3] == pytest.approx(proofs.DANGER, abs=40), y
    # wrapped to the card's width (four lines on the phone), read back word by word
    # the reader has no "·": compare the words either side of it
    def words(t):
        return [w for w in t.split() if w not in ("·", "-")]

    assert words(_card_texts(sheet, under, red=True)) == words(f"flash 1f {tcf(at)} · src {tcf(src)}")
    # the lane card: grey, "ends 1f before #6"; both Bench cards: "dup 66f with"
    benches = [(i, r) for i, r in enumerate(truth, 1) if r[0] == "Bench"]
    (ia, ra), (ib, rb) = benches
    shared = min(ra[4] + ra[3], rb[4] + rb[3]) - max(ra[4], rb[4])
    lane_text = " ".join(_card_texts(sheet, lane_i, red=False).split())
    assert f"ends 1f before #{nxt}" in lane_text, lane_text
    assert f"dup {shared}f with #{ia if lane_i == ib else ib}" in lane_text, lane_text
    other = ia if lane_i == ib else ib
    assert f"dup {shared}f with #{lane_i}" in " ".join(_card_texts(sheet, other, red=False).split())
    assert shared == 66 and (under, nxt, lane_i) == (4, 6, 5)


@needs_ffmpeg
def test_a_page_that_does_not_hold_every_clip_says_where_the_rest_are(gym, tmp_path):
    sheet = _sheet(gym["timeline"], tmp_path, "phone", str(gym["edited"]))
    assert len(sheet["pages"]) == 2
    rest = [b["index"] for b in sheet["boxes"] if b["page"] == 2]
    png, raster = rs.load(sheet["pages"][0]), sheet["rasters"][0]
    foot = max(raster.runs, key=lambda r: r.y)
    span = f"#{rest[0]}" + (f"-#{rest[-1]}" if len(rest) > 1 else "")
    assert _read(png, foot) == f"page 2: {span} and the dissolve"


# ---- 2. legibility: glyphs >= 14 px delivered, long edge and patches in budget ------

def test_a_6px_font_is_refused():
    r = rs.Raster.filled(400, 100, proofs.GROUND)
    six = dataclasses.replace(rs.face(24), cap=6)
    r.text("00:00:01:00", six, 8, 8, proofs.INK)
    assert any("6" in p and "14" in p for p in rs.legibility_problems(r)), rs.legibility_problems(r)
    ok = rs.Raster.filled(400, 100, proofs.GROUND)
    ok.text("00:00:01:00", rs.face(24), 8, 8, proofs.INK)
    assert rs.legibility_problems(ok) == []


def test_a_page_over_the_budget_is_refused():
    assert rs.legibility_problems(rs.Raster.filled(1700, 400, proofs.GROUND))
    assert rs.legibility_problems(rs.Raster.filled(1500, 1500, proofs.GROUND))  # 2,916 patches
    assert rs.legibility_problems(rs.Raster.filled(1568, 560, proofs.GROUND)) == []
    assert rs.legibility_problems(rs.Raster.filled(400, 100, proofs.GROUND), cells=13)


@needs_ffmpeg
@pytest.mark.parametrize("layout", ["desktop", "phone"])
def test_both_layouts_are_legible_at_their_delivered_size(gym, tmp_path, layout):
    sheet = _sheet(gym["timeline"], tmp_path, layout, str(gym["edited"]))
    lay = sheet["layout"]
    assert sheet["problems"] == []
    assert sheet["per_page"] <= rs.CELLS_MAX
    for raster in sheet["rasters"]:
        assert raster.width <= rs.LONG_EDGE_MAX and raster.height <= rs.LONG_EDGE_MAX
        assert rs.visual_tokens(raster.width, raster.height) <= rs.VISUAL_TOKENS_MAX
        for run in raster.runs:
            assert run.face.cap * run.face.scale * lay.delivered >= rs.GLYPH_MIN, run.text
    if layout == "phone":
        assert lay.width * lay.delivered == 390


@needs_ffmpeg
@pytest.mark.parametrize("layout", ["desktop", "phone"])
def test_more_than_a_page_of_clips_paginates_with_no_collision(synth, tmp_path, layout):
    spine = "\n".join(f'            <asset-clip ref="a1" offset="{i}s" name="Shot {i + 1}" start="{i}s" duration="1s"/>'
                      for i in range(14))
    tl = _xml(tmp_path / "many.fcpxml", spine, _assets(synth), "14s", "Fourteen cuts")
    sheet = _sheet(tl, tmp_path, layout)
    assert len(sheet["pages"]) >= 2 and sheet["problems"] == []
    assert sheet["per_page"] <= rs.CELLS_MAX
    assert f"page {len(sheet['pages'])}/{len(sheet['pages'])}" in [r.text for r in sheet["rasters"][-1].runs]
    shown = []
    for raster in sheet["rasters"]:
        shown += [r.text[4:] for r in _runs(raster, r"rec \d\d:\d\d:\d\d:\d\d")]
    assert shown == [tc(i) for i in range(14)]


@needs_ffmpeg
def test_a_long_name_wraps_and_is_never_cut(synth, tmp_path):
    name = "A very long clip name from the camera roll take 12 of 40"
    spine = (f'            <asset-clip ref="a1" offset="0s" name="{name}" start="0s" duration="2s"/>\n'
             '            <asset-clip ref="a1" offset="2s" name="B" start="5s" duration="2s"/>')
    tl = _xml(tmp_path / "long.fcpxml", spine, _assets(synth), "4s")
    for layout in ("desktop", "phone"):
        sheet = _sheet(tl, tmp_path, layout)
        raster = sheet["rasters"][0]
        top = sheet["layout"].margin + sheet["geometry"]["head_h"]
        first_col = [r for r in raster.runs if r.y >= top and r.x == sheet["layout"].margin
                     and not re.match(r"(rec|src|to) ", r.text) and not r.text.startswith("#")]
        assert " ".join(r.text for r in sorted(first_col, key=lambda r: r.y)) == name
        assert sheet["problems"] == []


def test_collisions_are_seen():
    r = rs.Raster.filled(400, 100, proofs.GROUND)
    f = rs.face(24)
    r.text("Squat", f, 10, 10, proofs.INK)
    r.text("Press", f, 10 + f.measure("Squa"), 10, proofs.INK)
    assert rs.collisions(r)
    clear = rs.Raster.filled(400, 100, proofs.GROUND)
    clear.text("Squat", f, 10, 10, proofs.INK)
    clear.text("Press", f, 10 + f.measure("Squat "), 10, proofs.INK)
    assert rs.collisions(clear) == []


# ---- 3. counts, markers and edit points agree across outputs -----------------------

COUNTS = re.compile(r"(\d+) clips? \+ (\d+) connected")


@needs_ffmpeg
def test_the_clip_count_is_one_number_in_every_output(gym, tmp_path):
    import server
    from tools import preview as pv

    tl, path = gym["timeline"], str(gym["edited"])
    truth = (str(len(tl.clips)), str(len(tl.connected_clips)))
    timeline_text = asyncio.run(pv.handle_preview_timeline({"filepath": path}))[0].text
    analyze = asyncio.run(server.TOOL_HANDLERS["analyze_timeline"]({"filepath": path}))[0].text
    sheet = _sheet(tl, tmp_path, "desktop", path)
    png = rs.load(sheet["pages"][0])
    header = " ".join(_read(png, r) for r in sheet["rasters"][0].runs if r.y < sheet["geometry"]["head_h"])
    found = [COUNTS.search(t).groups() for t in (timeline_text.splitlines()[0], analyze, header)]
    assert found == [truth] * 3, found
    assert truth == ("6", "1")


@needs_ffmpeg
def test_inspect_counts_every_marker_and_says_what_the_edit_points_are(gym):
    import server

    tl = gym["timeline"]
    text = asyncio.run(server.TOOL_HANDLERS["analyze_timeline"]({"filepath": str(gym["edited"])}))[0].text
    markers = list(tl.markers) + [m for c in tl.all_clips() for m in c.markers]
    chapters = [m for m in markers if m.marker_type.value == "chapter"]
    assert f"**Total**: {len(markers)}" in text and len(markers) == 4
    assert f"**Chapters**: {len(chapters)}" in text
    assert "**Edit points**: 5 (4 cuts, 1 dissolve)" in text


# ---- 4. the check: bands on their own axis, removed spans, the cut, levels ----------

def _gym_check(gym, tmp_path, **kw):
    graph = filtergraph.compile_timeline(gym["timeline"])
    squat = str(gym["media"]["Squat"])
    kept = proofs.kept_ranges(graph, squat)
    return proofs.visual_check(squat, Fraction(3), Fraction(9), str(tmp_path / "check.png"), fps=24, kept=kept, **kw)


def _ruler_map(png, raster, band, x0, x1):
    """The time axis a band's ruler DRAWS, read off the PNG: its tick columns
    and the timecodes printed under them, fitted to t = a + b x."""
    y = band["y_ruler"] + 4
    cols = [x for x in range(x0, x1) if png.get(x, y)[:3] == pytest.approx(proofs.ACCENT, abs=40)]
    labels = [r for r in raster.runs if r.y == band["y_ruler"] + 10]
    pairs = []
    for run in labels:  # a label hangs from the tick at its left
        text = _read(png, run, alphabet=DIGITS)
        x = min(cols, key=lambda c: abs(c - (run.x - proofs.RULER_LABEL_PAD)))
        if abs(x - (run.x - proofs.RULER_LABEL_PAD)) <= 1:
            pairs.append((x, seconds_of(text)))
    assert len(pairs) >= 2, pairs
    (xa, ta), (xb, tb) = pairs[0], pairs[-1]
    return lambda x: ta + (tb - ta) * (Fraction(str(x)) - xa) / (xb - xa)


@needs_ffmpeg
def test_every_thumbnail_sits_at_its_own_time_on_its_bands_ruler(gym, tmp_path):
    """Final Cut's filmstrip and waveform share one axis. Each band here is
    its frames over its own ruler: a thumbnail's centre, read through the
    ruler drawn under it, is the timecode printed under the thumbnail, to a
    frame. (Round 1 stacked two rows on a one-row ruler: 05:06 over 07:00.)"""
    result = _gym_check(gym, tmp_path)
    png, raster = rs.load(result["path"]), result["raster"]
    g = result["geometry"]
    for b, band in enumerate(result["bands"]):
        to_t = _ruler_map(png, raster, band, g["x0"], g["x1"])
        labels = [r for r in raster.runs if r.y == band["y_label"]]
        boxes = [f for f in result["frames"] if f["band"] == b]
        assert len(labels) == len(boxes) == proofs.CHECK_PER_BAND
        for box, run in zip(boxes, sorted(labels, key=lambda r: r.x)):
            printed = seconds_of(_read(png, run, alphabet=DIGITS))
            centre = box["x"] + box["w"] / 2
            assert abs(to_t(centre) - printed) <= Fraction(1, 24), (b, float(to_t(centre)), float(printed))
            assert box["x"] <= run.x + run.width / 2 <= box["x"] + box["w"]
    assert result["problems"] == []


@needs_ffmpeg
@pytest.mark.parametrize("start, end", [(Fraction(1, 2), Fraction(37, 10)), (Fraction(0), Fraction(29)),
                                        (Fraction(3), Fraction(7, 2))])
def test_every_ruler_tick_is_within_a_pixel_of_its_time(synth, tmp_path, start, end):
    """Each band's ticks, read off every tick column and every row the tick
    claims, sit within a pixel of their time on that band's axis."""
    result = proofs.visual_check(str(synth / "bars.mp4"), start, end, str(tmp_path / "c.png"),
                                 cut=(start + end) / 2, fps=24)
    png, g = rs.load(result["path"]), result["geometry"]
    x0, x1, span = g["x0"], g["x1"], g["span"]
    for band in result["bands"]:
        b0, b1, y = band["start"], band["end"], band["y_ruler"]
        drawn = [x for x in range(x0, x1) if png.get(x, y + 4)[:3] == pytest.approx(proofs.ACCENT, abs=24)]
        assert len(drawn) == len(band["ticks"]) >= 2
        for (t, _), x in zip(band["ticks"], drawn):
            where = x0 + float((t - b0) / (b1 - b0)) * span
            assert abs(x - where) <= 1, f"tick for {t}s at {x}, its time is at {where:.2f}"
            for row in range(y + 1, y + 9):  # every row the tick claims
                assert png.get(x, row)[:3] == pytest.approx(proofs.ACCENT, abs=24), (x, row)
    assert result["problems"] == []


@needs_ffmpeg
@pytest.mark.parametrize("start, end", [(Fraction(3), Fraction(9)), (Fraction(0), Fraction(29)), (Fraction(3), Fraction(7, 2))])
def test_every_ruler_label_hangs_from_its_tick_at_one_step(synth, tmp_path, start, end):
    """Left-anchored at the tick, as Final Cut anchors them, so none is
    pulled in at an edge; labels at one fixed step (every k-th tick), so a
    tick is unlabelled only because the step skips it."""
    result = proofs.visual_check(str(synth / "bars.mp4"), start, end, str(tmp_path / "r.png"), fps=24)
    png = rs.load(result["path"])
    for band in result["bands"]:
        labels = sorted((r for r in result["raster"].runs if r.y == band["y_ruler"] + 10), key=lambda r: r.x)
        tick_x = [x for _t, x in band["ticks"]]
        anchored = [tick_x.index(r.x - proofs.RULER_LABEL_PAD) for r in labels]
        step = band["label_step"]
        assert anchored == [n for n in range(0, len(tick_x), step)][:len(anchored)], (anchored, step)
        assert len(anchored) >= len(range(0, len(tick_x), step)) - 1
        for a, b in zip(labels, labels[1:]):  # never two labels within 8 px
            assert b.x >= a.x + a.width + 8, (a.text, b.text)
        for r, n in zip(labels, anchored):
            assert _read(png, r, alphabet=DIGITS) == tc(band["ticks"][n][0])


@needs_ffmpeg
def test_the_join_is_marked_where_it_is_on_both_bands(gym, tmp_path):
    """Band 1 marks the out-point (05:01, the first frame not played); band 2
    marks the in-point (06:11, the first frame played after the cut), each
    read through the ruler drawn on its own band. No thumbnail is lit (round
    2 lit 06:22, which read as a join near 06:15)."""
    tl = gym["timeline"]
    pieces = sorted((frames_of(c.source_start), frames_of(c.source_start) + frames_of(c.duration))
                    for c in tl.clips if c.name == "Squat")
    out_f, in_f = pieces[0][1], pieces[1][0]
    result = _gym_check(gym, tmp_path)
    png, raster, g = rs.load(result["path"]), result["raster"], result["geometry"]
    found = {}
    for b, band in enumerate(result["bands"]):
        for x in sorted(_cut_columns(png, band, g["x0"], g["x1"])):
            found.setdefault(b, []).append(x)
    # each line is 3 px wide: its centre is the join's x
    centres = {b: xs[len(xs) // 2] for b, xs in found.items()}
    assert set(centres) == {0, 1}
    t_out = _ruler_map(png, raster, result["bands"][0], g["x0"], g["x1"])(centres[0])
    t_in = _ruler_map(png, raster, result["bands"][1], g["x0"], g["x1"])(centres[1])
    assert abs(t_out - Fraction(out_f, 24)) <= Fraction(1, 24), float(t_out)
    assert abs(t_in - Fraction(in_f, 24)) <= Fraction(1, 24), float(t_in)
    for box in result["frames"]:
        assert png.get(box["x"] + 1, box["y"] + 60)[:3] != pytest.approx(proofs.ACCENT, abs=40), tc(box["t"])
    accent_labels = [r.text for r in raster.runs if r.y in {bd["y_label"] for bd in result["bands"]}
                     and png.get(r.x + 2, r.y + 12)[:3] == pytest.approx(proofs.ACCENT, abs=40)]
    assert accent_labels == []


@needs_ffmpeg
def test_the_join_sits_off_the_band_grid_under_a_rule_and_a_heading(gym, tmp_path):
    """Nothing below a band's ruler that is not on its axis, unless it sits
    under a heading and a rule: the join's frames are at least 32 px below
    the last band, under a full-width rule and the heading."""
    result = _gym_check(gym, tmp_path)
    png, raster = rs.load(result["path"]), result["raster"]
    last = result["bands"][-1]
    rule = result["pair"]["rule"]
    assert rule - last["bottom"] >= 32 - 12
    assert all(png.get(x, rule)[:3] == pytest.approx(proofs.LINE_STRONG, abs=10)
               for x in range(16, png.width - 16))
    heading = next(r for r in raster.runs if r.text.startswith("the join, as played"))
    assert rule < heading.y < result["pair"]["y"]
    for r in raster.runs:  # every run under the last band is part of the join section
        if r.y > last["bottom"]:
            assert r.y > rule, r.text


def _ink_rows(png, run) -> tuple:
    """The first and last rows of a run's box that carry ink (not ground)."""
    rows = [y for y in range(run.y, run.y + run.height)
            if any(max(png.get(x, y)[:3]) > 60 for x in range(run.x, run.x + run.width))]
    return rows[0], rows[-1]


def _tick_y(png, x, near: int) -> int:
    """The row of the INK tick at column x nearest ``near``."""
    rows = [y for y in range(near - 24, near + 25) if png.get(x, y)[:3] == pytest.approx(proofs.INK, abs=30)]
    return min(rows, key=lambda y: abs(y - near))


def _dash_y(png, band, x0, x1) -> int:
    """The waveform row with the most INK dashes: the silence threshold line."""
    def ink(y):
        return sum(1 for x in range(x0, x1 - 8) if png.get(x, y)[:3] == pytest.approx(proofs.INK, abs=30))
    return max(range(band["y_wave"], band["y_wave"] + proofs.WAVE_H), key=ink)


def _scale(gym, tmp_path, check):
    png, raster, g = rs.load(check["path"]), check["raster"], check["geometry"]
    out = []
    for band in check["bands"]:
        runs = sorted((r for r in raster.runs if r.x > g["x1"] and band["y_wave"] - 40 <= r.y < band["bottom"]),
                      key=lambda r: r.y)
        ticks = [(_tick_y(png, g["x1"] + 2, y), _read(png, r)) for (v, y), r in zip(band["scale"], runs)]
        out.append((band, runs, ticks))
    return png, g, out


@needs_ffmpeg
def test_the_level_scale_is_centred_on_its_ticks(gym, tmp_path):
    """Round 3 hung each label's cell from its tick, so the ink sat half a
    division low and the -40 line read as -30. Each label's INK, read off the
    PNG, is centred within 1 px of its tick's row; the labels read 0 dB, -20
    and the detector's threshold."""
    check = _gym_check(gym, tmp_path)
    png, g, bands = _scale(gym, tmp_path, check)
    for band, runs, ticks in bands:
        assert [t for _, t in ticks] == ["0 dB", "-20", "-40 silence"]
        for run, (y, _text), value in zip(runs, ticks, (0, -20, -40)):
            top, bottom = _ink_rows(png, run)
            assert abs((top + bottom) / 2 - y) <= 1, (run.text, top, bottom, y)
            # and the tick is at its level: 60 dB over the band's level height
            assert abs(y - (band["base"] - round((value + 60) / 60 * band["level"]))) <= 1, (value, y)


@needs_ffmpeg
@pytest.mark.parametrize("threshold", [-40.0, -50.0])
def test_the_dashed_line_is_the_detectors_threshold(synth, tmp_path, threshold):
    """The dashed line, read through the scale's own ticks (0 dB and -20),
    sits at the threshold the silence detector used, within 1 px, and its
    label says so; the detector used it (the -48 dB section is silence to a
    -40 dB detector and sound to a -50 dB one)."""
    quiet = str(synth / "quiet.mov")
    check = proofs.visual_check(quiet, Fraction(0), Fraction(4), str(tmp_path / "q.png"), fps=24,
                                threshold_db=threshold)
    png, g, bands = _scale(None, tmp_path, check)
    for band, runs, ticks in bands:
        (y0, t0), (y20, t20), (yt, tt) = ticks
        assert (t0, t20, tt) == ("0 dB", "-20", f"{threshold:g} silence")
        want = y0 + (threshold / -20) * (y20 - y0)
        assert abs(_dash_y(png, band, g["x0"], g["x1"]) - want) <= 1, (threshold, want)
    found = [(round(float(a), 1), round(float(b), 1)) for a, b in check["spans"]]
    assert found == ([(1.5, 2.5)] if threshold == -40.0 else []), found


@needs_ffmpeg
def test_every_range_is_in_to_exclusive_out_with_its_length(gym, tmp_path):
    """One convention: the out-point is the first frame NOT in the range
    (Final Cut's), written in-out with the length, so out - in = length."""
    tl = gym["timeline"]
    pieces = sorted((frames_of(c.source_start), frames_of(c.source_start) + frames_of(c.duration))
                    for c in tl.clips if c.name == "Squat")
    result = _gym_check(gym, tmp_path)
    png, raster = rs.load(result["path"]), result["raster"]
    # the drawn text (the font has no reader for "·"); every timecode in it
    # is also read back off the PNG below
    texts = [r.text for r in raster.runs]
    for r in raster.runs:
        for m in re.finditer(r"\d\d:\d\d:\d\d:\d\d", r.text):
            at = r.x + m.start() * r.face.advance
            assert rs.read_text(png, r.face, at, r.y, 11, alphabet=DIGITS) == m.group(0), r.text
    head = next(t for t in texts if t.startswith("Squat.mov"))
    m = re.search(r"src (\S+)-(\S+) · (\d+)f", head)
    assert m and (seconds_of(m.group(2)) - seconds_of(m.group(1))) * 24 == int(m.group(3)) == 144
    removed = next(t for t in texts if t.startswith("removed "))
    m = re.search(r"removed (\S+)-(\S+) · (\d+)f", removed)
    assert m and (seconds_of(m.group(2)) - seconds_of(m.group(1))) * 24 == int(m.group(3))
    assert (m.group(1), m.group(2), int(m.group(3))) == (tcf(pieces[0][1]), tcf(pieces[1][0]), pieces[1][0] - pieces[0][1])
    # "silence to 00:00:06:12" names where a carried silence ends: its
    # exclusive end, the span's own (checked in its test), not a range
    assert not [t for t in texts if " to " in t and not t.startswith("silence to ")]


@needs_ffmpeg
def test_removed_frames_are_dimmed_and_the_cut_shows_both_kept_frames(gym, tmp_path):
    """Truth from the parsed clips of Squat.mov: the edit keeps
    [in, in + length) of each; between two kept pieces the frames are
    removed. Frames inside are dimmed and tagged; the join names the last
    and first kept frames and the record time of the cut."""
    tl = gym["timeline"]
    pieces = sorted((frames_of(c.source_start), frames_of(c.source_start) + frames_of(c.duration), frames_of(c.start))
                    for c in tl.clips if c.name == "Squat")
    (_a_in, a_out, _), (b_in, _, b_rec) = pieces[0], pieces[1]
    result = _gym_check(gym, tmp_path)
    png, raster = rs.load(result["path"]), result["raster"]
    tags = [r for r in raster.runs if r.text == "removed"]
    for box in result["frames"]:
        k = int(box["t"] * 24 + Fraction(1, 2))
        gone = a_out <= k < b_in
        tagged = any(t.x == box["x"] + 4 and t.y == box["y"] + 1 for t in tags)
        assert tagged == gone, (tc(box["t"]), gone)
    lines = [_read(png, r) for r in raster.runs if r.y >= result["pair"]["rule"]]
    assert "the join, as played: cut at " in lines and f"rec {tcf(b_rec)}" in lines
    assert f"last kept  src {tcf(a_out - 1)}" in lines
    assert f"first kept src {tcf(b_in)}" in lines


@needs_ffmpeg
def test_each_join_frame_is_captioned_with_its_rec_and_src(gym, tmp_path):
    """Round 3 captioned the pair 00:00:05:00 and 00:00:06:11 under a heading
    that says rec: they are source times. Each frame now says both, the rec
    read through its own clip (the last kept frame of the piece before the
    cut, the first of the piece after), the src from the file."""
    tl = gym["timeline"]
    clips = sorted((frames_of(c.source_start), frames_of(c.source_start) + frames_of(c.duration), frames_of(c.start))
                   for c in tl.clips if c.name == "Squat")
    (a_in, a_out, a_rec), (b_in, _b_out, b_rec) = clips[0], clips[1]
    result = _gym_check(gym, tmp_path)
    png, raster = rs.load(result["path"]), result["raster"]
    y = result["pair"]["y"] + result["pair"]["frame_h"] + 4
    f = result["geometry"]["face"]
    recs = sorted((r for r in raster.runs if r.y == y), key=lambda r: r.x)
    srcs = sorted((r for r in raster.runs if r.y == y + f.height), key=lambda r: r.x)
    assert [_read(png, r) for r in recs] == [f"rec {tcf(a_rec + (a_out - 1 - a_in))}", f"rec {tcf(b_rec)}"]
    assert [_read(png, r) for r in srcs] == [f"src {tcf(a_out - 1)}", f"src {tcf(b_in)}"]
    for rec, src in zip(recs, srcs):  # each caption pair under its own frame
        assert rec.x == src.x


def silence_label_problems(result) -> list[str]:
    """Every label on a band's waveform strip lies inside a silence of that
    band (by the band's own axis, the span's pixels less its padding): a
    label never sits over the sound."""
    g, raster = result["geometry"], result["raster"]
    x0, x1, span = g["x0"], g["x1"], g["span"]
    out = []
    for i, band in enumerate(result["bands"]):
        b0, b1 = band["start"], band["end"]

        def to_x(t, b0=b0, b1=b1):
            return x0 + int(round(float((t - b0) / (b1 - b0) * span)))

        silent = [(to_x(max(a, b0)), to_x(min(c, b1))) for a, c in result["spans"] if min(c, b1) > max(a, b0)]
        for r in raster.runs:
            if band["y_wave"] <= r.y < band["y_wave"] + proofs.WAVE_H and r.x < x1:
                if not any(lo <= r.x and r.x + r.width <= hi for lo, hi in silent):
                    out.append(f"band {i + 1}: {r.text!r} at x {r.x}-{r.x + r.width}, silence at {silent}")
    return out


@needs_ffmpeg
def test_a_silence_carried_into_the_next_band_says_where_it_ends_inside_the_silence(gym, tmp_path):
    """The rest between the second and third squat set starts in band 1 and
    carries into band 2 for half a second: too narrow there for its end, so
    band 1 says it, on a second line under the name, inside the silence; no
    label sits over the sound (0.32 residue: band 2's label covered ~1 s)."""
    result = _gym_check(gym, tmp_path)
    png, raster = rs.load(result["path"]), result["raster"]
    (a, c), = result["spans"]
    first, second = result["bands"]
    assert a < second["start"] < c
    x1 = result["geometry"]["x1"]

    def labels(band):
        return [_read(png, r) for r in sorted(raster.runs, key=lambda r: (r.y, r.x))
                if band["y_wave"] <= r.y < band["y_wave"] + proofs.WAVE_H and r.x < x1]

    frames = round((c - a) * 24)
    assert labels(first) == [f"silence 1.5s ({frames}f)", f"to {tc(c)}"]
    assert labels(second) == []
    assert silence_label_problems(result) == []


@needs_ffmpeg
def test_the_silence_label_gate_goes_red(gym, tmp_path, monkeypatch):
    """Mutation check: a label let out of its span (0.32's placement, which
    only had to stay inside the band) is seen over the sound."""
    monkeypatch.setattr(proofs, "silence_end_fits", lambda *a, **k: True)
    monkeypatch.setattr(proofs, "SILENCE_PAD", -400)
    assert silence_label_problems(_gym_check(gym, tmp_path))


@needs_ffmpeg
def test_the_waveform_is_drawn_in_decibels_with_the_threshold(synth, tmp_path):
    """A 0.5-amplitude sine: RMS -9.03 dBFS, peak -6.02. Rectified, on a
    -60..0 dB scale over the band's level height above the baseline, the RMS
    bar is round(51/60 * level) tall in the accent with the peak above it in
    grey, and the -40 dB threshold is a dashed line, on every column."""
    result = proofs.visual_check(str(synth / "tone.mov"), Fraction(0), Fraction(4), str(tmp_path / "t.png"), fps=24)
    png, g = rs.load(result["path"]), result["geometry"]
    for band in result["bands"]:
        base, level = band["base"], band["level"]
        rms_h = round((60 - 9.0309) / 60 * level)
        thr_h = round((60 - 40) / 60 * level)
        for x in range(g["x0"], g["x1"]):
            # 14 samples a column, under one period of 440 Hz at 8 kHz: a
            # column's RMS sits within a couple of dB of the sine's
            assert png.get(x, base - rms_h + 5)[:3] == pytest.approx(proofs.ACCENT, abs=40), x
            assert png.get(x, base - rms_h - 5)[:3] != pytest.approx(proofs.ACCENT, abs=40), x
        dashes = [x for x in range(g["x0"], g["x1"]) if png.get(x, base - thr_h)[:3] == pytest.approx(proofs.INK, abs=30)]
        assert len(dashes) >= (g["x1"] - g["x0"]) // 2 - 4


def _cut_columns(png, band, x0, x1) -> set:
    """The columns the cut line covers: accent on EVERY row of the waveform
    band (the waveform itself leaves its baseline and dashes uncovered)."""
    rows = range(band["y_wave"], band["y_wave"] + proofs.WAVE_H)
    return {x for x in range(x0, x1)
            if all(png.get(x, y)[:3] == pytest.approx(proofs.ACCENT, abs=40) for y in rows)}


@needs_ffmpeg
def test_no_label_sits_on_a_line_or_mark(gym, tmp_path):
    """Round 2 put "silence 1.5s" under the cut line. Every label in a band's
    waveform keeps 8 px from the cut line read off the PNG, and the check's
    own record of its lines and marks meets no label."""
    result = _gym_check(gym, tmp_path)
    png, g = rs.load(result["path"]), result["geometry"]
    cut_seen = False
    for band in result["bands"]:
        cols = _cut_columns(png, band, g["x0"], g["x1"])
        cut_seen |= bool(cols)
        for run in result["raster"].runs:
            if band["y_wave"] <= run.y < band["y_wave"] + proofs.WAVE_H:
                near = set(range(run.x - proofs.MARK_CLEAR, run.x + run.width + proofs.MARK_CLEAR))
                assert not (near & cols), (run.text, sorted(near & cols)[:3])
    assert cut_seen
    assert proofs.mark_problems(result["raster"].runs, result["marks"]) == []
    assert result["problems"] == []


def test_a_label_on_a_line_is_seen():
    """The rule sees what it guards: a label on a line, or within 8 px of
    it, is reported; one 8 px clear is not."""
    r = rs.Raster.filled(240, 80, (0, 0, 0))
    f = rs.face(32)
    run = r.text("silence", f, 50, 4, (255, 255, 255))
    right = run.x + run.width
    assert proofs.mark_problems(r.runs, [(60, 0, 3, 60, "cut line")])
    assert proofs.mark_problems(r.runs, [(right + proofs.MARK_CLEAR - 1, 0, 3, 60, "cut line")])
    assert proofs.mark_problems(r.runs, [(right + proofs.MARK_CLEAR, 0, 3, 60, "cut line")]) == []
    assert proofs.mark_problems(r.runs, [(60, 4 + run.height, 3, 8, "tick")]) == []  # the row under it


@needs_ffmpeg
def test_the_check_reply_writes_every_range_one_way(gym):
    """The text beside the picture: every range in-out with an en dash, the
    out-point exclusive, its length after it; no "to", no "[3s - 9s]"."""
    reply = _call("preview", "preview_check", {"source": str(gym["media"]["Squat"]), "start": 3, "end": 9,
                                               "filepath": str(gym["edited"])})
    text = reply[0].text
    assert " to " not in text and "s - " not in text, text
    ranges = re.findall(r"(\d\d:\d\d:\d\d:\d\d)([–-])(\d\d:\d\d:\d\d:\d\d) · (\d+)f", text)
    assert len(ranges) >= 4, text  # the source range, the silence, the removed span (twice)
    for a, dash, b, n in ranges:
        assert dash == "–", text
        assert (seconds_of(b) - seconds_of(a)) * 24 == int(n), (a, b, n)
    assert "src 00:00:03:00–00:00:09:00 · 144f" in text


@needs_ffmpeg
def test_the_removed_span_is_not_red(gym, tmp_path):
    """A removed silence is the edit working, not a failure: nothing outside
    the pictures is danger red."""
    result = _gym_check(gym, tmp_path)
    png = rs.load(result["path"])
    boxes = [(f["x"], f["y"], f["w"], f["h"]) for f in result["frames"]]
    pair = result["pair"]["rule"]
    red = palette.rgb(palette.dark("danger"))
    hits = []
    for y in range(png.height):
        for x in range(0, png.width, 2):
            if y >= pair and x < 520:
                continue  # the pair's pictures
            if any(bx <= x < bx + bw and by <= y < by + bh for bx, by, bw, bh in boxes):
                continue
            if png.get(x, y)[:3] == pytest.approx(red, abs=40):
                hits.append((x, y))
    assert hits == [], hits[:5]


@needs_ffmpeg
def test_the_removed_count_and_the_silence_agree(gym, tmp_path):
    """The waveform says the silence's length, the footer what the edit
    removed: 1.5s is 36f and 34f were removed, so the footer says the
    difference (1f kept each side), read from the parsed edit."""
    tl = gym["timeline"]
    pieces = sorted((frames_of(c.source_start), frames_of(c.source_start) + frames_of(c.duration))
                    for c in tl.clips if c.name == "Squat")
    removed = pieces[1][0] - pieces[0][1]
    result = _gym_check(gym, tmp_path)
    raster = result["raster"]
    texts = {r.text for r in raster.runs}
    label = next(t for t in texts if t.startswith("silence ") and "(" in t)
    silence = int(re.search(r"\((\d+)f\)", label).group(1))
    assert f"removed {tcf(pieces[0][1])}-{tcf(pieces[1][0])} · {removed}f" in texts
    sides = next(t for t in texts if t.startswith(f"silence {silence}f, "))
    before, after = (1, 1) if "each side" in sides else tuple(int(n) for n in re.findall(r"(\d+)f kept", sides))
    if "each side" in sides:
        before = after = int(re.search(r", (\d+)f kept each side", sides).group(1))
    assert before + removed + after == silence, (sides, removed, silence)


@needs_ffmpeg
def test_the_padding_is_read_from_the_edit_not_assumed(synth, tmp_path):
    """A silence from 1.5 s to 2.5 s (24f) cut out from 2f after its start to
    1f before its end: the footer says 2f kept before, 1f after."""
    gap = str(synth / "gap.mov")
    kept = [(Fraction(0), Fraction(38, 24), Fraction(0)), (Fraction(59, 24), Fraction(4), Fraction(38, 24))]
    result = proofs.visual_check(gap, Fraction(0), Fraction(4), str(tmp_path / "g.png"), fps=24, kept=kept)
    assert result["pair"]["lines"][3] == f"removed {tcf(38)}-{tcf(59)} · 21f"
    assert result["pair"]["lines"][4] == "silence 24f, 2f kept before, 1f kept after"


@needs_ffmpeg
def test_a_silence_is_named_once_and_its_box_is_neutral_grey(gym, tmp_path):
    result = _gym_check(gym, tmp_path)
    names = [r.text for r in result["raster"].runs if r.text.startswith("silence") and "(" in r.text]
    assert names == ["silence 1.5s (36f)"]
    png = rs.load(result["path"])
    band = result["bands"][0]
    x = result["geometry"]["x0"] + result["geometry"]["span"] - 40
    r, gg, b = png.get(x, band["y_wave"] + proofs.WAVE_H - 4)[:3]
    assert r == gg == b == palette.rgb(palette.dark("panel"))[0]


REC_SPAN = re.compile(r"(?:rec|REC) \d\d:\d\d:\d\d:\d\d")


def _cyan_chars(png, run) -> set:
    """Indexes of the run's characters whose cell carries accent cyan ink."""
    out = set()
    adv = run.face.advance
    for i in range(len(run.text)):
        cell = range(run.x + i * adv, run.x + (i + 1) * adv)
        if any(png.get(x, y)[:3] == pytest.approx(proofs.ACCENT, abs=40)
               for x in cell for y in range(run.y, run.y + run.height, 2) if 0 <= x < png.width and y < png.height):
            out.add(i)
    return out


def _cyan_problems(png, runs) -> list:
    """Every cyan character that is not part of "rec <timecode>": cyan is
    record time, and only record time."""
    bad = []
    for run in runs:
        allowed = {i for m in REC_SPAN.finditer(run.text) for i in range(m.start(), m.end())}
        stray = sorted(_cyan_chars(png, run) - allowed - {i for i, ch in enumerate(run.text) if ch == " "})
        if stray:
            bad.append(f"{run.text!r}: cyan at {''.join(run.text[i] for i in stray)!r}")
    return bad


@needs_ffmpeg
def test_cyan_text_is_record_time_on_every_picture(gym, burned, tmp_path):
    """One colour rule on every picture: cyan text is a record time ("rec
    00:00:15:03", "REC 00:00:18:00"). Round 3 drew the frame burn's SOURCE
    timecode, the join's source times and the proxy's layer name in cyan.
    Each picture's runs are read off its own pixels."""
    tl = gym["timeline"]
    pictures = []
    for layout in ("desktop", "phone"):
        sheet = _sheet(tl, tmp_path, layout, str(gym["edited"]))
        pictures += [(f"sheet {layout} {i}", rs.load(p), r.runs) for i, (p, r) in enumerate(zip(sheet["pages"], sheet["rasters"]))]
    check = _gym_check(gym, tmp_path)
    pictures.append(("check", rs.load(check["path"]), check["raster"].runs))
    graph = filtergraph.compile_timeline(tl)
    rows = [("Squat", str(gym["media"]["Squat"]), Fraction(5, 2), Fraction(5, 2), 0.5)]
    strip = proofs.scene_strip(rows, tmp_path, 24, scenes=[(0, Fraction(5, 2)), (Fraction(5, 2), 4)], threshold=0.3)
    pictures.append(("scenes", rs.load(strip["pages"][0]), strip["rasters"][0].runs))
    reply = _call("preview", "preview_frame", {"source": str(gym["media"]["Squat"]), "at": 7.25, "burn": True})
    (_m, data), = _images(reply)
    frame = _png(data, tmp_path)
    pictures.append(("frame", frame, _chip_runs(frame, proofs.frame_lines(str(gym["media"]["Squat"]), Fraction(29, 4), 24))))
    poster = _burned_frame(burned["burned"], 432, tmp_path)
    lines = proofs.burn_lines(proofs.burn_text(graph, 432, 24, 720))
    pictures.append(("proxy f432", poster, _chip_runs(poster, lines, rows=proofs.burn_rows(graph))))
    problems = [f"{name}: {p}" for name, png, runs in pictures for p in _cyan_problems(png, runs)]
    assert problems == []
    # and the rule can see: the record times ARE cyan where they are drawn
    assert any(_cyan_chars(png, r) for name, png, runs in pictures if name == "proxy f432" for r in runs)


def _chip_runs(picture, lines, rows: int = 0) -> list:
    """The runs a burned chip drew, at their place on ``picture`` (inside
    action safe, bottom left)."""
    f = proofs.burn_face(picture.height) if picture.height >= 540 else rs.face(24)
    chip = proofs._chip(lines, f, rows=rows)
    x, bottom = proofs.action_safe(picture.width, picture.height)
    y = picture.height - bottom - chip.height
    lines = {}
    for run in sorted(chip.runs, key=lambda r: (r.y, r.x)):  # a line's pieces are one run of text
        if run.y in lines:
            first = lines[run.y]
            lines[run.y] = rs.TextRun(first.text + run.text, first.x, first.y, first.face)
        else:
            lines[run.y] = rs.TextRun(run.text, run.x + x, run.y + y, run.face)
    return list(lines.values())


def _burned_frame(path: str, k: int, tmp_path) -> rs.Raster:
    out = tmp_path / f"f{k}.png"
    _ff("-i", str(path), "-vf", f"select=eq(n\\,{k})", "-frames:v", "1", str(out))
    return rs.load(str(out))


# ---- 5. the burn-in names what is on screen, every frame --------------------------

def _burn_truth(tl, k: int) -> tuple:
    """The lines a frame of the gym proxy must carry, from the parsed clips:
    "REC <tc> · f<k>  <the picture on top>", "SRC <its file> <its tc>", and
    while the connected clip plays, "over <the spine clip's file> <its tc>",
    each read through its own clip."""
    spine = next(c for c in tl.clips if frames_of(c.start) <= k < frames_of(c.start) + frames_of(c.duration))
    lane = next((c for c in tl.connected_clips
                 if frames_of(c.timeline_start) <= k < frames_of(c.timeline_start) + frames_of(c.duration)), None)
    top, start = (lane, frames_of(lane.timeline_start)) if lane is not None else (spine, frames_of(spine.start))
    what = f"{lane.name} (L{lane.lane})" if lane is not None else spine.name
    src = frames_of(top.source_start) + (k - start)
    over = ""
    if lane is not None:
        over = f"over {Path(spine.media_path).name} {tcf(frames_of(spine.source_start) + (k - frames_of(spine.start)))}"
    return f"REC {tcf(k)} · f{k}  {what}", f"SRC {Path(top.media_path).name} {tcf(src)}", over


@needs_ffmpeg
def test_every_burned_frame_names_what_is_on_screen_and_its_source(gym, burned):
    """Every frame's chip, read back from the burned MP4 at the action-safe
    place (64 px in, 36 px up at 1280x720): the record time and frame, what
    is on top, its source, and the source of the clip it covers."""
    tl = gym["timeline"]
    assert burned["error"] is None and burned["verified"] is True, burned
    assert burned["size"] == "1280x720"
    strips = proofs.burned_strips(burned["burned"], 1280, 720, lines=3)
    total = frames_of(tl.clips[-1].start) + frames_of(tl.clips[-1].duration)
    assert len(strips) == total
    wrong = []
    for k, strip in enumerate(strips):  # every frame
        lines = [t for t in _burn_truth(tl, k) if t]
        first = 3 - len(lines)  # the box sits at the bottom of the strip
        alphabet = "".join(sorted(set("".join(lines) + DIGITS)))
        got = tuple(proofs.read_burn(strip, 720, first + i, len(t), alphabet) for i, t in enumerate(lines))
        if got != tuple(lines):
            wrong.append((k, got, lines))
    assert wrong == [], wrong[:3]
    assert _burn_truth(tl, 432) == ("REC 00:00:18:00 · f432  Bench (L1)", "SRC Bench.mov 00:00:00:21",
                                    "over Squat.mov 00:00:15:20")


@needs_ffmpeg
def test_the_chip_is_opaque_true_black_inside_action_safe(burned, tmp_path):
    """One chip style, opaque #000 (round 1 blended 70% black), its box
    inside 5% action safe: nothing left of x 64 or below y 684 at 1280x720
    (a player's control bar covers the edge)."""
    strips = proofs.burned_strips(burned["burned"], 1280, 720, lines=3)
    for k in range(0, len(strips), 24):
        r, g, b = strips[k].get(2, strips[k].height - 4)[:3]
        assert max(r, g, b) <= 10, (k, (r, g, b))
    assert proofs.action_safe(1280, 720) == (64, 36) and proofs.action_safe(640, 360) == (32, 18)
    frame = _burned_frame(burned["burned"], 432, tmp_path)
    # the chip's left edge: the first black column in its bottom padding
    # row; the picture left of it is not black
    y = 720 - 36 - 2
    row = [max(frame.get(x, y)[:3]) for x in range(0, 200)]
    left = next(x for x in range(200) if all(v <= 12 for v in row[x:x + 40]))
    assert 63 <= left <= 65, left


@needs_ffmpeg
def test_a_dissolve_after_hard_cuts_renders_in_the_full_graph(burned):
    """0.31 failed this graph: xfade refused the concat's 1/1000000 timebase
    against the clips' 1/24, so the proxy fell back to hard cuts and silence."""
    assert not any("refused" in note for note in burned["substitutions"]), burned["substitutions"]
    assert [t.kind for t in burned["transitions"]] == ["fade"]


@needs_ffmpeg
def test_the_poster_and_the_burned_letters_are_legible(burned):
    poster = rs.load(burned["poster"])
    assert (poster.width, poster.height) == (1280, 720)
    f = proofs.burn_face(720)
    assert f.cap * f.scale >= rs.GLYPH_MIN
    assert f.cap * f.scale * 880 / 1280 >= 12  # a README shows it at 880 px


@needs_ffmpeg
def test_burning_before_verify_lanes_would_fail_the_instrument(synth, tmp_path):
    """A white quarter-size picture-in-picture in the bottom-left corner over
    a dark spine. The burn-in chip covers its lower half: the instrument run
    on the burned file reports the lane NOT drawn. render_proxy must read the
    clean file, and does: the clean render verifies."""
    spine = '''            <asset-clip ref="a3" offset="0s" name="Dark" start="0s" duration="3s">
                <asset-clip ref="a2" lane="1" offset="0s" name="White" start="0s" duration="3s">
                    <adjust-transform position="-66.6667 -37.5" scale="0.25 0.25"/>
                </asset-clip>
            </asset-clip>'''
    tl = _xml(tmp_path / "pip.fcpxml", spine, _assets(synth), "3s")
    with _offline():
        result = render.render_proxy(tl, out_path=str(tmp_path / "pip.mp4"), burn_in=True)
    assert result["burned"], result.get("burn_error")
    assert [v for _, v, _ in result["lanes"]] == [True], result["lanes"]
    assert result["verified"] is True
    graph = filtergraph.compile_timeline(tl, render._probes(tl))
    on_burned = render.verify_lanes(graph, result["burned"], 720)
    assert [v for _, v, _ in on_burned] == [False], on_burned


# ---- 6. the frame burn and the scenes strip ----------------------------------------

def _call(tool, action, args):
    import server

    return asyncio.run(server.call_tool(tool, {"action": action, "args": args}))


def _images(blocks) -> list:
    out = []
    for b in blocks:
        if getattr(b, "type", "") != "image":
            continue
        wire = b.model_dump(by_alias=True, exclude_none=True)
        out.append((wire["mimeType"], base64.b64decode(wire["data"])))
    return out


def _png(data: bytes, tmp_path: Path, name: str = "block.png") -> rs.Raster:
    path = tmp_path / name
    path.write_bytes(data)
    return rs.load(str(path))


@pytest.fixture
def ntsc_source(tmp_path):
    source = tmp_path / "clip.mov"
    _ff("-f", "lavfi", "-i", "testsrc2=s=320x180:r=60000/1001:d=13.013",
        "-f", "lavfi", "-i", "sine=f=440:r=48000:d=13.013",
        "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "pcm_s16le", str(source))
    return source


@needs_ffmpeg
def test_probe_reads_the_ntsc_source_rate_and_frame_count(ntsc_source):
    info = render.probe_source(str(ntsc_source))
    assert info.fps == Fraction(60000, 1001)
    assert info.frames == 780
    assert info.has_audio


@needs_ffmpeg
def test_preview_check_uses_ntsc_source_frames(ntsc_source, tmp_path):
    reply = _call("preview", "preview_check", {
        "source": str(ntsc_source), "start": 0, "end": 13.013, "cut": 0.833,
    })
    assert "src 00:00:00:00–00:00:13:00 · 780f" in reply[0].text
    assert "last kept  src 00:00:00:49" in reply[0].text
    assert "first kept src 00:00:00:50" in reply[0].text
    (_mime, data), = _images(reply)
    png = _png(data, tmp_path)
    header = "clip.mov · src 00:00:00:00-00:00:13:00 · 780f"
    assert rs.read_text(png, rs.face(32), 16, 16, len(header), alphabet=rs.READABLE + "·") == header


@needs_ffmpeg
@pytest.mark.parametrize("at", [0.833, 0.839])
def test_preview_frame_seeks_and_labels_ntsc_source_frame_50(ntsc_source, tmp_path, at):
    reply = _call("preview", "preview_frame", {"source": str(ntsc_source), "at": at, "burn": True})
    assert "burned in: SRC clip.mov 00:00:00:50 · f50" in reply[0].text
    (_mime, data), = _images(reply)
    png = _png(data, tmp_path)
    f = rs.face(24)
    sx, sb = proofs.action_safe(png.width, png.height)
    y = png.height - sb - (f.height + proofs.BURN_PAD) + proofs.BURN_PAD // 2
    x = sx + proofs.BURN_PAD
    assert rs.read_text(png, f, x, y, 11, alphabet=DIGITS) == "00:00:00:50"
    assert rs.read_text(png, f, x + f.measure("00:00:00:50 · "), y, 3) == "f50"
    expected = _frame_by_index(str(ntsc_source), 50, 320, 180)
    next_frame = _frame_by_index(str(ntsc_source), 51, 320, 180)
    same = _diff(png, 0, 0, expected, 320, 100)
    after = _diff(png, 0, 0, next_frame, 320, 100)
    assert same < 1 and after > same + 1, (same, after)


@pytest.fixture
def ntsc_timeline(ntsc_source, tmp_path):
    path = tmp_path / "ntsc.fcpxml"
    path.write_text(f'''<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE fcpxml>
<fcpxml version="1.13">
  <resources>
    <format id="r1" frameDuration="1001/60000s" width="320" height="180"/>
    <asset id="r2" name="clip" start="0s" duration="780780/60000s" hasVideo="1" hasAudio="1" format="r1">
      <media-rep kind="original-media" src="{ntsc_source.as_uri()}"/>
    </asset>
  </resources>
  <library><event name="E"><project name="NTSC">
    <sequence format="r1" duration="780780/60000s" tcStart="0s" tcFormat="NDF"><spine>
      <asset-clip ref="r2" name="clip" offset="0s" start="0s" duration="780780/60000s"/>
    </spine></sequence>
  </project></event></library>
</fcpxml>''')
    return path


@needs_ffmpeg
def test_analyze_timeline_measures_the_picture_in_ntsc_frames(ntsc_timeline):
    timeline = FCPXMLParser().parse_file(str(ntsc_timeline)).timelines[0]
    assert filtergraph.compile_timeline(timeline).total_frames == 312
    reply = _call("inspect", "analyze_timeline", {"filepath": str(ntsc_timeline)})
    assert "**Duration**: 00:00:13:00 (780f" in reply[0].text
    assert "**Shortest on screen**: 780f (clip)" in reply[0].text


@needs_ffmpeg
def test_preview_sheet_prints_ntsc_timeline_frames(ntsc_timeline, tmp_path):
    reply = _call("preview", "preview_sheet", {"filepath": str(ntsc_timeline)})
    assert "Duration: 00:00:13:00 · 780f" in reply[0].text
    assert "#1 clip rec 00:00:00:00 780f" in reply[0].text
    (_mime, data), = _images(reply)
    png = _png(data, tmp_path)
    lay = proofs.LAYOUTS["desktop"]
    assert rs.read_text(png, rs.face(24), lay.margin, lay.margin + rs.face(32).height,
                        11, alphabet=DIGITS) == "00:00:13:00"


def _ntsc_cuts(tmp_path, spine: str):
    """A 59.94p timeline over media that need not exist: the text outputs only read the XML."""
    path = tmp_path / "cuts.fcpxml"
    path.write_text(f'''<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE fcpxml>
<fcpxml version="1.13">
  <resources>
    <format id="r1" frameDuration="1001/60000s" width="320" height="180"/>
    <asset id="r2" name="a" start="0s" duration="600600/60000s" hasVideo="1" format="r1">
      <media-rep kind="original-media" src="{(tmp_path / "a.mov").as_uri()}"/>
    </asset>
  </resources>
  <library><event name="E"><project name="Cuts">
    <sequence format="r1" duration="600600/60000s" tcStart="0s" tcFormat="NDF"><spine>{spine}</spine></sequence>
  </project></event></library>
</fcpxml>''')
    return path, FCPXMLParser().parse_file(str(path)).timelines[0]


def _ntsc_clip(name: str, offset: int, frames: int, start: int = 0) -> str:
    return (f'<asset-clip ref="r2" name="{name}" offset="{offset * 1001}/60000s" '
            f'start="{start * 1001}/60000s" duration="{frames * 1001}/60000s"/>')


def test_preview_timeline_and_burn_count_ntsc_frames(tmp_path):
    path, timeline = _ntsc_cuts(tmp_path, _ntsc_clip("one", 0, 300) + _ntsc_clip("two", 300, 300, 300))
    graph = filtergraph.compile_timeline(timeline)
    text = proofs.text_timeline(timeline, graph, 100, filepath=str(path))
    assert "00:00:10:00 · 600f" in text.splitlines()[0]
    row = next(line for line in text.splitlines() if line.startswith("2 "))
    assert row.split()[2:5] == ["00:00:05:00", "00:00:10:00", "300f"]
    # output frame 120 is 5.0 s, the cut's neighbourhood: never a frame of the other clip
    assert proofs.burn_text(graph, 0, 59.94)[0].startswith("REC 00:00:00:00 · f0")
    for k in range(graph.total_frames):
        rec = proofs.burn_text(graph, k, 59.94)[0]
        n = int(rec.split(" · f")[1].split()[0])
        assert rec.endswith("one") == (n < 300), (k, rec)
    assert int(proofs.burn_text(graph, graph.total_frames - 1, 59.94)[0].split(" · f")[1].split()[0]) >= 595


@pytest.mark.parametrize("frames", [7, 8, 11, 30])
def test_a_transition_keeps_its_length_in_ntsc_frames(tmp_path, frames):
    spine = (_ntsc_clip("one", 0, 300, 60)
             + f'<transition name="Cross Dissolve" offset="{(300 - frames // 2) * 1001}/60000s" '
               f'duration="{frames * 1001}/60000s"/>'
             + _ntsc_clip("two", 300, 300, 60))
    path, timeline = _ntsc_cuts(tmp_path, spine)
    for name in ("one", "two"):  # the compiler skips a transition beside missing media
        (tmp_path / "a.mov").touch()
    graph = filtergraph.compile_timeline(timeline)
    assert graph.transitions, graph.substitutions
    text = proofs.text_timeline(timeline, graph, 100, filepath=str(path))
    assert f"D {frames}f" in text
    into = [c.transition_in for c in proofs.sheet_cells(graph, 59.94) if c.transition_in]
    assert into == [f"{frames}f"]


def test_view_lists_a_flash_in_ntsc_frames(tmp_path):
    from fcpxml import timeline_app

    _path, timeline = _ntsc_cuts(tmp_path, _ntsc_clip("one", 0, 300) + _ntsc_clip("blip", 300, 2)
                                 + _ntsc_clip("two", 302, 298, 300))
    (flash,) = timeline_app._picture_flashes(timeline)
    assert (flash["frames"], flash["verdict"]) == (2, "WARN")
    assert Fraction(flash["start"].rstrip("s")) == Fraction(300 * 1001, 60000)
    assert Fraction(flash["duration"].rstrip("s")) == Fraction(2 * 1001, 60000)


@needs_ffmpeg
def test_scene_strip_counts_ntsc_frames(ntsc_source, tmp_path):
    end = Fraction(780 * 1001, 60000)
    rows = [("clip", str(ntsc_source), Fraction(1), Fraction(1))]
    strip = proofs.scene_strip(rows, tmp_path, 59.94, scenes=[(0, end)])
    words = [run.text for run in strip["rasters"][0].runs]
    assert "1  00:00:00:00  780f" in words


@needs_ffmpeg
def test_the_frame_burn_names_the_file_its_timecode_and_frame_number(gym, tmp_path):
    """Read at the action-safe place: 32 px in and 18 px up at 640x360."""
    squat = str(gym["media"]["Squat"])
    reply = _call("preview", "preview_frame", {"source": squat, "at": 7.25, "burn": True})
    (_mime, data), = _images(reply)
    png = _png(data, tmp_path)
    f = rs.face(24)
    sx, sb = proofs.action_safe(png.width, png.height)
    assert (sx, sb) == (32, 18)
    y = png.height - sb - (f.height + proofs.BURN_PAD) + proofs.BURN_PAD // 2
    x = sx + proofs.BURN_PAD
    want = f"SRC Squat.mov {tcf(174)}"
    assert rs.read_text(png, f, x, y, len(want)) == want
    assert rs.read_text(png, f, x + f.measure(want + " · "), y, 4) == "f174"


@needs_ffmpeg
@pytest.mark.parametrize("at", [7.25, 7.26, 3.0])
def test_the_frame_is_the_frame_its_timecode_names(synth, tmp_path, at):
    """testsrc2 changes every frame: the picture preview_frame returns is the
    frame round(at x 24), decoded here by its index, not the one after it."""
    bars = str(synth / "bars.mp4")
    reply = _call("preview", "preview_frame", {"source": bars, "at": at})
    (_mime, data), = _images(reply)
    png = _png(data, tmp_path)
    k = int(Fraction(str(at)) * 24 + Fraction(1, 2))
    same = _diff(png, 0, 0, _frame_by_index(bars, k, png.width, png.height), png.width, png.height)
    after = _diff(png, 0, 0, _frame_by_index(bars, k + 1, png.width, png.height), png.width, png.height)
    assert same < 3 and after > same + 3, (same, after)


@needs_ffmpeg
def test_the_scenes_strip_names_each_side_and_scores_each_cut(gym, tmp_path):
    # the ffmpeg backend by name: its score is read against ffmpeg's own
    # metadata below, and "auto" picks PySceneDetect when the scenes extra
    # is installed (it hands back no per-cut score)
    reply = _call("scenes", "detect_scenes", {"filepath": str(gym["takes"]), "backend": "ffmpeg"})
    text = reply[0].text
    times = [Fraction(t).limit_denominator(1000) for t in
             re.findall(r"\|\s*Montage\s*\|[^|]*\|\s*([0-9.]+)s?\s*\|", text)]
    assert len(times) >= 2, text
    (_mime, data), *_ = _images(reply)
    png = _png(data, tmp_path)
    f = rs.face(32)
    montage = str(Path(gym["takes"]).parent / "media" / "Montage.mov")
    # the detector's own score for each cut, measured here
    probe = subprocess.run(["ffmpeg", "-hide_banner", "-nostdin", "-i", montage, "-an", "-vf",
                            "select='gt(scene,0.3)',metadata=print", "-f", "null", "-"],
                           capture_output=True, text=True, timeout=120).stderr
    scores = [float(v) for v in re.findall(r"lavfi\.scene_score=([0-9.]+)", probe)]
    head_h = 2 * f.height + 8
    for i, t in enumerate(times):
        y = 16 + head_h + i * (225 + 12)
        k = int(t * 24 + Fraction(1, 2))
        before = rs.read_text(png, f, 16 + 6, y + 225 - f.height - 2, 11, alphabet=DIGITS)
        after = rs.read_text(png, f, 16 + 412 + 6, y + 225 - f.height - 2, 11, alphabet=DIGITS)
        assert (before, after) == (tcf(k - 1), tcf(k))
        tx = 16 + 2 * (400 + 12)
        assert rs.read_text(png, f, tx, y + f.height, 15) == f"rec {tcf(k)}"
        line = f"score {scores[i]:.2f} > 0.3"
        assert rs.read_text(png, f, tx, y + 2 * f.height, len(line)) == line
        # the before frame IS the last frame before the cut
        shot = _frame_by_index(montage, k - 1, 400, 225)
        assert _diff(png, 16, y, shot, 400, 150) < 6
        assert _diff(png, 16, y, _frame_by_index(montage, k, 400, 225), 400, 150) > 15
    runs_text = rs.read_text(png, f, 16, 16 + f.height, 50)
    assert "source = timeline" in runs_text
    bounds = [0] + [int(t * 24 + Fraction(1, 2)) for t in times] + [240]
    list_y = 16 + head_h + len(times) * (225 + 12)
    for i, (a, b) in enumerate(zip(bounds, bounds[1:]), 1):
        want = f"{i}  {tcf(a)}  {b - a}f"
        assert rs.read_text(png, f, 16, list_y + i * f.height, len(want)) == want


# ---- 7. image blocks on the wire, each under its cap ----------------------------

def _size(data: bytes, tmp_path: Path) -> tuple:
    path = tmp_path / "block.bin"
    path.write_bytes(data)
    return rs.image_size(str(path))


@needs_ffmpeg
@pytest.mark.parametrize("action, args", [
    ("preview_sheet", lambda g: {"filepath": str(g["edited"])}),
    ("preview_sheet", lambda g: {"filepath": str(g["edited"]), "layout": "phone"}),
    ("preview_check", lambda g: {"source": str(g["media"]["Squat"]), "start": 3, "end": 9,
                                 "filepath": str(g["edited"])}),
    ("preview_frame", lambda g: {"source": str(g["media"]["Press"]), "at": 2, "burn": True}),
])
def test_each_preview_answers_with_an_image_block_under_its_cap(gym, tmp_path, action, args):
    from tools import preview as pv

    reply = _call("preview", action, args(gym))
    assert reply[0].type == "text"
    images = _images(reply)
    assert len(images) >= 1, reply[0].text
    for mime, data in images:
        assert mime in ("image/png", "image/jpeg")
        assert data[:8] == b"\x89PNG\r\n\x1a\n" if mime == "image/png" else data[:2] == b"\xff\xd8"
        assert len(data) <= pv.IMAGE_BLOCK_MAX_BYTES
        w, h = _size(data, tmp_path)
        assert max(w, h) <= rs.LONG_EDGE_MAX and rs.visual_tokens(w, h) <= rs.VISUAL_TOKENS_MAX


@needs_ffmpeg
def test_preview_render_answers_with_a_poster_and_a_link(synth, tmp_path, monkeypatch):
    from tools import preview as pv

    monkeypatch.setattr(pv, "_open_beside_terminal", lambda paths: None)
    spine = '            <asset-clip ref="a1" offset="0s" name="Bars" start="0s" duration="2s"/>'
    path = tmp_path / "short.fcpxml"
    _xml(path, spine, _assets(synth), "2s")
    reply = _call("preview", "preview_render", {"filepath": str(path), "burn_in": True})
    assert "1280x720" in reply[0].text
    assert len(_images(reply)) == 1
    links = [b for b in reply if getattr(b, "type", "") == "resource_link"]
    assert len(links) == 1
    uri = links[0].model_dump(by_alias=True)["uri"]
    assert str(uri).startswith("file://") and str(uri).endswith("_burnin.mp4")
    assert Path(str(uri)[len("file://"):]).is_file()


def test_the_journal_seam_keeps_the_pictures_when_it_rewrites_the_text():
    """_journaled rewrites a reply's leading text (the sha256 footer after a
    write, the autopush line, the unreviewed note). Until 0.32 it rebuilt the
    reply from that text alone; a write that also answers with a picture
    would have lost it. No write action returns a picture yet, so this is
    held at the helper every one of those rewrites goes through."""
    from mcp.types import ImageContent

    import server

    image = ImageContent(type="image", data=base64.b64encode(b"\x89PNG\r\n\x1a\n").decode(), mimeType="image/png")
    reply = server._text_result("Saved to: x.fcpxml") + [image]
    out = server._with_text(reply, "Saved to: x.fcpxml\nsha256: 0")
    assert out[0].text.endswith("sha256: 0")
    assert out[1:] == [image]


@needs_ffmpeg
def test_an_image_over_the_cap_is_left_out_and_said_so(gym, monkeypatch):
    from tools import preview as pv

    monkeypatch.setattr(pv, "IMAGE_BLOCK_MAX_BYTES", 2_000)
    reply = _call("preview", "preview_sheet", {"filepath": str(gym["edited"])})
    assert _images(reply) == []
    assert "over the inline size cap" in reply[0].text


# ---- 8. one palette; contrast; red only for failure -------------------------------

def test_every_text_colour_the_proofs_use_reads_at_4_5_to_1():
    hexes = {k: palette.dark(k) for k in ("ground", "panel", "ink", "mute", "accent", "danger", "on-media")}
    for fg in ("ink", "mute", "accent", "danger", "on-media"):
        for bg in ("ground", "panel"):
            assert palette.contrast(hexes[fg], hexes[bg]) >= 4.5, (fg, bg)
    assert hexes["ground"] == "#000000" and hexes["accent"] == "#00E5FF"


@needs_ffmpeg
def test_red_appears_only_for_a_failure(synth, tmp_path):
    spine = ('            <asset-clip ref="a1" offset="0s" name="Here" start="0s" duration="2s"/>\n'
             '            <asset-clip ref="a9" offset="2s" name="Gone" start="0s" duration="2s"/>')
    assets = _assets(synth) + ('\n        <asset id="a9" name="Gone" start="0s" duration="4s" hasVideo="1" format="r1">'
                               f'<media-rep kind="original-media" src="file://{tmp_path}/gone.mp4"/></asset>')
    tl = _xml(tmp_path / "missing.fcpxml", spine, assets, "4s")
    raster = _sheet(tl, tmp_path, "desktop")["rasters"][0]
    red = [r.text for r in raster.runs
           if any(raster.get(x, y)[:3] == proofs.DANGER for x in range(r.x, r.x + r.width)
                  for y in range(r.y, r.y + r.height))]
    assert red == ["media missing"]


# ---- 9. the text timeline ---------------------------------------------------------

ROW = re.compile(r"^(\d+)\s+(V|L\d+)\s+(\S+)\s+(\S+)\s+(\d+)f\s+(D \d+f)?\s*(\S+)\s+(\S+)\s+(\S+)\s+(\S+)\s*$")


def _columns(header: str) -> list:
    """The start column of each heading in the list's header row."""
    return [m.start() for m in re.finditer(r"\S+(?: \S+)?", header)]


def _table(text: str) -> tuple:
    """(header names, rows as {name: value}) of the text timeline's list,
    each value sliced at its header's column: a value under the wrong header
    lands in that header's slot."""
    lines = text.splitlines()
    head = next(i for i, r in enumerate(lines) if r.startswith("#   "))
    starts = [(m.start(), m.group(0)) for m in re.finditer(r"\S+(?: (?:in|out))?", lines[head])]
    rows = []
    for r in lines[head + 1:]:
        cells = {}
        for j, (at, name) in enumerate(starts):
            end = starts[j + 1][0] if j + 1 < len(starts) else len(r)
            cells[name] = r[at:end].strip() if j + 1 < len(starts) else r[at:].strip()
        rows.append(cells)
    return [n for _, n in starts], rows


@needs_ffmpeg
def test_the_text_timeline_is_an_edl_whose_numbers_add_up(gym):
    tl = gym["timeline"]
    graph = filtergraph.compile_timeline(tl)
    text = proofs.text_timeline(tl, graph, 64, filepath=str(gym["edited"]))
    rows = text.splitlines()
    sha = hashlib.sha256(Path(gym["edited"]).read_bytes()).hexdigest()
    assert rows[0].endswith(f" · sha256 {sha[:7]}")
    names = [r[:10].strip() for r in rows]
    assert names[1:7] == ["time", "", "legend", "markers", "lane 1", "spine"]
    assert rows[3][10:] == "^ marker, [=] clip, X dissolve (D in the list), ! flash"
    # every time label starts on its own tick, the last one too
    ticks = [i for i, ch in enumerate(rows[2]) if ch == "|"]
    starts = [m.start() for m in re.finditer(r"\S+", rows[1][10:])]
    assert [10 + s0 for s0 in starts] == ticks[:len(starts)] and rows[1].rstrip().endswith("30.0s")
    assert rows[5].split()[-1] == "Bench" and "[" in rows[5]
    header, table = _table(text)
    assert header == ["#", "track", "rec in", "rec out", "length", "tr", "clip", "source", "src in", "src out", "note"]
    for row in table:  # a file name or nothing under source; a marker has no clip or source
        assert row["source"] == "" or re.fullmatch(r"\S+\.(mov|mp4|m4v|wav|mxf|png)", row["source"]), row
        if row["#"] == "^":
            assert row["clip"] == "" and row["source"] == "" and row["note"].endswith("(chapter)"), row
    events = [r for r in table if r["#"].isdigit()]
    truth = _record_truth(tl)
    assert [e["clip"] for e in events] == [r[0] for r in truth]
    for e, r in zip(events, truth):
        assert e["track"] == ("AV" if r[1] == 0 else f"L{r[1]} AV")  # every clip here plays picture and sound
        rec_in, rec_out, length = seconds_of(e["rec in"]), seconds_of(e["rec out"]), int(e["length"][:-1])
        assert (rec_in, length) == (Fraction(r[2], 24), r[3])
        assert rec_in + Fraction(length, 24) == rec_out
        assert (e["source"], e["src in"], e["src out"]) == (r[5], tcf(r[4]), tcf(r[4] + r[3]))
    spine = [e for e in events if e["track"] == "AV"]
    for a, b in zip(spine, spine[1:]):
        assert a["rec out"] == b["rec in"]
    t = tl.transitions[0]
    cut, half = frames_of(t.start), frames_of(t.duration) // 2
    finish = next(e for e in events if e["clip"] == "Finish")
    assert finish["tr"] == f"D {frames_of(t.duration)}f"
    dissolve = next(r for r in table if r["#"] == "D")
    assert (dissolve["rec in"], dissolve["rec out"]) == (tcf(cut - half), tcf(cut + half))
    assert dissolve["clip"] == t.name and dissolve["source"] == ""
    assert dissolve["note"] == f"Press > Finish, centred on {tcf(cut)}"
    flash = next(r for r in table if r["#"] == "!")
    lane = tl.connected_clips[0]
    at = frames_of(lane.timeline_start) + frames_of(lane.duration)
    assert flash["rec in"] == tcf(at) and flash["length"] == "1f" and flash["source"] == "Squat.mov"
    assert flash["note"] == "flash between Bench (L1) and Press"
    assert len([r for r in table if r["#"] == "^"]) == 4


# ---- 10. diagnose and inspect --------------------------------------------------------

def _validate(gym):
    import server

    return asyncio.run(server.handle_validate_timeline({"filepath": str(gym["edited"])}))[0].text


@needs_ffmpeg
def test_the_flash_frame_in_the_picture_is_found_and_the_fix_fits_the_media(gym):
    """Bench (L1) ends at frame 483 and Press starts at 484: one frame of
    Squat shows between them. The fix leads with what the media allows,
    says what it costs (the frames Bench already shares with Bench (L1) grow
    by one), and names what a ripple would move, in words, not "(s)"."""
    tl = gym["timeline"]
    lane = tl.connected_clips[0]
    lane_end = frames_of(lane.timeline_start) + frames_of(lane.duration)
    press = next(c for c in tl.clips if c.name == "Press")
    gap = frames_of(press.start) - lane_end
    assert gap == 1
    text = _validate(gym)
    row = next(r for r in text.splitlines() if "| Flash Frames |" in r)
    assert "FAIL" in row and tcf(lane_end) in row
    assert f"Squat shows for {gap}f between Bench (L1) and Press" in text
    src_out = frames_of(lane.source_start) + frames_of(lane.duration)
    media_end = int(lane.media.origin * 24 + lane.media.duration * 24)
    bench = next(c for c in tl.clips if c.name == "Bench")
    b_in = frames_of(bench.source_start)
    grows = min(src_out + 1, b_in + frames_of(bench.duration)) - max(frames_of(lane.source_start), b_in)
    assert (f"extend Bench (L1) out by 1f, to src {tcf(src_out + 1)} (Bench.mov has media to {tcf(media_end)}; "
            f"the duplicate with Bench grows to {grows}f)") in text
    assert grows == 67
    assert f"its src in is {tcf(frames_of(press.source_start))}" in text and "Press.mov has 0f before it" in text
    after = [c.name for c in tl.clips if frames_of(c.start) >= lane_end + 1]
    markers = [m for c in tl.all_clips() for m in c.markers
               if m.timeline_start is not None and frames_of(m.timeline_start) >= lane_end + 1]
    moved = len([t for t in tl.transitions if frames_of(t.start) >= lane_end + 1])
    assert (f"ripple would close it but moves {', '.join(after)}, {moved} transition and "
            f"{len(markers)} markers 1f earlier") in text
    assert (moved, len(markers)) == (1, 2)


@needs_ffmpeg
def test_diagnose_splits_duplicate_frames_from_reused_sources(gym):
    text = _validate(gym)
    assert "fill_gaps" not in text and "Use `fix_flash_frames`" not in text
    summary = [r for r in text.splitlines() if r.startswith("| ") and "|--" not in r and "Check" not in r
               and "Issue" not in r and r.count("|") == 5]
    glyph = re.compile("^\\| (✓ PASS|\u26a0\ufe0e WARN|✗ FAIL|· INFO) \\| ")
    for r in summary:
        assert glyph.match(r), r
    rows = {r.split("|")[2].strip(): r for r in summary}
    assert "WARN" in rows["Duplicate frames"]
    assert "INFO" in rows["Reused source"] and "00:00:05:00, 00:00:10:01, 00:00:15:03" in rows["Reused source"]
    assert "Squat" not in rows["Duplicate frames"]
    # the score is derived from what was found: FAIL -10, WARN -3, INFO free
    counts = _verdict_counts(text)
    health = 100 - 10 * counts["FAIL"] - 3 * counts["WARN"]
    assert f"**Health Score**: {health}% from the" in text


@needs_ffmpeg
def test_duplicate_frames_say_where_the_shared_frames_play(gym):
    """Round 3 printed the two clips' starts (00:00:17:03 for the lane copy,
    whose shared frames start 6f in, at 00:00:17:09). Each printed range,
    mapped back through its clip, is the source range both uses show."""
    tl = gym["timeline"]
    uses = [(frames_of(c.start), frames_of(c.source_start), frames_of(c.duration)) for c in tl.clips if c.name == "Bench"]
    uses += [(frames_of(c.timeline_start), frames_of(c.source_start), frames_of(c.duration))
             for c in tl.connected_clips if c.name == "Bench"]
    lo = max(s for _, s, _ in uses)
    hi = min(s + d for _, s, d in uses)
    text = _validate(gym)
    summary = next(r for r in text.splitlines() if "| Duplicate frames |" in r)
    issue = next(r for r in text.splitlines() if "Same frames used twice" in r)
    for line in (summary, issue):
        ranges = re.findall(r"(\d\d:\d\d:\d\d:\d\d)–(\d\d:\d\d:\d\d:\d\d)", line.split("|")[4 if line is summary else 2])
        assert len(ranges) == 2, line
        for (a, b), (rec, src, _d) in zip(ranges, sorted(uses)):
            fa, fb = int(seconds_of(a) * 24), int(seconds_of(b) * 24)
            assert (src + fa - rec, src + fb - rec) == (lo, hi), (a, b)
    assert "00:00:00:00–00:00:02:18, 00:00:17:09–00:00:20:03" in summary


@needs_ffmpeg
def test_diagnose_checks_handles_offline_media_and_formats_and_says_what_it_does_not(gym):
    """The real handle sizes for the dissolve (from the parsed asset lengths),
    offline media, frame rate and size against the sequence (a 3x upscale is
    a WARN), a "Not checked" line naming what it cannot see. The verdict
    leads, its counts are the Issues table's; Found is what a check found,
    so every PASS row reads 0."""
    tl = gym["timeline"]
    text = _validate(gym)
    t = tl.transitions[0]
    press = next(c for c in tl.clips if c.name == "Press")
    finish = next(c for c in tl.clips if c.name == "Finish")
    tail = int((press.media.origin + press.media.duration) * 24) - (frames_of(press.source_start) + frames_of(press.duration))
    head = frames_of(finish.source_start) - int(finish.media.origin * 24)
    need = frames_of(t.duration) // 2
    row = next(r for r in text.splitlines() if "| Transition handles |" in r)
    assert f"Press tail needs {need}f, has {tail}f" in row and f"Finish head needs {need}f, has {head}f" in row
    assert "PASS" in row and "1 checked" in row
    assert "PASS" in next(r for r in text.splitlines() if "| Offline media |" in r)
    sizes = next(r for r in text.splitlines() if "| Frame rate and size |" in r)
    assert "WARN" in sizes
    assert "640x360 in a 1920x1080 sequence (scaled up 3x" in text
    assert "Not checked: loudness, true peak, black or frozen frames" in text
    # 0.33: the eighth check reads each file's own clock (#45); the gym
    # media has no timecode track and its assets start at 0s, so it passes.
    assert "PASS" in next(r for r in text.splitlines() if "| Media clock |" in r)
    assert "from the 9 checks below" in text
    lines = text.splitlines()
    head_i = next(i for i, r in enumerate(lines) if r.startswith("| Result | Check |"))
    assert lines[head_i] == "| Result | Check | Found | Where |"
    for r in lines[head_i + 2:]:
        if not r.startswith("| "):
            break
        verdict, found = r.split("|")[1].strip(), r.split("|")[3].strip()
        if verdict.endswith("PASS"):
            assert found == "0", r
    # the verdict leads, and its counts are the issues listed
    first = next(r for r in lines if r.startswith("## "))
    counts = _verdict_counts(text)
    assert first.startswith("## Verdict: FAIL")
    issues = [r for r in lines if r.startswith("| ") and r.count("|") == 4 and "Issue" not in r and "--" not in r]
    assert {v: sum(1 for r in issues if v in r.split("|")[1]) for v in ("FAIL", "WARN", "INFO")} == \
        {v: counts[v] for v in ("FAIL", "WARN", "INFO")}
    assert (counts["FAIL"], counts["WARN"], counts["INFO"]) == (1, 2, 1)


@needs_ffmpeg
def test_a_short_handle_fails_and_a_retimed_rate_warns(gym, tmp_path, monkeypatch):
    """Finish moved to src 0 has no head for the dissolve's 6f: FAIL with the
    real numbers. Press.mov read as 30 fps in the 24 fps sequence: WARN."""
    import server
    from fcpxml import render

    src = Path(gym["edited"]).read_text()
    old = 'name="Finish" start="6/24s"'
    assert src.count(old) == 1
    short = tmp_path / "short-head.fcpxml"
    short.write_text(src.replace(old, 'name="Finish" start="0s"'))
    real = render.stream_facts

    def facts(path):
        out = real(path)
        if out and Path(path).name == "Press.mov":
            out = {**out, "fps": Fraction(30)}
        return out

    monkeypatch.setattr(render, "stream_facts", facts)
    text = asyncio.run(server.handle_validate_timeline({"filepath": str(short)}))[0].text
    handles = next(r for r in text.splitlines() if "| Transition handles |" in r)
    assert "FAIL" in handles and "Finish head needs 6f, has 0f" in handles and "Press tail needs 6f, has 6f" in handles
    assert handles.split("|")[3].strip() == "1"  # found: the one short transition
    rates = next(r for r in text.splitlines() if "| Frame rate and size |" in r)
    assert "WARN" in rates
    assert "Press.mov is 30.000 fps in a 24.000 fps sequence (retimed)" in text


def test_an_offline_clip_fails_diagnose(tmp_path):
    import server

    src = (REPO / "examples" / "sample.fcpxml").read_text()
    text = asyncio.run(server.handle_validate_timeline({"filepath": str(REPO / "examples" / "sample.fcpxml")}))[0].text
    row = next(r for r in text.splitlines() if "| Offline media |" in r)
    assert "FAIL" in row and src  # sample.fcpxml points at media that is not on this machine
    assert "`deliver · relink_media`" in text


@needs_ffmpeg
def test_inspect_names_the_fail_the_audio_and_both_rates(gym):
    """inspect's Diagnose line carries every count diagnose prints (round 3
    dropped the WARN), parsed from both and compared; Pacing says it counts
    spine clips and names the shortest picture on screen, a 1f flash read
    from the clips; the audio as measured."""
    import server

    tl = gym["timeline"]
    text = asyncio.run(server.TOOL_HANDLERS["analyze_timeline"]({"filepath": str(gym["edited"])}))[0].text
    lane = tl.connected_clips[0]
    at = frames_of(lane.timeline_start) + frames_of(lane.duration)
    diag = next(r for r in text.splitlines() if "**Verdict" in r)
    m = re.search(r"\*\*Verdict (\w+)\*\*: (\d+) FAIL \(flash ([\d:]+)\), (\d+) WARN, (\d+) INFO", diag)
    assert m, diag
    counts = _verdict_counts(_validate(gym))
    assert (m.group(1), int(m.group(2)), int(m.group(4)), int(m.group(5))) == \
        (counts["verdict"], counts["FAIL"], counts["WARN"], counts["INFO"])
    assert m.group(3) == tcf(at)
    minutes = Fraction(frames_of(tl.clips[-1].start) + frames_of(tl.clips[-1].duration), 24 * 60)
    edits, cuts = len(tl.clips) - 1, len(tl.clips) - 1 - len(tl.transitions)
    assert f"**Edits/minute**: {float(edits / minutes):.1f} · cuts/minute {float(cuts / minutes):.1f}" in text
    assert "## Pacing (spine clips)" in text
    press = next(c for c in tl.clips if c.name == "Press")
    under = next(c for c in tl.clips if frames_of(c.start) <= at < frames_of(c.start) + frames_of(c.duration))
    shortest = frames_of(press.start) - at
    assert f"**Shortest on screen**: {shortest}f ({under.name}, flash at {tcf(at)})" in text
    assert "## Audio" in text and "**Clips with sound**: 7 of 7" in text and "1 ch, 48000 Hz" in text


def _template_plurals(path: Path) -> list:
    """Every string in a module's code (docstrings and comments aside) that
    prints a noun as "word(s)"."""
    import ast

    tree = ast.parse(path.read_text(encoding="utf-8"))
    docs = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and node.body:
            first = node.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant):
                docs.add(id(first.value))
    out = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docs:
            if re.search(r"(?<!function )\b[a-z][A-Za-z]*\(s\)", node.value):  # not a JS function's argument
                out.append(f"{path.name}:{node.lineno}: {node.value.strip()[:60]!r}")
    return out


def test_no_output_says_word_s():
    """"1 transition(s) and 2 marker(s)" read as a template. Every string
    the server, its tools and the fcpxml modules print is scanned."""
    files = [REPO / "server.py", *sorted((REPO / "tools").glob("*.py")), *sorted((REPO / "fcpxml").glob("*.py"))]
    assert [p for f in files for p in _template_plurals(f)] == []
    probe = REPO / "tests" / "_plural_probe.py"
    try:
        probe.write_text('x = f"{n} marker(s) moved"\n')
        assert _template_plurals(probe)
    finally:
        probe.unlink()


EMOJI_FORM = {"\u26a0"}  # glyphs with an emoji presentation the server prints


def _emoji_problems(text: str) -> list:
    """Each glyph that can render as an emoji, written as itself or as a
    Python escape in source (server.py spells the warning sign "\\u26a0")."""
    out = []
    for i, ch in enumerate(text):
        if ch in EMOJI_FORM and text[i + 1:i + 2] != "\ufe0e":
            out.append(f"{ch!r} at {i} without U+FE0E")
        if ch == "\ufe0f" or ord(ch) >= 0x1F000:
            out.append(f"{ch!r} at {i} is emoji")
    forms = "|".join(f"\\\\u{ord(ch):04x}(?!\\\\ufe0e)" for ch in sorted(EMOJI_FORM))
    for m in re.finditer(forms + r"|\\ufe0f|\\U0001[fF][0-9a-fA-F]{3}", text, flags=re.IGNORECASE):
        out.append(f"{m.group(0)} at {m.start()} is an escape for an emoji form")
    return out


def test_no_glyph_the_server_prints_can_render_as_an_emoji():
    for path in [REPO / "server.py", *sorted((REPO / "tools").glob("*.py"))]:
        assert _emoji_problems(path.read_text(encoding="utf-8")) == [], path.name
    assert _emoji_problems("⚠ WARN") and _emoji_problems("📚") and not _emoji_problems("\u26a0\ufe0e WARN")
    assert _emoji_problems('W = "\\u26a0"') and not _emoji_problems('W = "\\u26a0\\ufe0e"')


def test_lengths_round_half_up_exactly():
    """A float's half-to-even printed 5.25 s as 5.2 on the sheet."""
    assert [proofs._seconds_label(Fraction(x)) for x in ("21/4", "19/4", "0", "125/2", "120")] == \
        ["5.3s", "4.8s", "0.0s", "1m02.5s", "2m00.0s"]


@needs_ffmpeg
@pytest.mark.parametrize("layout", ["desktop", "phone"])
def test_native_frame_labels_on_a_5994_contact_sheet(tmp_path, layout):
    source = tmp_path / "native.mp4"
    _ff("-f", "lavfi", "-i", "color=blue:s=96x54:r=60000/1001",
        "-frames:v", "780", "-c:v", "libx264", "-threads", "1", str(source))
    path = tmp_path / "native.fcpxml"
    path.write_text(f"""<fcpxml version="1.11">
  <resources>
    <format id="r1" frameDuration="1001/60000s" width="96" height="54"/>
    <asset id="r2" start="0s" duration="780780/60000s" hasVideo="1" format="r1">
      <media-rep kind="original-media" src="{source.as_uri()}"/>
    </asset>
  </resources>
  <library><event name="Test"><project name="Native timing">
    <sequence format="r1" duration="780780/60000s" tcStart="0s" tcFormat="NDF">
      <spine>
        <asset-clip name="First" ref="r2" offset="0s" start="0s" duration="360360/60000s"/>
        <asset-clip name="Second" ref="r2" offset="360360/60000s" start="360360/60000s" duration="420420/60000s"/>
      </spine>
    </sequence>
  </project></event></library>
</fcpxml>""")
    tl = FCPXMLParser().parse_file(str(path)).timelines[0]
    graph = filtergraph.compile_timeline(tl)
    sheet = proofs.contact_sheet(tl, graph, tmp_path, layout=layout, filepath=str(path))
    png, raster = rs.load(sheet["pages"][0]), sheet["rasters"][0]
    assert tl.duration.frames == 780
    assert graph.total_frames == 312  # the render clock must not change
    assert [(cell.start, cell.frames) for cell in sheet["cells"]] == [(0, 360), (360, 420)]
    assert [_read(png, r) for r in _runs(raster, r"rec \d\d:\d\d:\d\d:\d\d")] == [
        "rec 00:00:00:00", "rec 00:00:06:00",
    ]
    assert [_read(png, r) for r in _runs(raster, r"(?:360|420)f")] == ["360f", "420f"]
    head = " ".join(_read(png, r) for r in raster.runs if r.y < sheet["geometry"]["head_h"])
    assert "00:00:13:00" in head
    assert "00:00:05:12" not in head
