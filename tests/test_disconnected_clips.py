"""Clips disconnected from the storyline (Final Cut Pro 13, FCPXML 1.15).

Final Cut keeps such a clip at its place in time while the storyline under it is edited. In the file it
still hangs from a storyline clip, with ``flags="1"``, so every edit that moves, cuts or deletes that clip has
to hang it somewhere else to leave it where it was.
"""
import asyncio
import random
import xml.etree.ElementTree as ET
from collections import Counter
from fractions import Fraction

import pytest

import server
from fcpxml.dtd import validate_against_dtd
from fcpxml.parser import FCPXMLParser
from fcpxml.writer import FCPXMLModifier

HOUR = 108000  # frames at 30 fps


def t(frames):
    return f"{frames * 100}/3000s"


def frames(value):
    return Fraction((value or "0s").rstrip("s")) * 30


def hung(name, at, length=20, lane=1, held=True, tag="asset-clip"):
    flags = ' flags="1"' if held else ""
    if tag == "spine":
        return (f'<spine lane="{lane}" offset="{t(at)}"{flags}><asset-clip ref="s" name="{name}" offset="0s" '
                f'duration="{t(length)}"/></spine>')
    return f'<asset-clip ref="s" name="{name}" lane="{lane}" offset="{t(at)}" duration="{t(length)}"{flags}/>'


def host(name, offset, start, length, inside=""):
    return (f'<asset-clip ref="a" name="{name}" offset="{t(offset)}" start="{t(HOUR + start)}" '
            f'duration="{t(length)}" format="r1">{inside}</asset-clip>')


def document(spine, length):
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE fcpxml>\n<fcpxml version="1.15"><resources>'
        '<format id="r1" frameDuration="100/3000s" width="1280" height="720"/>'
        '<asset id="a" name="talk" start="3600s" duration="60s" hasVideo="1" hasAudio="1" format="r1" '
        'audioSources="1" audioChannels="1" audioRate="48000"><media-rep kind="original-media" src="file:///talk.mov"/>'
        '</asset><asset id="s" name="screen" start="0s" duration="60s" hasVideo="1" format="r1">'
        '<media-rep kind="original-media" src="file:///screen.mov"/></asset></resources><library><event name="e">'
        f'<project name="p"><sequence format="r1" duration="{t(length)}" tcStart="0s" tcFormat="NDF"><spine>{spine}'
        '</spine></sequence></project></event></library></fcpxml>')


@pytest.fixture
def cut(tmp_path):
    """A, B, C of 90 frames each. Over B: "held" at 100 (disconnected) and "tied" at 110 (connected).
    A disconnected storyline over C at 190."""
    path = tmp_path / "in.fcpxml"
    path.write_text(document(
        host("A", 0, 0, 90)
        + host("B", 90, 150, 90, hung("held", HOUR + 160) + hung("tied", HOUR + 170, lane=2, held=False))
        + host("C", 180, 300, 90, hung("story", HOUR + 310, tag="spine")), 270))
    return path


def spine_of(path):
    return ET.parse(path).getroot().find(".//project/sequence/spine")


def places(path):
    """{name: [timeline frame, ...]} of everything hanging from the storyline."""
    found = {}
    for item in spine_of(path):
        for child in item:
            if child.get("lane"):
                name = child.get("name") or child.find("*").get("name")
                at = frames(item.get("offset")) - frames(item.get("start")) + frames(child.get("offset"))
                found.setdefault(name, []).append(at)
    return found


def run(tool, action, path, **args):
    out = path.parent / f"{action}-out.fcpxml"
    reply = asyncio.run(server.call_tool(tool, {"action": action, "args": {
        "filepath": str(path), "output_path": str(out), **args}}))[0].text
    assert out.exists(), reply
    valid, detail = validate_against_dtd(str(out))
    assert valid is not False, detail
    assert "_held" not in out.read_text()
    return out, reply


@pytest.mark.parametrize("tool,action,args,tied", [
    ("edit", "trim_clip", {"clip_id": "A", "trim_end": "-1s"}, 80),
    ("edit", "delete_clips", {"clip_ids": ["A"]}, 20),
    ("edit", "insert_clip", {"asset_id": "s", "position": "start", "duration": "1s"}, 140),
    ("edit", "reorder_clips", {"clip_ids": ["C"], "target_position": "start"}, 200),
    ("edit", "change_speed", {"clip_id": "A", "speed": 2.0}, None),
])
def test_an_edit_before_it_leaves_it_in_place(cut, tool, action, args, tied):
    out, reply = run(tool, action, cut, **args)
    assert places(out)["held"] == [100]
    assert places(out)["story"] == [190]
    if tied is not None:  # an ordinary connected clip still travels with its host
        assert places(out)["tied"] == [tied]


def test_deleting_the_clip_it_hangs_from_keeps_it(cut):
    out, reply = run("edit", "delete_clips", cut, clip_ids=["B"])
    assert places(out) == {"held": [100], "story": [190]}
    assert "1 disconnected clip" in reply or "2 disconnected clips" in reply


def test_the_reply_names_what_was_kept(cut):
    _, reply = run("edit", "trim_clip", cut, clip_id="A", trim_end="-1s")
    assert "2 disconnected clips" in reply and "'held'" in reply


def test_an_edit_that_moves_nothing_says_nothing(cut):
    out, reply = run("mark", "add_marker", cut, timecode="1s", name="x")
    assert places(out)["held"] == [100]
    assert "disconnected" not in reply


def test_a_file_without_any_is_not_touched(tmp_path):
    path = tmp_path / "plain.fcpxml"
    path.write_text(document(host("A", 0, 0, 90) + host("B", 90, 150, 90, hung("tied", HOUR + 160, held=False)), 180))
    out, reply = run("edit", "trim_clip", path, clip_id="A", trim_end="-1s")
    assert places(out) == {"tied": [70]}
    assert "disconnected" not in reply


@pytest.mark.parametrize("held", [True, False])
def test_splitting_the_host_keeps_one_of_each(cut, held):
    out, _ = run("edit", "split_clip", cut, clip_id="B", split_points=["5/30s", "1s"])
    assert places(out) == {"held": [100], "tied": [110], "story": [190]}


def test_cutting_silence_from_the_host(cut):
    """20 frames go from B before both, so the connected clip comes 5 earlier and the disconnected one stays."""
    modifier = FCPXMLModifier(str(cut))
    from fcpxml.models import TimeValue
    modifier.cut_clip_ranges(modifier._get_spine()[1], [(TimeValue(2, 30), TimeValue(7, 30))])
    out = cut.parent / "silence.fcpxml"
    modifier.save(str(out))
    assert places(out) == {"held": [100], "tied": [105], "story": [190]}


def test_a_connected_clip_whose_anchor_is_cut_out_goes_to_the_join(cut):
    modifier = FCPXMLModifier(str(cut))
    from fcpxml.models import TimeValue
    modifier.cut_clip_ranges(modifier._get_spine()[1], [(TimeValue(15, 30), TimeValue(30, 30))])
    out = cut.parent / "join.fcpxml"
    modifier.save(str(out))
    assert places(out) == {"held": [100], "tied": [105], "story": [190]}


def test_saving_twice_is_the_same_as_once(cut):
    modifier = FCPXMLModifier(str(cut))
    modifier.trim_clip("A", trim_end="-1s")
    one, two = cut.parent / "one.fcpxml", cut.parent / "two.fcpxml"
    modifier.save(str(one))
    modifier.save(str(two))
    assert one.read_text() == two.read_text()


def test_into_a_compound_clip_it_goes_along(cut):
    out, _ = run("generate", "create_compound_clip", cut, clip_ids=["B", "C"], name="group")
    names = Counter(e.get("name") for e in ET.parse(out).getroot().iter("asset-clip"))
    assert names["held"] == 1


def test_the_list_says_which_are_disconnected(cut):
    reply = asyncio.run(server.call_tool("inspect", {"action": "list_connected_clips", "args": {
        "filepath": str(cut)}}))[0].text
    row = {line.split("|")[2].strip(): line for line in reply.splitlines() if line.startswith("| ") and "asset" in line}
    assert "disconnected" in row["held"] and "disconnected" in row["story"]
    assert "disconnected" not in row["tied"]
    held = {c.name: c.disconnected for c in FCPXMLParser().parse_file(str(cut)).timelines[0].connected_clips}
    assert held == {"held": True, "tied": False, "story": True}


def test_resolve_gets_no_attribute_its_version_lacks(cut):
    out, _ = run("deliver", "export_resolve_xml", cut, confirm_unreviewed=True)
    assert "flags=" not in out.read_text()


def test_random_edits_never_move_or_copy_one(tmp_path):
    rng = random.Random(49)
    moved = 0
    for case in range(120):
        hosts, at, want = [], 0, {}
        for i in range(rng.randint(3, 6)):
            length, inside = rng.randint(20, 90), ""
            if rng.random() < .6:
                where = rng.randint(0, length - 1)
                inside = hung(f"h{i}", HOUR + 100 * i + where, rng.randint(5, 40))
                want[f"h{i}"] = [at + where]
            hosts.append(host(f"c{i}", at, 100 * i, length, inside))
            at += length
        path = tmp_path / "r.fcpxml"
        path.write_text(document("".join(hosts), at))
        modifier = FCPXMLModifier(str(path))
        for _ in range(rng.randint(1, 3)):
            name = rng.choice([e.get("name") for e in modifier._get_spine() if e.get("name", "").startswith("c")])
            edit = rng.choice(["trim", "delete", "reorder", "split"])
            if len(modifier._get_spine()) < 3:
                break
            if edit == "trim":
                modifier.trim_clip(name, trim_end="-3/30s")
            elif edit == "delete":
                modifier.delete_clip([name])
            elif edit == "reorder":
                modifier.reorder_clips([name], rng.choice(["start", "end"]))
            else:
                modifier.split_clip(name, ["7/30s"])
                break
        out = tmp_path / "o.fcpxml"
        modifier.save(str(out))
        assert places(out) == want, case
        moved += bool(want)
    assert moved > 80


# The storyline Final Cut 13.0.1 exported for a clip held before the start and one held past the end: each hangs
# from a gap flagged 2, after the storyline's own items and at its own offset.
PLACEHOLDERS = (
    '<gap name="Gap" offset="-1/6s" flags="2" duration="2000/3000s">'
    '<asset-clip ref="s" lane="1" offset="0s" flags="1" name="early" duration="2000/3000s"/></gap>'
    '<gap name="Gap" offset="22/3s" flags="2" duration="1s">'
    '<asset-clip ref="s" lane="1" offset="0s" flags="1" name="late" duration="1s"/></gap>')


@pytest.fixture
def exported(tmp_path):
    path = tmp_path / "exported.fcpxml"
    path.write_text(document(host("A", 0, 0, 90) + host("B", 90, 150, 90) + PLACEHOLDERS, 250))
    return path


def test_final_cuts_placeholder_gaps_are_read_where_they_play(exported):
    timeline = FCPXMLParser().parse_file(str(exported)).timelines[0]
    assert {c.name: c.timeline_start.frames for c in timeline.connected_clips} == {"early": -5, "late": 220}
    assert sum(c.duration.frames for c in timeline.clips) == 180
    assert not getattr(timeline, "gaps", [])


def test_editing_a_file_with_placeholder_gaps(exported):
    out, reply = run("edit", "trim_clip", exported, clip_id="A", trim_end="-1s")
    assert places(out) == {"early": [-5], "late": [220]}
    assert [item.get("name") for item in spine_of(out)] == ["A", "B"]


def test_a_change_list_does_not_count_placeholder_gaps(exported, tmp_path):
    from fcpxml import changes
    plain = tmp_path / "plain.fcpxml"
    FCPXMLModifier(str(exported)).save(str(plain))
    text = changes.render(changes.compare(str(plain), str(exported)))
    assert "moved" not in text and "Gap" not in text


def test_an_ordinary_gap_keeps_its_time(tmp_path):
    path = tmp_path / "gap.fcpxml"
    path.write_text(document(
        host("A", 0, 0, 90) + f'<gap name="Gap" offset="{t(90)}" start="3600s" duration="{t(30)}">'
        + hung("over gap", HOUR + 5) + "</gap>" + host("B", 120, 150, 90), 210))
    out, _ = run("edit", "trim_clip", path, clip_id="A", trim_end="-1s")
    assert places(out) == {"over gap": [95]}
    assert [item.tag for item in spine_of(out)] == ["asset-clip", "gap", "asset-clip"]


def test_deleting_everything_under_it_leaves_it_on_a_gap(tmp_path):
    path = tmp_path / "one.fcpxml"
    path.write_text(document(host("A", 0, 0, 90, hung("held", HOUR + 30)), 90))
    out, _ = run("edit", "delete_clips", path, clip_ids=["A"])
    assert places(out) == {"held": [30]}


def test_synced_sound_stays_in_every_piece_of_a_synchronized_clip(tmp_path):
    path = tmp_path / "sync.fcpxml"
    path.write_text(document(
        f'<sync-clip name="S" offset="0s" start="0s" duration="{t(90)}" format="r1">'
        f'<asset-clip ref="s" name="picture" offset="0s" duration="{t(90)}"/>'
        f'<asset-clip ref="s" name="boom" lane="-1" offset="0s" duration="{t(90)}"/></sync-clip>', 90))
    modifier = FCPXMLModifier(str(path))
    from fcpxml.models import TimeValue
    modifier.cut_clip_ranges(modifier._get_spine()[0], [(TimeValue(1, 1), TimeValue(2, 1))])
    names = [[child.get("name") for child in piece] for piece in modifier._get_spine()]
    assert names == [["picture", "boom"], ["picture", "boom"]]


def test_a_clip_with_no_written_start_splits_right(tmp_path):
    path = tmp_path / "bare.fcpxml"
    path.write_text(document(
        f'<asset-clip ref="s" name="A" offset="0s" duration="{t(90)}">'
        + hung("held", 10) + hung("tied", 40, lane=2, held=False) + "</asset-clip>", 90))
    out, _ = run("edit", "split_clip", path, clip_id="A", split_points=["1s"])
    assert places(out) == {"held": [10], "tied": [40]}


def test_an_early_connected_clip_stays_with_the_first_piece(tmp_path):
    path = tmp_path / "early.fcpxml"
    path.write_text(document(host("A", 0, 60, 90, hung("early", HOUR + 55, held=False)
                                  + hung("late", HOUR + 160, lane=2, held=False)), 90))
    out, _ = run("edit", "split_clip", path, clip_id="A", split_points=["1s", "2s"])
    assert places(out) == {"early": [-5], "late": [100]}


def test_a_clip_whose_asset_starts_at_an_hour_and_writes_no_start_splits_right(tmp_path):
    path = tmp_path / "bare_hour.fcpxml"
    path.write_text(document(
        f'<asset-clip ref="a" name="A" offset="0s" duration="{t(90)}">'
        + hung("held", 40) + hung("tied", 45, lane=2, held=False) + "</asset-clip>", 90))
    out, _ = run("edit", "split_clip", path, clip_id="A", split_points=["1s"])
    assert places(out) == {"held": [40], "tied": [45]}


def test_on_a_cut_it_hangs_from_the_clip_that_starts_there(tmp_path):
    path = tmp_path / "edge.fcpxml"
    path.write_text(document(
        host("A", 0, 0, 30) + host("B", 30, 150, 60, hung("held", HOUR + 180)) + host("C", 90, 300, 90), 180))
    out, _ = run("edit", "delete_clips", path, clip_ids=["A"])  # C now starts at 60, where it is held
    assert places(out) == {"held": [60]}
    assert [[child.get("name") for child in item] for item in spine_of(out)] == [[], ["held"]]


def test_a_storyline_of_nothing_but_placeholders_is_left_as_it_is(tmp_path):
    path = tmp_path / "only.fcpxml"
    path.write_text(document(PLACEHOLDERS, 250))
    out = tmp_path / "only-out.fcpxml"
    FCPXMLModifier(str(path)).save(str(out))
    assert places(out) == {"early": [-5], "late": [220]}


def test_one_held_over_a_synchronized_clip_is_not_its_synced_sound(tmp_path):
    path = tmp_path / "sync_held.fcpxml"
    path.write_text(document(
        f'<sync-clip name="S" offset="0s" start="0s" duration="{t(90)}" format="r1">'
        f'<asset-clip ref="s" name="picture" offset="0s" duration="{t(90)}"/>'
        f'<asset-clip ref="s" name="boom" lane="-1" offset="0s" duration="{t(90)}"/>'
        + hung("held", 40) + "</sync-clip>", 90))
    modifier = FCPXMLModifier(str(path))
    from fcpxml.models import TimeValue
    modifier.cut_clip_ranges(modifier._get_spine()[0], [(TimeValue(1, 2), TimeValue(1, 1))])
    names = [[child.get("name") for child in piece] for piece in modifier._get_spine()]
    assert names == [["picture", "boom"], ["picture", "boom", "held"]]


def test_resolve_gets_no_placeholder_gap(exported):
    out, _ = run("deliver", "export_resolve_xml", exported, confirm_unreviewed=True)
    assert [item.get("name") for item in spine_of(out)] == ["A", "B"]


@pytest.mark.parametrize("origin,at,length", [(0, -150, 60), (0, -10, 40), (HOUR, HOUR + 30, 20)])
def test_the_gap_that_takes_over_an_emptied_storyline_has_a_length(tmp_path, origin, at, length):
    path = tmp_path / "emptied.fcpxml"
    text = document(host("A", origin, 0, 90, hung("held", HOUR + at - origin, length)), 90)
    path.write_text(text.replace('tcStart="0s"', f'tcStart="{t(origin)}"'))
    out, _ = run("edit", "delete_clips", path, clip_ids=["A"])
    assert places(out) == {"held": [at]}
    gap, = spine_of(out)
    assert frames(gap.get("offset")) == origin and 0 < frames(gap.get("duration")) <= length + 30


def test_over_an_audition_it_hangs_from_the_pick(tmp_path):
    path = tmp_path / "audition.fcpxml"
    picks = "".join(f'<asset-clip ref="s" name="{n}" start="1s" duration="{t(90)}"/>' for n in ("pick", "other"))
    path.write_text(document(
        host("A", 0, 0, 90) + f'<audition offset="{t(90)}">{picks}</audition>' + PLACEHOLDERS, 250))
    out, _ = run("edit", "trim_clip", path, clip_id="A", trim_end="-1s")
    audition = spine_of(out)[1]
    assert [child.get("name") for child in audition] == ["pick", "other"]
    late = audition[0][0]
    assert late.get("name") == "late"
    assert frames(audition.get("offset")) - 30 + frames(late.get("offset")) == 220


def test_storyline_clips_that_write_no_offset(tmp_path):
    import re
    path = tmp_path / "no_offset.fcpxml"
    path.write_text(re.sub(r'(<asset-clip ref="a" name="\w+") offset="[^"]*"', r"\1", document(
        host("A", 0, 0, 90) + host("B", 90, 150, 90, hung("held", HOUR + 160)) + PLACEHOLDERS, 250)))
    timeline = FCPXMLParser().parse_file(str(path)).timelines[0]
    assert {c.name: c.timeline_start.frames for c in timeline.connected_clips} == {
        "early": -5, "held": 100, "late": 220}


def test_splitting_a_clip_of_no_length_does_not_crash(tmp_path):
    path = tmp_path / "empty.fcpxml"
    path.write_text(document(host("A", 0, 0, 0, hung("tied", HOUR, held=False)) + host("B", 0, 0, 90), 90))
    assert FCPXMLModifier(str(path)).split_clip("A", ["0s"]) == []
