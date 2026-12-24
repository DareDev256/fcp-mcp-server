"""The cuts a spine roll must not damage: split edits, clips whose clock starts
at 0, rate-conformed clips, synced sound, and cuts a few frames apart.

24 fps, times in frames. A is at 0, B at 100, C at 200, unless a test says so.
"""

import random
import xml.etree.ElementTree as ET
from fractions import Fraction

import pytest

from fcpxml.dtd import validate_against_dtd
from fcpxml.rational import parse_seconds
from fcpxml.writer import FCPXMLModifier

RESOURCES = '''
<format id="r1" frameDuration="1/24s" width="1920" height="1080"/>
<format id="r2" name="FFVideoFormatRateUndefined"/>
<asset id="a" name="src" start="0s" duration="100s" hasVideo="1" hasAudio="1" format="r1">
  <media-rep kind="original-media" src="file:///t.mov"/></asset>
<asset id="still" name="still" start="0s" duration="0s" hasVideo="1" format="r2">
  <media-rep kind="original-media" src="file:///s.png"/></asset>
<effect id="t" name="Basic Title" uid=".../Titles.localized/Basic.moti"/>
<media id="m" name="Angles"><multicam format="r1"><mc-angle name="1" angleID="x"/></multicam></media>'''


def f(frames) -> str:
    return f"{frames}/24s"


def frames(value) -> Fraction:
    return parse_seconds(value) * 24


def clip(name, offset, start, duration, attrs="", inside="", tag="asset-clip", ref="a"):
    ref = f'ref="{ref}"' if ref else ""
    start = "" if start is None else f'start="{f(start)}"'
    return (f'<{tag} {ref} name="{name}" offset="{f(offset)}" {start} '
            f'duration="{f(duration)}" {attrs}>{inside}</{tag}>')


def snap(tmp_path, spine, beats, max_shift=6):
    path = tmp_path / "cut.fcpxml"
    path.write_text(
        '<?xml version="1.0" encoding="UTF-8"?><!DOCTYPE fcpxml><fcpxml version="1.13">'
        f'<resources>{RESOURCES}</resources><library><event name="e"><project name="p">'
        f'<sequence format="r1"><spine>{"".join(spine)}</spine></sequence>'
        '</project></event></library></fcpxml>')
    modifier = FCPXMLModifier(str(path))
    report = modifier.snap_spine_cuts([Fraction(b, 24) for b in beats], max_shift)
    return modifier, report, list(modifier._get_spine())


def sound(item):
    """The timeline frames an item's sound plays over."""
    start = frames(item.get("start", "0s"))
    begins = frames(item.get("audioStart")) if item.get("audioStart") else start
    length = frames(item.get("audioDuration") or item.get("duration"))
    at = frames(item.get("offset")) + begins - start
    return at, at + length


def on_timeline(host, child):
    attr = "start" if child.tag in ("marker", "keyword") else "offset"
    return frames(host.get("offset")) + frames(child.get(attr)) - frames(host.get("start", "0s"))


SPLIT = 'audioStart="{}" audioDuration="{}"'


class TestSplitEdits:
    """Sound and picture roll together, so what overlapped still does."""

    @pytest.mark.parametrize("beat", [97, 103])
    @pytest.mark.parametrize("a,b", [
        (SPLIT.format(f(240), f(100)), ""),                               # written out, but straight
        ("", SPLIT.format(f(710), f(110))),                               # B's sound leads by 10
        (SPLIT.format(f(240), f(110)), ""),                               # A's sound lags by 10
        (SPLIT.format(f(240), f(106)), SPLIT.format(f(726), f(94))),      # the sound cuts 6 later
    ])
    def test_the_sound_at_the_cut_keeps_its_overlap(self, tmp_path, a, b, beat):
        spine = [clip("A", 0, 240, 100, a), clip("B", 100, 720, 100, b)]
        before = [sound(ET.fromstring(s)) for s in spine]
        _, report, (out, inc) = snap(tmp_path, spine, [beat])
        assert [m["shift_frames"] for m in report["moved"]] == [beat - 100]
        assert sound(out) == (before[0][0], before[0][1] + beat - 100)
        assert sound(inc) == (before[1][0] + beat - 100, before[1][1])

    def test_sound_with_no_media_left_is_not_rolled(self, tmp_path):
        # A's picture has 20 frames to spare; its sound already uses the last one
        spine = [clip("A", 0, 2280, 100, SPLIT.format(f(2280), f(120))), clip("B", 100, 720, 100)]
        _, report, items = snap(tmp_path, spine, [103])
        assert report["skipped"][0]["reason"] == "A has no sound past its out point"
        assert items[1].get("offset") == f(100)

    def test_sound_with_no_media_before_it_is_not_rolled(self, tmp_path):
        # B's picture has 10 frames before its in point; its sound already starts on the first one
        spine = [clip("A", 0, 240, 100), clip("B", 100, 10, 100, SPLIT.format(f(0), f(110)))]
        _, report, items = snap(tmp_path, spine, [97])
        assert report["skipped"][0]["reason"] == "B has no sound before its in point"
        assert items[1].get("offset") == f(100)

    def test_sound_is_never_rolled_away(self, tmp_path):
        # A plays only its last 2 frames of sound
        spine = [clip("A", 0, 240, 100, SPLIT.format(f(338), f(2))), clip("B", 100, 720, 100)]
        _, report, items = snap(tmp_path, spine, [97])
        assert report["skipped"][0]["reason"] == "would leave the sound of A under one frame"
        assert items[0].get("audioDuration") == f(2)

    def test_sound_may_not_reach_past_the_clip_it_overlaps(self, tmp_path):
        # B's sound leads by 6; A is 8 long and would shrink to 5
        spine = [clip("Z", 0, 0, 92), clip("A", 92, 240, 8), clip("B", 100, 720, 100, SPLIT.format(f(714), f(106)))]
        _, report, items = snap(tmp_path, spine, [97])
        assert report["skipped"][0]["reason"] == "the sound of B would run past A"
        assert items[2].get("offset") == f(100)


class TestClocksThatStartAtZero:

    @pytest.mark.parametrize("item", [
        dict(tag="gap", ref=None, start=None),
        dict(tag="title", ref="t", start=0),
        dict(tag="video", ref="still", start=1),
    ])
    def test_growing_to_the_left_never_writes_a_negative_time(self, tmp_path, item):
        begins = item["start"] or 0
        inside = (clip("T", begins + 10, 0, 20, 'lane="1"', tag="title", ref="t")
                  + f'<marker start="{f(begins + 30)}" duration="1/24s" value="m"/>'
                  + f'<keyword start="{f(begins + 40)}" duration="{f(5)}" value="k"/>')
        spine = [clip("A", 0, 240, 100), clip("B", 100, duration=100, inside=inside, **item)]
        modifier, report, (_, b) = snap(tmp_path, spine, [97])
        assert [m["shift_frames"] for m in report["moved"]] == [-3]
        assert "-" not in "".join(e.get(k, "") for e in modifier.root.iter()
                                  for k in ("start", "offset", "duration"))
        assert (frames(b.get("offset")), frames(b.get("duration"))) == (97, 103)
        assert [on_timeline(b, c) for c in b] == [110, 130, 140]

    def test_an_animated_title_is_left_alone(self, tmp_path):
        moving = ('<param name="Opacity" key="1"><keyframeAnimation><keyframe time="0s" value="0"/>'
                  '<keyframe time="1s" value="1"/></keyframeAnimation></param>')
        spine = [clip("A", 0, 240, 100), clip("B", 100, 0, 100, inside=moving, tag="title", ref="t")]
        _, report, items = snap(tmp_path, spine, [97])
        assert report["skipped"][0]["reason"] == "B is animated and has no time before its in point"
        assert items[1].get("start") == f(0)


class TestClipsWhoseClockIsNotTheTimelines:

    @pytest.mark.parametrize("beat", [97, 103])
    def test_a_conformed_clip_keeps_its_in_point(self, tmp_path, beat):
        spine = [clip("A", 0, 240, 100), clip("B", 100, 720, 100, inside='<conform-rate srcFrameRate="25"/>')]
        _, report, items = snap(tmp_path, spine, [beat])
        assert report["skipped"][0]["reason"] == "B is rate-conformed"
        assert items[1].get("start") == f(720)

    def test_a_conform_that_changes_no_time_still_rolls(self, tmp_path):
        spine = [clip("A", 0, 240, 100),
                 clip("B", 100, 720, 100, inside='<conform-rate scaleEnabled="0" srcFrameRate="25"/>')]
        _, report, _ = snap(tmp_path, spine, [103])
        assert len(report["moved"]) == 1

    def test_a_retime_inside_a_clip_shows_the_same_frames(self, tmp_path):
        # Trimming the wrapper does not move what is inside it, so this one is safe to roll.
        inner = (f'<video ref="a" offset="0s" start="0s" duration="{f(200)}"><timeMap><timept time="0s" value="0s"/>'
                 '<timept time="10s" value="20s"/></timeMap></video>')
        spine = [clip("A", 0, 240, 100), clip("B", 100, 0, 100, inside=inner, tag="clip", ref=None)]
        _, report, (_, b) = snap(tmp_path, spine, [103])
        assert len(report["moved"]) == 1
        assert frames(b.get("start")) - frames(b.get("offset")) == -100
        assert ET.tostring(b[0]) == ET.tostring(ET.fromstring(inner))


def test_an_in_point_between_two_sequence_frames_is_kept_exactly(tmp_path):
    # 48 fps media: an in point on a half frame of the timeline
    spine = [clip("A", 0, 240, 100), clip("B", 100, 720, 100).replace(f(720), "1441/48s")]
    _, _, (_, b) = snap(tmp_path, spine, [103])
    assert parse_seconds(b.get("start")) == Fraction(1441 + 6, 48)


@pytest.mark.parametrize("tag,child", [("sync-clip", "asset-clip"), ("clip", "audio")])
def test_a_clip_keeps_its_own_synced_sound(tmp_path, tag, child):
    inside = (clip("cam", 0, 720, 100, tag="video") + clip("boom", 0, 720, 100, 'lane="-1"', tag=child))
    spine = [clip("A", 0, 240, 100), clip("B", 100, 0, 100, inside=inside, tag=tag, ref=None)]
    _, report, (a, b) = snap(tmp_path, spine, [103])
    assert len(report["moved"]) == 1
    assert len(a) == 0
    assert [c.get("name") for c in b] == ["cam", "boom"]


def test_beats_on_a_multicam_clip_are_heard(tmp_path):
    beat = f'<marker start="{f(3)}" duration="1/24s" value="beat"/>'
    spine = [clip("A", 0, 240, 100), clip("B", 100, 0, 100, inside=beat, tag="mc-clip", ref="m")]
    modifier, _, _ = snap(tmp_path, spine, [])
    assert modifier.timeline_marker_seconds() == [Fraction(103, 24)]


def test_a_cut_after_an_opening_title_is_reported_where_it_is(tmp_path):
    beat = f'<marker start="{f(723)}" duration="1/24s" value="beat"/>'
    spine = [clip("T", 0, 86400, 100, tag="title", ref="t"), clip("B", 100, 720, 100, inside=beat)]
    modifier, _, _ = snap(tmp_path, spine, [])
    moved = modifier.snap_spine_cuts(modifier.timeline_marker_seconds())["moved"]
    assert [(m["at_seconds"], m["to_seconds"]) for m in moved] == [(100 / 24, 103 / 24)]


def test_two_cuts_never_meet_on_one_beat(tmp_path):
    spine = [clip("A", 0, 240, 100), clip("B", 100, 720, 4), clip("C", 104, 960, 100)]
    _, report, items = snap(tmp_path, spine, [102])
    assert [frames(i.get("offset")) for i in items] == [0, 102, 104]
    assert report["skipped"][0]["reason"] == "would leave B under one frame"


def test_many_close_cuts_keep_every_frame_and_every_attachment(tmp_path):
    """Random cuts 1 to 12 frames apart, all moved by one call."""
    moved = 0
    for seed in range(150):
        rng = random.Random(seed)
        spine, at, hung = [], 0, {}
        for i in range(rng.randint(3, 9)):
            length, kind = rng.randint(1, 12), rng.choice(["asset-clip"] * 4 + ["gap", "title", "video"])
            begins = rng.randint(0, 3) if kind != "asset-clip" else rng.randint(20, 900)
            t, m = rng.randrange(length), rng.randrange(length)
            hung[f"T{i}"], hung[f"M{i}"] = at + t, at + m
            inside = (clip(f"T{i}", begins + t, 0, 5, 'lane="1"', tag="title", ref="t")
                      + f'<marker start="{f(begins + m)}" duration="1/24s" value="M{i}"/>')
            split = ""
            if kind == "asset-clip" and rng.random() < 0.4:
                lead, lag = rng.randint(0, 3), rng.randint(0, 3)
                split = SPLIT.format(f(begins - lead), f(length + lead + lag))
            ref = {"gap": None, "title": "t", "video": "still"}.get(kind, "a")
            spine.append(clip(f"c{i}", at, begins, length, split, inside, kind, ref))
            at += length
        was = {e.get("name"): e for e in map(ET.fromstring, spine)}
        beats = sorted(rng.sample(range(at), min(at, 5)))
        modifier, report, items = snap(tmp_path, spine, beats)
        moved += len(report["moved"])

        assert sum(len(report[k]) for k in ("moved", "already_aligned", "out_of_range", "skipped")) \
            == report["considered"] == len(items) - 1, seed
        end = Fraction(0)
        for item in items:
            assert frames(item.get("offset")) == end, seed
            assert frames(item.get("duration")) >= 1, seed
            assert frames(item.get("start", "0s")) >= 0, seed
            end += frames(item.get("duration"))
            old = was[item.get("name")]
            if item.tag == "asset-clip":  # the same source frame at the same moment
                assert (frames(item.get("start")) - frames(item.get("offset"))
                        == frames(old.get("start")) - frames(old.get("offset"))), seed
        assert end == at, seed
        for (left, right) in zip(items, items[1:]):  # overlap (+) or hole (-) in the sound at the cut
            a, b = was[left.get("name")], was[right.get("name")]
            assert sound(left)[1] - sound(right)[0] == sound(a)[1] - sound(b)[0], seed
        now = {c.get("name") or c.get("value"): on_timeline(host, c) for host in items for c in host}
        assert now == hung, seed
        if seed < 5:
            out = tmp_path / "out.fcpxml"
            modifier.save(str(out))
            valid, why = validate_against_dtd(str(out))
            assert valid is not False, (seed, why)  # None: no Final Cut or no xmllint here
    assert moved > 200
