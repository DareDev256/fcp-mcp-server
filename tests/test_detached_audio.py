"""srcEnable: a clip that plays only its picture, or only its sound.

Final Cut writes srcEnable="video" on a cutaway connected as video only and on
a clip whose audio was detached, and srcEnable="audio" on the detached sound.
Until this was read, the preview played a muted cutaway's sound, played
detached sound twice, and diagnose called a clip and its own sound "the same
frames used twice".
"""

import shutil
import subprocess
import xml.etree.ElementTree as ET
from array import array

import pytest

import server
from fcpxml import render
from fcpxml.parser import FCPXMLParser

needs_ffmpeg = pytest.mark.skipif(
    not (shutil.which("ffmpeg") and shutil.which("ffprobe")), reason="ffmpeg/ffprobe not installed")

DOC = """<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE fcpxml>
<fcpxml version="1.13"><resources>
<format id="r1" frameDuration="1/30s" width="320" height="180"/>
<asset id="cam" name="Cam" start="0s" duration="8s" hasVideo="1" hasAudio="1" format="r1"><media-rep kind="original-media" src="{cam}"/></asset>
<asset id="roll" name="Roll" start="0s" duration="8s" hasVideo="1" hasAudio="1" format="r1"><media-rep kind="original-media" src="{roll}"/></asset>
</resources><library><event name="E"><project name="P"><sequence format="r1" duration="4s" tcStart="0s"><spine>
{spine}
</spine></sequence></project></event></library></fcpxml>"""

WHOLE = '<asset-clip ref="cam" offset="0s" name="Talk" start="0s" duration="4s"/>'
DETACHED = """<asset-clip ref="cam" offset="0s" name="Talk" start="0s" duration="4s" srcEnable="video">
<asset-clip ref="cam" lane="-1" offset="0s" name="Talk" start="0s" duration="4s" srcEnable="audio" audioRole="dialogue"/>
</asset-clip>"""
CUTAWAY = """<asset-clip ref="cam" offset="0s" name="Talk" start="0s" duration="4s" srcEnable="video">
<asset-clip ref="roll" lane="1" offset="1s" name="Roll" start="0s" duration="2s"{enable}/>
</asset-clip>"""


@pytest.fixture
def cut(tmp_path):
    def write(spine, name="cut", cam=None, roll=None):
        for media in ("cam.mp4", "roll.mp4"):
            (tmp_path / media).touch()
        path = tmp_path / f"{name}.fcpxml"
        path.write_text(DOC.format(spine=spine, cam=cam or (tmp_path / "cam.mp4").as_uri(),
                                   roll=roll or (tmp_path / "roll.mp4").as_uri()), encoding="utf-8")
        return path
    return write


async def _call(tool, action, path, **args):
    result = await server.call_tool(tool, {"action": action, "args": {"filepath": str(path), **args}})
    return result[0].text


@pytest.mark.parametrize("enable, picture, sound", [
    ("", True, True), (' srcEnable="all"', True, True),
    (' srcEnable="video"', True, False), (' srcEnable="audio"', False, True),
])
def test_the_parser_reads_which_half_a_clip_plays(cut, enable, picture, sound):
    path = cut(WHOLE.replace("/>", enable + "/>"))
    clip = FCPXMLParser().parse_file(str(path)).timelines[0].clips[0]
    assert (clip.media.has_video, clip.media.has_audio) == (picture, sound)


async def test_a_clip_and_its_detached_sound_are_not_duplicate_frames(cut):
    report = await _call("diagnose", "validate_timeline", cut(DETACHED))
    assert "Same frames used twice" not in report
    # Nor are two storyline clips where the second is only heard.
    heard = WHOLE + WHOLE.replace('offset="0s"', 'offset="4s" srcEnable="audio"')
    assert "Same frames used twice" not in await _call("diagnose", "validate_timeline", cut(heard, "heard"))
    # The check still sees a picture that really is shown twice.
    twice = WHOLE + WHOLE.replace('offset="0s"', 'offset="4s"')
    report = await _call("diagnose", "validate_timeline", cut(twice, "twice"))
    assert "Same frames used twice" in report


async def test_inspect_counts_only_the_clips_that_are_heard(cut):
    report = await _call("inspect", "analyze_timeline", cut(DETACHED))
    assert "**Clips with sound**: 1 of 2" in report


async def test_silence_in_a_muted_cutaway_is_not_reported(cut, monkeypatch):
    from tools import media
    monkeypatch.setattr(media, "_silence_cached", lambda *a: [(0.5, 1.5)])
    muted = await _call("diagnose", "detect_media_silence", cut(CUTAWAY.format(enable=' srcEnable="video"')))
    assert "**Silence Spans Found**: 0" in muted and "plays its picture only" in muted
    heard = await _call("diagnose", "detect_media_silence", cut(CUTAWAY.format(enable=""), "heard"))
    assert "**Silence Spans Found**: 1" in heard


async def test_exports_put_each_half_on_its_own_track(cut):
    path = cut(DETACHED)
    edl = await _call("deliver", "export_edl", path, confirm_unreviewed=True)
    assert edl.count("FROM CLIP NAME: Talk") == 1
    assert "1 sound-only clip" in edl

    lifted = DETACHED.replace('lane="-1"', 'lane="1"')
    for name, spine in (("below", DETACHED), ("above", lifted)):
        source = cut(spine, name)
        out = source.with_name(f"{name}.xml")
        await _call("deliver", "export_fcp7_xml", source, output_path=str(out), confirm_unreviewed=True)
        media = ET.parse(out).find(".//sequence/media")
        assert len(media.findall("video/track/clipitem")) == 1, name
        assert len(media.findall("audio/track/clipitem")) == 1, name

    # Music connected above the storyline does not cost the storyline its sound.
    music = cut(WHOLE.replace("/>", ">") + '<asset-clip ref="roll" lane="1" offset="0s" name="Music" '
                'start="0s" duration="4s" srcEnable="audio"/></asset-clip>', "music")
    out = music.with_name("music.xml")
    await _call("deliver", "export_fcp7_xml", music, output_path=str(out), confirm_unreviewed=True)
    names = [n.text for n in ET.parse(out).findall(".//sequence/media/audio/track/clipitem/name")]
    assert sorted(names) == ["Music", "Talk"]

    # Detached sound sits on lane -1; the clips beside it keep their own sound,
    # and a storyline clip that is only heard takes no picture track.
    mixed = cut(DETACHED + '<asset-clip ref="roll" offset="4s" name="Whole" start="0s" duration="2s"/>'
                '<asset-clip ref="roll" offset="6s" name="Voice" start="0s" duration="2s" srcEnable="audio"/>',
                "mixed")
    out = mixed.with_name("mixed.xml")
    await _call("deliver", "export_fcp7_xml", mixed, output_path=str(out), confirm_unreviewed=True)
    media = ET.parse(out).find(".//sequence/media")
    assert [n.text for n in media.findall("video/track/clipitem/name")] == ["Talk", "Whole"]
    assert sorted(n.text for n in media.findall("audio/track/clipitem/name")) == ["Talk", "Voice", "Whole"]

    # A picture-only clip under the storyline is named, never written as sound.
    under = cut(CUTAWAY.format(enable=' srcEnable="video"').replace('lane="1"', 'lane="-1"'), "under")
    out = under.with_name("under.xml")
    reply = await _call("deliver", "export_fcp7_xml", under, output_path=str(out), confirm_unreviewed=True)
    assert "1 picture-only clip below the storyline: Roll" in reply
    assert ET.parse(out).findall(".//sequence/media/audio/track/clipitem") == []

    # Final Cut's component elements make the same choice as srcEnable.
    parts = cut('<video ref="cam" offset="0s" name="Talk" start="0s" duration="4s">'
                '<audio ref="cam" lane="-1" offset="0s" name="Talk" start="0s" duration="4s"/></video>', "parts")
    out = parts.with_name("parts.xml")
    await _call("deliver", "export_fcp7_xml", parts, output_path=str(out), confirm_unreviewed=True)
    media = ET.parse(out).find(".//sequence/media")
    assert len(media.findall("video/track/clipitem")) == len(media.findall("audio/track/clipitem")) == 1

    # A still has no sound to write, with or without music under it.
    still = cut('<video ref="pic" offset="0s" name="Card" start="3600s" duration="4s">'
                '<asset-clip ref="roll" lane="-1" offset="3600s" name="Music" start="0s" duration="4s"/></video>',
                "still")
    still.write_text(still.read_text().replace("</resources>", '<asset id="pic" name="Card" start="0s" '
                     'duration="0s" hasVideo="1"><media-rep kind="original-media" src="file:///card.png"/>'
                     '</asset></resources>'), encoding="utf-8")
    out = still.with_name("still.xml")
    await _call("deliver", "export_fcp7_xml", still, output_path=str(out), confirm_unreviewed=True)
    names = [n.text for n in ET.parse(out).findall(".//sequence/media/audio/track/clipitem/name")]
    assert names == ["Music"]

    # Neither does a still marked sound-only on an upper lane, nor a file that declares no sound.
    path = cut(WHOLE.replace("/>", ">") + '<asset-clip ref="pic" lane="1" offset="1s" name="Card" start="0s" '
               'duration="1s" srcEnable="audio"/></asset-clip>'
               '<asset-clip ref="mute" offset="4s" name="Screen" start="0s" duration="2s"/>', "quiet")
    path.write_text(path.read_text().replace("</resources>", '<asset id="pic" name="Card" start="0s" '
                    'duration="0s" hasVideo="1"><media-rep kind="original-media" src="file:///card.png"/></asset>'
                    '<asset id="mute" name="Screen" start="0s" duration="8s" hasVideo="1" format="r1"><media-rep '
                    'kind="original-media" src="file:///screen.mov"/></asset></resources>'), encoding="utf-8")
    out = path.with_name("quiet.xml")
    reply = await _call("deliver", "export_fcp7_xml", path, output_path=str(out), confirm_unreviewed=True)
    media = ET.parse(out).find(".//sequence/media")
    assert [n.text for n in media.findall("video/track/clipitem/name")] == ["Talk", "Screen"]
    assert [n.text for n in media.findall("audio/track/clipitem/name")] == ["Talk"]
    assert "Audio of 1 clip whose file declares no sound: Screen" in reply

    # A voiceover file has no picture: above the storyline it is sound, not a video clip.
    # A silent file below it is named, and a file that declares neither half keeps its sound.
    path = cut(WHOLE.replace("/>", ">") + '<asset-clip ref="vo" lane="1" offset="1s" name="Voice" start="0s" '
               'duration="1s"/><asset-clip ref="mute" lane="-1" offset="1s" name="Screen" start="0s" duration="1s"/>'
               '</asset-clip><asset-clip ref="bare" offset="4s" name="Bare" start="0s" duration="2s"/>', "voice")
    path.write_text(path.read_text().replace("</resources>", '<asset id="vo" name="Voice" start="0s" '
                    'duration="8s" hasAudio="1"><media-rep kind="original-media" src="file:///vo.wav"/></asset>'
                    '<asset id="mute" name="Screen" start="0s" duration="8s" hasVideo="1" format="r1"><media-rep '
                    'kind="original-media" src="file:///screen.mov"/></asset>'
                    '<asset id="bare" name="Bare" start="0s" duration="8s" format="r1"><media-rep '
                    'kind="original-media" src="file:///bare.mov"/></asset></resources>'), encoding="utf-8")
    out = path.with_name("voice.xml")
    reply = await _call("deliver", "export_fcp7_xml", path, output_path=str(out), confirm_unreviewed=True)
    media = ET.parse(out).find(".//sequence/media")
    assert [n.text for n in media.findall("video/track/clipitem/name")] == ["Talk", "Bare"]
    assert [n.text for n in media.findall("audio/track/clipitem/name")] == ["Talk", "Bare", "Voice"]
    assert "Audio of 1 clip whose file declares no sound: Screen" in reply and "upper lanes" not in reply
    edl = await _call("deliver", "export_edl", path, confirm_unreviewed=True)
    assert "FROM CLIP NAME: Voice" not in edl and "1 sound-only clip: Voice" in edl
    # Switched off as well, it is still not an event, so the reply does not call it one.
    path.write_text(path.read_text().replace('name="Voice" start="0s" duration="1s"',
                                             'name="Voice" start="0s" duration="1s" enabled="0"'), encoding="utf-8")
    assert "disabled clip" not in await _call("deliver", "export_edl", path, confirm_unreviewed=True)

    # A cut with no sound at all gets no audio clips invented for it.
    silent = cut(WHOLE.replace("/>", ' srcEnable="video"/>'), "silent")
    out = silent.with_name("silent.xml")
    await _call("deliver", "export_fcp7_xml", silent, output_path=str(out), confirm_unreviewed=True)
    assert ET.parse(out).findall(".//sequence/media/audio/track/clipitem") == []


# ---- measured in the rendered file ---------------------------------------------------

@pytest.fixture(scope="module")
def tones(tmp_path_factory):
    folder = tmp_path_factory.mktemp("tones")
    for name, tone in (("cam", 440), ("roll", 1500)):
        subprocess.run(
            ["ffmpeg", "-hide_banner", "-nostdin", "-y", "-loglevel", "error",
             "-f", "lavfi", "-i", "testsrc2=size=320x180:rate=30:duration=8",
             "-f", "lavfi", "-i", f"sine=frequency={tone}:duration=8",
             "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(folder / f"{name}.mp4")],
            check=True, timeout=120)
    return {name: (folder / f"{name}.mp4").as_uri() for name in ("cam", "roll")}


def _loudness(path, at, length=0.25):
    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-ss", str(at), "-t", str(length), "-i", str(path),
         "-vn", "-ac", "1", "-ar", "8000", "-f", "s16le", "-"],
        capture_output=True, timeout=60, check=True).stdout
    samples = array("h", raw[:len(raw) // 2 * 2])
    return (sum(s * s for s in samples) / len(samples)) ** 0.5 / 32768 if samples else 0.0


def _rendered(path):
    out = path.with_suffix(".mp4")
    result = render.render_proxy(FCPXMLParser().parse_file(str(path)).timelines[0], out_path=str(out), height=180)
    assert result["error"] is None, result
    return out


@needs_ffmpeg
def test_detached_sound_plays_once_at_its_own_level(cut, tones):
    whole = _loudness(_rendered(cut(WHOLE, "whole", **tones)), 2)
    detached = _loudness(_rendered(cut(DETACHED, "detached", **tones)), 2)
    assert whole > 0.05
    assert detached == pytest.approx(whole, rel=0.05)


@needs_ffmpeg
def test_a_cutaway_connected_as_video_only_is_seen_and_not_heard(cut, tones):
    heard = _rendered(cut(CUTAWAY.format(enable=""), "heard", **tones))
    muted = _rendered(cut(CUTAWAY.format(enable=' srcEnable="video"'), "muted", **tones))
    assert _loudness(heard, 1.8) > 0.05
    assert render.probe_audio_duration(str(muted)) is None or _loudness(muted, 1.8) < 0.005
