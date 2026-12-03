"""FCPXML 1.15 (Final Cut Pro 13.0, 2026-11-18).

1.15 adds <adjust-natural-motion-blur>, the last intrinsic on a <video>.
Writers that did not know the tag ranked it after everything, so a new
marker landed BEFORE it and the file no longer matched Apple's DTD.
"""

import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from fcpxml.keyframes import _insert_adjustment
from fcpxml.writer import FCPXMLModifier, _check_child_order

DTD = Path(
    "/Applications/Final Cut Pro.app/Contents/Frameworks/Interchange.framework"
    "/Versions/A/Resources/FCPXMLv1_15.dtd"
)

DOC = """<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE fcpxml>
<fcpxml version="1.15"><resources>
<format id="r1" frameDuration="100/2400s" width="1920" height="1080"/>
<asset id="r2" name="A" start="0s" duration="480000/2400s" hasVideo="1" format="r1">
<media-rep kind="original-media" src="file:///tmp/a.mov"/></asset></resources>
<library><event name="E"><project name="P">
<sequence format="r1" duration="48000/2400s" tcStart="0s"><spine>
<video ref="r2" name="One" offset="0s" duration="24000/2400s" start="0s">
<adjust-transform><param name="position"><keyframeAnimation>
<keyframe time="0s" value="0 0" interp="hold"/>
<keyframe time="2400/2400s" value="5 0" interp="bezier"/>
</keyframeAnimation></param></adjust-transform>
<adjust-natural-motion-blur amount="50"/>
</video>
<gap name="Gap" offset="24000/2400s" duration="24000/2400s" start="0s" flags="1"/>
</spine></sequence></project></event></library></fcpxml>
"""


@pytest.fixture
def source(tmp_path):
    path = tmp_path / "in.fcpxml"
    path.write_text(DOC)
    return path


def _marked(source, tmp_path):
    modifier = FCPXMLModifier(str(source))
    modifier.add_marker("One", "00:00:01:00", "check")
    out = tmp_path / "out.fcpxml"
    modifier.save(str(out))
    return out


def test_marker_goes_after_natural_motion_blur(source, tmp_path):
    video = ET.parse(_marked(source, tmp_path)).getroot().find(".//video")
    assert [c.tag for c in video] == [
        "adjust-transform", "adjust-natural-motion-blur", "marker",
    ]


def test_115_attributes_survive_an_edit(source, tmp_path):
    text = _marked(source, tmp_path).read_text()
    for kept in ('version="1.15"', 'interp="hold"', 'interp="bezier"', 'flags="1"'):
        assert kept in text


def test_new_adjustment_goes_before_natural_motion_blur():
    video = ET.fromstring("<video><adjust-natural-motion-blur/><marker/></video>")
    _insert_adjustment(video, ET.Element("adjust-blend"))
    assert [c.tag for c in video] == [
        "adjust-blend", "adjust-natural-motion-blur", "marker",
    ]


def test_valid_115_order_raises_no_warning():
    root = ET.fromstring(
        '<spine><video name="v"><adjust-natural-motion-blur/><marker/></video></spine>'
    )
    assert _check_child_order(root) == []


@pytest.mark.skipif(not DTD.exists(), reason="Final Cut Pro 13 DTD not installed")
def test_edited_file_matches_apples_115_dtd(source, tmp_path):
    for path in (source, _marked(source, tmp_path)):
        result = subprocess.run(
            ["xmllint", "--noout", "--dtdvalid", DTD.as_uri(), str(path)],
            capture_output=True, text=True,
        )
        assert result.returncode == 0, result.stderr
