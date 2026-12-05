"""Regressions for the music-bed and project-rename review."""

import hashlib
import xml.etree.ElementTree as ET
from fractions import Fraction

import pytest

import server
from fcpxml import writer
from fcpxml.dtd import validate_against_dtd

OPENING = '<asset-clip ref="r2" name="Opening" offset="0s" start="10s" duration="5s"/>'
TITLE = (
    '<title ref="r4" offset="0s" duration="5s"><param name="Opacity" value="1"/>'
    '<text>Opening credits</text><text-style-def id="ts1"><text-style/></text-style-def>'
    '<note>Opening card</note><marker start="0s" value="Credits"/></title>'
)
AUDITION = (
    '<audition offset="0s">'
    '<asset-clip ref="r2" name="Active take" start="10s" duration="2s"/>'
    '<asset-clip ref="r2" name="Alternate take" start="20s" duration="4s"/>'
    '</audition><asset-clip ref="r2" offset="2s" start="30s" duration="3s"/>'
)


@pytest.fixture
def project(tmp_path, monkeypatch):
    cut = tmp_path / "cut"
    cut.mkdir()
    monkeypatch.setattr(server, "READ_ROOTS", server._read_roots_from_env({"FCP_PROJECTS_DIRS": str(cut)}))
    monkeypatch.delenv("FCP_MCP_AUTOPUSH", raising=False)

    def write(spine=OPENING, duration="5s"):
        path = cut / "edit.fcpxml"
        duration_attr = f' duration="{duration}"' if duration is not None else ""
        path.write_text(
            '<fcpxml version="1.14"><resources>'
            '<format id="r1" frameDuration="1/30s" width="1280" height="720"/>'
            '<asset id="r2" name="Camera" start="0s" duration="60s" format="r1" hasVideo="1" hasAudio="1">'
            f'<media-rep kind="original-media" src="{(cut / "camera.mov").as_uri()}"/></asset>'
            '<asset id="r3" name="Score" start="0s" duration="30s" hasAudio="1">'
            f'<media-rep kind="original-media" src="{(cut / "score.wav").as_uri()}"/></asset>'
            '<effect id="r4" name="Title" uid="Synthetic title"/>'
            '<media id="r5" name="Multicam"><multicam format="r1">'
            '<mc-angle name="Camera" angleID="a1"><asset-clip ref="r2" duration="5s"/></mc-angle>'
            '</multicam></media>'
            '<media id="r6" name="Compound"><sequence format="r1" duration="5s">'
            '<spine><asset-clip ref="r2" duration="5s"/></spine></sequence></media>'
            '</resources><library><event name="Event"><project name="Cut A">'
            f'<sequence format="r1" tcStart="0s"{duration_attr}><spine>{spine}</spine>'
            '</sequence></project></event></library></fcpxml>',
            encoding="utf-8",
        )
        return path

    return write


async def edit(path, output, action, *, group="edit", **args):
    reply = await server.call_tool(group, {"action": action, "args": {
        "filepath": str(path), "output_path": str(output), **args,
    }})
    return reply[0].text


async def add_bed(path):
    output = path.with_name("bed.fcpxml")
    reply = await edit(path, output, "add_audio", asset_id="r3")
    assert output.is_file(), reply
    return output, ET.parse(output).find(".//project/sequence/spine")


def assert_dtd_valid(path):
    valid, detail = validate_against_dtd(str(path), "1.14")
    if valid is not None:
        assert valid, detail


async def test_title_bed_child_order(project):
    _, spine = await add_bed(project(TITLE))
    assert [child.tag for child in spine[0]] == [
        "param", "text", "text-style-def", "note", "asset-clip", "marker",
    ]


async def test_title_bed_passes_apple_dtd(project):
    path = project(TITLE)
    valid, detail = validate_against_dtd(str(path), "1.14")
    if valid is None:
        pytest.skip(detail)
    assert valid, detail
    output, _ = await add_bed(path)
    assert_dtd_valid(output)


@pytest.mark.parametrize(("opener", "order"), [
    ('<mc-clip ref="r5" duration="5s"><mc-source angleID="a1"/></mc-clip>', ["mc-source", "asset-clip"]),
    ('<video ref="r2" duration="5s"><param name="Opacity" value="1"/></video>', ["param", "asset-clip"]),
    ('<live-drawing duration="5s"><param name="Opacity" value="1"/></live-drawing>', ["param", "asset-clip"]),
    ('<sync-clip duration="5s"><video ref="r2" duration="5s"/><sync-source sourceID="storyline"/></sync-clip>',
     ["video", "asset-clip", "sync-source"]),
    ('<ref-clip ref="r6" duration="5s"><audio-role-source role="dialogue"/></ref-clip>',
     ["asset-clip", "audio-role-source"]),
    ('<gap duration="5s"><note>Placeholder</note></gap>', ["note", "asset-clip"]),
    ('<audio ref="r3" duration="5s"><adjust-volume amount="-3dB"/></audio>', ["adjust-volume", "asset-clip"]),
    ('<clip duration="5s"><video ref="r2" duration="5s"/></clip>', ["video", "asset-clip"]),
], ids=["multicam", "video", "live-drawing", "sync", "reference", "gap", "audio", "clip"])
async def test_bed_other_opener_child_order(project, opener, order):
    path = project(opener)
    assert_dtd_valid(path)
    output, spine = await add_bed(path)
    assert [child.tag for child in spine[0]] == order
    assert_dtd_valid(output)


@pytest.mark.parametrize("parent", [None, "Opening"], ids=["bed", "explicit-parent"])
@pytest.mark.parametrize("use_uri", [False, True], ids=["path", "file-url"])
async def test_audio_src_is_sandboxed_before_probe(project, tmp_path, monkeypatch, parent, use_uri):
    path = project()
    other = tmp_path / "other"
    other.mkdir()
    source = other / "test score.wav"
    source.touch()
    output = path.with_name("audio.fcpxml")

    def probe(src):
        raise ValueError("audio media probe reached")

    monkeypatch.setattr(writer, "_probe_audio_info", probe)
    args = {"parent_clip_id": parent} if parent else {}
    text = await edit(path, output, "add_audio", src=source.as_uri() if use_uri else str(source), **args)
    assert "Media path escapes the allowed roots" in text, text
    assert not output.exists()


@pytest.mark.parametrize("parent", [None, "Opening"], ids=["bed", "explicit-parent"])
@pytest.mark.parametrize("lane", [0, 1.5, "-1", True, False], ids=["zero", "fraction", "string", "true", "false"])
async def test_audio_refuses_invalid_anchored_lane(project, parent, lane):
    path = project()
    output = path.with_name("audio.fcpxml")
    args = {"parent_clip_id": parent} if parent else {}
    text = await edit(path, output, "add_audio", asset_id="r3", lane=lane, **args)
    written = ET.parse(output).find(".//project/sequence/spine/*/asset-clip") if output.exists() else None
    assert "lane must be a nonzero integer" in text, (text, written.attrib if written is not None else None)
    assert not output.exists()


def seconds(element, attr):
    return Fraction(element.get(attr, "0s").removesuffix("s"))


@pytest.mark.parametrize("duration", ["5s", None], ids=["declared-duration", "implicit-duration"])
async def test_bed_starts_with_the_active_audition_take(project, duration):
    path = project(AUDITION, duration=duration)
    assert_dtd_valid(path)
    output, spine = await add_bed(path)
    hosts = [(host, bed) for host in spine.iter("asset-clip")
             for bed in host.findall("asset-clip[@audioRole='music']")]
    assert len(hosts) == 1
    host, bed = hosts[0]
    offset = seconds(spine[0], "offset") if host is spine[0][0] else seconds(host, "offset")
    start = offset + seconds(bed, "offset") - seconds(host, "start")
    assert (start, start + seconds(bed, "duration")) == (0, 5)
    assert host is spine[0][0]
    assert_dtd_valid(output)


async def test_bed_covers_leading_transition(project):
    path = project(
        '<transition name="Fade in" offset="0s" duration="2s"/>'
        '<asset-clip ref="r2" offset="1s" start="10s" duration="4s"/>'
    )
    assert_dtd_valid(path)
    output, spine = await add_bed(path)
    host = spine[1]
    bed = host.find("asset-clip[@audioRole='music']")
    assert bed is not None
    start = seconds(host, "offset") + seconds(bed, "offset") - seconds(host, "start")
    assert (start, start + seconds(bed, "duration")) == (0, 5)
    assert_dtd_valid(output)


@pytest.mark.parametrize(("group", "action", "args", "xpath", "attr", "value"), [
    ("edit", "set_project_name", {"name": "Cut B"}, ".//project", "name", "Cut B"),
    ("mark", "edit_markers", {"edits": [{"match": "Beat", "value": "Downbeat"}]},
     ".//project//marker", "value", "Downbeat"),
], ids=["set_project_name", "edit_markers"])
async def test_clip_edit_accepts_matching_project_hash(project, group, action, args, xpath, attr, value):
    path = project(OPENING.replace('/>', '><marker start="10s" value="Beat"/></asset-clip>'))
    output = path.with_name("edited.fcpxml")
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    text = await edit(path, output, action, group=group, expected_sha256=digest, **args)
    assert output.is_file(), text
    assert ET.parse(output).find(xpath).get(attr) == value
