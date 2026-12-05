"""set_project_name: rename a project and give it a fresh uid, so Final Cut imports it as a new project."""

import pytest

from fcpxml import clip_edits
from fcpxml.writer import FCPXMLModifier


def doc(tmp_path, spine):
    text = ('<fcpxml version="1.14"><resources>'
            '<format id="r1" frameDuration="1/30s" width="1280" height="720"/>'
            '<asset id="r2" name="Source" start="0s" duration="60s" format="r1" hasVideo="1" hasAudio="1">'
            '<media-rep kind="original-media" src="file:///synthetic.mov"/></asset>'
            '</resources><library><event name="E"><project name="P">'
            f'<sequence format="r1" duration="30s"><spine>{spine}</spine></sequence></project></event></library></fcpxml>')
    path = tmp_path / "in.fcpxml"
    path.write_text(text)
    return FCPXMLModifier(str(path))


def test_set_project_name_gives_a_fresh_uid(tmp_path, monkeypatch):
    import asyncio
    import json

    import server
    monkeypatch.setenv("FCP_PROJECTS_DIRS", str(tmp_path))
    modifier = doc(tmp_path, '<asset-clip ref="r2" offset="0s" start="0s" duration="5s" name="A"/>')
    modifier.root.find(".//project").set("uid", "OLD")
    modifier.save(str(tmp_path / "in.fcpxml"))
    out = tmp_path / "out.fcpxml"
    content = asyncio.run(server.TOOL_HANDLERS["set_project_name"]({"filepath": str(tmp_path / "in.fcpxml"), "name": "Cut Q",
                                                                   "output_path": str(out)}))
    result = json.loads(content[0].text)["result"]
    assert result["previous"] == {"name": "P", "uid": "OLD"} and result["name"] == "Cut Q" and result["uid"] != "OLD"
    with pytest.raises(ValueError, match="without / or :"):
        clip_edits.set_project_name(modifier.root, "a/b")
