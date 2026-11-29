"""set_audio_enhancements, replace_media, edit_markers and clip_path targeting.

The audio-channel-source shape is the one Final Cut 12 exports for a clip with
Hum Removal, Voice Enhance EQ and Voice Isolation at 35%::

    <audio-channel-source srcCh="1,2" outCh="L,R" role="dialogue.dialogue-1">
      <adjust-humReduction frequency="60"/><adjust-EQ mode="voice_enhance"/>
      <adjust-voiceIsolation amount="0.35"/></audio-channel-source>
"""

import json
import shutil
import subprocess
import xml.etree.ElementTree as ET

import pytest

import server
from fcpxml import clip_edits
from fcpxml.dtd import available_dtd_versions

XML = '''<fcpxml version="1.13"><resources>
<format id="r1" name="FFVideoFormat1080p2997" frameDuration="1001/30000s" width="1920" height="1080"/>
<asset id="r2" name="A" start="0s" duration="100s" hasVideo="1" hasAudio="1" audioSources="1" audioChannels="2" format="r1">
<media-rep kind="original-media" src="file:///a.mov"/></asset>
<asset id="r3" name="Silent" start="0s" duration="100s" hasVideo="1" format="r1">
<media-rep kind="original-media" src="file:///b.mov"/></asset></resources>
<library><event name="E"><project name="Clip edits test">
<sequence format="r1" duration="450450/30000s" tcStart="0s"><spine>
<asset-clip name="Talk" ref="r2" offset="0s" start="10s" duration="150150/30000s" audioRole="dialogue">
<adjust-volume amount="3dB"/><marker start="11s" duration="1001/30000s" value="LABEL: old words"/></asset-clip>
<asset-clip name="Talk" ref="r2" offset="150150/30000s" start="20s" duration="150150/30000s" audioRole="dialogue">
<marker start="21s" duration="1001/30000s" value="LABEL: twin"/></asset-clip>
<asset-clip name="Clone" ref="r3" offset="300300/30000s" duration="150150/30000s" format="r1">
<timeMap><timept time="0s" value="0s" interp="smooth2"/><timept time="150150/30000s" value="7s" interp="smooth2"/></timeMap>
<marker start="1s" duration="1001/30000s" value="LABEL: twin"/></asset-clip>
</spine></sequence></project></event></library></fcpxml>'''

SPINE = "/fcpxml[1]/library[1]/event[1]/project[1]/sequence[1]/spine[1]"
TALK_1, TALK_2, CLONE = (f"{SPINE}/asset-clip[{n}]" for n in (1, 2, 3))
HAS_DTD = "1.13" in available_dtd_versions()


@pytest.fixture
def project(tmp_path, monkeypatch):
    path = tmp_path / "input.fcpxml"
    path.write_text(XML)
    monkeypatch.setattr(server, "READ_ROOTS", [str(tmp_path)])
    monkeypatch.delenv("FCP_MCP_AUTOPUSH", raising=False)
    return path


async def call(group, action, args):
    result = await server.call_tool(group, {"action": action, "args": args})
    return result[0].text


def spine(path):
    return [c for c in next(ET.parse(path).getroot().iter("project")).find("sequence/spine")]


# ---- audio enhancements -------------------------------------------------

def test_enhancements_take_final_cuts_own_shape_and_order():
    root = ET.fromstring(XML)
    clip_edits.set_audio_enhancements(root, [TALK_1], {
        "voice_isolation": 0.35, "eq": "voice_enhance", "hum_reduction": 60,
        "loudness": {"amount": 0.2, "uniformity": 0.3}, "noise_reduction": 0.5})
    clip = clip_edits.resolve(root, TALK_1)
    source = clip.find("audio-channel-source")
    assert source.attrib == {"srcCh": "1,2", "outCh": "L,R", "role": "dialogue.dialogue-1"}
    assert [c.tag for c in source] == ["adjust-loudness", "adjust-noiseReduction", "adjust-humReduction",
                                       "adjust-EQ", "adjust-voiceIsolation"]
    assert source.find("adjust-voiceIsolation").get("amount") == "0.35"
    # after the markers, before any filter: the DTD's place for it in asset-clip
    assert [c.tag for c in clip] == ["adjust-volume", "marker", "audio-channel-source"]


def test_omitted_keys_stay_and_null_removes():
    root = ET.fromstring(XML)
    clip_edits.set_audio_enhancements(root, [TALK_1], {"voice_isolation": 0.35, "eq": "voice_enhance"})
    clip_edits.set_audio_enhancements(root, [TALK_1], {"voice_isolation": None, "noise_reduction": 0.4})
    source = clip_edits.resolve(root, TALK_1).find("audio-channel-source")
    assert [c.tag for c in source] == ["adjust-noiseReduction", "adjust-EQ"]
    assert len(clip_edits.resolve(root, TALK_1).findall("audio-channel-source")) == 1


def test_removing_from_a_clip_with_none_adds_nothing():
    root = ET.fromstring(XML)
    clip_edits.set_audio_enhancements(root, [TALK_2], {"voice_isolation": None})
    assert clip_edits.resolve(root, TALK_2).find("audio-channel-source") is None


@pytest.mark.parametrize("spec, message", [
    ({"voice_isolation": 35}, "between 0 and 1"),
    ({"voice_isolation": True}, "must be a number"),
    ({"eq": "voice"}, "eq must be one of"),
    ({"hum_reduction": 55}, "50, 60"),
    ({"loudness": {"amount": 0.2}}, "loudness must be"),
    ({}, "at least one"),
    ({"reverb": 1}, "Unknown enhancement"),
])
def test_bad_values_are_refused_before_any_change(spec, message):
    root = ET.fromstring(XML)
    with pytest.raises(ValueError, match=message):
        clip_edits.set_audio_enhancements(root, [TALK_1], spec)
    assert clip_edits.resolve(root, TALK_1).find("audio-channel-source") is None


def test_a_clip_without_audio_stops_the_whole_batch():
    root = ET.fromstring(XML)
    with pytest.raises(ValueError, match="has no audio"):
        clip_edits.set_audio_enhancements(root, [TALK_1, CLONE], {"voice_isolation": 0.3})
    assert clip_edits.resolve(root, TALK_1).find("audio-channel-source") is None


async def test_set_audio_enhancements_over_mcp_reaches_only_the_named_twin(project, tmp_path):
    out = tmp_path / "audio.fcpxml"
    text = await call("edit", "set_audio_enhancements", {
        "filepath": str(project), "clip_paths": [TALK_2], "voice_isolation": 0.35,
        "eq": "voice_enhance", "output_path": str(out)})
    result = json.loads(text.split("\n\n")[0]) if text.startswith("{") else None
    assert out.exists(), text
    clips = spine(out)
    assert clips[0].find("audio-channel-source") is None
    assert clips[1].find("audio-channel-source/adjust-voiceIsolation").get("amount") == "0.35"
    if HAS_DTD and result:
        assert result["validation"]["apple_dtd"] == "passed"


# ---- replace_media ------------------------------------------------------

def _video(path, seconds, size="640x360", audio=False):
    if shutil.which("ffmpeg") is None:
        pytest.skip("ffmpeg not installed")
    cmd = ["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i",
           f"color=c=blue:s={size}:r=30000/1001:d={seconds}"]
    if audio:
        cmd += ["-f", "lavfi", "-i", "sine=frequency=440", "-shortest", "-c:a", "aac"]
    subprocess.run(cmd + ["-c:v", "libx264", "-pix_fmt", "yuv420p", str(path)], check=True, timeout=60)
    return path


async def test_replace_media_keeps_timing_speed_and_markers(project, tmp_path):
    media = _video(tmp_path / "clone-4k.mp4", 8, size="1280x720")
    out = tmp_path / "replaced.fcpxml"
    text = await call("edit", "replace_media", {"filepath": str(project), "clip_path": CLONE,
                                                "src": str(media), "output_path": str(out)})
    assert out.exists(), text
    before, after = spine(project)[2], spine(out)[2]
    assert after.get("ref") != before.get("ref")
    for attr in ("offset", "duration", "name"):
        assert after.get(attr) == before.get(attr)
    assert [p.attrib for p in after.find("timeMap")] == [p.attrib for p in before.find("timeMap")]
    assert after.find("marker").get("value") == "LABEL: twin"
    root = ET.parse(out).getroot()
    asset = next(a for a in root.iter("asset") if a.get("id") == after.get("ref"))
    fmt = next(f for f in root.iter("format") if f.get("id") == asset.get("format"))
    assert (fmt.get("width"), fmt.get("height")) == ("1280", "720")
    assert after.get("format") == asset.get("format")


async def test_replace_media_refuses_a_file_shorter_than_the_clip_reads(project, tmp_path):
    media = _video(tmp_path / "short.mp4", 3)
    out = tmp_path / "short.fcpxml"
    text = await call("edit", "replace_media", {"filepath": str(project), "clip_path": CLONE,
                                                "src": str(media), "output_path": str(out)})
    assert not out.exists()
    assert "reads media up to 7.000s" in text


async def test_replace_media_refuses_media_outside_the_sandbox(project, tmp_path):
    text = await call("edit", "replace_media", {"filepath": str(project), "clip_path": CLONE,
                                                "src": "/etc/hosts"})
    assert "escapes the allowed roots" in text, text


# ---- clip_path for split / trim / delete -------------------------------

async def test_split_trim_and_delete_reach_the_first_of_two_twins(project, tmp_path):
    a, b, c = (tmp_path / f"{n}.fcpxml" for n in "abc")
    await call("edit", "split_clip", {"filepath": str(project), "clip_id": TALK_1,
                                      "split_points": ["60060/30000s"], "output_path": str(a)})
    clips = spine(a)
    # the first twin was split: four clips, the second twin untouched
    assert len(clips) == 4 and clips[2].get("start") == "20s"
    await call("edit", "trim_clip", {"filepath": str(a), "clip_id": f"{SPINE}/asset-clip[2]",
                                     "trim_start": "13s", "ripple": True, "output_path": str(b)})
    assert spine(b)[1].get("start") == "13s"
    await call("edit", "delete_clips", {"filepath": str(b), "clip_ids": [f"{SPINE}/asset-clip[1]", f"{SPINE}/asset-clip[3]"],
                                        "ripple": True, "output_path": str(c)})
    left = spine(c)
    assert [(x.get("name"), x.get("start")) for x in left] == [("Talk", "13s"), ("Clone", None)]
    assert left[0].get("offset") == "0s"


# ---- edit_markers -------------------------------------------------------

def test_edit_markers_renames_one_and_refuses_ambiguity():
    root = ET.fromstring(XML)
    clip_edits.edit_markers(root, [{"match": "LABEL: old words", "value": "LABEL: new words"}])
    values = [m.get("value") for m in root.iter("marker")]
    assert "LABEL: new words" in values and "LABEL: old words" not in values
    with pytest.raises(ValueError, match="2 markers"):
        clip_edits.edit_markers(root, [{"match": "LABEL: twin", "delete": True}])
    clip_edits.edit_markers(root, [{"match": "LABEL: twin", "clip_path": CLONE, "delete": True}])
    assert [m.get("value") for m in root.iter("marker")].count("LABEL: twin") == 1


def test_edit_markers_checks_every_edit_before_applying_any():
    root = ET.fromstring(XML)
    with pytest.raises(ValueError, match="no marker reads"):
        clip_edits.edit_markers(root, [{"match": "LABEL: old words", "delete": True},
                                       {"match": "missing", "delete": True}])
    assert "LABEL: old words" in [m.get("value") for m in root.iter("marker")]


async def test_edit_markers_over_mcp(project, tmp_path):
    out = tmp_path / "markers.fcpxml"
    await call("mark", "edit_markers", {"filepath": str(project), "output_path": str(out),
                                        "edits": [{"match": "LABEL: twin", "all": True, "delete": True}]})
    assert out.exists()
    assert [m.get("value") for m in ET.parse(out).getroot().iter("marker")] == ["LABEL: old words"]


# ---- copy_filters -------------------------------------------------------

LUT_XML = XML.replace(
    '<asset id="r3"',
    '<effect id="r9" name="Custom LUT" uid="FxPlug:14B39AEF-607D-42DF-98DD-DB3DD345E925"/>'
    '<effect id="r8" name="Reverb" uid="FFAudioReverb"/><asset id="r3"').replace(
    '<marker start="11s" duration="1001/30000s" value="LABEL: old words"/></asset-clip>',
    '<marker start="11s" duration="1001/30000s" value="LABEL: old words"/>'
    '<filter-video ref="r9" name="Custom LUT"><data key="effectConfig">ZW5jb2RlZA==</data>'
    '<param name="LUT" key="3" value="b3BhcXVlIGZpbGUgcmVm"/><param name="Input" key="100/101" value="0 (Rec. 709)"/>'
    '<param name="Output" key="100/102" value="0 (Rec. 709)"/></filter-video></asset-clip>').replace(
    '<marker start="21s" duration="1001/30000s" value="LABEL: twin"/></asset-clip>',
    '<marker start="21s" duration="1001/30000s" value="LABEL: twin"/><filter-audio ref="r8" name="Reverb"/></asset-clip>')


def test_copy_filters_copies_final_cuts_element_exactly_and_before_audio_filters():
    root = ET.fromstring(LUT_XML)
    clip_edits.copy_filters(root, TALK_1, [TALK_2, CLONE])
    source = clip_edits.resolve(root, TALK_1).find("filter-video")
    for path in (TALK_2, CLONE):
        clip = clip_edits.resolve(root, path, tags=("asset-clip",))
        copied = clip.find("filter-video")
        assert ET.tostring(copied) == ET.tostring(source)
        tags = [c.tag for c in clip]
        if "filter-audio" in tags:
            assert tags.index("filter-video") < tags.index("filter-audio")


def test_copy_filters_replaces_the_same_effect_instead_of_stacking():
    root = ET.fromstring(LUT_XML)
    clip_edits.copy_filters(root, TALK_1, [TALK_2])
    clip_edits.copy_filters(root, TALK_1, [TALK_2])
    assert len(clip_edits.resolve(root, TALK_2).findall("filter-video")) == 1
    clip_edits.copy_filters(root, TALK_1, [TALK_2], replace=False)
    assert len(clip_edits.resolve(root, TALK_2).findall("filter-video")) == 2


@pytest.mark.parametrize("kwargs, message", [
    (dict(from_clip_path=TALK_2, to_clip_paths=[CLONE]), "has no video effect"),
    (dict(from_clip_path=TALK_1, to_clip_paths=[CLONE], names=["Blur"]), "named Blur"),
    (dict(from_clip_path=TALK_1, to_clip_paths=[TALK_1]), "is the source clip"),
    (dict(from_clip_path=TALK_1, to_clip_paths=[CLONE, CLONE]), "twice"),
])
def test_copy_filters_refuses_before_changing_anything(kwargs, message):
    root = ET.fromstring(LUT_XML)
    with pytest.raises(ValueError, match=message):
        clip_edits.copy_filters(root, **kwargs)
    assert clip_edits.resolve(root, CLONE, tags=("asset-clip",)).find("filter-video") is None


async def test_copy_filters_over_mcp(project, tmp_path):
    project.write_text(LUT_XML)
    out = tmp_path / "lut.fcpxml"
    text = await call("edit", "copy_filters", {"filepath": str(project), "from_clip_path": TALK_1,
                                               "to_clip_paths": [TALK_2, CLONE], "names": ["Custom LUT"],
                                               "output_path": str(out)})
    assert out.exists(), text
    clips = spine(out)
    assert all(c.find("filter-video[@name='Custom LUT']") is not None for c in clips)
    if HAS_DTD:
        assert '"apple_dtd": "passed"' in text
