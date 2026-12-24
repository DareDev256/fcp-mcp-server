"""Every kind of storyline item keeps its place when something before it changes.

Until 0.51 the ripple passed over titles, multicam, synchronized, audition and live-drawing items: a trim moved what
came after them and left them where they were, so the storyline overlapped.
"""
import asyncio
import json
import xml.etree.ElementTree as ET
from fractions import Fraction

import pytest

import server
from fcpxml.dtd import validate_against_dtd
from fcpxml.models import TimeValue
from fcpxml.writer import FCPXMLModifier

HOUR = 108000  # frames at 30 fps


def t(frames):
    return f"{frames * 100}/3000s"


def frames(value):
    return Fraction((value or "0s").rstrip("s")) * 30


def clip(name, at, start=None, inside=""):
    return (f'<asset-clip ref="a" name="{name}" offset="{t(at)}" start="{t(HOUR + (at if start is None else start))}" '
            f'duration="{t(60)}" format="r1">{inside}</asset-clip>')


ITEMS = {
    "clip": lambda at: clip("X", at, 60),
    "gap": lambda at: f'<gap name="X" offset="{t(at)}" start="3600s" duration="{t(60)}"/>',
    "title": lambda at: f'<title ref="e" name="X" offset="{t(at)}" start="3600s" duration="{t(60)}"/>',
    "multicam": lambda at: (f'<mc-clip ref="m" name="X" offset="{t(at)}" start="0s" duration="{t(60)}">'
                            '<mc-source angleID="1"/></mc-clip>'),
    "synchronized": lambda at: (
        f'<sync-clip name="X" offset="{t(at)}" start="0s" duration="{t(60)}" format="r1">'
        f'<asset-clip ref="s" offset="0s" name="picture" duration="{t(60)}"/>'
        f'<asset-clip ref="s" lane="-1" offset="0s" name="boom" duration="{t(60)}"/></sync-clip>'),
    "audition": lambda at: (f'<audition offset="{t(at)}"><asset-clip ref="s" name="X" start="0s" duration="{t(60)}"/>'
                            f'<asset-clip ref="s" name="other" start="0s" duration="{t(60)}"/></audition>'),
}


def write(path, spine, length, tc="0s"):
    path.write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE fcpxml>\n<fcpxml version="1.13"><resources>'
        '<format id="r1" frameDuration="100/3000s" width="1280" height="720"/>'
        '<asset id="a" name="a" start="3600s" duration="60s" hasVideo="1" format="r1">'
        '<media-rep kind="original-media" src="file:///a.mov"/></asset>'
        '<asset id="s" name="s" start="0s" duration="60s" hasVideo="1" format="r1">'
        '<media-rep kind="original-media" src="file:///s.mov"/></asset><effect id="e" name="T" uid="x"/>'
        '<media id="m" name="m"><multicam format="r1"><mc-angle name="1" angleID="1">'
        '<asset-clip ref="s" offset="0s" duration="60s"/></mc-angle></multicam></media></resources>'
        f'<library><event name="e"><project name="p"><sequence format="r1" duration="{t(length)}" tcStart="{tc}">'
        f'<spine>{spine}</spine></sequence></project></event></library></fcpxml>')
    return path


def storyline(path):
    """[(name, start, length)] of everything that takes storyline time."""
    rows = []
    for item in ET.parse(path).getroot().find(".//project/sequence/spine"):
        if item.tag != "transition":
            shown = item[0] if item.tag == "audition" else item
            rows.append((shown.get("name"), frames(item.get("offset")), frames(shown.get("duration"))))
    return rows


def whole(path, start=0):
    at = start
    for name, offset, length in storyline(path):
        assert offset == at, (name, float(offset), float(at))
        at += length
    valid, detail = validate_against_dtd(str(path))
    assert valid is not False, detail
    return at


EDITS = {
    "trim": (lambda m: m.trim_clip("A", trim_end="-1s"), 210),
    "delete": (lambda m: m.delete_clip(["A"]), 180),
    "silence": (lambda m: m.cut_clip_ranges(m._get_spine()[0], [(TimeValue(10, 30), TimeValue(20, 30))]), 230),
    "reorder to start": (lambda m: m.reorder_clips(["C"], "start"), 240),
    "reorder to end": (lambda m: m.reorder_clips(["A"], "end"), 240),
    "insert": (lambda m: m.insert_clip(asset_id="s", position="start", duration="1s"), 270),
    "split": (lambda m: m.split_clip("A", ["1s"]), 240),
}


@pytest.mark.parametrize("opens", [0, HOUR])
@pytest.mark.parametrize("edit", EDITS)
@pytest.mark.parametrize("kind", ITEMS)
def test_the_storyline_stays_whole(tmp_path, kind, edit, opens):
    path = write(tmp_path / "in.fcpxml", clip("A", opens, 0) + ITEMS[kind](opens + 60)
                 + clip("B", opens + 120, 120) + clip("C", opens + 180, 180), 240, f"{opens // 30}s")
    modifier = FCPXMLModifier(str(path))
    change, length = EDITS[edit]
    change(modifier)
    out = tmp_path / "out.fcpxml"
    modifier.save(str(out))
    assert whole(out, opens) == opens + length
    sequence = ET.parse(out).getroot().find(".//project/sequence")
    assert frames(sequence.get("duration")) == length


def test_an_audition_at_the_end_counts(tmp_path):
    path = write(tmp_path / "in.fcpxml", clip("A", 0) + clip("B", 60) + ITEMS["audition"](120), 180)
    modifier = FCPXMLModifier(str(path))
    modifier.reorder_clips(["A"], "end")
    out = tmp_path / "out.fcpxml"
    modifier.save(str(out))
    assert [row[:2] for row in storyline(out)] == [("B", 0), ("X", 60), ("A", 120)]


@pytest.mark.parametrize("opens", [0, HOUR])
def test_a_transition_stays_on_its_cut(tmp_path, opens):
    path = write(tmp_path / "in.fcpxml", clip("A", opens, 0) + clip("B", opens + 60, 60)
                 + f'<transition name="Cross Dissolve" offset="{t(opens + 115)}" duration="{t(10)}"/>'
                 + clip("C", opens + 120, 120) + clip("D", opens + 180, 180), 240, f"{opens // 30}s")
    modifier = FCPXMLModifier(str(path))
    modifier.reorder_clips(["A"], "end")  # B, dissolve, C, D, A
    out = tmp_path / "out.fcpxml"
    modifier.save(str(out))
    assert whole(out, opens) == opens + 240
    transition = ET.parse(out).getroot().find(".//project/sequence/spine/transition")
    assert frames(transition.get("offset")) == opens + 55


def beats(tmp_path, spine, length, times, tc="0s"):
    path = write(tmp_path / "in.fcpxml", spine, length, tc)
    (tmp_path / "beats.json").write_text(json.dumps({"beats": times}))
    out = tmp_path / "out.fcpxml"
    reply = asyncio.run(server.call_tool("mark", {"action": "import_beat_markers", "args": {
        "filepath": str(path), "beats_path": str(tmp_path / "beats.json"), "output_path": str(out)}}))[0].text
    assert out.exists(), reply
    valid, detail = validate_against_dtd(str(out))
    assert valid is not False, detail
    return out, FCPXMLModifier(str(out)).timeline_marker_seconds()


@pytest.mark.parametrize("opens", [0, HOUR])
@pytest.mark.parametrize("kind", ITEMS)
def test_a_beat_lands_on_any_item(tmp_path, kind, opens):
    times = [0.5, 2.5, 3.9, 4.0, 5.0]
    out, found = beats(tmp_path, clip("A", opens, 0) + ITEMS[kind](opens + 60) + clip("B", opens + 120, 120), 180,
                       times, f"{opens // 30}s")
    assert [float(x) for x in found] == pytest.approx(times)
    assert len(ET.parse(out).getroot().findall(".//project//marker")) == 5


@pytest.mark.parametrize("opens", [0, HOUR])
@pytest.mark.parametrize("kind", ["title", "multicam", "synchronized"])
def test_beats_on_a_timeline_that_opens_on_one(tmp_path, kind, opens):
    out, found = beats(tmp_path, ITEMS[kind](opens) + clip("A", opens + 60, 60), 120, [1.0, 3.0], f"{opens // 30}s")
    assert [float(x) for x in found] == [1.0, 3.0]
    spine = ET.parse(out).getroot().find(".//project/sequence/spine")
    assert [len(item.findall("marker")) for item in spine] == [1, 1]


def test_a_beat_beside_a_transition_goes_on_the_clip(tmp_path):
    out, found = beats(tmp_path, clip("A", HOUR, 0) + f'<transition name="d" offset="{t(HOUR + 55)}" '
                       f'duration="{t(10)}"/>' + clip("B", HOUR + 60, 60), 120, [2.1], "3600s")
    assert [float(x) for x in found] == [2.1]
    assert not ET.parse(out).getroot().findall(".//transition/marker")


@pytest.mark.parametrize("kind", ["multicam", "audition"])
def test_markers_at_cuts_and_intervals_reach_every_item(tmp_path, kind):
    path = write(tmp_path / "in.fcpxml", clip("A", 0) + ITEMS[kind](60) + clip("B", 120), 180)
    modifier = FCPXMLModifier(str(path))
    assert len(modifier.batch_add_markers([], auto_at_cuts=True)) == 3
    assert len(modifier.batch_add_markers([], auto_at_intervals="00:00:01:15")) == 3  # 1.5 s, 3 s, 4.5 s


def test_a_clip_connected_to_a_multicam_snaps_but_synced_sound_does_not(tmp_path):
    held = f'<asset-clip ref="s" name="over" lane="1" offset="{t(10)}" duration="{t(20)}"/>'
    multicam = ITEMS["multicam"](60).replace("</mc-clip>", held + "</mc-clip>")
    path = write(tmp_path / "in.fcpxml", clip("A", 0) + multicam + ITEMS["synchronized"](120), 180)
    found = [element.get("name") for _, element, _ in FCPXMLModifier(str(path)).iter_connected_clips()]
    assert found == ["over"]


def test_a_gap_beside_a_multicam_does_not_stretch_the_clip_beyond_it(tmp_path):
    path = write(tmp_path / "in.fcpxml", clip("A", 0) + ITEMS["multicam"](60) + ITEMS["gap"](120)
                 + clip("B", 180), 240)
    modifier = FCPXMLModifier(str(path))
    modifier.fill_gaps(mode="extend_previous")
    assert modifier._get_spine()[0].get("duration") == t(60)


def test_after_an_audition_is_after_its_pick(tmp_path):
    path = write(tmp_path / "in.fcpxml", clip("A", 0) + ITEMS["audition"](60), 120)
    modifier = FCPXMLModifier(str(path))
    modifier.insert_clip(asset_id="s", position="end", duration="1s")
    out = tmp_path / "out.fcpxml"
    modifier.save(str(out))
    assert whole(out) == 150


def test_the_start_of_a_storyline_at_one_hour_is_one_hour(tmp_path):
    path = write(tmp_path / "in.fcpxml", clip("A", HOUR, 0) + clip("B", HOUR + 60, 60), 120, "3600s")
    modifier = FCPXMLModifier(str(path))
    modifier.reorder_clips(["B"], "start", ripple=False)
    assert frames(modifier._get_spine()[0].get("offset")) == HOUR


def dissolve(at, length=10):
    return f'<transition name="Cross Dissolve" offset="{t(at)}" duration="{t(length)}"/>'


def placed(tmp_path, spine, length, change, tc="0s"):
    """(start of the one transition, storyline length) after an edit, in frames from the storyline's start."""
    modifier = FCPXMLModifier(str(write(tmp_path / "in.fcpxml", spine, length, tc)))
    change(modifier)
    out = tmp_path / "out.fcpxml"
    modifier.save(str(out))
    opens = frames(tc)
    end = whole(out, opens)
    transition = ET.parse(out).getroot().find(".//project/sequence/spine/transition")
    return frames(transition.get("offset")) - opens, end - opens


@pytest.mark.parametrize("opens", [0, HOUR])
@pytest.mark.parametrize("change", [lambda m: m.delete_clip(["A"]), lambda m: m.reorder_clips(["A"], "end")])
def test_a_transition_left_first_fades_in(tmp_path, change, opens):
    spine = clip("A", opens, 0) + dissolve(opens + 55) + clip("B", opens + 60, 60)
    assert placed(tmp_path, spine, 120, change, f"{opens // 30}s")[0] == 0


@pytest.mark.parametrize("change", [lambda m: m.delete_clip(["B"]), lambda m: m.reorder_clips(["B"], "start")])
def test_a_transition_left_last_fades_out(tmp_path, change):
    start, end = placed(tmp_path, clip("A", 0) + dissolve(55) + clip("B", 60), 120, change)
    assert start + 10 == end


def test_a_transition_off_centre_keeps_its_distance_whatever_moves(tmp_path):
    spine = clip("A", 0) + clip("B", 60) + dissolve(117, 15) + clip("C", 120) + clip("D", 180)
    # 3 frames ahead of the cut in the file; D, now beside it, was 63 away
    assert placed(tmp_path, spine, 240, lambda m: m.reorder_clips(["C"], "end"))[0] == 117
    assert placed(tmp_path, spine, 240, lambda m: m.trim_clip("A", trim_end="-1s"))[0] == 87


def test_a_fade_out_stays_at_the_end(tmp_path):
    spine = clip("A", 0) + clip("B", 60) + dissolve(100, 20)
    assert placed(tmp_path, spine, 120, lambda m: m.reorder_clips(["B"], "start")) == (100, 120)
    assert placed(tmp_path, spine, 120, lambda m: m.trim_clip("A", trim_end="-1s")) == (70, 90)


def test_the_end_after_a_transition_is_where_the_last_clip_ends(tmp_path):
    spine = clip("A", 0) + dissolve(45, 30)  # written past the end
    assert placed(tmp_path, spine, 60, lambda m: m.insert_clip(asset_id="s", position="end", duration="1s"))[1] == 90


def test_a_transition_with_no_position_is_centred(tmp_path):
    bare = f'<transition name="Cross Dissolve" duration="{t(11)}"/>'
    spine = clip("A", 0) + clip("B", 60) + bare + clip("C", 120)
    assert placed(tmp_path, spine, 180, lambda m: m.trim_clip("A", trim_end="-1s"))[0] == 85


def test_a_transition_written_off_its_cut_goes_back_to_it(tmp_path):
    spine = clip("A", 0) + clip("B", 60) + dissolve(20) + clip("C", 120)
    assert placed(tmp_path, spine, 180, lambda m: m.trim_clip("A", trim_end="-1s"))[0] == 85


@pytest.mark.parametrize("change", [lambda m: m.delete_clip(["B"]), lambda m: m.reorder_clips(["B"], "end")])
def test_two_transitions_left_on_one_cut_become_one(tmp_path, change):
    spine = clip("A", 0) + dissolve(55) + clip("B", 60) + dissolve(114, 12) + clip("C", 120)
    path = write(tmp_path / "in.fcpxml", spine, 180)
    modifier = FCPXMLModifier(str(path))
    change(modifier)
    left = modifier._get_spine().findall("transition")
    assert [(frames(x.get("offset")), frames(x.get("duration"))) for x in left] == [(55, 10)]


@pytest.mark.parametrize("second", [55, 58])
def test_two_transitions_an_earlier_version_left_on_one_cut(tmp_path, second):
    """The one kept stays where it was, not at the other one's start."""
    spine = clip("A", 0) + clip("B", 60) + dissolve(115) + dissolve(second + 60) + clip("C", 120)
    path = write(tmp_path / "in.fcpxml", spine, 180)
    modifier = FCPXMLModifier(str(path))
    modifier.trim_clip("A", trim_end="-1s")
    assert [frames(x.get("offset")) for x in modifier._get_spine().findall("transition")] == [85]


def test_a_fade_that_ends_up_inside_keeps_to_its_clip(tmp_path):
    fade_in = dissolve(0) + clip("A", 0) + clip("B", 60)
    assert placed(tmp_path, fade_in, 120, lambda m: m.reorder_clips(["B"], "start"))[0] == 60
    fade_out = clip("A", 0) + clip("B", 60) + dissolve(110)
    assert placed(tmp_path, fade_out, 120, lambda m: m.reorder_clips(["A"], "end"))[0] == 50


def test_a_transition_longer_than_what_is_left_of_its_clip(tmp_path):
    cut = clip("A", 0) + dissolve(55) + clip("B", 60)
    assert placed(tmp_path, cut, 120, lambda m: m.trim_clip("A", trim_end="-57/30s"))[0] == 0
    path = write(tmp_path / "fade.fcpxml", clip("A", 0) + dissolve(40, 20), 60)
    modifier = FCPXMLModifier(str(path))
    modifier.trim_clip("A", trim_end="-55/30s")
    transition = modifier._get_spine().find("transition")
    assert (frames(transition.get("offset")), frames(transition.get("duration"))) == (0, 5)


def test_a_connected_storyline_keeps_its_transitions(tmp_path):
    inner = (f'<spine lane="1" offset="{t(HOUR)}">' + ITEMS["clip"](0) + dissolve(57) + ITEMS["clip"](60) + "</spine>")
    modifier = FCPXMLModifier(str(write(tmp_path / "in.fcpxml", clip("A", 0, 0, inner) + clip("B", 60), 120)))
    connected = modifier.root.find(".//spine[@lane]")
    modifier._recalculate_offsets(connected)
    assert frames(connected.find("transition").get("offset")) == 57
