"""flatten_compound_clip on compound clips read back from a saved file."""

import xml.etree.ElementTree as ET

import pytest

from fcpxml.writer import FCPXMLModifier

_DOC = """<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE fcpxml>
<fcpxml version="1.11">
  <resources>
    <format id="r1" frameDuration="1/25s" width="1920" height="1080"/>
    <asset id="r2" name="a" start="0s" duration="100s" hasVideo="1" format="r1">
      <media-rep kind="original-media" src="file:///tmp/a.mov"/>
    </asset>
    <media id="r3" name="Intro">
      <sequence format="r1" duration="4s" tcStart="0s">
        <spine>
          <asset-clip ref="r2" offset="0s" name="one" duration="2s"/>
          <asset-clip ref="r2" offset="2s" name="two" start="10s" duration="2s"/>
        </spine>
      </sequence>
    </media>
  </resources>
  <library><event name="e"><project name="p">
    <sequence format="r1" duration="8s">
      <spine>
        <ref-clip ref="r3" offset="0s" name="Intro" duration="4s"/>
        <ref-clip ref="r3" offset="4s" name="Intro again" duration="4s"/>
      </spine>
    </sequence>
  </project></event></library>
</fcpxml>
"""

_FIRST = "/fcpxml[1]/library[1]/event[1]/project[1]/sequence[1]/spine[1]/ref-clip[1]"


def _modifier(tmp_path, doc=_DOC):
    path = tmp_path / "in.fcpxml"
    path.write_text(doc)
    return FCPXMLModifier(str(path))


def _spine(modifier):
    return [(c.tag, c.get("name"), c.get("offset")) for c in modifier._get_spine()]


def _seconds(modifier):
    return [
        (c.get("name"), modifier._parse_time(c.get("offset")).to_seconds())
        for c in modifier._get_spine()
    ]


def test_media_used_twice_survives_flattening_one_use(tmp_path):
    modifier = _modifier(tmp_path)
    modifier.flatten_compound_clip(_FIRST)
    out = tmp_path / "out.fcpxml"
    modifier.save(str(out))
    root = ET.parse(out).getroot()
    resources = {e.get("id") for e in root.find("resources")}
    assert {e.get("ref") for e in root.iter() if e.get("ref")} <= resources
    assert _seconds(modifier) == [("one", 0), ("two", 2), ("Intro again", 4)]


def test_media_used_once_is_removed(tmp_path):
    doc = _DOC.replace('<ref-clip ref="r3" offset="4s" name="Intro again" duration="4s"/>', "")
    modifier = _modifier(tmp_path, doc)
    modifier.flatten_compound_clip(_FIRST)
    assert modifier.root.find("resources/media") is None


def test_shared_compound_with_titles_is_refused(tmp_path):
    doc = _DOC.replace(
        '<asset-clip ref="r2" offset="0s" name="one" duration="2s"/>',
        '<title ref="r2" offset="0s" name="one" duration="2s"><text-style-def id="ts1"/></title>',
    )
    modifier = _modifier(tmp_path, doc)
    before = _spine(modifier)
    with pytest.raises(ValueError, match="text style"):
        modifier.flatten_compound_clip(_FIRST)
    assert _spine(modifier) == before


def test_a_transition_inside_the_compound_does_not_move_the_clips(tmp_path):
    doc = _DOC.replace(
        '<asset-clip ref="r2" offset="2s"',
        '<transition name="Cross Dissolve" offset="1s" duration="2s"/>\n'
        '          <asset-clip ref="r2" offset="2s"',
    )
    modifier = _modifier(tmp_path, doc)
    modifier.flatten_compound_clip(_FIRST)
    assert _seconds(modifier)[:3] == [("one", 0), ("Cross Dissolve", 1), ("two", 2)]


@pytest.mark.parametrize("use", [
    '<ref-clip ref="r3" offset="0s" name="Intro" start="1s" duration="3s"/>',
    '<ref-clip ref="r3" offset="0s" name="Intro" duration="3s"/>',
    '<ref-clip ref="r3" offset="0s" name="Intro" duration="4s" enabled="0"/>',
    '<ref-clip ref="r3" offset="0s" name="Intro" duration="4s">'
    '<marker start="1s" duration="1/25s" value="note"/></ref-clip>',
])
def test_a_use_that_would_lose_something_is_refused(tmp_path, use):
    doc = _DOC.replace('<ref-clip ref="r3" offset="0s" name="Intro" duration="4s"/>', use)
    modifier = _modifier(tmp_path, doc)
    before = _spine(modifier)
    with pytest.raises(ValueError, match="Nothing was written"):
        modifier.flatten_compound_clip(_FIRST)
    assert _spine(modifier) == before


@pytest.mark.parametrize("name", ["Intro", "Intro again"])
def test_a_compound_in_a_loaded_file_is_found_by_name(tmp_path, name):
    modifier = _modifier(tmp_path)
    assert len(modifier.flatten_compound_clip(name)) == 2


def test_a_name_shared_by_two_uses_is_refused(tmp_path):
    modifier = _modifier(tmp_path, _DOC.replace('name="Intro again"', 'name="Intro"'))
    before = _spine(modifier)
    with pytest.raises(ValueError, match="clip_path"):
        modifier.flatten_compound_clip("Intro")
    assert _spine(modifier) == before
