"""add_audio without a parent (a music bed) on a real-world shape: a compound clip's
<media><sequence> listed before the project, and the first clip's name repeated later.
Before the fix the bed attached to the LAST clip of that name and ran for the compound's
length, on lane -1 whatever was asked."""

import shutil
import subprocess
import xml.etree.ElementTree as ET
from fractions import Fraction

import pytest

import server

XML = '''<fcpxml version="1.13"><resources>
<format id="r1" name="FFVideoFormat1080p2997" frameDuration="1001/30000s" width="1920" height="1080"/>
<asset id="r2" name="Cam" start="0s" duration="1000s" hasVideo="1" hasAudio="1" audioSources="1" audioChannels="2" format="r1">
<media-rep kind="original-media" src="file:///cam.mov"/></asset>
<media id="r3" name="Compound"><sequence format="r1" duration="300300/30000s"><spine>
<asset-clip ref="r2" offset="0s" name="Cam" duration="300300/30000s"/></spine></sequence></media></resources>
<library><event name="E"><project name="Bed test">
<sequence format="r1" duration="1801800/30000s" tcStart="0s"><spine>
<asset-clip name="Start" ref="r2" offset="0s" start="10s" duration="300300/30000s"/>
<asset-clip name="Talk" ref="r2" offset="300300/30000s" start="100s" duration="1201200/30000s"/>
<asset-clip name="Start" ref="r2" offset="1501500/30000s" start="200s" duration="300300/30000s"/>
</spine></sequence></project></event></library></fcpxml>'''


@pytest.fixture
def project(tmp_path, monkeypatch):
    path = tmp_path / "input.fcpxml"
    path.write_text(XML)
    monkeypatch.setattr(server, "READ_ROOTS", [str(tmp_path)])
    monkeypatch.delenv("FCP_MCP_AUTOPUSH", raising=False)
    return path


async def test_music_bed_starts_at_the_first_clip_and_runs_the_project_length(project, tmp_path):
    if shutil.which("ffmpeg") is None:
        pytest.skip("ffmpeg not installed")
    wav = tmp_path / "score.wav"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "sine=frequency=220:duration=70",
                    "-ar", "48000", "-ac", "2", str(wav)], check=True, timeout=60)
    out = tmp_path / "bed.fcpxml"
    await server.call_tool("edit", {"action": "add_audio", "args": {"filepath": str(project), "src": str(wav),
                                                                    "role": "music", "lane": -2, "output_path": str(out)}})
    root = ET.parse(out).getroot()
    spine = next(root.iter("project")).find("sequence/spine")
    beds = [(i, c) for i, clip in enumerate(spine) for c in clip if c.get("audioRole") == "music"]
    assert len(beds) == 1
    index, bed = beds[0]
    assert index == 0                                   # the first clip, not the later "Start"
    assert bed.get("lane") == "-2"
    assert Fraction(bed.get("offset").rstrip("s")) == 10                       # at the parent's start, its clock
    assert Fraction(bed.get("duration").rstrip("s")) == Fraction(1801800, 30000)   # 60.06 s, not the compound's 10 s
