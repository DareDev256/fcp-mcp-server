"""Caption generation and export through the transcript tool."""

import json
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

import server
from fcpxml import captions, dtd, journal
from fcpxml.rational import parse_seconds

DTD = Path(
    "/Applications/Final Cut Pro.app/Contents/Frameworks/Interchange.framework"
    "/Versions/A/Resources/FCPXMLv1_15.dtd"
)

PROJECT = """<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE fcpxml>
<fcpxml version="1.15">
  <resources>
    <format id="r1" frameDuration="1/24s" width="1920" height="1080"/>
    <asset id="r2" start="3600s" duration="30s" hasAudio="1" hasVideo="1" format="r1">
      <media-rep kind="original-media" src="{media}"/>
    </asset>
  </resources>
  <library><event name="Event"><project name="Cut">
    <sequence format="r1" duration="16s" tcStart="3600s">
      <spine>
        <gap offset="3600s" start="40s" duration="2s"/>
        <asset-clip name="Interview" ref="r2" offset="3602s" start="3602s" duration="10s">
          <adjust-transform/>
          <marker start="3602s" value="Keep this marker"/>
        </asset-clip>
        <asset-clip name="Interview" ref="r2" start="3614s" duration="4s"/>
      </spine>
    </sequence>
  </project></event></library>
</fcpxml>
"""


@pytest.fixture
def source(tmp_path, monkeypatch):
    media = tmp_path / "interview.mov"
    media.touch()
    source = tmp_path / "cut.fcpxml"
    source.write_text(PROJECT.format(media=media.as_uri()), encoding="utf-8")
    monkeypatch.setattr(server, "transcribe", lambda *a, **kw: pytest.fail("transcribe called"))
    monkeypatch.delenv("FCP_MCP_AUTOPUSH", raising=False)
    return source


def _cache(source, words):
    source.with_name("interview_transcript.json").write_text(json.dumps({
        "words": [{"word": text, "start": start, "end": end} for text, start, end in words],
    }), encoding="utf-8")


@pytest.fixture
def cached(source):
    words = [
        ("Outside", 0, 1),
        ("These", 2.25, 2.4), ("captions", 2.4, 2.55), ("keep", 2.55, 2.7),
        ("each", 2.7, 2.85), ("spoken", 2.85, 3), ("word", 3, 3.2),
        ("together", 3.2, 3.45), ("on", 3.45, 3.55), ("screen.", 3.55, 3.75),
        ("Another", 3.75, 4), ("thought", 4, 4.25),
        ("After", 5.5, 5.75), ("the", 5.75, 6), ("pause.", 6, 6.25),
        ("Unused", 12, 13),
        ("Later.", 14.25, 14.75),
    ]
    _cache(source, words)
    return source


async def _call(action, source, **args):
    result = await server.call_tool("transcript", {
        "action": action, "args": {"filepath": str(source), **args},
    })
    return result[0].text


async def _generate(source, **args):
    output = source.with_name("cut_captions.fcpxml")
    reply = await _call("transcript_to_captions", source, **args)
    assert output.is_file(), reply
    return output


async def test_write_captions_on_each_spine_clips_local_clock(cached, monkeypatch):
    written = await _generate(cached)
    clips = ET.parse(written).findall(".//project/sequence/spine/asset-clip")
    assert [len(clip.findall("caption")) for clip in clips] == [3, 1]
    assert [child.tag for child in clips[0]] == [
        "adjust-transform", "caption", "caption", "caption", "marker",
    ]
    captions = [caption for clip in clips for caption in clip.findall("caption")]
    assert [parse_seconds(cap.attrib["offset"]) for cap in captions] == [
        parse_seconds(value) for value in ("14409/4s", "14415/4s", "7211/2s", "14457/4s")
    ]
    assert [parse_seconds(cap.attrib["duration"]) for cap in captions] == [
        parse_seconds(value) for value in ("3/2s", "1s", "1s", "1s")
    ]
    assert [cap.findtext("text/text-style") for cap in captions] == [
        "These captions keep each spoken word\ntogether on screen.",
        "Another thought", "After the pause.", "Later.",
    ]
    styles = []
    for cap in captions:
        assert cap.attrib["lane"] == "1"
        assert cap.attrib["role"] == "iTT?captionFormat=ITT.en"
        style = cap.find("text-style-def")
        assert cap.find("text/text-style").attrib["ref"] == style.attrib["id"]
        styles.append(style.attrib["id"])
    assert len(set(styles)) == len(styles)
    if DTD.is_file():
        monkeypatch.setenv("FCPXML_DTD_DIR", str(DTD.parent))
        valid, detail = dtd.validate_against_dtd(str(written), "1.15")
        assert valid, detail


async def test_transcript_reads_from_asset_start_when_clip_start_is_omitted(source):
    tree = ET.parse(source)
    host = tree.find(".//sequence/spine/asset-clip")
    del host.attrib["start"]
    tree.write(source, encoding="utf-8")
    _cache(source, [("From the start.", 0.25, 0.5)])
    written = await _generate(source)
    assert ET.parse(written).findtext(".//caption/text/text-style") == "From the start."


async def test_caption_offset_uses_asset_start_when_clip_start_is_omitted(source, monkeypatch):
    tree = ET.parse(source)
    host = tree.find(".//sequence/spine/asset-clip")
    del host.attrib["start"]
    tree.write(source, encoding="utf-8")
    _cache(source, [("Hello", 0.25, 0.5)])
    cue = captions.Cue(parse_seconds("1/4s"), parse_seconds("5/4s"), "Hello")
    monkeypatch.setattr(captions, "group_words", lambda *args: [cue])
    written = await _generate(source)
    caption = ET.parse(written).find(".//sequence/spine/asset-clip/caption")
    assert parse_seconds(caption.attrib["offset"]) == parse_seconds("14401/4s")


async def test_generated_captions_round_trip_to_srt(cached):
    written = await _generate(cached, format="SRT", language="fr-CA")
    assert {cap.attrib["role"] for cap in ET.parse(written).iter("caption")} == {
        "SRT?captionFormat=SRT.fr-CA",
    }
    expected = (
        "1\n00:00:02,250 --> 00:00:03,750\nThese captions keep each spoken word\n"
        "together on screen.\n\n2\n00:00:03,750 --> 00:00:04,750\nAnother thought\n\n"
        "3\n00:00:05,500 --> 00:00:06,500\nAfter the pause.\n\n"
        "4\n00:00:12,250 --> 00:00:13,250\nLater.\n"
    )
    reply = await _call("captions_to_srt", written)
    srt = written.with_suffix(".srt")
    assert srt.is_file(), reply
    assert srt.read_text(encoding="utf-8") == expected


async def test_export_reads_native_caption_runs_and_orders_by_timeline(source):
    tree = ET.parse(source)
    spine = tree.find(".//project/sequence/spine")
    spine[0].append(ET.fromstring(
        '<caption lane="1" offset="81/2s" duration="1s" role="iTT?captionFormat=ITT.en">'
        '<text placement="bottom">A <text-style ref="ts1">styled</text-style> word</text>'
        '<text>Second line.</text><text-style-def id="ts1"><text-style italic="1"/>'
        '</text-style-def><note>Not part of the caption.</note></caption>'
    ))
    # The host is trimmed, and the secondary spine has its own clock.
    spine[1].insert(1, ET.fromstring(
        '<spine lane="2" offset="3607s"><gap duration="1s"/>'
        '<title ref="r3" start="100s" duration="2s">'
        '<caption lane="1" offset="201/2s" duration="3/2s"><text>Nested</text></caption>'
        '</title></spine>'
    ))
    spine[1].insert(2, ET.fromstring(
        '<caption lane="1" offset="3603s" duration="1s"><text>Earlier</text></caption>'
    ))
    ET.SubElement(tree.find("resources"), "effect", id="r3", name="Title", uid="Title")
    tree.write(source, encoding="utf-8")
    output = source.with_name("native.srt")
    reply = await _call("captions_to_srt", source, output_path=str(output))
    assert output.is_file(), reply
    assert output.read_text(encoding="utf-8") == (
        "1\n00:00:00,500 --> 00:00:01,500\nA styled word\nSecond line.\n\n"
        "2\n00:00:03,000 --> 00:00:04,000\nEarlier\n\n"
        "3\n00:00:08,500 --> 00:00:10,000\nNested\n"
    )


async def test_export_uses_asset_start_when_clip_start_is_omitted(source):
    tree = ET.parse(source)
    host = tree.find(".//sequence/spine/asset-clip")
    del host.attrib["start"]
    host.insert(1, ET.fromstring(
        '<caption lane="1" offset="3602s" duration="2s"><text>Hello</text></caption>'
    ))
    tree.write(source, encoding="utf-8")
    reply = await _call("captions_to_srt", source)
    output = source.with_suffix(".srt")
    assert output.is_file(), reply
    assert output.read_text(encoding="utf-8") == "1\n00:00:04,000 --> 00:00:06,000\nHello\n"


@pytest.mark.parametrize("disabled", ["caption", "host"])
async def test_export_skips_disabled_captions_and_hosts(source, disabled):
    tree = ET.parse(source)
    host, next_host = tree.findall(".//sequence/spine/asset-clip")
    hidden = ET.fromstring(
        '<caption lane="1" offset="3602s" duration="1s"><text>Hidden</text></caption>'
    )
    host.insert(1, hidden)
    (hidden if disabled == "caption" else host).set("enabled", "0")
    next_host.append(ET.fromstring(
        '<caption lane="1" offset="3614s" duration="1s"><text>Visible</text></caption>'
    ))
    tree.write(source, encoding="utf-8")
    reply = await _call("captions_to_srt", source)
    output = source.with_suffix(".srt")
    assert output.is_file(), reply
    assert output.read_text(encoding="utf-8") == "1\n00:00:12,000 --> 00:00:13,000\nVisible\n"


async def test_export_drops_blank_lines_inside_cues(source):
    tree = ET.parse(source)
    host = tree.find(".//sequence/spine/asset-clip")
    host.insert(1, ET.fromstring(
        '<caption lane="1" offset="3602s" duration="1s">'
        '<text>Line 1</text><text>   </text><text>Line 2\n \nLine 3</text></caption>'
    ))
    tree.write(source, encoding="utf-8")
    reply = await _call("captions_to_srt", source)
    output = source.with_suffix(".srt")
    assert output.is_file(), reply
    assert output.read_text(encoding="utf-8") == (
        "1\n00:00:02,000 --> 00:00:03,000\nLine 1\nLine 2\nLine 3\n"
    )


def test_short_clip_keeps_words_together_at_preferred_break():
    words = [
        {"word": "One.", "start": 0, "end": 0.2},
        {"word": "Two.", "start": 1, "end": 1.2},
    ]
    assert captions.group_words(
        words, parse_seconds("0s"), parse_seconds("3/2s"), parse_seconds("1/24s"),
    ) == [captions.Cue(parse_seconds("0s"), parse_seconds("29/24s"), "One. Two.")]


async def test_caption_text_and_duration_limits(source):
    source.write_text(source.read_text().replace('frameDuration="1/24s"', 'frameDuration="1001/24000s"'))
    _cache(source, [
        ("one", 2, 3), ("two", 3, 4), ("three", 4, 5), ("four", 5, 6),
        ("five", 6, 7), ("six", 7, 8), ("seven", 8, 8.25),
        ("a" * 42, 8.25, 8.5), ("b" * 42, 8.5, 8.75), ("c" * 43, 8.75, 9),
    ])
    captions = list(ET.parse(await _generate(source)).iter("caption"))
    texts = [cap.findtext("text/text-style") for cap in captions]
    assert len(captions) >= 3
    assert "".join("".join(text.split()) for text in texts) == (
        "onetwothreefourfivesixseven" + "a" * 42 + "b" * 42 + "c" * 43
    )
    for cap, text in zip(captions, texts):
        duration = parse_seconds(cap.attrib["duration"])
        assert 1 <= duration <= 6
        assert (duration / parse_seconds("1001/24000s")).denominator == 1
        assert 1 <= len(text.splitlines()) <= 2
        assert all(1 <= len(line) <= 42 for line in text.splitlines())


async def test_no_cached_transcript_refuses_without_writing(source):
    reply = await _call("transcript_to_captions", source)
    assert "no cached transcript" in reply.lower()
    assert "transcribe_media" in reply
    assert not source.with_name("cut_captions.fcpxml").exists()


async def test_no_captions_refuses_without_writing(source):
    reply = await _call("captions_to_srt", source)
    assert "no captions" in reply.lower()
    assert not source.with_suffix(".srt").exists()


async def test_caption_writes_use_project_guard_sandbox_and_undo(cached):
    reply = await _call("transcript_to_captions", cached, expected_sha256="0" * 64)
    assert "changed since you last read it" in reply
    assert not cached.with_name("cut_captions.fcpxml").exists()
    written = await _generate(cached, expected_sha256=journal.file_hash(str(cached)))
    escaped = cached.parent.parent / f"{cached.parent.name}.srt"
    reply = await _call("captions_to_srt", written, output_path=str(escaped))
    assert "Output path escapes allowed directory" in reply
    assert not escaped.exists()
    reply = await _call("captions_to_srt", written)
    srt = written.with_suffix(".srt")
    assert srt.is_file(), reply
    records = journal.records(str(cached))
    assert {r["action"] for r in records} >= {"transcript_to_captions", "captions_to_srt"}
    assert journal.undo(str(cached))[0]["undid"] == "captions_to_srt"
    assert not srt.exists()


def _edit(source, change):
    tree = ET.parse(source)
    change(tree.findall(".//sequence/spine/asset-clip"))
    tree.write(source, encoding="utf-8")


async def test_a_second_run_does_not_stack_captions_of_the_same_language(cached):
    written = await _generate(cached)
    reply = await _call("transcript_to_captions", written)
    assert "already has 4 captions" in reply and "en" in reply
    assert not written.with_name("cut_captions_captions.fcpxml").exists()
    # Another language is a different caption track, so it is allowed.
    await _call("transcript_to_captions", written, language="fr")
    both = ET.parse(written.with_name("cut_captions_captions.fcpxml"))
    assert len(list(both.iter("caption"))) == 8


async def test_srt_holds_one_language_and_asks_which_when_there_are_two(cached):
    written = await _generate(cached)
    await _call("transcript_to_captions", written, language="fr")
    both = written.with_name("cut_captions_captions.fcpxml")
    reply = await _call("captions_to_srt", both)
    assert "en" in reply and "fr" in reply and "language" in reply
    assert not both.with_suffix(".srt").exists()
    await _call("captions_to_srt", both, language="fr")
    assert both.with_suffix(".srt").read_text(encoding="utf-8").count("-->") == 4


async def test_another_caption_format_is_not_a_way_around_the_stacking_guard(cached):
    written = await _generate(cached)
    reply = await _call("transcript_to_captions", written, format="SRT")
    assert "already has 4 captions" in reply


async def test_srt_never_mixes_two_formats_of_one_language(cached):
    written = await _generate(cached)
    tree = ET.parse(written)
    for host in tree.findall(".//sequence/spine/asset-clip"):
        for caption in host.findall("caption"):
            twin = ET.fromstring(ET.tostring(caption))
            twin.set("role", "SRT?captionFormat=SRT.EN")
            for text in twin.iter("text-style"):
                text.text = "OTHER" if text.text else text.text
            host.insert(list(host).index(caption), twin)
    tree.write(written, encoding="utf-8")
    reply = await _call("captions_to_srt", written, language="en")
    assert "more than one set" in reply and "SRT en" in reply and "iTT en" in reply
    await _call("captions_to_srt", written, language="EN", format="iTT")
    srt = written.with_suffix(".srt").read_text(encoding="utf-8")
    assert srt.count("-->") == 4 and "OTHER" not in srt


@pytest.mark.parametrize("role, args", [
    ("CEA-608?captionFormat=CEA608.en", {"format": "cea608"}),
    ("Captions", {}),
])
async def test_captions_in_a_role_this_server_does_not_write_are_exported(cached, role, args):
    written = await _generate(cached)
    tree = ET.parse(written)
    for caption in tree.iter("caption"):
        caption.set("role", role)
    tree.write(written, encoding="utf-8")
    await _call("captions_to_srt", written, **args)
    assert written.with_suffix(".srt").read_text(encoding="utf-8").count("-->") == 4


async def test_two_named_roles_without_a_format_are_two_sets(cached):
    written = await _generate(cached)
    tree = ET.parse(written)
    for number, caption in enumerate(tree.iter("caption")):
        caption.set("role", "French" if number else "Captions")
    tree.write(written, encoding="utf-8")
    reply = await _call("captions_to_srt", written)
    assert "more than one set of captions (captions, french)" in reply
    await _call("captions_to_srt", written, format="French")
    assert written.with_suffix(".srt").read_text(encoding="utf-8").count("-->") == 3


async def test_disabled_captions_neither_block_nor_count(cached):
    written = await _generate(cached)
    await _call("transcript_to_captions", written, language="fr")
    both = written.with_name("cut_captions_captions.fcpxml")
    tree = ET.parse(both)
    for caption in tree.iter("caption"):
        if caption.get("role").endswith(".fr"):
            caption.set("enabled", "0")
    tree.write(both, encoding="utf-8")
    await _call("captions_to_srt", both)
    assert both.with_suffix(".srt").read_text(encoding="utf-8").count("-->") == 4
    assert "Wrote 4 captions" in await _call("transcript_to_captions", both, language="fr")


async def test_a_clip_too_short_for_its_speech_is_skipped_not_fatal(cached):
    _edit(cached, lambda clips: clips[1].set("duration", "3/4s"))
    reply = await _call("transcript_to_captions", cached)
    written = cached.with_name("cut_captions.fcpxml")
    assert written.is_file(), reply
    assert "Skipped" in reply and "one-second" in reply
    clips = ET.parse(written).findall(".//sequence/spine/asset-clip")
    assert [len(clip.findall("caption")) for clip in clips] == [3, 0]


@pytest.mark.parametrize("scale, counts", [(None, [0, 1]), ("0", [3, 1])])
async def test_a_rate_conformed_clip_is_skipped_unless_scaling_is_off(cached, scale, counts):
    def conform(clips):
        node = ET.Element("conform-rate", srcFrameRate="60")
        if scale:
            node.set("scaleEnabled", scale)
        clips[0].insert(0, node)
    _edit(cached, conform)
    written = await _generate(cached)
    clips = ET.parse(written).findall(".//sequence/spine/asset-clip")
    assert [len(clip.findall("caption")) for clip in clips] == counts
