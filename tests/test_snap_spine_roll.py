"""``snap_to_beats`` rolls spine cuts instead of stretching one side.

Moving a cut used to change the outgoing clip's duration and the incoming
clip's offset only. The incoming clip kept its start and duration, so the
timeline gained an overlap or a hole and a different length, and the times
were float-derived rationals off the frame grid.
"""

import asyncio
import json
import re
import xml.etree.ElementTree as ET
from fractions import Fraction

import pytest

import server
from fcpxml.rational import parse_seconds
from fcpxml.writer import FCPXMLModifier

FD = Fraction(1001, 30000)  # one frame at 29.97


def _run(coro):
    return asyncio.run(coro)


def _t(frames: int) -> str:
    return f"{frames * 1001}/30000s"


def _timeline(tmp_path, clips, asset_frames=1800, name="cut.fcpxml"):
    """A 29.97 spine of asset-clips; *clips* is [(name, start_f, dur_f), ...]."""
    spine, offset = [], 0
    for clip_name, start, dur in clips:
        spine.append(
            f'<asset-clip ref="r2" name="{clip_name}" offset="{_t(offset)}" '
            f'start="{_t(start)}" duration="{_t(dur)}" tcFormat="NDF"/>'
        )
        offset += dur
    xml = f'''<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE fcpxml>
<fcpxml version="1.13">
  <resources>
    <format id="r1" frameDuration="1001/30000s" width="1920" height="1080"/>
    <asset id="r2" name="src" start="0s" duration="{_t(asset_frames)}" hasVideo="1" format="r1">
      <media-rep kind="original-media" src="file:///tmp/src.mov"/>
    </asset>
  </resources>
  <library><event name="e"><project name="p">
    <sequence format="r1" duration="{_t(offset)}" tcStart="0s" tcFormat="NDF">
      <spine>{"".join(spine)}</spine>
    </sequence>
  </project></event></library>
</fcpxml>'''
    path = tmp_path / name
    path.write_text(xml)
    return path


def _marked(tmp_path, path, beats):
    beats_path = tmp_path / "beats.json"
    beats_path.write_text(json.dumps({"bpm": 120.0, "beats": beats}))
    marked = tmp_path / "marked.fcpxml"
    _run(server.handle_import_beat_markers({
        "filepath": str(path), "beats_path": str(beats_path),
        "output_path": str(marked),
    }))
    return marked


def _spine(path):
    root = ET.parse(path).getroot()
    return [
        {k: parse_seconds(e.get(k)) for k in ("offset", "start", "duration")}
        | {"name": e.get("name"), "element": e}
        for e in root.find(".//spine")
    ]


def _snap(path, out, **kw):
    return _run(server.handle_snap_to_beats({
        "filepath": str(path), "output_path": str(out), **kw,
    }))[0].text


class TestSpineSnapIsARollEdit:

    def _cut(self, tmp_path, beats):
        # cuts at frames 60 and 150; plenty of source media either side
        path = _timeline(tmp_path, [("a", 300, 60), ("b", 600, 90), ("c", 900, 60)])
        out = tmp_path / "synced.fcpxml"
        text = _snap(_marked(tmp_path, path, beats), out)
        return path, out, text

    def test_every_time_value_lands_on_the_frame_grid(self, tmp_path):
        # beats 3 frames after the first cut, 2 before the second
        _, out, _ = self._cut(tmp_path, [float(63 * FD), float(148 * FD)])
        values = re.findall(r'(?:offset|start|duration)="([0-9/]+)s"', out.read_text())
        assert values
        for v in values:
            assert (parse_seconds(v) / FD).denominator == 1, v

    def test_length_and_continuity_are_preserved(self, tmp_path):
        path, out, text = self._cut(tmp_path, [float(63 * FD), float(148 * FD)])
        before, after = _spine(path), _spine(out)
        total = lambda s: s[-1]["offset"] + s[-1]["duration"]  # noqa: E731
        assert total(after) == total(before)
        for prev, nxt in zip(after, after[1:]):
            assert prev["offset"] + prev["duration"] == nxt["offset"]
        assert [c["offset"] for c in after[1:]] == [63 * FD, 148 * FD]
        assert "2 of 2 cuts moved" in text

    def test_incoming_source_moves_with_the_cut(self, tmp_path):
        path, out, _ = self._cut(tmp_path, [float(63 * FD)])
        b_before, b_after = _spine(path)[1], _spine(out)[1]
        # A roll keeps each clip's source-to-timeline mapping, so the frame
        # on screen at any instant after the cut is unchanged.
        assert (b_after["start"] - b_after["offset"]
                == b_before["start"] - b_before["offset"])

    def test_every_cut_lands_in_exactly_one_bucket(self, tmp_path):
        # one beat in reach of cut 1, nothing near cut 2
        _, _, text = self._cut(tmp_path, [float(63 * FD)])
        assert "1 of 2 cuts moved" in text
        assert "No Marker Within 6 Frames**: 1" in text

    def test_roll_without_source_media_is_skipped_not_forced(self, tmp_path):
        # clip a uses the asset up to its very last frame, so it cannot grow
        path = _timeline(tmp_path, [("a", 1740, 60), ("b", 0, 90)], asset_frames=1800)
        out = tmp_path / "synced.fcpxml"
        text = _snap(_marked(tmp_path, path, [float(63 * FD)]), out)
        assert "0 of 1 cut moved" in text
        assert "no media past its out point" in text
        assert _spine(out)[0]["duration"] == 60 * FD

    def test_marker_left_outside_its_host_is_rehomed(self, tmp_path):
        # Beats at frames 57 and 58 are both imported onto clip a.  The cut
        # at 60 rolls to the nearer one, 58, so a now ends exactly where the
        # frame-58 marker sits: it is outside a and must move to b.
        path = _timeline(tmp_path, [("a", 300, 60), ("b", 600, 90)])
        out = tmp_path / "synced.fcpxml"
        _snap(_marked(tmp_path, path, [float(57 * FD), float(58 * FD)]), out)
        after = _spine(out)
        assert after[0]["duration"] == 58 * FD
        assert sum(1 for _ in after[1]["element"].iter("marker")) == 1
        for clip in after:
            host_end = clip["start"] + clip["duration"]
            for marker in clip["element"].iter("marker"):
                at = parse_seconds(marker.get("start"))
                assert clip["start"] <= at < host_end, (clip["name"], at)
        assert sum(1 for _ in ET.parse(out).getroot().iter("marker")) == 2

    def _snap_xml(self, tmp_path, edit, beats, clips=None, **kw):
        """Snap a cut whose XML *edit* changed after the beats went in."""
        path = _timeline(tmp_path, clips or [("a", 300, 60), ("b", 600, 90), ("c", 900, 60)], **kw)
        marked = _marked(tmp_path, path, beats)
        marked.write_text(edit(marked.read_text()))
        out = tmp_path / "synced.fcpxml"
        return _spine(marked), _snap(marked, out), _spine(out)

    @pytest.mark.parametrize("tag", ["mc-clip", "sync-clip", "ref-clip"])
    def test_clips_either_side_of_a_container_are_not_adjacent(self, tmp_path, tag):
        def edit(xml):
            root = ET.fromstring(xml)
            root.find(".//spine")[1].tag = tag
            return ET.tostring(root, encoding="unicode")

        # the first roll takes frames from the container, which is safe; the
        # second needs more of it than the document can vouch for
        before, text, after = self._snap_xml(
            tmp_path, edit, [float(63 * FD), float(153 * FD)])
        assert "cannot tell how much media b has to spare" in text
        assert after[2]["offset"] == before[2]["offset"]
        for prev, nxt in zip(after, after[1:]):
            assert prev["offset"] + prev["duration"] == nxt["offset"]

    @pytest.mark.parametrize("beat", [57, 63])
    def test_connected_title_on_the_cut_keeps_its_timeline_position(self, tmp_path, beat):
        # the title starts one frame to the side of the cut that gets rolled over
        at = 61 if beat > 60 else 58
        host, local = ("b", 600 + at - 60) if at >= 60 else ("a", 300 + at)

        def edit(xml):
            root = ET.fromstring(xml)
            clip = next(c for c in root.find(".//spine") if c.get("name") == host)
            clip.insert(0, ET.Element("title", {
                "lane": "1", "name": "T", "offset": _t(local), "duration": _t(20)}))
            return ET.tostring(root, encoding="unicode")

        path = tmp_path / "titled.fcpxml"
        source = _timeline(tmp_path, [("a", 300, 60), ("b", 600, 90)])
        path.write_text(edit(_marked(tmp_path, source, [float(beat * FD)]).read_text()))
        modifier = FCPXMLModifier(str(path))
        report = modifier.snap_spine_cuts(modifier.timeline_marker_seconds())
        assert [m["shift_frames"] for m in report["moved"]] == [beat - 60]
        found = [(clip, t) for clip in modifier._get_spine() for t in clip.iter("title")]
        assert len(found) == 1
        clip, title = found[0]
        assert clip.get("name") != host
        assert (parse_seconds(title.get("offset")) - parse_seconds(clip.get("start"))
                + parse_seconds(clip.get("offset"))) == at * FD

    def test_a_cut_under_a_transition_is_named_and_left_alone(self, tmp_path):
        def edit(xml):
            root = ET.fromstring(xml)
            root.find(".//spine").insert(1, ET.Element("transition", {
                "name": "Cross Dissolve", "offset": _t(55), "duration": _t(10)}))
            return ET.tostring(root, encoding="unicode")

        before, text, after = self._snap_xml(tmp_path, edit, [float(63 * FD)])
        assert "next to a transition" in text
        assert "**Cuts Considered**: 2" in text
        keys = ("offset", "start", "duration")
        assert [[c[k] for k in keys] for c in after] == [[c[k] for k in keys] for c in before]

    def test_a_hole_before_the_clip_is_not_rolled(self, tmp_path):
        def edit(xml):
            return xml.replace(f'offset="{_t(60)}"', f'offset="{_t(61)}"')

        before, text, after = self._snap_xml(tmp_path, edit, [float(64 * FD)])
        assert "does not meet the end of a" in text
        assert after[1]["offset"] == before[1]["offset"]

    @pytest.mark.parametrize("child,reason", [
        ('<timeMap><timept time="0s" value="0s"/><timept time="10s" value="20s"/></timeMap>',
         "a is retimed"),
        ('<conform-rate srcFrameRate="24"/>', "cannot tell how much media a has to spare"),
    ])
    def test_retimed_and_conformed_clips_are_not_stretched(self, tmp_path, child, reason):
        def edit(xml):
            root = ET.fromstring(xml)
            root.find(".//spine")[0].insert(0, ET.fromstring(child))
            return ET.tostring(root, encoding="unicode")

        before, text, after = self._snap_xml(tmp_path, edit, [float(63 * FD)])
        assert reason in text
        assert after[0]["duration"] == before[0]["duration"]
