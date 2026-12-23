"""Exercise retake removal through the grouped tool with cached words only."""

import json
import xml.etree.ElementTree as ET
from fractions import Fraction
from pathlib import Path

import pytest

import server
from fcpxml import index, journal

PROJECT = """<fcpxml version="1.13">
  <resources>
    <format id="r1" name="FFVideoFormat1080p24" frameDuration="1/24s" width="1920" height="1080"/>
    <asset id="r2" name="Interview" start="3600s" duration="24s" hasVideo="1" hasAudio="1" format="r1">
      <media-rep kind="original-media" src="{src}"/>
    </asset>
  </resources>
  <library><event name="Test"><project name="Retakes">
    <sequence format="r1" duration="16s" tcStart="100s" tcFormat="NDF"><spine>
      <asset-clip ref="r2" name="Interview" offset="100s" start="3602s" duration="14s"/>
      <gap name="Tail" offset="114s" start="0s" duration="2s"/>
    </spine></sequence>
  </project></event></library>
</fcpxml>"""


def cache_lines(sidecar, *lines):
    words = [
        {"word": word, "start": start + i / 2, "end": start + (i + 1) / 2}
        for start, line in lines
        for i, word in enumerate(line.split())
    ]
    sidecar.write_text(json.dumps({"words": words}))


@pytest.fixture
def interview(tmp_path, monkeypatch):
    def unexpected_transcription(*args, **kwargs):
        pytest.fail("remove_retakes must use cached words")

    monkeypatch.setattr(server, "transcribe", unexpected_transcription)
    media = tmp_path / "interview.mov"
    media.touch()
    sidecar = tmp_path / "interview_transcript.json"
    cache_lines(sidecar,
                (2, "Let's begin."),
                (4, "We can fix this tomorrow."),
                (7, "we can fix this today!"),
                (10, "We can fix those hinges."),
                (13, "We can fix both lights."),
                (18, "We can fix this tomorrow."))
    project = tmp_path / "project.fcpxml"
    project.write_text(PROJECT.format(src=media.as_uri()))
    return project, sidecar


async def remove_retakes(project, **kwargs):
    result = await server.call_tool("transcript", {"action": "remove_retakes", "args": {
        "filepath": str(project), **kwargs,
    }})
    return result[0].text


def seconds(element, attr):
    return Fraction(element.attrib[attr].removesuffix("s"))


async def test_dry_run_reports_only_the_retaken_line(interview):
    project, sidecar = interview
    before = {p: p.read_bytes() for p in (project, sidecar)}
    preview = json.loads(await remove_retakes(project))
    assert preview["applied"] is False
    cut, = preview["cuts"]
    assert cut["clip"] == "Interview"
    assert cut["earlier_take"] == {
        "start": "00:01:42:00", "end": "00:01:44:12", "text": "We can fix this tomorrow.",
    }
    assert cut["kept_take"] == {
        "start": "00:01:45:00", "end": "00:01:47:12", "text": "we can fix this today!",
    }
    assert cut["similarity"] == pytest.approx(0.8)
    assert {p: p.read_bytes() for p in project.parent.iterdir() if p.suffix in (".fcpxml", ".json")} == before
    assert journal.records(str(project)) == []


async def test_retakes_outside_window_are_ignored(interview):
    project, _ = interview
    preview = json.loads(await remove_retakes(project, window_seconds=2))
    assert preview["cuts"] == []


async def test_back_to_back_restarts_keep_the_last_take(interview):
    project, sidecar = interview
    cache_lines(sidecar, (2, "We are ready now we are ready now we are ready now!"))
    preview = json.loads(await remove_retakes(project))
    assert [cut["earlier_take"]["start"] for cut in preview["cuts"]] == ["00:01:40:00", "00:01:42:00"]
    assert [cut["kept_take"]["start"] for cut in preview["cuts"]] == ["00:01:44:00", "00:01:44:00"]


@pytest.mark.parametrize("edit", ["split-audio", "connected-clip"])
async def test_head_l_cut_refuses_an_outgoing_clip_with_existing_edits(interview, edit):
    project, sidecar = interview
    cache_lines(sidecar, (2, "We can fix this."), (5, "We can fix this."))
    tree = ET.parse(project)
    spine = tree.find(".//spine")
    outgoing = ET.Element("asset-clip", ref="r2", name="Outgoing", offset="99s", start="3600s", duration="1s")
    if edit == "split-audio":
        outgoing.set("audioStart", "3600s")
        outgoing.set("audioDuration", "25/24s")
    else:
        ET.SubElement(outgoing, "asset-clip", ref="r2", lane="1", offset="3600s", start="3600s", duration="1s")
    spine.insert(0, outgoing)
    tree.write(project)

    reply = await remove_retakes(project, clip_name="Interview", apply=True, split="l")
    assert "Outgoing" in reply and "split audio or connected clips" in reply
    assert list(project.parent.glob("*.fcpxml")) == [project]
    assert journal.records(str(project)) == []


@pytest.mark.parametrize("unknown_opening", [0, 4])
async def test_retakes_do_not_cross_known_speakers_with_unknown_opening(interview, unknown_opening):
    project, sidecar = interview
    cache_lines(sidecar, (2, "We can fix this."), (5, "We can fix this."))
    data = json.loads(sidecar.read_text())
    for i, word in enumerate(data["words"]):
        word["speaker"] = None if i == unknown_opening else ("A" if i < 4 else "B")
    sidecar.write_text(json.dumps(data))

    assert json.loads(await remove_retakes(project))["cuts"] == []


async def test_unknown_word_does_not_join_two_known_speakers(interview):
    project, sidecar = interview
    cache_lines(sidecar, (2, "We can fix this right away next week."),
                (7, "We can fix this right away next week."))
    data = json.loads(sidecar.read_text())
    for word, speaker in zip(data["words"], ["A"] * 3 + [None] + ["B"] * 4 + ["A"] * 8, strict=True):
        word["speaker"] = speaker
    sidecar.write_text(json.dumps(data))

    cut, = json.loads(await remove_retakes(project))["cuts"]
    assert cut["earlier_take"]["text"] == "We can fix this"
    assert cut["earlier_take"]["end"] == "00:01:42:00"


async def test_unsorted_words_keep_the_head_join_for_j_cut(interview):
    project, sidecar = interview
    cache_lines(sidecar, (8, "They have enough time."), (10.5, "They have enough time."),
                (2, "We can fix this."), (4.5, "We can fix this."))
    tree = ET.parse(project)
    sequence = tree.find(".//sequence")
    sequence.set("tcStart", "98s")
    sequence.set("duration", "18s")
    sequence.find("spine").insert(0, ET.Element("gap", offset="98s", duration="2s"))
    tree.write(project)

    result = json.loads(await remove_retakes(project, apply=True, split="j"))
    assert [cut["earlier_take"]["start"] for cut in result["cuts"]] == ["00:01:40:00", "00:01:46:00"]
    pieces = ET.parse(result["output_path"]).findall(".//spine/asset-clip")
    assert [seconds(clip, "audioStart") for clip in pieces] == [Fraction(14415, 4), Fraction(14439, 4)]


@pytest.mark.parametrize("frame, earlier_end, kept_start, kept_word_duration, out_point", [
    ("1/24s", 4.03, 4.034, 0.5, Fraction(2)),
    ("1001/24000s", 15.999, 15.9992, 0.0002, Fraction(335 * 1001, 24000)),
], ids=["subframe-restart", "ntsc-clip-end"])
async def test_rounded_retakes_preserve_kept_word_attack(interview, frame, earlier_end, kept_start,
                                                         kept_word_duration, out_point):
    project, sidecar = interview
    project.write_text(project.read_text().replace('frameDuration="1/24s"', f'frameDuration="{frame}"'))
    cache_lines(sidecar, (2, "We are ready now"), (kept_start, "We are ready now!"))
    data = json.loads(sidecar.read_text())
    data["words"][3]["end"] = earlier_end
    for i, word in enumerate(data["words"][4:]):
        word.update(start=kept_start + i * kept_word_duration, end=kept_start + (i + 1) * kept_word_duration)
    sidecar.write_text(json.dumps(data))

    result = json.loads(await remove_retakes(project, apply=True))
    assert len(result["cuts"]) == 1
    kept = ET.parse(result["output_path"]).find(".//spine/asset-clip")
    assert seconds(kept, "start") == 3602 + out_point
    assert seconds(kept, "start") - 3600 <= Fraction(str(kept_start))


@pytest.mark.parametrize("lines", [
    [(2, "It works in staging now"), (5.1, "It works in staging only for read requests and fails on writes.")],
    [(2, "We are going to win, we are going to lose")],
    [(2, "We are going to win this match with our team"),
     (7.6, "We are going to lose this match with our team if we stop.")],
], ids=["staging", "win-or-lose", "ninety-percent-prefix"])
async def test_different_unpunctuated_lines_are_not_retakes(interview, lines):
    project, sidecar = interview
    cache_lines(sidecar, *lines)

    assert json.loads(await remove_retakes(project))["cuts"] == []


async def test_missing_clip_start_uses_asset_start_for_head_l_cut(interview):
    project, sidecar = interview
    cache_lines(sidecar, (0, "We can fix this."), (3, "We can fix this."))
    tree = ET.parse(project)
    spine = tree.find(".//spine")
    spine.find("asset-clip").attrib.pop("start")
    spine.insert(0, ET.Element("asset-clip", ref="r2", name="Outgoing", offset="99s", duration="1s"))
    tree.write(project)

    result = json.loads(await remove_retakes(project, clip_name="Interview", apply=True, split="l"))
    cut, = result["cuts"]
    assert cut["earlier_take"]["start"] == "00:01:40:00"
    outgoing, kept = ET.parse(result["output_path"]).findall(".//spine/asset-clip")
    assert seconds(outgoing, "audioStart") == 3600
    assert seconds(outgoing, "audioDuration") == Fraction(5, 4)
    assert seconds(kept, "start") == 3602


async def test_overlapping_retakes_report_each_removed_frame_once(interview):
    project, sidecar = interview
    cache_lines(sidecar, (2, "We can fix this."), (3.9, "We can fix this."), (7, "We can fix this."))
    result = json.loads(await remove_retakes(project, apply=True))
    first, second = [cut["earlier_take"] for cut in result["cuts"]]
    assert first["start"] == "00:01:40:00"
    assert first["end"] == second["start"] == "00:01:42:00"
    assert second["end"] == "00:01:43:22"
    kept = ET.parse(result["output_path"]).find(".//spine/asset-clip")
    assert seconds(kept, "duration") == Fraction(121, 12)


@pytest.mark.parametrize("split", [None, "j", "l"])
async def test_apply_ripples_and_writes_split_audio(interview, split):
    project, _ = interview
    original = project.read_bytes()
    options = {"split": split, "frames": 6} if split else {}
    result = json.loads(await remove_retakes(project, apply=True, **options))
    assert result["applied"] is True
    assert len(result["cuts"]) == 1
    output = Path(result["output_path"])
    sequence = ET.parse(output).find(".//sequence")
    assert seconds(sequence, "duration") == Fraction(27, 2)
    left, right, tail = sequence.find("spine")
    assert [(seconds(el, "offset"), seconds(el, "start"), seconds(el, "duration")) for el in (left, right)] == [
        (100, 3602, 2), (102, Fraction(7213, 2), Fraction(19, 2)),
    ]
    assert seconds(tail, "offset") == Fraction(223, 2)
    if split:
        clip = right if split == "j" else left
        lead = Fraction(1, 4) if split == "j" else 0
        assert seconds(clip, "audioStart") == seconds(clip, "start") - lead
        assert seconds(clip, "audioDuration") == seconds(clip, "duration") + Fraction(1, 4)
    else:
        assert all("audioStart" not in el.attrib for el in (left, right))
    assert project.read_bytes() == original


async def test_missing_transcript_refuses_with_a_next_action(interview):
    project, sidecar = interview
    sidecar.unlink()
    reply = await remove_retakes(project, apply=True)
    assert "Interview" in reply
    assert "cached transcript" in reply and "transcribe_media" in reply
    assert list(project.parent.glob("*.fcpxml")) == [project]
    assert journal.records(str(project)) == []
    cache = index.index_path()
    assert cache is None or not cache.exists()


async def test_dry_run_reuses_a_transcript_in_the_index(interview, monkeypatch):
    project, sidecar = interview
    monkeypatch.setenv("FCP_MCP_INDEX", str(project.parent / "retakes.db"))
    with index.Index.open() as db:
        db.put_transcript(str(project.parent / "interview.mov"), json.loads(sidecar.read_text()))
    sidecar.unlink()
    result = json.loads(await remove_retakes(project))
    assert len(result["cuts"]) == 1
    assert not sidecar.exists()


async def test_split_without_enough_handle_does_not_publish(interview):
    project, _ = interview
    reply = await remove_retakes(project, apply=True, split="j", frames=60)
    assert "lead would run past" in reply
    assert list(project.parent.glob("*.fcpxml")) == [project]
    assert journal.records(str(project)) == []


async def test_ripple_shortens_sequence_when_the_interview_is_the_last_clip(interview):
    project, _ = interview
    tree = ET.parse(project)
    sequence = tree.find(".//sequence")
    sequence.set("duration", "14s")
    spine = sequence.find("spine")
    spine.remove(spine.find("gap"))
    tree.write(project)
    result = json.loads(await remove_retakes(project, apply=True))
    sequence = ET.parse(result["output_path"]).find(".//sequence")
    assert seconds(sequence, "duration") == Fraction(23, 2)


async def test_apply_uses_guard_and_can_be_undone(interview):
    project, _ = interview
    original = project.read_bytes()
    refused = await remove_retakes(project, apply=True, expected_sha256="stale")
    assert "changed since you last read it" in refused
    assert journal.records(str(project)) == []
    result = json.loads(await remove_retakes(project, apply=True, expected_sha256=journal.file_hash(str(project))))
    output = Path(result["output_path"])
    row, = journal.records(str(project))
    assert (row["tool"], row["action"]) == ("transcript", "remove_retakes")
    assert row["output"]["sha256"] == result["sha256"][output.name]
    undo = await server.call_tool("organize", {"action": "undo", "args": {"filepath": str(project)}})
    assert "Undid 1 operation" in undo[0].text
    assert not output.exists()
    assert project.read_bytes() == original


async def test_a_clip_name_that_matches_nothing_is_an_error_not_no_retakes(interview):
    project, _ = interview
    reply = await remove_retakes(project, clip_name="Intervew")
    assert "Intervew" in reply and "Interview" in reply
    assert "cuts" not in reply


@pytest.mark.parametrize("scale, refused", [(None, True), ("0", False)])
async def test_a_rate_conformed_clip_is_refused_unless_scaling_is_off(interview, scale, refused):
    project, _ = interview
    tree = ET.parse(project)
    node = ET.SubElement(tree.find(".//spine/asset-clip"), "conform-rate", srcFrameRate="60")
    if scale:
        node.set("scaleEnabled", scale)
    tree.write(project)
    reply = await remove_retakes(project)
    assert ("frame rate is conformed" in reply) is refused
