"""Flattening compound clips in the shapes Final Cut Pro itself writes.

Every compound in the Final Cut exports we could find (BBC fcpx-xml-composer,
OpenTimelineIO's adapter samples) carries ``useAudioSubroles="1"``, and the ones
in an event a ``modDate``. Neither changes the picture or the sound of a whole
use, so neither may stop the flatten.
"""
import xml.etree.ElementTree as ET

import pytest

from fcpxml.writer import FCPXMLModifier

_DOC = """<?xml version="1.0" encoding="UTF-8"?>
<fcpxml version="1.13">
  <resources>
    <format id="r0" frameDuration="1/50s" width="1280" height="720"/>
    <format id="r1" frameDuration="1/25s" width="1920" height="1080"/>
    <asset id="r2" name="a" start="0s" duration="60s" hasVideo="1" format="r1"/>
    <media id="r3" name="Intro">
      <sequence format="r1" duration="4s" tcStart="0s" tcFormat="NDF">
        <spine>
          <asset-clip ref="r2" offset="0s" name="one" duration="2s"/>
          <asset-clip ref="r2" offset="2s" name="two" start="10s" duration="2s"/>
        </spine>
      </sequence>
    </media>
  </resources>
  <library><event name="e"><project name="p">
    <sequence format="r1" duration="9s" tcStart="3600s">
      <spine>
        <asset-clip ref="r2" offset="3600s" name="lead" duration="5s"/>
        <ref-clip ref="r3" offset="3605s" name="Intro" duration="4s"/>
      </spine>
    </sequence>
  </project></event></library>
</fcpxml>
"""
_USE = '<ref-clip ref="r3" offset="3605s" name="Intro" duration="4s"/>'
_SPINE = "/fcpxml[1]/library[1]/event[1]/project[1]/sequence[1]/spine[1]"


def _modifier(tmp_path, *swaps):
    doc = _DOC
    for old, new in swaps:
        assert old in doc
        doc = doc.replace(old, new)
    path = tmp_path / "in.fcpxml"
    path.write_text(doc)
    return FCPXMLModifier(str(path))


def _spine(modifier):
    return [
        (c.get("name"), modifier._parse_time(c.get("offset")).to_seconds())
        for c in modifier._get_spine()
    ]


_FLAT = [("lead", 3600), ("one", 3605), ("two", 3607)]


@pytest.mark.parametrize("attrs", [
    'useAudioSubroles="1"',
    'useAudioSubroles="1" modDate="2019-06-11 00:51:43 +0100"',
    'enabled="1" srcEnable="all" useAudioSubroles="0"',
])
def test_attributes_final_cut_writes_on_a_plain_use_do_not_stop_it(tmp_path, attrs):
    modifier = _modifier(tmp_path, (_USE, _USE.replace("/>", f" {attrs}/>")))
    modifier.flatten_compound_clip("Intro")
    assert _spine(modifier) == _FLAT


@pytest.mark.parametrize("attrs", [
    'enabled="0"', 'srcEnable="video"', 'srcEnable="audio"',
    'audioStart="1s" audioDuration="2s"',
])
def test_attributes_that_change_the_cut_still_stop_it(tmp_path, attrs):
    modifier = _modifier(tmp_path, (_USE, _USE.replace("/>", f" {attrs}/>")))
    with pytest.raises(ValueError, match="Nothing was written"):
        modifier.flatten_compound_clip("Intro")


def test_inner_clips_without_an_offset_follow_each_other(tmp_path):
    """``offset`` is optional in the DTD; a storyline item without one comes next."""
    modifier = _modifier(
        tmp_path, ('offset="0s" name="one"', 'name="one"'), ('offset="2s" name="two"', 'name="two"'))
    modifier.flatten_compound_clip("Intro")
    assert _spine(modifier) == _FLAT


def test_a_transition_takes_no_room_when_offsets_are_missing(tmp_path):
    modifier = _modifier(
        tmp_path, ('<asset-clip ref="r2" offset="2s" name="two"',
                   '<transition name="Dissolve" offset="1s" duration="2s"/>'
                   '<asset-clip ref="r2" name="two"'))
    modifier.flatten_compound_clip("Intro")
    assert _spine(modifier) == [("lead", 3600), ("one", 3605), ("Dissolve", 3606), ("two", 3607)]


def test_a_compound_that_does_not_state_its_length_is_measured(tmp_path):
    bare = ('<sequence format="r1" duration="4s" tcStart="0s"', '<sequence format="r1" tcStart="0s"')
    modifier = _modifier(tmp_path, bare)
    modifier.flatten_compound_clip("Intro")
    assert _spine(modifier) == _FLAT
    trimmed = _modifier(tmp_path, bare, (_USE, _USE.replace('"4s"', '"3s"')))
    with pytest.raises(ValueError, match="Nothing was written"):
        trimmed.flatten_compound_clip("Intro")


@pytest.mark.parametrize("other", [
    'frameDuration="1/50s" width="1920" height="1080"',
    'frameDuration="1/25s" width="1280" height="1080"',
    'frameDuration="1/25s" width="1920" height="720"',
])
def test_a_compound_with_another_frame_rate_or_size_is_refused(tmp_path, other):
    """Its clips would land between the project's frames, or change size."""
    modifier = _modifier(
        tmp_path,
        ('frameDuration="1/50s" width="1280" height="720"', other),
        ('<sequence format="r1" duration="4s"', '<sequence format="r0" duration="4s"'))
    before = _spine(modifier)
    with pytest.raises(ValueError, match="frame rate or size.*Nothing was written"):
        modifier.flatten_compound_clip("Intro")
    assert _spine(modifier) == before


def test_the_same_format_under_another_id_is_fine(tmp_path):
    modifier = _modifier(
        tmp_path,
        ('<format id="r0" frameDuration="1/50s" width="1280" height="720"/>',
         '<format id="r0" frameDuration="100/2500s" width="1920" height="1080"/>'),
        ('<sequence format="r1" duration="4s"', '<sequence format="r0" duration="4s"'))
    modifier.flatten_compound_clip("Intro")
    assert _spine(modifier) == _FLAT


def test_a_compound_we_make_takes_the_projects_format_not_the_first_one(tmp_path):
    """Until now it took the first <format> in the file: here 720p50 in a 1080p25 cut."""
    modifier = _modifier(tmp_path)
    modifier.create_compound_clip(["lead"], "Opening")
    made = [m for m in modifier.root.iter("media") if m.get("name") == "Opening"][0]
    assert made.find("sequence").get("format") == "r1"
    out = tmp_path / "out.fcpxml"
    modifier.save(str(out))
    again = FCPXMLModifier(str(out))
    again.flatten_compound_clip("Opening")
    assert _spine(again)[0] == ("lead", 3600)


def test_a_connected_compound_is_refused_in_words(tmp_path):
    """Only the main storyline can take the clips; the reply must say so."""
    host = '<asset-clip ref="r2" offset="3600s" name="lead" duration="5s"/>'
    modifier = _modifier(tmp_path, (host, host.replace("/>", ">") + (
        '<ref-clip ref="r3" lane="1" offset="0s" name="Overlay" duration="4s"/></asset-clip>')))
    before = ET.tostring(modifier.root)
    for ask in ("Overlay", f"{_SPINE}/asset-clip[1]/ref-clip[1]"):
        with pytest.raises(ValueError, match="main storyline.*Nothing was written"):
            modifier.flatten_compound_clip(ask)
    assert ET.tostring(modifier.root) == before


def test_a_compound_without_an_offset_sits_after_the_clip_before_it(tmp_path):
    modifier = _modifier(tmp_path, (_USE, _USE.replace(' offset="3605s"', "")))
    modifier.flatten_compound_clip("Intro")
    assert _spine(modifier) == _FLAT


def test_a_transition_without_an_offset_is_not_given_a_wrong_one(tmp_path):
    modifier = _modifier(
        tmp_path, ('<asset-clip ref="r2" offset="2s" name="two"',
                   '<transition name="Dissolve" duration="2s"/><asset-clip ref="r2" name="two"'))
    modifier.flatten_compound_clip("Intro")
    items = {c.get("name"): c for c in modifier._get_spine()}
    assert items["Dissolve"].get("offset") is None
    assert modifier._parse_time(items["two"].get("offset")).to_seconds() == 3607


def test_a_shared_compound_with_object_tracking_is_refused(tmp_path):
    """A second copy of the tracking shape would repeat an ID, which Final Cut rejects."""
    modifier = _modifier(
        tmp_path,
        ('name="one" duration="2s"/>', 'name="one" duration="2s"><object-tracker>'
         '<tracking-shape id="ts0" name="Face"/></object-tracker></asset-clip>'),
        (_USE, _USE + _USE.replace("3605s", "3609s").replace("Intro", "Again")))
    with pytest.raises(ValueError, match="object tracking.*Nothing was written"):
        modifier.flatten_compound_clip("Intro")


def test_a_compound_with_its_own_timecode_lands_in_the_same_place(tmp_path):
    modifier = _modifier(
        tmp_path,
        ('duration="4s" tcStart="0s"', 'duration="4s" tcStart="7200s"'),
        ('offset="0s" name="one"', 'offset="7200s" name="one"'),
        ('offset="2s" name="two"', 'offset="7202s" name="two"'),
        (_USE, _USE.replace("/>", ' start="7200s"/>')))
    modifier.flatten_compound_clip("Intro")
    assert _spine(modifier) == _FLAT


def test_a_first_compound_without_an_offset_starts_at_the_projects_timecode(tmp_path):
    modifier = _modifier(
        tmp_path,
        ('<asset-clip ref="r2" offset="3600s" name="lead" duration="5s"/>', ""),
        (_USE, _USE.replace(' offset="3605s"', "")))
    modifier.flatten_compound_clip("Intro")
    assert _spine(modifier) == [("one", 3600), ("two", 3602)]


def test_a_missing_start_on_a_timecoded_compound_is_not_its_beginning(tmp_path):
    """Final Cut 13.0.1 writes back ``start="7200s"`` when given it and nothing
    when not (2026-12-26), so no ``start`` means 0 there, not the first frame."""
    modifier = _modifier(
        tmp_path,
        ('duration="4s" tcStart="0s"', 'duration="4s" tcStart="7200s"'),
        ('offset="0s" name="one"', 'offset="7200s" name="one"'),
        ('offset="2s" name="two"', 'offset="7202s" name="two"'))
    with pytest.raises(ValueError, match="Nothing was written"):
        modifier.flatten_compound_clip("Intro")
