"""``fcpxml.changes``: what changed between two cuts (fcp-changes/1).

The truth is never read from the module under test. A cut here is plain data
(``Cut``), this file writes the XML from it and works out where every clip
sits with its own arithmetic, and a random edit changes the data and states
the one change it must produce. The property test then requires the compare to
report exactly those changes, field by field, over 240 seeded cases, and the
mirror image when the files are swapped.
"""

from __future__ import annotations

import copy
import json
import random
import re
import xml.etree.ElementTree as ET
from fractions import Fraction
from pathlib import Path
from xml.sax.saxutils import quoteattr

import pytest

from fcpxml import changes

F = Fraction
FRAME = F(1001, 24000)


def t(value: F) -> str:
    value = F(value)
    return f"{value.numerator}s" if value.denominator == 1 else f"{value.numerator}/{value.denominator}s"


def fr(n: int) -> F:
    return n * FRAME


# -- a cut as plain data -------------------------------------------------------

def clip(name, src, start, frames, **more):
    """start: frames into the file. The asset's clock begins at 3600s."""
    return {"kind": "clip", "name": name, "src": src, "in": fr(start), "len": fr(frames), "speed": F(1),
            "on": True, "props": {}, "markers": [], "hung": [], "out": None, **more}


def gap(frames):
    return {"kind": "gap", "name": "Gap", "src": None, "in": F(0), "len": fr(frames), "speed": F(1),
            "on": True, "props": {}, "markers": [], "hung": [], "out": None}


def title(name, text, frames, lane, into):
    return {**clip(name, None, 0, frames), "kind": "title", "text": text, "lane": lane, "into": fr(into)}


def hang(c, lane, into):
    """Connect *c* on *lane*, *into* frames after its host begins."""
    return {**c, "lane": lane, "into": fr(into)}


ORIGIN = F(3600)
DEFAULTS = {"volume": "0dB", "scale": "1 1", "position": "0 0", "opacity": "1"}


class Cut:
    def __init__(self, spine, size=(1920, 1080), name="Cut"):
        self.spine, self.size, self.name = spine, size, name

    # the XML

    def xml(self, shuffle: random.Random | None = None) -> str:
        srcs = sorted({c["src"] for c in self.everything() if c["src"]})
        ids = {s: f"a{i}" for i, s in enumerate(srcs)}
        if shuffle:
            order = list(srcs)
            shuffle.shuffle(order)
            ids = {s: f"zz{i}" for i, s in enumerate(order)}
            srcs = order
        res = [f'<format id="r1" frameDuration="1001/24000s" width="{self.size[0]}" height="{self.size[1]}"/>',
               '<format id="r2" frameDuration="1001/24000s" width="3840" height="2160"/>',
               '<effect id="t1" name="Basic Title" uid="Titles/Basic.moti"/>',
               '<effect id="x1" name="Cross Dissolve" uid="FxPlug:1"/>']
        res += [f'<asset id="{ids[s]}" name={quoteattr(s)} start="3600s" duration="10000s" hasVideo="1" format="r2">'
                f'<media-rep kind="original-media" src="file:///m/{s}.mov"/></asset>' for s in srcs]
        if shuffle:
            shuffle.shuffle(res)
        body, at = [], F(0)
        for c in self.spine:
            body.append(self._elem(c, ids, at + 3600))
            at += c["len"]
            if c["out"]:
                name, length = c["out"]
                body.append(f'<transition name={quoteattr(name)} offset="{t(at + 3600 - length / 2)}" '
                            f'duration="{t(length)}"/>')
        return (f'<fcpxml version="1.13"><resources>{"".join(res)}</resources><library><event name="E">'
                f'<project name={quoteattr(self.name)}><sequence format="r1" duration="{t(at)}">'
                f'<spine>{"".join(body)}</spine></sequence></project></event></library></fcpxml>')

    def _local(self, c):
        """Where the clip's own clock starts."""
        return ORIGIN + c["in"] if c["kind"] != "gap" else ORIGIN

    def _elem(self, c, ids, offset, lane=None):
        start = self._local(c)
        tag = {"gap": "gap", "title": "title"}.get(c["kind"], "asset-clip")
        attrs = {"name": c["name"], "offset": t(offset), "start": t(start), "duration": t(c["len"])}
        if lane:
            attrs["lane"] = str(lane)
        if c["kind"] == "clip":
            attrs["ref"] = ids[c["src"]]
        if c["kind"] == "title":
            attrs["ref"] = "t1"
        if not c["on"]:
            attrs["enabled"] = "0"
        inner = []
        if c["kind"] == "title":
            inner.append(f'<text><text-style ref="ts1">{c["text"]}</text-style></text>'
                         '<text-style-def id="ts1"><text-style font="Helvetica"/></text-style-def>')
        if c["speed"] != 1:
            lo, hi = start - 100, start + c["len"] + 100
            inner.append(f'<timeMap><timept time="{t(lo)}" value="{t(start - 100 * c["speed"])}" interp="linear"/>'
                         f'<timept time="{t(hi)}" value="{t(start + (hi - start) * c["speed"])}" interp="linear"/></timeMap>')
        p = c["props"]
        if "scale" in p or "position" in p:
            inner.append("<adjust-transform" + "".join(f' {k}="{p[k]}"' for k in ("position", "scale") if k in p) + "/>")
        if "opacity" in p:
            inner.append(f'<adjust-blend amount="{p["opacity"]}"/>')
        if "volume" in p:
            inner.append(f'<adjust-volume amount="{p["volume"]}"/>')
        for h in c["hung"]:
            if h.get("story"):
                at, items = F(0), []
                for s in h["story"]:
                    items.append(self._elem(s, ids, at))
                    at += s["len"]
                inner.append(f'<spine lane="{h["lane"]}" offset="{t(start + h["into"])}">{"".join(items)}</spine>')
            else:
                inner.append(self._elem(h, ids, start + h["into"], h["lane"]))
        for name, into in c["markers"]:
            inner.append(f'<marker value={quoteattr(name)} start="{t(start + into)}" duration="{t(FRAME)}"/>')
        return f'<{tag} {" ".join(f"{k}={quoteattr(v)}" for k, v in attrs.items())}>{"".join(inner)}</{tag}>'

    # where everything is

    def everything(self):
        for c in self.spine:
            yield c
            for h in c["hung"]:
                yield from h.get("story") or [h]

    def layout(self) -> dict:
        """uid -> the before/after object, from this file's own arithmetic."""
        rows, at = [], F(0)
        for c in self.spine:
            rows.append((0, at, c))
            for h in c["hung"]:
                if h.get("story"):
                    inner = at + h["into"]
                    for s in h["story"]:
                        rows.append((h["lane"], inner, s))
                        inner += s["len"]
                else:
                    rows.append((h["lane"], at + h["into"], h))
            at += c["len"]
        out, count = {}, {}
        for lane, where, c in sorted(rows, key=lambda r: (r[0], r[1])):
            n = count[lane] = count.get(lane, -1) + 1
            out[c["uid"]] = {"lane": lane, "clip": c["name"], "spot": {
                "at": t(where), "length": t(c["len"]), "source_in": t(self._local(c)),
                "source": f"/m/{c['src']}.mov" if c["src"] else "", "index": n}}
        return out

    def stamp(self):
        for n, c in enumerate(self.everything()):
            c.setdefault("uid", f"u{n}")
        return self


def write(tmp_path, name, cut, **kw) -> str:
    path = tmp_path / name
    path.write_text(cut.xml(**kw) if isinstance(cut, Cut) else cut)
    return str(path)


def diff(tmp_path, a, b):
    return changes.compare(write(tmp_path, "a.fcpxml", a), write(tmp_path, "b.fcpxml", b))


def basic() -> Cut:
    return Cut([clip("One", "A", 0, 48), clip("Two", "B", 100, 48), clip("Three", "C", 50, 72),
                clip("Four", "D", 0, 96)]).stamp()


def edited(change, base=basic):
    a = base()
    b = copy.deepcopy(a)
    change(b)
    return a, b


FLIP = {"added": "removed", "enabled": "disabled", "marker_added": "marker_removed",
        "transition_added": "transition_removed"}
FLIP |= {v: k for k, v in FLIP.items()}


def mirror(change: dict) -> dict:
    """What the swapped compare must say, apart from the sentence."""
    out = {k: v for k, v in change.items() if k not in ("text", "clip", "lane")}
    out["kind"] = FLIP.get(change["kind"], change["kind"])
    out["before"], out["after"] = change["after"], change["before"]
    if "text_before" in change:
        out["text_before"], out["text_after"] = change["text_after"], change["text_before"]
    if "properties" in change:
        out["properties"] = [{"name": p["name"], "before": p["after"], "after": p["before"]} for p in change["properties"]]
    return out


def without_words(change: dict) -> dict:
    return {k: v for k, v in change.items() if k not in ("text", "clip", "lane")}


# -- the contract --------------------------------------------------------------

def test_the_document_has_exactly_the_contract_keys(tmp_path):
    a, b = edited(lambda c: c.spine[1].update(len=fr(24)))
    out = diff(tmp_path, a, b)
    assert list(out) == ["schema", "baseline", "current", "identical", "changes", "not_compared", "summary"]
    assert out["schema"] == "fcp-changes/1"
    assert set(out["baseline"]) == set(out["current"]) == {"path", "sha256", "name", "duration"}
    assert out["baseline"]["duration"] == t(fr(264)) and out["current"]["duration"] == t(fr(240))
    (change,) = out["changes"]
    assert list(change) == ["kind", "clip", "lane", "before", "after", "edge", "shifted_only", "matched_by", "text"]
    assert change["before"] == {"at": t(fr(48)), "length": t(fr(48)), "source_in": t(3600 + fr(100)),
                                "source": "/m/B.mov", "index": 1}
    assert change["after"] == {**change["before"], "length": t(fr(24))}
    assert (change["edge"], change["shifted_only"], change["matched_by"]) == ("end", False, "source+in")
    assert out["summary"] == "1 change: 1 clip trimmed; 2 clips only slid along"
    json.dumps(out, allow_nan=False)


def add_marker(name, into):
    return lambda c: c.spine[1]["markers"].append((name, fr(into)))


def with_marker():
    cut = basic()
    cut.spine[1]["markers"].append(("Look", fr(10)))
    return cut


def with_transition():
    cut = basic()
    cut.spine[0]["out"] = ("Cross Dissolve", fr(24))
    return cut


def with_title():
    cut = basic()
    cut.spine[0]["hung"].append(title("Lower third", "Ada", 24, 1, 5))
    return cut.stamp()


def set_text(c):
    c.spine[0]["hung"][0]["text"] = "Ada L."


# kind -> (edit, base cut, the exact sentence)
SENTENCES = {
    "added": (lambda c: c.spine.insert(1, {**clip("New", "N", 0, 24), "uid": "n"}), basic,
              '"New" was added on the main storyline at 00:00:02:00, length 00:00:01:00.'),
    "removed": (lambda c: c.spine.pop(1), basic,
                '"Two" was removed from the main storyline at 00:00:02:00, length 00:00:02:00.'),
    "moved": (lambda c: c.spine.append(c.spine.pop(0)), basic,
              '"One" moved on the main storyline from 00:00:00:00 to 00:00:09:00.'),
    "trimmed": (lambda c: c.spine[1].update({"in": fr(110), "len": fr(38)}), basic,
                '"Two" was trimmed at the start, length 00:00:02:00 to 00:00:01:14.'),
    "replaced": (lambda c: c.spine[1].update(src="Z"), basic, '"Two" has new media: Z.mov instead of B.mov.'),
    "retimed": (lambda c: c.spine[1].update(speed=F(2), len=fr(24)), basic,
                '"Two" changed speed from 100% to 200%, length 00:00:02:00 to 00:00:01:00.'),
    "adjusted": (lambda c: c.spine[1].update(props={"volume": "-6dB", "scale": "1.2 1.2"}), basic,
                 '"Two" was adjusted: volume 0dB to -6dB, scale 1 1 to 1.2 1.2.'),
    "disabled": (lambda c: c.spine[1].update(on=False), basic, '"Two" was turned off.'),
    "title_changed": (set_text, with_title, 'The text of "Lower third" changed from "Ada" to "Ada L.".'),
    "marker_added": (add_marker("Check", 12), basic, 'Marker "Check" was added on "Two" at 00:00:02:12.'),
    "marker_removed": (lambda c: c.spine[1]["markers"].clear(), with_marker,
                       'Marker "Look" was removed from "Two" at 00:00:02:10.'),
    "marker_moved": (lambda c: c.spine[1].update(markers=[("Look", fr(20))]), with_marker,
                     'Marker "Look" on "Two" moved from 00:00:02:10 to 00:00:02:20.'),
    "transition_added": (lambda c: c.spine[0].update(out=("Cross Dissolve", fr(24))), basic,
                         'Cross Dissolve was added between "One" and "Two", length 00:00:01:00.'),
    "transition_removed": (lambda c: c.spine[0].update(out=None), with_transition,
                           'Cross Dissolve was removed between "One" and "Two", length 00:00:01:00.'),
    "transition_changed": (lambda c: c.spine[0].update(out=("Wipe", fr(12))), with_transition,
                           'The transition between "One" and "Two" changed from Cross Dissolve, length 00:00:01:00, '
                           'to Wipe, length 00:00:00:12.'),
    "format": (lambda c: setattr(c, "size", (1080, 1920)), basic,
               "The timeline format changed: size 1920x1080 to 1080x1920."),
}


@pytest.mark.parametrize("kind", [k for k in changes.KINDS if k != "enabled"])
def test_each_kind_has_one_fixed_sentence(tmp_path, kind):
    edit, base, sentence = SENTENCES[kind]
    out = diff(tmp_path, *edited(edit, base))
    assert [(c["kind"], c["text"]) for c in out["changes"]] == [(kind, sentence)]
    assert out["not_compared"] == []


def test_turned_on_is_turned_off_mirrored(tmp_path):
    a, b = edited(lambda c: c.spine[1].update(on=False))
    assert [(c["kind"], c["text"]) for c in diff(tmp_path, b, a)["changes"]] == [("enabled", '"Two" was turned on.')]


@pytest.mark.parametrize("edit,sentence", [
    (lambda c: c.spine[1].update({"in": fr(90), "len": fr(70)}),
     '"Two" was trimmed at both ends, length 00:00:02:00 to 00:00:02:22.'),
    (lambda c: c.spine[1].update({"in": fr(103)}),
     '"Two" was slipped: same length, source in-point 01:00:00:13 to 01:00:00:16.'),
    (lambda c: c.spine[1].update(name="Close-up"), '"Two" was renamed to "Close-up".'),
    (lambda c: c.spine.insert(1, {**gap(24), "uid": "g"}),
     '"Gap" was added on the main storyline at 00:00:02:00, length 00:00:01:00.'),
])
def test_the_variant_sentences(tmp_path, edit, sentence):
    assert [c["text"] for c in diff(tmp_path, *edited(edit))["changes"]] == [sentence]


def test_a_rename_and_a_swapped_file_are_told_apart(tmp_path):
    (renamed,) = diff(tmp_path, *edited(lambda c: c.spine[1].update(name="Close-up")))["changes"]
    (swapped,) = diff(tmp_path, *edited(lambda c: c.spine[1].update(src="Z")))["changes"]
    assert renamed["before"]["source"] == renamed["after"]["source"] and renamed["text_after"] == "Close-up"
    assert (swapped["before"]["source"], swapped["after"]["source"]) == ("/m/B.mov", "/m/Z.mov")
    assert swapped["matched_by"] == "name"


def test_a_removed_clip_says_its_markers_went_with_it(tmp_path):
    (c,) = diff(tmp_path, *edited(lambda c: c.spine.pop(1), with_marker))["changes"]
    assert c["text"].endswith("length 00:00:02:00, with 1 marker.")


# -- matching ------------------------------------------------------------------

def bladed(n=5) -> Cut:
    """One interview take cut in n pieces, all with the same name."""
    return Cut([clip("Interview", "I", 48 * i, 48) for i in range(n)]).stamp()


@pytest.mark.parametrize("gone", range(5))
def test_bladed_pieces_with_one_name_are_not_confused(tmp_path, gone):
    out = diff(tmp_path, *edited(lambda c: c.spine.pop(gone), bladed))
    (c,) = out["changes"]
    assert c["kind"] == "removed" and c["before"]["source_in"] == t(3600 + fr(48 * gone))
    assert c["before"]["index"] == gone


def test_a_blade_is_a_trim_and_an_added_piece(tmp_path):
    def blade(c):
        c.spine[1]["len"] = fr(20)
        c.spine.insert(2, {**clip("Two", "B", 120, 28), "uid": "n"})
    out = diff(tmp_path, *edited(blade))
    assert [(c["kind"], c["edge"], c["clip"]) for c in out["changes"]] == [("trimmed", "end", "Two"), ("added", None, "Two")]
    assert "slid" not in out["summary"]


def test_one_of_two_identical_clips_removed_is_the_one_whose_neighbours_say_so(tmp_path):
    def twice():
        return Cut([clip("Logo", "L", 0, 24), clip("One", "A", 0, 48), clip("Logo", "L", 0, 24),
                    clip("Two", "B", 0, 48)]).stamp()
    for gone, index in ((0, 0), (2, 2)):
        (c,) = diff(tmp_path, *edited(lambda c, g=gone: c.spine.pop(g), twice))["changes"]
        assert (c["kind"], c["clip"], c["before"]["index"]) == ("removed", "Logo", index)


def test_a_relinked_file_with_the_same_uid_is_matched_by_id(tmp_path):
    xml = basic().xml().replace('name="B" start', 'name="B" uid="U1" start')
    (c,) = diff(tmp_path, xml, xml.replace("/m/B.mov", "/new/B.mov"))["changes"]
    assert (c["kind"], c["matched_by"]) == ("replaced", "id")
    assert c["text"] == '"Two" has new media: /new/B.mov instead of /m/B.mov.'


def test_the_uid_alone_recognises_a_clip_with_a_new_path_and_a_new_name(tmp_path):
    xml = basic().xml().replace('name="B" start', 'name="B" uid="U1" start')
    out = diff(tmp_path, xml, xml.replace("/m/B.mov", "/new/B.mov").replace('"Two"', '"Close-up"'))
    assert [(c["kind"], c["matched_by"]) for c in out["changes"]] == [("replaced", "id"), ("title_changed", "id")]


def test_a_connected_clip_rides_its_host_and_moves_only_on_its_own(tmp_path):
    def base():
        cut = basic()
        cut.spine[2]["hung"].append(hang(clip("Cutaway", "K", 0, 24), 1, 10))
        return cut.stamp()

    out = diff(tmp_path, *edited(lambda c: c.spine.pop(0), base))
    assert [c["kind"] for c in out["changes"]] == ["removed"]
    assert out["summary"] == "1 change: 1 clip removed; 4 clips only slid along"

    def nudge(c):
        c.spine[2]["hung"][0]["into"] += fr(3)
    (c,) = diff(tmp_path, *edited(nudge, base))["changes"]
    assert c["text"] == '"Cutaway" moved on lane 1 from 00:00:04:10 to 00:00:04:13.'


def test_lifting_a_clip_to_a_lane_is_a_move(tmp_path):
    def lift(c):
        up = c.spine.pop(1)
        c.spine.insert(1, {**gap(48), "uid": "g"})
        c.spine[1]["hung"].append(hang(up, 1, 0))
    out = diff(tmp_path, *edited(lift))
    assert [c["text"] for c in out["changes"]] == [
        '"Gap" was added on the main storyline at 00:00:02:00, length 00:00:02:00.',
        '"Two" moved from the main storyline at 00:00:02:00 to lane 1 at 00:00:02:00.']


def test_a_storyline_that_moves_is_one_change(tmp_path):
    def base():
        cut = basic()
        story = [clip(f"S{i}", f"S{i}", 0, 12) for i in range(3)]
        cut.spine[1]["hung"].append({"story": story, "lane": 2, "into": fr(4)})
        return cut.stamp()

    def slide(c):
        c.spine[1]["hung"][0]["into"] += fr(5)
    out = diff(tmp_path, *edited(slide, base))
    assert [(c["kind"], c["clip"]) for c in out["changes"]] == [("moved", "S0")]
    assert "2 clips only slid" in out["summary"]

    def trim(c):
        c.spine[1]["hung"][0]["story"][0]["len"] = fr(8)
    out = diff(tmp_path, *edited(trim, base))
    assert [(c["kind"], c["clip"]) for c in out["changes"]] == [("trimmed", "S0")]


def test_one_frame_and_less_than_one_frame_are_seen(tmp_path):
    for step in (FRAME, FRAME / 7):
        a, b = edited(lambda c, s=step: c.spine[1].update(len=fr(48) + s))
        (c,) = diff(tmp_path, a, b)["changes"]
        assert c["kind"] == "trimmed" and c["after"]["length"] == t(fr(48) + step)
    assert c["text"].endswith(f"length {t(fr(48))} to {t(fr(48) + FRAME / 7)}.")


# -- identical, and honest about the rest --------------------------------------

def test_the_same_bytes_are_identical(tmp_path):
    out = diff(tmp_path, rich(), rich())
    assert out["identical"] is True and out["changes"] == [] and out["not_compared"] == []
    assert out["summary"] == "no change: the two cuts are identical"


@pytest.mark.parametrize("name", ["sample", "music-video"])
def test_the_example_files_are_identical_to_themselves(name):
    path = str(Path(__file__).parent.parent / "examples" / f"{name}.fcpxml")
    assert changes.compare(path, path)["identical"] is True


def rich() -> str:
    """Every sort of thing a cut can carry."""
    return """<fcpxml version="1.13"><resources>
<format id="r1" name="F" frameDuration="1/24s" width="1920" height="1080" colorSpace="1-1-1 (Rec. 709)" fieldOrder="progressive"/>
<format id="r2" frameDuration="1/25s" width="1280" height="720"/>
<asset id="a1" name="A" uid="UA" start="3600s" duration="100s" hasVideo="1" hasAudio="1" format="r2" audioRate="48000">
<media-rep kind="original-media" src="file:///m/A%20one.mov"/><metadata><md key="k" value="v"/></metadata></asset>
<asset id="a2" name="B" start="0s" duration="100s" hasVideo="1" format="r1"><media-rep kind="original-media" src="file:///m/B.mov"/></asset>
<asset id="a3" name="Spare" start="0s" duration="5s"><media-rep kind="original-media" src="file:///m/S.mov"/></asset>
<effect id="e1" name="Blur" uid="FxPlug:B"/><effect id="e2" name="Basic" uid="T/B.moti"/><effect id="e3" name="Dissolve" uid="FxPlug:D"/>
<media id="m1" name="Cam" uid="UM"><multicam format="r1"><mc-angle name="1" angleID="x"><asset-clip ref="a1" offset="0s" start="3600s" duration="50s"/></mc-angle>
<mc-angle name="2" angleID="y"><asset-clip ref="a2" offset="0s" start="0s" duration="50s"/></mc-angle></multicam></media>
<media id="m2" name="Nest"><sequence format="r1" duration="4s"><spine><asset-clip ref="a2" offset="0s" start="1s" duration="4s"/></spine></sequence></media>
</resources><library location="file:///L.fcpbundle/"><event name="Day 1" uid="EV"><asset-clip name="Bin" ref="a2" start="0s" duration="9s"/>
<project name="Cut" uid="P1" modDate="2026-01-01"><sequence format="r1" duration="24s" tcStart="3600s" tcFormat="NDF" audioLayout="stereo" audioRate="48k">
<note>seq note</note><spine>
<asset-clip name="One" ref="a1" offset="3600s" start="3602s" duration="4s" audioRole="dialogue" format="r2" tcFormat="NDF">
<note>n</note><conform-rate srcFrameRate="25"/><adjust-crop mode="trim"><trim-rect left="5"/></adjust-crop><adjust-conform type="fill"/>
<adjust-transform position="1 2" scale="1.1 1.1" rotation="3" anchor="4 5"><param name="rotation"><keyframeAnimation><keyframe time="3602s" value="1"/></keyframeAnimation></param></adjust-transform>
<adjust-blend amount="0.8" mode="5"/><adjust-stabilization type="automatic"/><adjust-colorConform enabled="1"/>
<adjust-volume amount="-3dB"><param name="amount"><fadeIn type="easeIn" duration="1s"/></param></adjust-volume><adjust-panner mode="1"/>
<title name="Lower" ref="e2" lane="1" offset="3603s" start="3600s" duration="1s" role="titles"><param name="Pos" key="9" value="1 1"/>
<text roll-up-height="2"><text-style ref="ts1">Ada</text-style></text><text-style-def id="ts1"><text-style font="H" fontSize="12"/></text-style-def></title>
<caption name="Cap" lane="2" offset="3603s" duration="1s" role="iTT?captionFormat=ITT.en"><text>hello</text></caption>
<spine lane="3" offset="3603s" name="story"><asset-clip name="S1" ref="a2" offset="0s" start="9s" duration="1s"/>
<transition name="Dissolve" offset="1/2s" duration="1s"><filter-video ref="e3" name="Dissolve"><param name="look" value="1"/></filter-video></transition>
<gap name="Gap" offset="1s" start="3600s" duration="1s"/><asset-clip name="S2" ref="a2" offset="2s" start="20s" duration="1s"/></spine>
<marker start="3603s" duration="1/24s" value="M1" note="mn" completed="0"/><chapter-marker start="3604s" duration="1/24s" value="C1" posterOffset="0s"/>
<keyword start="3602s" duration="4s" value="kw"/><rating name="fav" start="3602s" duration="4s" value="favorite"/>
<audio-channel-source srcCh="1, 2" role="dialogue"><adjust-volume amount="-1dB"/></audio-channel-source>
<filter-video ref="e1" name="Blur"><param name="Amount" value="10"/></filter-video><filter-audio ref="e1" name="Aud"/><metadata><md key="a" value="b"/></metadata></asset-clip>
<transition name="Dissolve" offset="3603s" duration="1s"/>
<mc-clip name="Multi" ref="m1" offset="3604s" start="10s" duration="4s"><mc-source angleID="x" srcEnable="all"/></mc-clip>
<ref-clip name="Nest" ref="m2" offset="3608s" duration="4s" srcEnable="all" useAudioSubroles="1"/>
<sync-clip name="Sync" offset="3612s" start="0s" duration="4s"><spine><asset-clip ref="a2" name="in" offset="0s" start="0s" duration="4s"/></spine><sync-source sourceID="storyline"/></sync-clip>
<clip name="Old" offset="3616s" start="1s" duration="4s"><video ref="a2" offset="0s" start="0s" duration="9s"/></clip>
<audition offset="3620s"><asset-clip name="Pick" ref="a2" start="30s" duration="2s"/><asset-clip name="Alt" ref="a2" start="40s" duration="2s"/></audition>
<asset-clip name="Fast" ref="a2" offset="3622s" start="50s" duration="2s"><timeMap frameSampling="floor" preservesPitch="1"><timept time="0s" value="0s" interp="linear"/><timept time="100s" value="200s" interp="linear"/></timeMap></asset-clip>
</spine></sequence></project><project name="Other"><sequence format="r1" duration="1s"><spine><gap name="Gap" start="0s" duration="1s"/></spine></sequence></project>
</event></library></fcpxml>"""


# What a compare may pass over in silence, and why: (element, attribute).
BOOKKEEPING = {
    ("fcpxml", "version"), ("library", "location"), ("event", "uid"), ("project", "uid"), ("project", "modDate"),
    ("format", "name"),    # the numbers beside it decide
    ("gap", "start"),      # a gap's clock is nobody's media
    ("gap", "offset"),     # what follows it says where it is itself
    ("sequence", "duration"),  # the items' lengths add up to it
}
MAIN_OFFSET = {"asset-clip", "mc-clip", "ref-clip", "sync-clip", "clip", "audition"}


def every_attribute(root):
    spine = root.find(".//project/sequence/spine")
    for elem in root.iter():
        for name in elem.attrib:
            if name == "id" or (elem.tag, name) in BOOKKEEPING:
                continue
            if name == "offset" and elem in list(spine) and elem.tag in MAIN_OFFSET:
                continue  # order and lengths place a storyline clip, as the parser reads it
            if name == "name" and elem.tag == "gap":
                continue
            yield elem, name


def mutated(value: str) -> str:
    if re.fullmatch(r"\d+(/\d+)?s", value):
        return t(changes.parse_seconds(value) + F(1, 48))
    if re.fullmatch(r"-?\d+", value):
        return str(int(value) + 1)
    if re.fullmatch(r"-?\d+\.\d+", value):
        return str(float(value) + 1)
    return value + "x"


def test_no_difference_is_passed_over_in_silence(tmp_path):
    """Change every attribute of a file that carries everything, one at a
    time: the compare must say something each time, or it must be on the
    short list of bookkeeping above."""
    a = write(tmp_path, "a.fcpxml", rich())
    root = ET.fromstring(rich())
    silent, tried = [], 0
    for elem, name in list(every_attribute(root)):
        was = elem.get(name)
        elem.set(name, {"enabled": "0"}.get(name) or mutated(was))
        out = changes.compare(a, write(tmp_path, "b.fcpxml", ET.tostring(root, encoding="unicode")))
        elem.set(name, was)
        tried += 1
        if out["identical"]:
            silent.append(f"{elem.tag} {elem.get('name') or elem.get('id') or ''} {name}={was}")
    assert tried > 200
    assert silent == [], "\n".join(silent)


def test_no_removed_element_is_passed_over_in_silence(tmp_path):
    a = write(tmp_path, "a.fcpxml", rich())
    root = ET.fromstring(rich())
    skip = {"fcpxml", "resources", "library", "sequence", "spine", "project", "event"}
    silent = []
    for parent in list(root.iter()):
        for n, child in enumerate(list(parent)):
            if child.tag in skip or child.tag == "format":
                continue
            parent.remove(child)
            out = changes.compare(a, write(tmp_path, "b.fcpxml", ET.tostring(root, encoding="unicode")))
            parent.insert(n, child)
            if out["identical"]:
                silent.append(f"{parent.tag} > {child.tag} {child.attrib}")
    assert silent == [], "\n".join(silent)


@pytest.mark.parametrize("old,new,label", [
    ('angleID="x" srcEnable="all"', 'angleID="y" srcEnable="all"', "multicam angles (Multi)"),
    ('start="1s" duration="4s"/></spine></sequence></media>', 'start="2s" duration="4s"/></spine></sequence></media>',
     "compound clip contents (Nest)"),
    ('name="Amount" value="10"', 'name="Amount" value="11"', "colour and effect settings (One)"),
    ('time="3602s" value="1"', 'time="3602s" value="2"', "keyframes and fades (One)"),
    ("<text>hello</text>", "<text>hallo</text>", "captions (One)"),
])
def test_what_is_seen_and_not_judged_is_named(tmp_path, old, new, label):
    assert old in rich()
    out = diff(tmp_path, rich(), rich().replace(old, new))
    assert out["changes"] == [] and out["identical"] is False
    assert out["not_compared"] == [label]
    assert out["summary"] == f"no change found in what was compared; not compared: {label}"


def test_ids_order_and_spelling_do_not_count(tmp_path):
    """The same cut with its resources renumbered and shuffled, its style ids
    renamed and its times spelled another way is the same cut."""
    cut = with_title()
    other = cut.xml(shuffle=random.Random(3)).replace("ts1", "ts9").replace('duration="10000s"', 'duration="20000/2s"')
    assert other != cut.xml()
    assert diff(tmp_path, cut, other)["identical"] is True


def test_a_bundle_sidecar_that_differs_is_named(tmp_path):
    for name in ("a", "b"):
        (tmp_path / f"{name}.fcpxmld").mkdir()
        (tmp_path / f"{name}.fcpxmld" / "Info.fcpxml").write_text(rich())
        (tmp_path / f"{name}.fcpxmld" / "track.dat").write_text("same")
    pair = [str(tmp_path / f"{n}.fcpxmld") for n in "ab"]
    assert changes.compare(*pair)["identical"] is True
    (tmp_path / "b.fcpxmld" / "track.dat").write_text("other")
    assert changes.compare(*pair)["not_compared"] == ["other files in the bundle"]


def test_a_file_without_a_timeline_is_refused_in_words(tmp_path):
    bare = write(tmp_path, "bare.fcpxml", "<fcpxml version='1.13'><resources/></fcpxml>")
    with pytest.raises(ValueError, match="bare.fcpxml has no timeline to compare"):
        changes.compare(bare, bare)


# -- against the files this server writes --------------------------------------

def test_the_servers_own_edits_read_back_as_what_they_are(tmp_path):
    from fcpxml.writer import FCPXMLModifier

    a = write(tmp_path, "a.fcpxml", basic())

    def after(edit):
        m = FCPXMLModifier(a)
        edit(m)
        return changes.compare(a, m.save(str(tmp_path / "b.fcpxml")))

    assert after(lambda m: None)["identical"] is True
    out = after(lambda m: m.change_speed("Two", 2.0))
    assert [c["text"] for c in out["changes"]] == [
        '"Two" changed speed from 100% to 200%, length 00:00:02:00 to 00:00:01:00.']
    assert out["not_compared"] == []
    out = after(lambda m: m.delete_clip(["Two"]))
    assert [c["kind"] for c in out["changes"]] == ["removed"]


# -- the property --------------------------------------------------------------

def random_cut(rng: random.Random) -> Cut:
    spine, take = [], 0
    for n in range(rng.randint(5, 10)):
        if rng.random() < 0.3:  # a take bladed into pieces, all with one name
            take += 1
            at = rng.randint(0, 50)
            for _ in range(rng.randint(2, 4)):
                size = rng.randint(30, 90)
                spine.append(clip(f"Take {take}", f"T{take}", at, size))
                at += size
        elif rng.random() < 0.12 and spine and spine[-1]["kind"] != "gap":
            spine.append(gap(rng.randint(20, 60)))
        else:
            spine.append(clip(f"Clip {n}", f"C{n}", rng.randint(0, 500), rng.randint(30, 120)))
    for n, c in enumerate(spine):
        if rng.random() < 0.3:
            c["hung"].append(hang(clip(f"Over {n}", f"O{n}", rng.randint(0, 90), rng.randint(10, 25)),
                                  rng.choice([1, 2, -1]), rng.randint(0, 4)))
        elif rng.random() < 0.2:
            c["hung"].append(title(f"Title {n}", f"Words {n}", rng.randint(10, 25), 3, rng.randint(0, 4)))
        elif rng.random() < 0.15:
            c["hung"].append({"story": [clip(f"Story {n}.{i}", f"S{n}{i}", 0, rng.randint(4, 9)) for i in range(3)],
                              "lane": 4, "into": fr(1)})
        if c["kind"] == "clip" and rng.random() < 0.3:
            c["markers"].append((f"Mark {n}", fr(rng.randint(1, 9))))
        after = spine[n + 1] if n + 1 < len(spine) else None
        if after and "gap" not in (c["kind"], after["kind"]) and rng.random() < 0.2:
            c["out"] = ("Cross Dissolve", fr(rng.choice([8, 12])))
    return Cut(spine).stamp()


def expected_spine_order(a: Cut, b: Cut):
    ids_b = [c["uid"] for c in b.spine]
    return [c["uid"] for c in a.spine if c["uid"] in ids_b]


def apply_random_edits(rng: random.Random, a: Cut) -> tuple[Cut, list[dict]]:
    """(the edited cut, what must be reported). Each edit touches its own
    clip, so no two of them can add up to a third thing."""
    b = copy.deepcopy(a)
    want: list[dict] = []  # {kind, uid, edge?, facts?}
    touched: set = set()

    def pick(test=lambda c: True):
        pool = [c for c in b.everything() if c["uid"] not in touched and test(c)]
        if not pool:
            return None
        c = rng.choice(pool)
        touched.add(c["uid"])
        return c

    def note(kind, c, **facts):
        want.append({"kind": kind, "uid": c["uid"], **facts})

    def on_spine(c):
        return any(c is s for s in b.spine)

    def plain(c):
        return c["kind"] == "clip"

    def add():
        new = {**clip(f"New {len(want)}", f"N{len(want)}", 5, rng.randint(20, 60)), "uid": f"new{len(want)}"}
        spots = [i for i in range(len(b.spine) + 1) if i == 0 or not b.spine[i - 1]["out"]]
        b.spine.insert(rng.choice(spots), new)
        touched.add(new["uid"])
        note("added", new)

    def add_gap():
        spots = [i for i in range(1, len(b.spine)) if not b.spine[i - 1]["out"]
                 and "gap" not in (b.spine[i - 1]["kind"], b.spine[i]["kind"])
                 and not {b.spine[i - 1]["uid"], b.spine[i]["uid"]} & touched]
        if spots:
            i = rng.choice(spots)
            touched.update({b.spine[i - 1]["uid"], b.spine[i]["uid"]})
            new = {**gap(rng.randint(5, 30)), "uid": f"gap{len(want)}"}
            touched.add(new["uid"])
            b.spine.insert(i, new)
            note("added", new)

    def remove():
        def alone(c):
            i = next((i for i, s in enumerate(b.spine) if s is c), None)
            return (i is not None and plain(c) and not c["hung"] and not c["out"]
                    and not (i and b.spine[i - 1]["out"]) and len(b.spine) > 4)
        if c := pick(alone):
            b.spine.remove(c)
            note("removed", c)

    def trim():
        if c := pick(lambda c: plain(c) and not c["markers"] and not c["hung"]):
            edge = rng.choice(["start", "end", "both"])
            by = rng.randint(1, 3)
            if edge != "end":
                c["in"] += fr(by)
                c["len"] -= fr(by)
            if edge != "start":
                c["len"] -= fr(1)
            note("trimmed", c, edge=edge)
            # a head trim of a clip in place changes nothing about the clips around it

    def slip():
        if c := pick(lambda c: plain(c) and not c["markers"] and not c["hung"] and not c["name"].startswith("Take")):
            c["in"] += fr(rng.randint(1, 3))
            note("trimmed", c, edge="both")

    def replace():
        if c := pick(plain):
            c["src"] = f"R{len(want)}"
            note("replaced", c, matched_by="name")

    def retime():
        if c := pick(lambda c: plain(c) and not c["markers"] and not c["hung"] and (c["len"] / FRAME) % 2 == 0):
            c["speed"], c["len"] = F(2), c["len"] / 2
            note("retimed", c, properties=[{"name": "speed", "before": "100%", "after": "200%"}])

    def adjust():
        if c := pick(plain):
            prop, value = rng.choice([("volume", "-6dB"), ("scale", "1.5 1.5"), ("position", "10 -4"), ("opacity", "0.5")])
            c["props"][prop] = value
            note("adjusted", c, properties=[{"name": prop, "before": DEFAULTS[prop], "after": value}])

    def switch():
        if c := pick(plain):
            c["on"] = False
            note("disabled", c)

    def rename():
        if c := pick(plain):
            was, c["name"] = c["name"], f"Renamed {len(want)}"
            note("title_changed", c, text_before=was, text_after=c["name"])

    def retitle():
        if c := pick(lambda c: c["kind"] == "title"):
            was, c["text"] = c["text"], "Other words"
            note("title_changed", c, text_before=was, text_after=c["text"])

    def nudge():
        hung = [h for c in b.spine for h in c["hung"] if not h.get("story") and h["uid"] not in touched]
        if hung:
            h = rng.choice(hung)
            touched.add(h["uid"])
            h["into"] += fr(rng.randint(1, 3))
            note("moved", h)

    def nudge_story():
        hung = [h for c in b.spine for h in c["hung"] if h.get("story") and not {s["uid"] for s in h["story"]} & touched]
        if hung:
            h = rng.choice(hung)
            touched.update(s["uid"] for s in h["story"])
            h["into"] += fr(2)
            note("moved", h["story"][0])

    def mark():
        if c := pick(plain):
            c["markers"].append((f"Fresh {len(want)}", fr(3)))
            want.append({"kind": "marker_added", "marker": c["markers"][-1][0], "host": c["uid"]})

    def unmark():
        if c := pick(lambda c: c["markers"] and on_spine(c)):
            name, _ = c["markers"].pop()
            want.append({"kind": "marker_removed", "marker": name, "host": c["uid"]})

    def shift_mark():
        if c := pick(lambda c: c["markers"] and on_spine(c)):
            name, into = c["markers"].pop()
            c["markers"].append((name, into + fr(5)))
            want.append({"kind": "marker_moved", "marker": name, "host": c["uid"]})

    def dissolve():
        spots = [i for i in range(len(b.spine) - 1) if "gap" not in (b.spine[i]["kind"], b.spine[i + 1]["kind"])
                 and not {b.spine[i]["uid"], b.spine[i + 1]["uid"]} & touched]
        if spots:
            i = rng.choice(spots)
            touched.update({b.spine[i]["uid"], b.spine[i + 1]["uid"]})
            had = b.spine[i]["out"]
            if had:
                b.spine[i]["out"] = rng.choice([None, ("Wipe", had[1]), (had[0], fr(20))])
                kind = "transition_changed" if b.spine[i]["out"] else "transition_removed"
            else:
                b.spine[i]["out"], kind = ("Cross Dissolve", fr(12)), "transition_added"
            want.append({"kind": kind, "after_clip": b.spine[i]["uid"]})

    edits = [add, add_gap, remove, trim, slip, replace, retime, adjust, switch, rename, retitle, nudge, nudge_story,
             mark, unmark, shift_mark, dissolve]
    for edit in rng.sample(edits, rng.randint(1, 7)):
        edit()
    if rng.random() < 0.35:
        move(rng, a, b, touched, note)
    if rng.random() < 0.1:
        b.size = (1080, 1920)
        want.append({"kind": "format"})
    return b, want


def move(rng, a, b, touched, note):
    """Take one storyline clip past two or more others that kept their order,
    so there is one shortest way to say it."""
    kept = {c["uid"] for c in a.spine if c["kind"] != "gap"}
    for i in rng.sample(range(len(b.spine)), len(b.spine)):
        c = b.spine[i]
        if c["kind"] != "clip" or c["uid"] in touched or c["uid"] not in kept or c["out"] or (i and b.spine[i - 1]["out"]):
            continue
        beside = [b.spine[j] for j in (i - 1, i + 1) if 0 <= j < len(b.spine)]
        if any(s["kind"] == "gap" for s in beside):
            continue
        for to in rng.sample(range(len(b.spine) - 1), len(b.spine) - 1):
            rest = b.spine[:i] + b.spine[i + 1:]
            passed = [s for s in rest[min(i, to):max(i, to)] if s["uid"] in kept and s["kind"] == "clip"]
            around = [rest[j] for j in (to - 1, to) if 0 <= j < len(rest)]
            if len(passed) < 2 or any(s["kind"] == "gap" for s in around) or (to and rest[to - 1]["out"]):
                continue
            b.spine[:] = rest[:to] + [c] + rest[to:]
            touched.add(c["uid"])
            note("moved", c)
            return


def spots(cut: Cut):
    """uid -> marker and cut positions, from this file's own arithmetic."""
    marks, cuts, at = {}, {}, F(0)
    for c in cut.spine:
        for name, into in c["markers"]:
            marks[name] = at + into
        for h in c["hung"]:
            for name, into in h.get("markers", ()):
                marks[name] = at + h["into"] + into
            inner = at + h["into"]
            for s in h.get("story") or ():
                for name, into in s["markers"]:
                    marks[name] = inner + into
                inner += s["len"]
        at += c["len"]
        if c["out"]:
            cuts[c["uid"]] = (at - c["out"][1] / 2, c["out"][1])
    return marks, cuts


def check_exactly(out: dict, a: Cut, b: Cut, want: list[dict]):
    before, after = a.layout(), b.layout()
    marks, cuts = (spots(a), spots(b)), None
    cuts = marks[0][1], marks[1][1]
    marks = marks[0][0], marks[1][0]
    left = list(out["changes"])
    for w in want:
        if "uid" in w:
            sides = (before.get(w["uid"]), after.get(w["uid"]))
            shown = sides[1] or sides[0]
            expect = {"kind": w["kind"], "clip": shown["clip"], "lane": shown["lane"],
                      "before": sides[0] and sides[0]["spot"], "after": sides[1] and sides[1]["spot"],
                      "edge": w.get("edge"), "shifted_only": False}
            expect |= {k: v for k, v in w.items() if k not in ("uid",)}
            hit = [c for c in left if all(c.get(k) == v for k, v in expect.items())]
        elif "marker" in w:
            ends = [None if m is None else t(m) for m in (marks[0].get(w["marker"]), marks[1].get(w["marker"]))]
            hit = [c for c in left if c["kind"] == w["kind"]
                   and [c["before"] and c["before"]["at"], c["after"] and c["after"]["at"]] == ends
                   and w["marker"] in (c["text_before"], c["text_after"])]
        elif "after_clip" in w:
            ends = [None if s is None else (t(s[0]), t(s[1])) for s in (cuts[0].get(w["after_clip"]), cuts[1].get(w["after_clip"]))]
            hit = [c for c in left if c["kind"] == w["kind"]
                   and [s and (s["at"], s["length"]) for s in (c["before"], c["after"])] == ends]
        else:
            hit = [c for c in left if c["kind"] == w["kind"]]
        assert len(hit) == 1, f"{w} was reported {len(hit)} times in {json.dumps(out['changes'], indent=1)}"
        left.remove(hit[0])
    assert left == [], f"reported but never done: {json.dumps(left, indent=1)}"
    assert out["not_compared"] == []
    listed = {w["uid"] for w in want if w["kind"] == "moved"}
    slid = sum(1 for u in set(before) & set(after) if u not in listed and before[u]["clip"] != "Gap"
               and before[u]["spot"]["at"] != after[u]["spot"]["at"])
    said = re.search(r"(\d+) clips? only slid", out["summary"])
    assert (int(said.group(1)) if said else 0) == slid


CASES = 240


@pytest.mark.parametrize("block", range(8))
def test_exactly_the_edits_that_were_made_are_reported(tmp_path, block):
    for seed in range(block * CASES // 8, (block + 1) * CASES // 8):
        rng = random.Random(seed)
        a = random_cut(rng)
        b, want = apply_random_edits(rng, a)
        pa, pb = write(tmp_path, "a.fcpxml", a), write(tmp_path, "b.fcpxml", b)
        out = changes.compare(pa, pb)
        try:
            check_exactly(out, a, b, want)
        except AssertionError as exc:
            raise AssertionError(f"seed {seed}: {exc}") from None
        back = changes.compare(pb, pa)
        assert [without_words(c) for c in back["changes"]] == [mirror(c) for c in out["changes"]], f"seed {seed}"
        # the same input, written with its resources in another order, gives the same document
        shuffled = write(tmp_path, "b.fcpxml", b, shuffle=rng)
        again = changes.compare(pa, shuffled)
        again["current"]["sha256"] = out["current"]["sha256"]
        assert json.dumps(again) == json.dumps(out), f"seed {seed}"


def test_the_property_covers_every_kind_of_edit():
    seen, total = set(), 0
    for seed in range(CASES):
        rng = random.Random(seed)
        _, want = apply_random_edits(rng, random_cut(rng))
        seen |= {w["kind"] for w in want}
        total += len(want)
    assert seen == set(changes.KINDS) - {"enabled"} and total > 500


@pytest.mark.parametrize("seed", range(40))
def test_two_unrelated_cuts_still_mirror(tmp_path, seed):
    """Nothing to recognise and every tie to break: the swap must still be
    the mirror image."""
    rng = random.Random(seed)
    names, srcs = ["A", "B"], ["X", "Y"]

    def mess():
        return Cut([gap(rng.choice([10, 20])) if rng.random() < 0.2 else
                    clip(rng.choice(names), rng.choice(srcs), rng.choice([0, 10, 20]), rng.choice([20, 40]))
                    for _ in range(12)]).stamp()
    pa, pb = write(tmp_path, "a.fcpxml", mess()), write(tmp_path, "b.fcpxml", mess())
    out, back = changes.compare(pa, pb), changes.compare(pb, pa)
    assert [without_words(c) for c in back["changes"]] == [mirror(c) for c in out["changes"]]


# -- the page ------------------------------------------------------------------

def test_render_escapes_names_and_paths(tmp_path):
    a, b = edited(lambda c: c.spine[1].update(name="<b>*x*</b> | `y`\n# z", len=fr(20)))
    page = changes.render(diff(tmp_path, a, b))
    assert "<b>" not in page.replace("\\<b\\>", "")
    assert "\n# z" not in page and "\\*x\\*" in page and "\\|" in page


def test_render_says_what_was_not_judged(tmp_path):
    out = diff(tmp_path, rich(), rich().replace("<text>hello</text>", "<text>hallo</text>"))
    page = changes.render(out)
    assert "Different, but not judged here:" in page and "- captions (One)" in page
