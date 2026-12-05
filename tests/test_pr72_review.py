"""Regressions for the combined review of the music bed, retime and split-edit work."""

import xml.etree.ElementTree as ET
from fractions import Fraction

import pytest

from fcpxml.clip_edits import set_split_edit
from fcpxml.dtd import validate_against_dtd
from fcpxml.rational import parse_seconds
from fcpxml.retime import RetimeEditor
from fcpxml.writer import FCPXMLModifier

CLIP = "/fcpxml[1]/library[1]/event[1]/project[1]/sequence[1]/spine[1]/asset-clip[{}]"


def _project(path, spine, *, version="1.13", asset_start="0s", asset_duration="10s", duration="5s"):
    media = path.parent.as_uri() + "/camera.mov"
    rep = f'<media-rep kind="original-media" src="{media}"/>'
    old = version == "1.8"
    duration_attr = f' duration="{duration}"' if duration else ""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        f'<fcpxml version="{version}"><resources>'
        '<format id="r1" frameDuration="1/30s" width="1280" height="720"/>'
        f'<asset id="r2" name="cam" start="{asset_start}" duration="{asset_duration}" format="r1" hasVideo="1" '
        f'hasAudio="1"{f" src={chr(34)}{media}{chr(34)}/>" if old else f">{rep}</asset>"}'
        '</resources><library><event name="E"><project name="P">'
        f'<sequence format="r1"{duration_attr}><spine>{spine}</spine></sequence>'
        '</project></event></library></fcpxml>'
    )
    return path


ONE = '<asset-clip ref="r2" name="a" offset="0s" duration="5s"/>'


@pytest.mark.parametrize("name", ["Info.fcpxml", "data.bin"])
@pytest.mark.parametrize("in_place", [False, True])
def test_bundle_save_never_writes_through_a_link_that_leaves_the_bundle(tmp_path, name, in_place):
    source = tmp_path / "in.fcpxmld"
    _project(source / "Info.fcpxml", ONE)
    (source / "data.bin").write_bytes(b"new")
    modifier = FCPXMLModifier(str(source))
    out = source if in_place else tmp_path / "out.fcpxmld"
    if in_place and name != "Info.fcpxml":
        pytest.skip("an in-place save writes only Info.fcpxml")
    out.mkdir(exist_ok=True)
    victim = tmp_path / "victim"
    victim.write_text("untouched")
    (out / name).unlink(missing_ok=True)
    (out / name).symlink_to(victim)
    with pytest.raises(ValueError, match="symlink"):
        modifier.save(str(out))
    assert victim.read_text() == "untouched"


def test_retime_edges_stay_inside_fcpxml_time_limits(tmp_path):
    project = FCPXMLModifier(str(_project(
        tmp_path / "in.fcpxml", '<asset-clip ref="r2" offset="0s" start="1s" duration="1s"/>',
        asset_start="1/120001s", asset_duration="1200071/120007s", duration="1s")))
    RetimeEditor(project).set_speed_curve(
        CLIP.format(1), [{"frame": 0, "speed": 1}, {"frame": 30, "speed": 1}], accept_fcp_export=True)
    out = tmp_path / "out.fcpxml"
    project.save(str(out))
    asset_end = Fraction(1, 120001) + Fraction(1200071, 120007)
    points = ET.parse(out).findall(".//timept")
    for point in points:
        for attr in ("time", "value"):
            assert parse_seconds(point.get(attr)).denominator < 2**32, point.get(attr)
    assert parse_seconds(points[0].get("value")) >= Fraction(1, 120001)
    assert asset_end - Fraction(1, 120000) <= parse_seconds(points[-1].get("value")) <= asset_end
    assert RetimeEditor(FCPXMLModifier(str(out))).list_speed_points(CLIP.format(1))["clips"]


@pytest.mark.parametrize("opener", [
    ONE,
    '<title ref="r3" offset="0s" duration="5s"/>',
])
def test_new_audio_asset_is_valid_in_fcpxml_1_8(tmp_path, opener):
    path = _project(tmp_path / "in.fcpxml", opener, version="1.8")
    if "title" in opener:
        path.write_text(path.read_text().replace("</resources>", '<effect id="r3" name="T" uid="T"/></resources>'))
    (tmp_path / "bed.wav").write_bytes(b"synthetic")
    modifier = FCPXMLModifier(str(path))
    modifier.add_music_bed(src=str(tmp_path / "bed.wav"))
    out = tmp_path / "out.fcpxml"
    modifier.save(str(out))
    saved = ET.parse(out)
    assert not saved.findall(".//media-rep")
    assert all(a.get("src") for a in saved.findall(".//asset"))
    valid, detail = validate_against_dtd(str(out), "1.8")
    assert valid is not False, detail
    # Saving does not rewrite the tree the caller is still editing.
    assert modifier.root.findall(".//media-rep")


def test_music_bed_covers_a_clip_with_an_implicit_duration(tmp_path):
    modifier = FCPXMLModifier(str(_project(
        tmp_path / "in.fcpxml", '<asset-clip ref="r2" name="a" offset="0s" start="2s"/>', duration=None)))
    bed = modifier.add_music_bed(asset_id="r2")
    assert parse_seconds(bed.get("duration")) == 8


def test_music_bed_refuses_a_timeline_it_cannot_measure(tmp_path):
    path = _project(tmp_path / "in.fcpxml", '<asset-clip ref="r2" name="a" offset="0s"/>', duration=None)
    path.write_text(path.read_text().replace(' duration="10s"', ""))
    with pytest.raises(ValueError, match="duration"):
        FCPXMLModifier(str(path)).add_music_bed(asset_id="r2")


@pytest.mark.parametrize(("lead", "lag", "target"), [(6, 0, 1), (0, 6, 1)])
def test_split_edit_beside_an_audition_reads_the_active_take(tmp_path, lead, lag, target):
    audition = ('<audition offset="{}"><asset-clip ref="r2" duration="2s"/>'
                '<asset-clip ref="r2" duration="1/30s"/></audition>')
    spine = (audition.format("0s") + '<asset-clip ref="r2" offset="2s" start="3s" duration="2s"/>'
             + audition.format("4s"))
    project = FCPXMLModifier(str(_project(tmp_path / "in.fcpxml", spine, duration="6s")))
    result = set_split_edit(project.root, CLIP.format(target), lead, lag)
    assert parse_seconds(result["audioDuration"]) == 2 + Fraction(6, 30)


def test_bundle_save_refuses_a_destination_that_is_itself_a_link(tmp_path):
    source = tmp_path / "in.fcpxmld"
    _project(source / "Info.fcpxml", ONE)
    other = tmp_path / "other.fcpxmld"
    other.mkdir()
    (other / "Info.fcpxml").write_text("untouched")
    (tmp_path / "out.fcpxmld").symlink_to(other, target_is_directory=True)
    with pytest.raises(ValueError, match="symlink"):
        FCPXMLModifier(str(source)).save(str(tmp_path / "out.fcpxmld"))
    assert (other / "Info.fcpxml").read_text() == "untouched"


def test_bundle_copy_never_writes_through_a_link_inside_the_destination(tmp_path):
    source = tmp_path / "in.fcpxmld"
    _project(source / "Info.fcpxml", ONE)
    (source / "data.bin").write_bytes(b"sidecar")
    out = tmp_path / "out.fcpxmld"
    out.mkdir()
    (out / "Info.fcpxml").write_text("untouched")
    (out / "data.bin").symlink_to("Info.fcpxml")
    with pytest.raises(ValueError, match="symlink"):
        FCPXMLModifier(str(source)).save(str(out))
    assert (out / "Info.fcpxml").read_text() == "untouched"


@pytest.mark.parametrize(("asset_start", "asset_duration", "start", "speed"), [
    ("1/120001s", "1200069/120007s", "1s", 8.999999),  # ends a fraction of a tick before the media does
    ("0s", "10s", "1s", 8.999999),
    ("0s", "10s", "1/300000s", 1),                     # starts a fraction of a tick after the media does
])
def test_retime_never_writes_two_points_on_one_source_time(tmp_path, asset_start, asset_duration, start, speed):
    project = FCPXMLModifier(str(_project(
        tmp_path / "in.fcpxml", f'<asset-clip ref="r2" offset="0s" start="{start}" duration="1s"/>',
        asset_start=asset_start, asset_duration=asset_duration, duration="1s")))
    RetimeEditor(project).set_speed_curve(
        CLIP.format(1), [{"frame": 0, "speed": speed}, {"frame": 30, "speed": speed}], accept_fcp_export=True)
    out = tmp_path / "out.fcpxml"
    project.save(str(out))
    points = [(parse_seconds(p.get("time")), parse_seconds(p.get("value"))) for p in ET.parse(out).findall(".//timept")]
    assert all(b[0] > a[0] and b[1] > a[1] for a, b in zip(points, points[1:])), points
    assert RetimeEditor(FCPXMLModifier(str(out))).list_speed_points(CLIP.format(1))["clips"][0]


def test_interval_markers_still_work_when_a_later_clip_has_no_knowable_duration(tmp_path):
    path = _project(tmp_path / "in.fcpxml",
                    ONE + '<asset-clip ref="r2" name="b" offset="5s"/>', duration=None)
    path.write_text(path.read_text().replace(' duration="10s"', ""))
    added = FCPXMLModifier(str(path)).batch_add_markers([], auto_at_intervals="1s")
    assert len(added) == 4
