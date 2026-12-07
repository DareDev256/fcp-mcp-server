"""A clip that asks for media its asset does not hold must FAIL diagnose.

``start="999999s"`` on a 102/30s asset passed every check (2026-12-04).
Document-only: no media files, no ffmpeg.
"""

import asyncio

import pytest

import server
from fcpxml.edl import edl_to_fcpxml
from fcpxml.parser import FCPXMLParser

RESOURCES = """
<format id="r1" frameDuration="1/30s" width="1080" height="1920"/>
<format id="r24" frameDuration="1/24s" width="1080" height="1920"/>
<format id="r25" frameDuration="1/25s" width="1080" height="1920"/>
<asset id="v" name="shot" start="0s" duration="102/30s" hasVideo="1" format="r1">
  <media-rep kind="original-media" src="file:///nowhere/shot.mp4"/></asset>
<asset id="a" name="voice" start="0s" duration="93840/48000s" hasAudio="1">
  <media-rep kind="original-media" src="file:///nowhere/voice.wav"/></asset>
<asset id="tc" name="camera" start="3600s" duration="10s" hasVideo="1" format="r1">
  <media-rep kind="original-media" src="file:///nowhere/camera.mov"/></asset>
<asset id="pal" name="pal" start="0s" duration="10s" hasVideo="1" format="r25">
  <media-rep kind="original-media" src="file:///nowhere/pal.mov"/></asset>
<asset id="png" name="card" start="0s" duration="0s" hasVideo="1" format="r1">
  <media-rep kind="original-media" src="file:///nowhere/card.png"/></asset>
<asset id="jpg" name="photo" start="0s" duration="1s" hasVideo="1" format="r1">
  <media-rep kind="original-media" src="file:///nowhere/photo.jpg"/></asset>
<effect id="gen" name="Custom" uid=".../Generators.localized/Solids.localized/Custom.moti"/>
"""


def _report(tmp_path, spine: str, sequence: str = "r1") -> str:
    path = tmp_path / "cut.fcpxml"
    path.write_text(
        f'<?xml version="1.0" encoding="UTF-8"?><!DOCTYPE fcpxml><fcpxml version="1.13">'
        f'<resources>{RESOURCES}</resources><library><event name="e"><project name="p">'
        f'<sequence format="{sequence}" duration="300s" tcStart="0s"><spine>{spine}</spine></sequence>'
        f'</project></event></library></fcpxml>')
    return asyncio.run(server.call_tool(
        "diagnose", {"action": "validate_timeline", "filepath": str(path), "checks": ["source_range"]}))[0].text


def _verdict(text: str) -> str:
    row = next(r for r in text.splitlines() if "| Source range |" in r)
    return row.split("|")[1].split()[-1]


def _clip(attrs: str, inner: str = "", tag: str = "asset-clip") -> str:
    return f'<{tag} offset="0s" {attrs}>{inner}</{tag}>'


HOST = 'ref="v" name="host" start="0s" duration="3s"'

BAD = {
    "start far past the end": _clip('ref="v" name="shot01" start="999999s" duration="72/30s"'),
    "runs two frames over": _clip('ref="v" start="32/30s" duration="72/30s"'),
    "starts before a timecoded asset": _clip('ref="tc" start="0s" duration="2s"'),
    "audio-only past the end": _clip('ref="a" start="5s" duration="1s"'),
    "audio element": _clip('ref="a" start="0s" duration="4s"', tag="audio"),
    "connected clip": _clip(HOST, '<asset-clip ref="a" lane="-1" offset="0s" start="999999s" duration="1s"/>'),
    "connected to a gap": '<gap offset="0s" start="3600s" duration="5s">'
                          '<asset-clip ref="v" lane="1" offset="3600s" start="9s" duration="1s"/></gap>',
    "connected storyline": _clip(HOST, '<spine lane="1" offset="0s">'
                                       '<asset-clip ref="v" offset="0s" start="9s" duration="1s"/></spine>'),
    "video inside a clip": _clip('start="0s" duration="2s"',
                                 '<video ref="v" offset="0s" start="50s" duration="2s"/>', tag="clip"),
    "split edit audio": _clip('ref="v" start="0s" duration="2s" audioStart="40s" audioDuration="2s"'),
    "retimed past the end": _clip('ref="v" start="0s" duration="3s"',
                                  '<timeMap><timept time="0s" value="0s" interp="linear"/>'
                                  '<timept time="3s" value="6s" interp="linear"/></timeMap>'),
}

GOOD = {
    "the whole asset": _clip('ref="v" start="0s" duration="102/30s"'),
    "sound rounded up to the frame grid": _clip('ref="a" start="0s" duration="59/30s"'),
    "timecoded asset on its clock": _clip('ref="tc" start="3605s" duration="5s"'),
    "timecoded asset, start omitted": _clip('ref="tc" duration="5s"'),
    "still with a zero duration": _clip('ref="png" start="3600s" duration="60s"', tag="video"),
    "still with a nominal duration": _clip('ref="jpg" start="3600s" duration="60s"', tag="video"),
    "generator": _clip('ref="gen" start="3600s" duration="60s"', tag="video"),
    "slow motion longer than the asset": _clip(
        'ref="v" start="0s" duration="6s"',
        '<timeMap><timept time="0s" value="0s"/><timept time="6s" value="102/30s"/></timeMap>'),
    "reverse": _clip('ref="v" start="0s" duration="3s"',
                     '<timeMap><timept time="0s" value="3s"/><timept time="3s" value="0s"/></timeMap>'),
    "trim deep into a slow map": _clip(
        'ref="v" start="8s" duration="2s"',
        '<timeMap><timept time="0s" value="0s"/><timept time="10s" value="102/30s"/></timeMap>'),
    "container trims its longer child": _clip(
        'start="1s" duration="2s"', '<video ref="v" offset="0s" start="0s" duration="60s"/>', tag="clip"),
}


@pytest.mark.parametrize("spine", BAD.values(), ids=BAD.keys())
def test_range_outside_the_asset_fails(tmp_path, spine):
    text = _report(tmp_path, spine)
    assert _verdict(text) == "FAIL"
    assert "## Verdict: FAIL" in text


def test_one_frame_over_warns_and_does_not_fail(tmp_path):
    """Files this tool wrote before 0.39.0 can run one frame past the asset
    they declare while the media on disk is longer."""
    text = _report(tmp_path, _clip('ref="v" start="31/30s" duration="72/30s"'))
    assert _verdict(text) == "WARN"
    assert "## Verdict: FAIL" not in text
    assert "(by one frame)" in text


@pytest.mark.parametrize("spine", GOOD.values(), ids=GOOD.keys())
def test_legitimate_ranges_pass(tmp_path, spine):
    assert _verdict(_report(tmp_path, spine)) == "PASS"


def test_rate_conform_stretches_the_asset_only_when_it_is_on(tmp_path):
    """25p in a 24p cut plays slower, so 10 s of media covers 250/24 s."""
    attrs = 'ref="pal" start="0s" duration="250/24s"'
    on = _clip(attrs, '<conform-rate srcFrameRate="25"/>')
    off = _clip(attrs, '<conform-rate scaleEnabled="0" srcFrameRate="25"/>')
    assert _verdict(_report(tmp_path, on, "r24")) == "PASS"
    assert _verdict(_report(tmp_path, off, "r24")) == "FAIL"


def test_the_report_names_the_clip_and_both_ranges(tmp_path):
    text = _report(tmp_path, BAD["start far past the end"])
    assert "shot01: source range 999999s to" in text and "which holds 0s to" in text


@pytest.mark.parametrize("fps", [23.976, 29.97, 30])
def test_import_edl_json_declares_assets_that_cover_their_clips(tmp_path, fps):
    """In-point and length snap to frames separately: 184.5-189.5 at 23.976
    ended one frame past the asset the same call declared."""
    for i, (a, b) in enumerate([(184.5, 189.5), (185.0, 188.5), (10.02, 12.04)]):
        out = tmp_path / f"{i}.fcpxml"
        edl_to_fcpxml({"sources": {"s": str(tmp_path / "s.mov")},
                       "ranges": [{"source": "s", "start": a, "end": b}]}, str(out), fps=fps)
        assert FCPXMLParser().parse_file(str(out)).timelines[0].range_faults == []
