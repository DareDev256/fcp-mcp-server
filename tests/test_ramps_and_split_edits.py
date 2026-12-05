"""Speed ramps on graded, marked clips Final Cut exported, and split (J/L) edits."""

import xml.etree.ElementTree as ET
from fractions import Fraction

import pytest

from fcpxml import clip_edits
from fcpxml.rational import parse_seconds
from fcpxml.retime import LinearTimeMap, RetimeEditor
from fcpxml.writer import FCPXMLModifier

LUT = '<filter-video ref="r9" name="Custom LUT"><param name="LUT" key="1" value="x"/></filter-video>'


def doc(tmp_path, spine, *, effects='<effect id="r9" name="Custom LUT" uid="FFCustomLUT"/>'):
    text = ('<fcpxml version="1.14"><resources>'
            '<format id="r1" frameDuration="1/30s" width="1280" height="720"/>'
            '<asset id="r2" name="Source" start="0s" duration="60s" format="r1" hasVideo="1" hasAudio="1">'
            '<media-rep kind="original-media" src="file:///synthetic.mov"/></asset>'
            f'{effects}</resources><library><event name="E"><project name="P">'
            f'<sequence format="r1" duration="30s"><spine>{spine}</spine></sequence></project></event></library></fcpxml>')
    path = tmp_path / "in.fcpxml"
    path.write_text(text)
    return FCPXMLModifier(str(path))


CLIP = "/fcpxml[1]/library[1]/event[1]/project[1]/sequence[1]/spine[1]/asset-clip[{}]"


def test_ramp_on_a_graded_marked_clip_keeps_length_and_lands_on_the_next_frame(tmp_path):
    # 1x, then 10 s of source at 5x (2 s) as Final Cut writes it (two smooth2 points), then 1x again.
    spine = ('<asset-clip ref="r2" offset="0s" start="0s" duration="5s" name="A"/>'
             '<asset-clip ref="r2" offset="5s" start="0s" duration="2s" name="A">'
             '<timeMap><timept time="0s" value="5s" interp="smooth2"/><timept time="2s" value="15s" interp="smooth2"/></timeMap>'
             f'<chapter-marker start="1s" duration="1/30s" value="Step"/>{LUT}</asset-clip>'
             '<asset-clip ref="r2" offset="7s" start="15s" duration="5s" name="A"/>')
    editor = RetimeEditor(doc(tmp_path, spine))
    listed = editor.list_speed_points(CLIP.format(2))["clips"][0]
    assert not listed["supported"] and listed["supported_with_accept_fcp_export"]
    with pytest.raises(ValueError, match="Unsupported speed target"):
        editor.set_speed_curve(CLIP.format(2), [{"frame": 0, "speed": 5}, {"frame": 60, "speed": 5}], ripple=False)
    # 12-frame ramps; hold speed solved so 2 s covers the same 10 s of source
    f, n, r = Fraction(1, 30), 60, 12
    v = (Fraction(10) / f - r) / (n - r)
    result = editor.set_speed_curve(CLIP.format(2), [{"frame": 0, "speed": 1}, {"frame": r, "speed": float(v)},
                                                      {"frame": n - r, "speed": float(v)}, {"frame": n, "speed": 1}], ripple=False,
                                    accept_fcp_export=True)
    assert result["duration_change"] == "0s"
    clip = editor.modifier.root.findall(".//spine/asset-clip")[1]
    mapping = LinearTimeMap.from_element(clip.find("timeMap"))
    # This clip started at local zero, 5 s into the media, so its local origin moves to make room for the pre-roll.
    start = parse_seconds(clip.get("start"))
    assert start > 0 and (start * 30).denominator == 1
    assert mapping.source_at(start) == 5 and abs(mapping.source_at(start + 2) - 15) < Fraction(1, 1000)
    assert parse_seconds(clip.find("chapter-marker").get("start")) - start == 1 and clip.find("filter-video") is not None
    # Written as Final Cut writes a map: from the media start to the media end (60 s), every point on its 1/120000 s tick.
    assert mapping.points[0][1] == 0 and mapping.points[-1][1] == 60
    assert all((t * 120000).denominator == 1 and (v * 120000).denominator == 1 for t, v in mapping.points)


def test_ramp_refuses_an_animated_effect_and_a_marker_it_would_cut_off(tmp_path):
    animated = '<filter-video ref="r9" name="Custom LUT"><param name="Mix" key="2"><keyframeAnimation><keyframe time="0s" value="1"/></keyframeAnimation></param></filter-video>'
    editor = RetimeEditor(doc(tmp_path, f'<asset-clip ref="r2" offset="0s" start="0s" duration="4s" name="A">{animated}</asset-clip>'))
    assert not editor.list_speed_points(CLIP.format(1))["clips"][0]["supported_with_accept_fcp_export"]
    editor = RetimeEditor(doc(tmp_path, '<asset-clip ref="r2" offset="0s" start="0s" duration="4s" name="A">'
                                        '<marker start="3s" duration="1/30s" value="late"/></asset-clip>'))
    with pytest.raises(ValueError, match="outside the retimed clip"):
        editor.set_speed_curve(CLIP.format(1), [{"frame": 0, "speed": 2}, {"frame": 60, "speed": 2}], accept_fcp_export=True)


def test_j_cut_leads_the_audio_without_moving_the_cut(tmp_path):
    modifier = doc(tmp_path, '<asset-clip ref="r2" offset="0s" start="0s" duration="5s" name="A"/>'
                             '<asset-clip ref="r2" offset="5s" start="20s" duration="5s" name="B"/>')
    result = clip_edits.set_split_edit(modifier.root, CLIP.format(2), audio_lead=8)
    clip = modifier.root.findall(".//spine/asset-clip")[1]
    assert clip.get("audioStart") == "296/15s" and clip.get("audioDuration") == "79/15s"   # 20 - 8/30 = 296/15, 5 + 8/30
    assert (clip.get("offset"), clip.get("start"), clip.get("duration")) == ("5s", "20s", "5s")
    assert result["audio_lead_frames"] == 8
    clip_edits.set_split_edit(modifier.root, CLIP.format(2))
    assert clip.get("audioStart") is None and clip.get("audioDuration") is None


@pytest.mark.parametrize("spine, kwargs, message", [
    ('<asset-clip ref="r2" offset="0s" start="0s" duration="5s"/><asset-clip ref="r2" offset="5s" start="0s" duration="5s"/>',
     {"audio_lead": 8}, "media before the in-point"),
    ('<asset-clip ref="r2" offset="0s" start="0s" duration="1/10s"/><asset-clip ref="r2" offset="1/10s" start="20s" duration="5s"/>',
     {"audio_lead": 8}, "start of the clip before it"),
    ('<asset-clip ref="r2" offset="0s" start="0s" duration="5s"/><asset-clip ref="r2" offset="5s" start="20s" duration="5s">'
     '<timeMap><timept time="0s" value="20s" interp="linear"/><timept time="5s" value="30s" interp="linear"/></timeMap></asset-clip>',
     {"audio_lead": 8}, "retimed"),
    ('<asset-clip ref="r2" offset="0s" start="0s" duration="5s"/><asset-clip ref="r2" offset="5s" start="20s" duration="5s"/>',
     {"audio_lead": -1}, "whole number"),
])
def test_split_edit_refusals(tmp_path, spine, kwargs, message):
    modifier = doc(tmp_path, spine)
    before = ET.tostring(modifier.root)
    with pytest.raises(ValueError, match=message):
        clip_edits.set_split_edit(modifier.root, CLIP.format(2), **kwargs)
    assert ET.tostring(modifier.root) == before


def test_set_split_edit_through_the_edit_tool(tmp_path, monkeypatch):
    import asyncio
    import json

    import server
    monkeypatch.setenv("FCP_PROJECTS_DIRS", str(tmp_path))
    doc(tmp_path, '<asset-clip ref="r2" offset="0s" start="0s" duration="5s" name="A"/>'
                  '<asset-clip ref="r2" offset="5s" start="20s" duration="5s" name="B"/>')
    out = tmp_path / "out.fcpxml"
    content = asyncio.run(server.TOOL_HANDLERS["set_split_edit"]({"filepath": str(tmp_path / "in.fcpxml"), "clip_path": CLIP.format(2),
                                                                 "audio_lead": 4, "output_path": str(out)}))
    result = json.loads(content[0].text)["result"]
    assert result["audioStart"] == "298/15s" and out.exists()
