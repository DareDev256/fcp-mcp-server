"""Regression coverage for speed curves, split edits and bundle publishing."""

import json
import xml.etree.ElementTree as ET
from fractions import Fraction

import pytest

from fcpxml.clip_edits import set_split_edit
from fcpxml.dtd import validate_against_dtd
from fcpxml.rational import parse_seconds
from fcpxml.retime import LinearTimeMap, RetimeEditor
from fcpxml.writer import FCPXMLModifier

CLIP = "/fcpxml[1]/library[1]/event[1]/project[1]/sequence[1]/spine[1]/asset-clip[{}]"


def _asset(ref, duration):
    length = f' duration="{duration}"' if duration is not None else ""
    return (f'<asset id="{ref}" start="0s"{length} format="r1" hasVideo="1" hasAudio="1">'
            '<media-rep kind="original-media" src="file:///synthetic.mov"/></asset>')


def _project(path, spine, *, frame="1/30s", asset_duration="60s", extra_assets="", duration="12s"):
    path.write_text(
        '<fcpxml version="1.14"><resources>'
        f'<format id="r1" frameDuration="{frame}" width="1280" height="720"/>'
        f'{_asset("r2", asset_duration)}{extra_assets}</resources>'
        '<library><event name="E"><project name="P">'
        f'<sequence format="r1" duration="{duration}"><spine>{spine}</spine></sequence>'
        '</project></event></library></fcpxml>'
    )
    return FCPXMLModifier(str(path))


def _retime(editor, frames, speed=1):
    return editor.set_speed_curve(
        CLIP.format(1), [{"frame": 0, "speed": speed}, {"frame": frames, "speed": speed}],
        accept_fcp_export=True,
    )


def _map(clip):
    return LinearTimeMap.from_element(clip.find("timeMap"))


def _assert_dtd(path):
    valid, detail = validate_against_dtd(str(path))
    assert valid is not False, detail


def test_non_tick_frame_keeps_exact_map_end(tmp_path):
    frame = "1001/48000s"
    project = _project(tmp_path / "in.fcpxml",
                       f'<asset-clip ref="r2" offset="0s" duration="{frame}"/>',
                       frame=frame, asset_duration=frame, duration=frame)
    _retime(RetimeEditor(project), 1)
    output = tmp_path / "out.fcpxml"
    project.save(str(output))
    _assert_dtd(output)

    listed = RetimeEditor(FCPXMLModifier(str(output))).list_speed_points(CLIP.format(1))["clips"][0]
    assert listed["supported_with_accept_fcp_export"], listed["unsupported_reasons"]
    assert listed["duration"] == listed["source_end"] == frame
    assert listed["source_start"] == "0s"
    assert listed["speed_points"][-1]["local_time"] == frame


def test_sub_tick_source_span_does_not_collapse(tmp_path):
    project = _project(tmp_path / "in.fcpxml", '<asset-clip ref="r2" offset="0s" duration="1/30s"/>')
    editor = RetimeEditor(project)
    _retime(editor, 1, speed=0.0001)

    clip = project.root.find(".//asset-clip")
    assert _map(clip).source_at(Fraction(1, 30)) == Fraction(1, 300000)
    assert _map(clip).points[-1][1] == 60
    assert editor.list_speed_points(CLIP.format(1))["clips"][0]["supported"]


TRIMMED_MAP = ('<timeMap><timept time="0s" value="5s" interp="linear"/>'
               '<timept time="2s" value="7s" interp="linear"/></timeMap>')


def test_trimmed_export_adds_preroll_and_shifts_local_times(tmp_path):
    project = _project(tmp_path / "in.fcpxml",
                       '<asset-clip ref="r2" offset="10s" start="0s" duration="2s" tcStart="3600s">'
                       f'{TRIMMED_MAP}'
                       '<adjust-transform><param name="position"><keyframeAnimation>'
                       '<keyframe time="1s" value="0 0"/></keyframeAnimation></param></adjust-transform>'
                       '<marker start="1/2s" duration="1/30s" value="Note"/>'
                       '<chapter-marker start="1s" value="Chapter" posterOffset="1/30s"/>'
                       '<keyword start="1s" duration="1s" value="Detail"/>'
                       '<keyword value="Whole clip"/>'
                       '<rating start="1/2s" duration="1s" value="favorite"/></asset-clip>')
    editor = RetimeEditor(project)
    clip = project.root.find(".//asset-clip")
    timed_attrs = {"marker": "start", "chapter-marker": "start", "keyword": "start",
                   "rating": "start", "keyframe": "time"}

    def local_times():
        start = parse_seconds(clip.get("start"))
        return {tag: parse_seconds(clip.find(f".//{tag}").get(attr)) - start
                for tag, attr in timed_attrs.items()}

    before = local_times()
    for _ in range(2):
        _retime(editor, 60)
        start = parse_seconds(clip.get("start"))
        mapping = _map(clip)
        assert mapping.points[0][1] == 0
        assert mapping.points[-1][1] == 60
        assert start > 0 and (start * 30).denominator == 1
        assert mapping.source_at(start) == 5
        assert mapping.source_at(start + 2) == 7
        assert local_times() == before
        assert clip.find("keyword[@value='Whole clip']").get("start") is None
        assert clip.find("chapter-marker").get("posterOffset") == "1/30s"
        assert (clip.get("offset"), clip.get("duration"), clip.get("tcStart")) == ("10s", "2s", "3600s")

    _assert_dtd(project.save(str(tmp_path / "out.fcpxml")))


def test_reset_speed_after_a_moved_local_origin(tmp_path):
    project = _project(tmp_path / "in.fcpxml",
                       f'<asset-clip ref="r2" offset="10s" start="0s" duration="2s">{TRIMMED_MAP}'
                       '<adjust-transform><param name="position"><keyframeAnimation>'
                       '<keyframe time="1s" value="0 0"/></keyframeAnimation></param></adjust-transform></asset-clip>')
    editor = RetimeEditor(project)
    _retime(editor, 60)
    editor.reset_speed(CLIP.format(1))
    clip = project.root.find(".//asset-clip")
    assert clip.find("timeMap") is None
    assert (clip.get("start"), clip.get("offset"), clip.get("duration")) == ("5s", "10s", "2s")
    assert parse_seconds(clip.find(".//keyframe").get("time")) == 6
    _assert_dtd(project.save(str(tmp_path / "out.fcpxml")))


def test_ramp_from_an_odd_source_timebase_stays_on_the_tick(tmp_path):
    project = _project(tmp_path / "in.fcpxml",
                       '<asset-clip ref="r2" offset="0s" start="0s" duration="2s">'
                       '<timeMap><timept time="0s" value="86486401/17982000s" interp="linear"/>'
                       '<timept time="2s" value="122450401/17982000s" interp="linear"/></timeMap></asset-clip>')
    _retime(RetimeEditor(project), 60)
    points = _map(project.root.find(".//asset-clip")).points
    assert all((t * 120000).denominator == 1 and (v * 120000).denominator == 1 for t, v in points)


def test_trimmed_export_with_connected_item_refuses_atomically(tmp_path):
    project = _project(tmp_path / "in.fcpxml",
                       f'<asset-clip ref="r2" offset="10s" start="0s" duration="2s">{TRIMMED_MAP}'
                       '<asset-clip ref="r2" lane="1" offset="1s" start="0s" duration="1s"/>'
                       '</asset-clip>')
    before = ET.tostring(project.root)
    with pytest.raises(ValueError, match="unsupported child/effect/anchor timing"):
        _retime(RetimeEditor(project), 60)
    assert ET.tostring(project.root) == before


@pytest.mark.parametrize("tag,value", [("keyword", "Detail"), ("rating", "favorite"), ("marker", "Note")])
def test_shortening_refuses_newly_truncated_range(tmp_path, tag, value):
    project = _project(tmp_path / "in.fcpxml", '<asset-clip ref="r2" offset="0s" duration="5s">'
                       f'<{tag} start="1s" duration="3s" value="{value}"/></asset-clip>')
    before = ET.tostring(project.root)
    with pytest.raises(ValueError, match=rf"<{tag}>.*would fall outside the retimed clip"):
        _retime(RetimeEditor(project), 60)
    assert ET.tostring(project.root) == before


def test_shortening_keeps_preexisting_annotation_overhang(tmp_path):
    project = _project(tmp_path / "in.fcpxml", '<asset-clip ref="r2" offset="0s" duration="5s">'
                       '<keyword start="1s" duration="6s" value="Detail"/></asset-clip>')
    _retime(RetimeEditor(project), 60)
    assert project.root.find(".//keyword").attrib == {"start": "1s", "duration": "6s", "value": "Detail"}


BEFORE = '<asset-clip ref="r2" offset="0s" start="10s" duration="5s"/>'
TARGET = '<asset-clip ref="r2" offset="5s" start="20s" duration="2s"/>'
AFTER = '<asset-clip ref="r2" offset="7s" start="30s" duration="5s"/>'


@pytest.mark.parametrize("side", ["before", "after"])
def test_split_edit_uses_implicit_neighbour_duration(tmp_path, side):
    before = '<asset-clip ref="r3" offset="0s"/>' if side == "before" else BEFORE
    after = '<asset-clip ref="r3" offset="7s"/>' if side == "after" else AFTER
    project = _project(tmp_path / "in.fcpxml", before + TARGET + after, extra_assets=_asset("r3", "5s"))
    _assert_dtd(project.path)
    if side == "before":
        split = set_split_edit(project.root, CLIP.format(2), audio_lead=8)
        assert split["audioStart"] == "296/15s"
    else:
        split = set_split_edit(project.root, CLIP.format(2), audio_lag=8)
        assert split["audioStart"] == "20s"
    assert split["audioDuration"] == "34/15s"


def test_split_edit_checks_target_implicit_outpoint(tmp_path):
    project = _project(tmp_path / "in.fcpxml", BEFORE + '<asset-clip ref="r3" offset="5s"/>' + AFTER,
                       extra_assets=_asset("r3", "2s"))
    before = ET.tostring(project.root)
    with pytest.raises(ValueError, match="media after the out-point"):
        set_split_edit(project.root, CLIP.format(2), audio_lag=8)
    assert ET.tostring(project.root) == before


@pytest.mark.parametrize("role", ["preceding", "target", "following"])
def test_split_edit_reports_unknown_duration(tmp_path, role):
    clips = [BEFORE, TARGET, AFTER]
    index = ["preceding", "target", "following"].index(role)
    clips[index] = f'<asset-clip ref="r3" offset="{[0, 5, 7][index]}s"/>'
    project = _project(tmp_path / "in.fcpxml", "".join(clips), extra_assets=_asset("r3", None))
    before = ET.tostring(project.root)
    with pytest.raises(ValueError, match="Cannot determine.*duration"):
        set_split_edit(project.root, CLIP.format(2), **({"audio_lead": 8} if index == 0 else {"audio_lag": 8}))
    assert ET.tostring(project.root) == before


@pytest.mark.parametrize("side", ["before", "after"])
def test_split_edit_skips_adjacent_transition(tmp_path, side):
    if side == "before":
        spine = BEFORE + '<transition offset="49/10s" duration="1/5s"/>' + TARGET + AFTER
        edit = {"audio_lead": 8}
    else:
        spine = BEFORE + TARGET + '<transition offset="69/10s" duration="1/5s"/>' + AFTER
        edit = {"audio_lag": 8}
    project = _project(tmp_path / "in.fcpxml", spine)
    _assert_dtd(project.path)
    split = set_split_edit(project.root, CLIP.format(2), **edit)
    assert split["audioDuration"] == "34/15s"


@pytest.fixture
def split_bundle(tmp_path, monkeypatch):
    import server

    allowed = tmp_path / "projects"
    allowed.mkdir()
    monkeypatch.setenv("FCP_PROJECTS_DIRS", str(allowed))
    monkeypatch.setattr(server, "READ_ROOTS", (str(allowed),))
    bundle = allowed / "in.fcpxmld"
    bundle.mkdir()
    _project(bundle / "Info.fcpxml", BEFORE + TARGET + AFTER)
    (bundle / "tracking").mkdir()
    _assert_dtd(bundle)
    return bundle


async def _split_bundle(bundle):
    import server

    return (await server.call_tool("set_split_edit", {
        "filepath": str(bundle), "clip_path": CLIP.format(2), "audio_lead": 8,
        "output_path": str(bundle.with_name("out.fcpxmld")),
    }))[0].text


@pytest.mark.asyncio
@pytest.mark.parametrize("name", ["sidecar.bin", "tracking/sidecar.bin"])
async def test_bundle_publisher_refuses_external_sidecar(tmp_path, split_bundle, name):
    dummy = tmp_path / "outside.bin"
    dummy.write_bytes(b"synthetic sidecar")
    (split_bundle / name).symlink_to(dummy)
    response = await _split_bundle(split_bundle)
    assert not split_bundle.with_name("out.fcpxmld").exists(), "Published a bundle containing an out-of-bundle sidecar"
    assert "sidecar" in response.lower() and "outside" in response.lower()


@pytest.mark.asyncio
async def test_bundle_publisher_keeps_internal_sidecar_links(split_bundle):
    (split_bundle / "tracking" / "real.bin").write_bytes(b"synthetic sidecar")
    (split_bundle / "tracking" / "alias.bin").symlink_to("real.bin")
    (split_bundle / "alias-dir").symlink_to("tracking", target_is_directory=True)
    response = json.loads(await _split_bundle(split_bundle))
    assert response["result"]["audioStart"] == "296/15s"
    out = split_bundle.with_name("out.fcpxmld")
    assert (out / "tracking" / "alias.bin").read_bytes() == b"synthetic sidecar"
    assert (out / "alias-dir" / "alias.bin").read_bytes() == b"synthetic sidecar"
