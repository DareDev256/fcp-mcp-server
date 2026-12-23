"""``fcpxml.changes``: the shapes an independent review of 0.45's compare found
it silent or wrong about. Each document here is written by hand, and each
expected time is worked out in the test."""

from __future__ import annotations

import random
import re
import xml.etree.ElementTree as ET
from fractions import Fraction

import pytest

from fcpxml import changes
from fcpxml.media_clock import smpte_frames
from fcpxml.parser import FCPXMLParser
from tests.test_changes import diff, mirror, rich, t, without_words, write

F = Fraction


def doc(spine: str, *, seq: str = "", under: str = "", rate: str = "1/24s", asset_start: str = "3600s",
        asset_rate: str | None = None) -> str:
    return f"""<fcpxml version="1.13"><resources>
<format id="r1" frameDuration="{rate}" width="1920" height="1080"/>
<format id="r2" frameDuration="{asset_rate or rate}" width="1920" height="1080"/>
<effect id="e1" name="Basic" uid="T/B.moti"/>
<asset id="a1" name="A" start="{asset_start}" duration="100s" hasVideo="1" format="r2"><media-rep kind="original-media" src="file:///m/A.mov"/></asset>
<asset id="a2" name="B" start="{asset_start}" duration="100s" hasVideo="1" format="r2"><media-rep kind="original-media" src="file:///m/B.mov"/></asset>
<asset id="a3" name="C" start="{asset_start}" duration="100s" hasVideo="1" format="r2"><media-rep kind="original-media" src="file:///m/C.mov"/></asset>
</resources><library><event name="E"><project name="P"><sequence format="r1" {seq}>{under}<spine>{spine}</spine></sequence></project></event></library></fcpxml>"""


def clip(name="One", ref="a1", start="3610s", length="4s", inner="", more="") -> str:
    return f'<asset-clip name="{name}" ref="{ref}" start="{start}" duration="{length}" {more}>{inner}</asset-clip>'


def both_ways(tmp_path, a: str, b: str) -> dict:
    """The compare, with its mirror image checked on the way."""
    out, back = diff(tmp_path, a, b), diff(tmp_path, b, a)
    assert [without_words(c) for c in back["changes"]] == [mirror(c) for c in out["changes"]]
    assert back["not_compared"] == out["not_compared"] and back["identical"] == out["identical"]
    return out


def kinds(out: dict) -> list:
    return [(c["kind"], c["clip"], c["edge"]) for c in out["changes"]]


# -- 1. titles -----------------------------------------------------------------

def styled(runs: str, name="Lower") -> str:
    return doc(f'<title name="{name}" ref="e1" start="3600s" duration="2s"><text>{runs}</text>'
               '<text-style-def id="ts1"><text-style font="H" bold="1"/></text-style-def>'
               '<text-style-def id="ts2"><text-style font="H"/></text-style-def></title>')


PLAIN_TITLE = '<text-style ref="ts1">Ada</text-style><text-style ref="ts2"> Lovelace</text-style>'


@pytest.mark.parametrize("runs", [
    '<text-style ref="ts1">Ada Love</text-style><text-style ref="ts2">lace</text-style>',
    '<text-style ref="ts1">Ada</text-style><text-style ref="ts2"> Lovelace </text-style>',
    '<text-style ref="ts1">Ada</text-style> <text-style ref="ts2">Lovelace</text-style>',
    '<text-style ref="ts1">Ada<param name="p" value="1"/></text-style><text-style ref="ts2"> Lovelace</text-style>',
])
def test_a_moved_style_boundary_or_a_space_is_named(tmp_path, runs):
    out = both_ways(tmp_path, styled(PLAIN_TITLE), styled(runs))
    assert not out["identical"] and out["changes"] == []
    assert [n.endswith("(Lower)") and n.startswith("title") for n in out["not_compared"]] == [True]


def test_indenting_a_title_changes_nothing(tmp_path):
    root = ET.fromstring(styled(PLAIN_TITLE))
    ET.indent(root)
    assert both_ways(tmp_path, styled(PLAIN_TITLE), ET.tostring(root, encoding="unicode"))["identical"]


def test_a_line_break_in_a_title_is_said_in_words_that_differ(tmp_path):
    a = styled('<text-style ref="ts1">Ada Lovelace</text-style>')
    out = both_ways(tmp_path, a, a.replace("Ada Lovelace", "Ada\nLovelace"))
    assert [c["text"] for c in out["changes"]] == [
        'The text of "Lower" changed only in its spaces or line breaks: "Ada Lovelace".']


# -- 2. speed settings ---------------------------------------------------------

def mapped(points, attrs="", start="3610s", length="4s", interp="linear", more="", **kw) -> str:
    inner = "".join(f'<timept time="{t(a)}" value="{t(b)}" interp="{interp}" {more}/>' for a, b in points)
    return doc(clip("Zero", "a2") + clip(start=start, length=length, inner=f"<timeMap {attrs}>{inner}</timeMap>")
               + clip("Three", "a3"), **kw)


NONE = doc(clip("Zero", "a2") + clip() + clip("Three", "a3"))
FLOW = 'frameSampling="optical-flow-frc" preservesPitch="0"'


def test_a_normal_speed_map_is_not_nothing(tmp_path):
    for attrs in (FLOW, ""):
        out = both_ways(tmp_path, NONE, mapped([(3600, 3600), (3700, 3700)], attrs))
        assert out["changes"] == [] and out["not_compared"] == ["speed map settings (One)"]


def test_the_settings_of_a_new_speed_are_named_beside_it(tmp_path):
    fast = [(3600, 3590), (3650, 3690)]  # local 3610 plays 3610, at 200%
    out = both_ways(tmp_path, NONE, mapped(fast, FLOW, length="2s"))
    assert kinds(out) == [("retimed", "One", None)] and out["not_compared"] == ["speed map settings (One)"]
    # what Final Cut assumes when nothing is written is not a setting
    out = both_ways(tmp_path, NONE, mapped(fast, 'frameSampling="floor" preservesPitch="1"', length="2s"))
    assert kinds(out) == [("retimed", "One", None)] and out["not_compared"] == []
    out = both_ways(tmp_path, NONE, mapped(fast, length="2s", more='outTime="1s"'))
    assert out["not_compared"] == ["speed point settings (One)"]
    out = both_ways(tmp_path, mapped(fast, length="2s"), mapped(fast, length="2s", interp="smooth2"))
    assert out["changes"] == [] and out["not_compared"] == ["speed point settings (One)"]


# -- 3. auditions --------------------------------------------------------------

def audition(wrapper="", inner="") -> str:
    return doc(f'<audition {wrapper}>{clip(more=inner)}{clip("Alt", "a2")}</audition>')


def test_the_wrapper_of_an_audition_counts(tmp_path):
    out = both_ways(tmp_path, audition(), audition('enabled="0"'))
    assert [(c["kind"], c["text"]) for c in out["changes"]] == [("disabled", '"One" was turned off.')]
    out = both_ways(tmp_path, audition(), audition('name="Takes"'))
    assert out["changes"] == [] and out["not_compared"] == ["audition settings (One)"]
    # off either way, but not the same file
    for a, b in (("", 'enabled="0"'), ('enabled="0"', 'enabled="0"')):
        out = both_ways(tmp_path, audition('enabled="0"'), audition(a, b))
        assert out["changes"] == [] and out["not_compared"] == ["audition settings (One)"]


# -- 4. a missing offset -------------------------------------------------------

def test_a_missing_offset_is_placed_where_the_parser_places_it(tmp_path):
    k = clip("K", "a2", "3620s", "1s", more='lane="1" %s')
    story = f'<spine lane="2" %s>{clip("S", "a3", "3620s", "1s", more="")}</spine>'
    for offset in ("", 'offset="0s"', 'offset="3611s"'):
        path = write(tmp_path, "a.fcpxml", doc(clip(inner=k % offset + story % offset)))
        truth = {c.name: c.timeline_start.seconds for c in FCPXMLParser().parse_file(path).timelines[0].connected_clips}
        assert {i.name: float(i.at) for i in changes._Cut(path).items if i.lane} == truth and len(truth) == 2
    bare, placed = (doc(clip(inner=k % o)) for o in ("", 'offset="3611s"'))
    assert kinds(both_ways(tmp_path, bare, placed)) == [("moved", "K", None)]


# -- 5. markers ----------------------------------------------------------------

def test_a_marker_moved_to_another_clip_at_the_same_time_is_a_move(tmp_path):
    def with_marker(on_top):
        m = '<marker value="Look" start="%s" duration="1/24s"/>'
        k = clip("K", "a2", "3620s", "2s", more='lane="1" offset="3611s"', inner=m % "3621s" if on_top else "")
        return doc(clip(inner=k + ("" if on_top else m % "3612s")))
    out = both_ways(tmp_path, with_marker(False), with_marker(True))
    assert [(c["kind"], c["text"]) for c in out["changes"]] == [
        ("marker_moved", 'Marker "Look" moved from "One" to "K", still at 00:00:02:00.')]


def test_a_marker_moved_between_two_uses_of_one_file_is_a_move(tmp_path):
    m = '<marker value="Look" start="3611s" duration="1/24s"/>'

    def two(first, second):
        return doc(clip("One", inner=first) + clip("Two", "a2") + clip("Again", start="3609s", inner=second))
    out = both_ways(tmp_path, two(m, ""), two("", m))
    assert [c["text"] for c in out["changes"]] == [
        'Marker "Look" moved from "One" at 00:00:01:00 to "Again" at 00:00:10:00.']


def test_the_marker_of_a_removed_clip_is_not_a_new_one_of_the_same_name(tmp_path):
    m = '<marker value="Fix" start="3611s" duration="1/24s"/>'
    a = doc(clip("One") + clip("Two", "a2", inner=m) + clip("Three", "a3"))
    b = doc(clip("One", inner=m) + clip("Three", "a3"))
    out = both_ways(tmp_path, a, b)
    assert sorted(c["text"] for c in out["changes"]) == [
        '"Two" was removed from the main storyline at 00:00:04:00, length 00:00:04:00, with 1 marker.',
        'Marker "Fix" was added on "One" at 00:00:01:00.']


def test_a_marker_on_a_bladed_off_piece_did_not_move_but_one_on_a_second_gap_did(tmp_path):
    m = '<marker value="Look" start="3613s" duration="1/24s"/>'
    a = doc(clip(inner=m))
    b = doc(clip(length="2s") + clip(start="3612s", length="2s", inner=m))
    assert kinds(both_ways(tmp_path, a, b)) == [("trimmed", "One", "end"), ("added", "One", None)]
    # an added use of the same frames is no blade: its marker is its own
    b = doc(clip() + clip("Two", "a2") + clip(inner=m))
    out = both_ways(tmp_path, doc(clip(inner=m) + clip("Two", "a2")), b)
    assert sorted(c["kind"] for c in out["changes"]) == ["added", "marker_removed"]
    assert "with 1 marker" in next(c["text"] for c in out["changes"] if c["kind"] == "added")

    def gaps(first, second):
        g = '<gap name="Gap" start="3600s" duration="2s">%s</gap>'
        n = '<marker value="G" start="3601s" duration="1/24s"/>'
        return doc(clip() + g % (n * first) + clip("Two", "a2") + g % (n * second) + clip("Three", "a3"))
    out = both_ways(tmp_path, gaps(1, 0), gaps(0, 1))
    assert [c["kind"] for c in out["changes"]] == ["marker_moved"]


@pytest.mark.parametrize("still", [False, True])
def test_the_clock_time_of_a_gap_or_a_still_recognises_no_marker(tmp_path, still):
    """Every gap and every still starts at the same clock time. A shortened
    one and a new one elsewhere are not two pieces of a blade."""
    def hold(length, n):
        m = '<marker value="G" start="3601s" duration="1/24s"/>' * n
        return (clip("Card", "a2", "3600s", length, inner=m) if still
                else f'<gap name="Gap" start="3600s" duration="{length}">{m}</gap>')
    a = doc(clip() + hold("2s", 1) + clip("Three", "a3"))
    b = doc(clip() + hold("1/2s", 0) + clip("Three", "a3") + hold("3s", 1))
    if still:
        a, b = (x.replace('name="B" start="3600s" duration="100s"', 'name="B" start="0s" duration="0s"') for x in (a, b))
    out = both_ways(tmp_path, a, b)
    assert sorted(c["kind"] for c in out["changes"]) == ["added", "marker_removed", "trimmed"]


# -- 6. speed ------------------------------------------------------------------

def one(tmp_path, a, b) -> list:
    return kinds(both_ways(tmp_path, a, b))


@pytest.mark.parametrize("start,length,points", [
    ("3610s", "2s", [(0, 0), (2, 4)]),                # change_speed: from 0, as long as the clip
    ("10s", "2s", [(0, -10), (50, 90)]),              # local time from 0, values from the start of the file
    ("3610s", "2s", [(0, 0), (1, 1), (2, 4)]),        # a curve written from 0
    ("10s", "2s", [(0, 3590), (50, 3690)]),           # local time from 0, values on the asset's clock
])
def test_a_map_from_zero_on_timecoded_media_is_a_retime(tmp_path, start, length, points):
    out = both_ways(tmp_path, NONE, mapped(points, start=start, length=length))
    assert kinds(out) == [("retimed", "One", None)]
    assert out["changes"][0]["after"]["source_in"] == "3610s"


def test_reversing_in_place_is_only_a_retime(tmp_path):
    for start, points in (("3610s", [(3610, 3614), (3614, 3610)]), ("3610s", [(0, 4), (4, 0)]),
                          ("86s", [(0, 3700), (100, 3600)]), ("86s", [(0, 100), (100, 0)])):
        out = both_ways(tmp_path, NONE, mapped(points, start=start))
        assert kinds(out) == [("retimed", "One", None)], (start, points)
        assert "from 100% to -100%" in out["changes"][0]["text"]


def test_trimming_inside_a_held_frame_is_a_trim(tmp_path):
    hold = [(3600, 3600), (3610, 3610), (3620, 3610), (3700, 3690)]
    a = mapped(hold, start="3611s", length="6s")
    assert one(tmp_path, a, mapped(hold, start="3611s", length="4s")) == [("trimmed", "One", "end")]
    assert one(tmp_path, a, mapped(hold, start="3613s", length="4s")) == [("trimmed", "One", "start")]
    out = both_ways(tmp_path, a, mapped(hold, start="3612s", length="6s"))
    assert [c["text"] for c in out["changes"]] == ['"One" was slipped inside a held frame: same length, same picture.']


def test_running_past_the_last_speed_point_keeps_the_in_point(tmp_path):
    for origin, points, start in (("3600s", [(3610, 3610), (3614, 3618)], "3611s"),
                                  ("0s", [(0, 0), (10, 20)], "2s"), ("0s", [(0, 0), (10, 20)], "5s")):
        a, b = (mapped(points, start=start, length=n, asset_start=origin) for n in ("3s", "7s"))
        out = both_ways(tmp_path, a, b)
        first = changes.parse_seconds(start)
        want = points[0][1] + 2 * (first - points[0][0])
        assert kinds(out) == [("trimmed", "One", "end")]
        assert {out["changes"][0][s]["source_in"] for s in ("before", "after")} == {t(want)}


def test_one_map_is_read_one_way_on_both_sides(tmp_path):
    """change_speed's map (from 0) on a clip that starts at 5s, trimmed since:
    each length alone would suggest another reading of the same map."""
    a, b = (mapped([(0, 0), (10, 5)], start="5s", length=n, asset_start="0s") for n in ("10s", "4s"))
    out = both_ways(tmp_path, a, b)
    assert kinds(out) == [("trimmed", "One", "end")]
    assert {out["changes"][0][s]["source_in"] for s in ("before", "after")} == {"5s"}


def test_a_jump_between_two_points_at_one_time_is_a_varying_speed(tmp_path):
    jump = mapped([(0, 0), (0, 5), (10, 15)], start="0s", asset_start="0s")
    plain = mapped([(0, 0), (10, 10)], start="0s", asset_start="0s")
    out = both_ways(tmp_path, plain, jump)
    assert "retimed" in [c["kind"] for c in out["changes"]]
    assert "from 100% to a varying speed" in next(c["text"] for c in out["changes"] if c["kind"] == "retimed")
    assert {c["after"]["source_in"] for c in out["changes"]} == {"5s"}


def test_each_speed_point_keeps_its_own_interpolation(tmp_path):
    def two_at_once(first, second):
        points = [("0s", "0s", "linear"), ("4s", "9s", first), ("4s", "2s", second), ("9s", "20s", "linear")]
        inner = "".join(f'<timept time="{a}" value="{b}" interp="{c}"/>' for a, b, c in points)
        return doc(clip(start="0s", length="9s", inner=f"<timeMap>{inner}</timeMap>"), asset_start="0s")
    (item,) = changes._Cut(write(tmp_path, "a.fcpxml", two_at_once("smooth2", "linear"))).items
    assert item.speed == ((0, 0, "linear"), (4, 9, "smooth2"), (4, 2, "linear"), (9, 20, "linear"))
    assert not both_ways(tmp_path, two_at_once("smooth2", "linear"), two_at_once("linear", "smooth2"))["identical"]


# -- 8. the times shown --------------------------------------------------------

def test_drop_frame_timelines_are_labelled_in_drop_frame(tmp_path):
    rate, frame = F(30000, 1001), F(1001, 30000)
    lengths = [1800, 16183, 48]
    names = [("One", "a1"), ("Two", "a2"), ("Three", "a3")]

    def cut(on, fmt="DF"):
        return doc("".join(clip(n, r, "0s", t(k * frame), more="" if n != on else 'enabled="0"') for (n, r), k in zip(names, lengths)),
                   seq=f'tcFormat="{fmt}"', rate="1001/30000s", asset_start="0s")

    def cut_without(fmt):
        return cut("", fmt).replace(clip("Three", "a3", "0s", t(48 * frame), more=""), "")
    for fmt, mark in (("DF", ";"), ("NDF", ":")):
        (c,) = both_ways(tmp_path, cut("", fmt), cut_without(fmt))["changes"]
        at, length = re.findall(r"\d\d:\d\d:\d\d[:;]\d\d", c["text"])
        assert at[8] == length[8] == mark
        assert (smpte_frames(at, rate), smpte_frames(length, rate)) == (1800 + 16183, 48)


def test_a_slip_is_labelled_at_the_medias_own_rate(tmp_path):
    def cut(start):
        return doc(clip("Zero", "a2", "3600s") + clip(start=start), rate="1/24s", asset_rate="1/60s")
    out = both_ways(tmp_path, cut("3610s"), cut(t(3610 + F(31, 60))))
    assert out["changes"][0]["text"].endswith("source in-point 01:00:10:00 to 01:00:10:31.")


def test_less_than_a_frame_is_never_shown_as_nothing(tmp_path):
    a = doc(clip() + clip("Two", "a2"))
    out = both_ways(tmp_path, a, doc(clip() + clip("Flash", "a3", length="1/48s") + clip("Two", "a2")))
    assert out["changes"][0]["text"] == '"Flash" was added on the main storyline at 00:00:04:00, length 1/48s.'
    out = both_ways(tmp_path, a, doc(clip(length="1/48s") + clip("Two", "a2")))
    assert out["changes"][0]["text"] == '"One" was trimmed at the end, length 00:00:04:00 to 1/48s.'


def test_a_marker_on_the_timeline_itself_counts_from_tcstart(tmp_path):
    def cut(at):
        return doc(clip(), seq='tcStart="3600s"', under=f'<marker value="Look" start="{at}" duration="1/24s"/>')
    out = both_ways(tmp_path, cut("3601s"), cut("3602s"))
    assert [c["text"] for c in out["changes"]] == ['Marker "Look" on the timeline moved from 00:00:01:00 to 00:00:02:00.']
    assert out["changes"][0]["before"]["at"] == "1s"


# -- 9 and 10 ------------------------------------------------------------------

def test_new_words_do_not_hide_a_new_name(tmp_path):
    out = both_ways(tmp_path, styled(PLAIN_TITLE), styled('<text-style ref="ts1">Bob</text-style>', "Upper"))
    assert [c["text"] for c in out["changes"]] == [
        'The text of "Upper" changed from "Ada Lovelace" to "Bob".', '"Lower" was renamed to "Upper".']
    assert "1 title changed" in out["summary"] and "1 clip renamed" in out["summary"]


def test_a_caption_on_the_storyline_takes_time_but_is_no_clip(tmp_path):
    cap = '<caption name="Cap" duration="2s"><text>%s</text></caption>'
    with_cap = doc(clip() + cap % "hi" + clip("Two", "a2"))
    path = write(tmp_path, "a.fcpxml", with_cap)
    truth = [(c.name, c.start.seconds) for c in FCPXMLParser().parse_file(path).timelines[0].clips]
    assert [(i.name, float(i.at)) for i in changes._Cut(path).items] == truth == [("One", 0.0), ("Two", 6.0)]
    out = both_ways(tmp_path, doc(clip() + clip("Two", "a2")), with_cap)
    assert out["changes"] == [] and out["not_compared"] == ["captions"]
    assert (out["baseline"]["duration"], out["current"]["duration"]) == ("8s", "10s")
    for other in (doc(clip() + cap % "ho" + clip("Two", "a2")), doc(cap % "hi" + clip() + clip("Two", "a2"))):
        assert both_ways(tmp_path, with_cap, other)["not_compared"] == ["captions"]


def test_a_caption_in_a_connected_storyline_takes_time_as_in_the_parser(tmp_path):
    cap = '<caption name="Cap" duration="1s"><text>hi</text></caption>'
    s = clip("S", "a2", length="1s"), clip("T", "a3", length="1s")

    def cut(*items):
        return doc(clip(inner=f'<spine lane="1" offset="3610s">{"".join(items)}</spine>'))
    path = write(tmp_path, "a.fcpxml", cut(s[0], cap, s[1]))
    truth = {c.name: c.timeline_start.seconds for c in FCPXMLParser().parse_file(path).timelines[0].connected_clips}
    assert {i.name: float(i.at) for i in changes._Cut(path).items if i.lane}.items() <= truth.items()
    assert both_ways(tmp_path, cut(s[0], cap, s[1]), cut(cap, *s))["not_compared"] == ["captions (One)"]


# -- the general rule ----------------------------------------------------------

def everything() -> str:
    """``rich`` with the shapes above added."""
    more = ('<audition name="Takes" offset="3700s"><asset-clip name="Pick" ref="a2" start="1s" duration="2s"/>'
            '<asset-clip name="Other" ref="a2" start="5s" duration="2s"/></audition>'
            '<asset-clip name="Fast" ref="a2" offset="3702s" start="4s" duration="2s"><timeMap frameSampling="floor">'
            '<timept time="0s" value="0s" interp="smooth2"/><timept time="50s" value="100s" interp="smooth2"/></timeMap></asset-clip>')
    head, tail = rich().rsplit("</spine></sequence></project>", 1)
    return f"{head}{more}</spine></sequence></project>{tail}"


def ignored(elem, parents) -> bool:
    """What the compare says it leaves out: bookmarks, import options, and
    the resources' and formats' own containers."""
    while elem is not None:
        if elem.tag in ("bookmark", "import-options"):
            return True
        elem = parents.get(elem)
    return False


def test_an_added_attribute_child_or_word_is_never_passed_over(tmp_path):
    a = write(tmp_path, "a.fcpxml", everything())
    root = ET.fromstring(everything())
    parents = {c: p for p in root.iter() for c in p}
    silent, tried = [], 0

    def check(what, elem):
        nonlocal tried
        tried += 1
        if changes.compare(a, write(tmp_path, "b.fcpxml", ET.tostring(root, encoding="unicode")))["identical"]:
            silent.append(f"{what}: {elem.tag} {elem.attrib}")
    for elem in list(root.iter()):
        if ignored(elem, parents) or elem.tag in ("fcpxml", "resources"):
            continue
        elem.set("newthing", "1")
        check("attribute", elem)
        del elem.attrib["newthing"]
        extra = ET.SubElement(elem, "newchild", x="1")
        check("child", elem)
        elem.remove(extra)
        was, elem.text = elem.text, (elem.text or "").rstrip() + " word"
        check("word", elem)
        elem.text = was
    assert tried > 250 and silent == [], "\n".join(silent)


def test_random_speed_maps_mirror_and_match_their_own_clip(tmp_path):
    """Any map against any other on the middle one of three clips: the clip is
    still the clip, the outer two are untouched, and a swap is the mirror."""
    rng = random.Random(7)

    def some():
        n = rng.randint(2, 4)
        times = sorted(rng.randint(0, 40) for _ in range(n))
        base = rng.choice([0, 3600])
        return mapped([(x + base, rng.randint(0, 90) + base) for x in times], start=t(base + rng.randint(0, 30)),
                      length=t(rng.randint(1, 12)), interp=rng.choice(["linear", "smooth2"]))
    for _ in range(80):
        out = both_ways(tmp_path, some(), some())
        assert {c["clip"] for c in out["changes"]} <= {"One"}
        assert not {"added", "removed"} & {c["kind"] for c in out["changes"]}


# -- second review ------------------------------------------------------------

def test_a_renamed_gap_is_counted_once_and_as_a_gap(tmp_path):
    def cut(gap, name):
        return doc(clip(name) + f'<gap name="{gap}" start="3600s" duration="2s"/>' + clip("Two", "a2"))
    out = both_ways(tmp_path, cut("Gap", "One"), cut("Pause", "One"))
    assert out["summary"] == "1 change: 1 gap renamed"
    out = both_ways(tmp_path, cut("Gap", "One"), cut("Pause", "Uno"))
    assert out["summary"] == "2 changes: 1 clip renamed, 1 gap renamed"


def test_the_marker_on_the_second_half_of_a_bladed_slow_clip_stayed(tmp_path):
    """A retimed clip's start and its markers are on its own slowed clock
    (docs/retiming.md), so 13 s is on the piece that starts at 10 s."""
    slow = ('<timeMap><timept time="0s" value="0s" interp="linear"/>'
            '<timept time="20s" value="10s" interp="linear"/></timeMap>')
    mark = '<marker start="13s" duration="1/24s" value="Hit"/>'
    a = doc(clip(start="0s", length="20s", inner=slow + mark), asset_start="0s")
    b = doc(clip(start="0s", length="10s", inner=slow) + clip(start="10s", length="10s", inner=slow + mark),
            asset_start="0s")
    assert sorted(c["kind"] for c in both_ways(tmp_path, a, b)["changes"]) == ["added", "trimmed"]
