"""EDL, xmeml and Resolve exports: source times, <file>, and what is left out.

The sample is a camera file on a 01:00:00:00 timecode clock, because every
defect here hid behind assets that start at 0s.
"""

import asyncio
import re
import xml.etree.ElementTree as ET

import pytest

import server
from fcpxml.export import DaVinciExporter

DOC = """<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE fcpxml>
<fcpxml version="1.11">
  <resources>
    <format id="r1" name="FFVideoFormat1080p24" frameDuration="1/24s" width="1920" height="1080"/>
    <asset id="a1" name="Cam" start="3600s" duration="120s" hasVideo="1" hasAudio="1" format="r1">
      <media-rep kind="original-media" src="file:///Media/My%20Cam.mov"/>
    </asset>
    <asset id="a2" name="Plain" start="0s" duration="60s" hasVideo="1" hasAudio="1" format="r1">
      <media-rep kind="original-media" src="file:///Media/plain.mov"/>
    </asset>
    <asset id="a3" name="Card" start="0s" duration="0s" hasVideo="1" format="r1">
      <media-rep kind="original-media" src="file:///Media/card.png"/>
    </asset>
    <effect id="e1" name="Cross Dissolve" uid="x"/>
  </resources>
  <library><event name="E"><project name="Interchange">
    <sequence format="r1" duration="15s" tcStart="0s" tcFormat="NDF">
      <spine>
        <asset-clip ref="a1" name="CAM" offset="0s" start="3630s" duration="5s">
          <asset-clip ref="a1" name="BROLL" lane="1" offset="3631s" start="3610s" duration="2s"/>
          <marker start="3631s" duration="1/24s" value="note"/>
        </asset-clip>
        <transition name="Cross Dissolve" offset="108/24s" duration="1s"/>
        <asset-clip ref="a2" name="PLAIN" offset="5s" start="10s" duration="5s">
          <timeMap>
            <timept time="0s" value="0s" interp="linear"/>
            <timept time="30s" value="60s" interp="linear"/>
          </timeMap>
        </asset-clip>
        <video ref="a3" name="CARD" offset="10s" start="3600s" duration="5s"/>
      </spine>
    </sequence>
  </project></event></library>
</fcpxml>"""

PLAIN_CUT = """<?xml version="1.0" encoding="UTF-8"?>
<fcpxml version="1.11">
  <resources>
    <format id="r1" name="FFVideoFormat1080p24" frameDuration="1/24s" width="1920" height="1080"/>
    <asset id="a2" name="Plain" start="0s" duration="60s" hasVideo="1" hasAudio="1" format="r1">
      <media-rep kind="original-media" src="file:///Media/plain.mov"/>
    </asset>
  </resources>
  <library><event name="E"><project name="Cut">
    <sequence format="r1" duration="5s">
      <spine><asset-clip ref="a2" name="PLAIN" offset="0s" start="30s" duration="5s"/></spine>
    </sequence>
  </project></event></library>
</fcpxml>"""

COMPOUND = """<?xml version="1.0" encoding="UTF-8"?>
<fcpxml version="1.11">
  <resources>
    <format id="r1" name="FFVideoFormat1080p24" frameDuration="1/24s" width="1920" height="1080"/>
    <asset id="a2" name="Plain" start="0s" duration="60s" hasVideo="1" format="r1">
      <media-rep kind="original-media" src="file:///Media/plain.mov"/>
    </asset>
    <media id="m1" name="Nest"><sequence format="r1" duration="10s"><spine>
      <asset-clip ref="a2" name="INNER" offset="0s" duration="10s"/>
    </spine></sequence></media>
  </resources>
  <library><event name="E"><project name="Compound">
    <sequence format="r1" duration="4s">
      <spine><ref-clip ref="m1" name="Nest" offset="0s" start="2s" duration="4s"/></spine>
    </sequence>
  </project></event></library>
</fcpxml>"""


def _write(tmp_path, xml, name="p.fcpxml"):
    path = tmp_path / name
    path.write_text(xml)
    return path


def _edl(path):
    return asyncio.run(server.handle_export_edl({"filepath": str(path)}))[0].text


def _events(text):
    """{clip name: (source in, source out, record in, record out)}."""
    rows = re.findall(r"^\d{3} .*?((?:\d\d:){3}\d\d(?: (?:\d\d:){3}\d\d){3})\n\* FROM CLIP NAME: (.*)$",
                      text, re.M)
    return {name: tuple(times.split()) for times, name in rows}


def _xmeml(tmp_path, xml=DOC):
    out = tmp_path / "out.xml"
    exporter = DaVinciExporter(str(_write(tmp_path, xml)))
    exporter.export_xmeml(str(out))
    return ET.parse(out).getroot(), exporter


def _items(root, name):
    return [i for i in root.iter("clipitem") if i.findtext("name") == name]


def _in_out(root, name):
    item = _items(root, name)[0]
    return int(item.findtext("in")), int(item.findtext("out"))


class TestEdlSourceTimes:
    def test_source_out_is_source_in_plus_duration(self, tmp_path):
        events = _events(_edl(_write(tmp_path, PLAIN_CUT)))
        assert events["PLAIN"] == ("00:00:30:00", "00:00:35:00", "00:00:00:00", "00:00:05:00")

    def test_source_times_stay_on_the_files_timecode_clock(self, tmp_path):
        events = _events(_edl(_write(tmp_path, DOC)))
        assert events["CAM"] == ("01:00:30:00", "01:00:35:00", "00:00:00:00", "00:00:05:00")
        assert events["BROLL"] == ("01:00:10:00", "01:00:12:00", "00:00:01:00", "00:00:03:00")


class TestXmemlSourceTimes:
    def test_in_out_are_frames_into_the_file(self, tmp_path):
        root, _ = _xmeml(tmp_path)
        assert _in_out(root, "CAM") == (30 * 24, 35 * 24)
        assert _in_out(root, "BROLL") == (10 * 24, 12 * 24)
        assert _in_out(root, "PLAIN") == (10 * 24, 15 * 24)

    def test_a_still_starts_at_its_one_picture(self, tmp_path):
        root, _ = _xmeml(tmp_path)
        assert _in_out(root, "CARD") == (0, 5 * 24)

    def test_a_start_before_the_asset_clock_is_clamped_and_said(self, tmp_path):
        xml = DOC.replace('name="CAM" offset="0s" start="3630s"', 'name="CAM" offset="0s"')
        root, exporter = _xmeml(tmp_path, xml)
        assert _in_out(root, "CAM") == (0, 5 * 24)
        assert any("before its file" in line and "CAM" in line for line in exporter.omitted)


class TestXmemlFileElement:
    def test_first_use_describes_the_file(self, tmp_path):
        root, _ = _xmeml(tmp_path)
        file = _items(root, "CAM")[0].find("file")
        assert file.get("id")
        assert file.findtext("name") == "My Cam.mov"
        assert file.findtext("pathurl") == "file:///Media/My%20Cam.mov"
        assert file.findtext("rate/timebase") == "24"
        assert file.findtext("rate/ntsc") == "FALSE"
        assert file.findtext("duration") == str(120 * 24)
        assert file.findtext("timecode/string") == "01:00:00:00"
        assert file.findtext("timecode/frame") == str(3600 * 24)
        assert file.findtext("timecode/displayformat") == "NDF"

    def test_later_uses_point_at_it_by_id(self, tmp_path):
        root, _ = _xmeml(tmp_path)
        files = [i.find("file") for i in root.iter("clipitem") if i.find("file") is not None]
        by_id = {}
        for file in files:
            by_id.setdefault(file.get("id"), []).append(file)
        assert len(by_id) == 3
        for uses in by_id.values():
            assert len(uses[0]) > 0
            assert all(len(again) == 0 for again in uses[1:])

    def test_a_compound_first_does_not_take_the_files_description(self, tmp_path):
        """A compound using a file before a direct use knows only its path. The
        direct use still describes the file in full (Codex review of #84)."""
        xml = COMPOUND.replace(
            '<spine><ref-clip ref="m1" name="Nest" offset="0s" start="2s" duration="4s"/></spine>',
            '<spine><ref-clip ref="m1" name="Nest" offset="0s" start="2s" duration="4s"/>'
            '<asset-clip ref="a2" name="DIRECT" offset="4s" start="0s" duration="2s"/></spine>',
        ).replace('<sequence format="r1" duration="4s">', '<sequence format="r1" duration="6s">')
        root, _ = _xmeml(tmp_path, xml)
        direct = _items(root, "DIRECT")[0].find("file")
        assert direct.findtext("duration") == str(60 * 24)
        assert direct.findtext("timecode/string") == "00:00:00:00"
        by_id = {}
        for file in root.iter("file"):
            by_id.setdefault(file.get("id"), []).append(file)
        for uses in by_id.values():
            assert len(uses[0]) > 0 and all(len(again) == 0 for again in uses[1:])

    def test_a_files_own_rate_is_written_not_the_sequences(self, tmp_path):
        xml = PLAIN_CUT.replace(
            "<asset ", '<format id="r9" frameDuration="1001/30000s" width="1280" height="720"/><asset ', 1
        ).replace('hasAudio="1" format="r1"', 'hasAudio="1" format="r9"')
        root, _ = _xmeml(tmp_path, xml)
        file = _items(root, "PLAIN")[0].find("file")
        assert (file.findtext("rate/timebase"), file.findtext("rate/ntsc")) == ("30", "TRUE")


class TestOmissionsAreSaid:
    def test_xmeml_reply_names_what_it_left_out(self, tmp_path):
        path = _write(tmp_path, DOC)
        text = asyncio.run(server.handle_export_fcp7_xml(
            {"filepath": str(path), "output_path": str(tmp_path / "o.xml")}))[0].text
        assert "Not carried" in text
        assert "1 transition" in text
        assert "1 marker" in text
        assert "1 speed change" in text and "PLAIN" in text

    def test_edl_reply_names_what_it_left_out(self, tmp_path):
        text = _edl(_write(tmp_path, DOC))
        assert "Not carried" in text
        assert "1 transition" in text
        assert "1 marker" in text
        assert "1 speed change" in text
        assert "1 connected clip" in text

    def test_spine_titles_are_named_and_music_below_keeps_the_spine_audio(self, tmp_path):
        xml = PLAIN_CUT.replace(
            'start="30s" duration="5s"/>',
            'start="30s" duration="5s"><asset-clip ref="a2" name="BED" lane="-1" offset="30s" '
            'duration="5s"/></asset-clip><title name="T" offset="5s" duration="1s"/>',
        )
        root, exporter = _xmeml(tmp_path, xml)
        assert "1 title" in "\n".join(exporter.omitted)
        names = [n.text for n in root.findall(".//sequence/media/audio/track/clipitem/name")]
        assert "BED" in names and len(names) == 1 + len(root.findall(".//sequence/media/video/track/clipitem"))

    @pytest.mark.parametrize("kind", ["xmeml", "edl"])
    def test_a_plain_cut_reports_nothing_dropped_that_it_lacks(self, tmp_path, kind):
        if kind == "edl":
            text = _edl(_write(tmp_path, PLAIN_CUT))
        else:
            text = "\n".join(_xmeml(tmp_path, PLAIN_CUT)[1].omitted)
        for word in ("transition", "marker", "speed change", "title", "compound"):
            assert word not in text


class TestResolveCompounds:
    def test_no_asset_clip_is_left_pointing_at_a_compound(self, tmp_path):
        out = tmp_path / "r.fcpxml"
        exporter = DaVinciExporter(str(_write(tmp_path, COMPOUND)))
        exporter.export_simplified_fcpxml(str(out), flatten_compounds=True)
        root = ET.parse(out).getroot()
        assets = {a.get("id") for a in root.iter("asset")}
        assert all(c.get("ref") in assets for c in root.iter("asset-clip"))
        nest = root.find(".//project//ref-clip")
        assert (nest.get("ref"), nest.get("start"), nest.get("duration")) == ("m1", "2s", "4s")
        assert any("not flattened" in line for line in exporter.omitted)

    def test_reply_says_the_compound_was_kept(self, tmp_path):
        path = _write(tmp_path, COMPOUND)
        text = asyncio.run(server.handle_export_resolve_xml(
            {"filepath": str(path), "output_path": str(tmp_path / "r.fcpxml")}))[0].text
        assert "not flattened" in text
        assert "flattened**: True" not in text
