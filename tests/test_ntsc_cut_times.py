"""A cut lands on the frame that was asked for, at every rate.

Silence removal, transcript cuts and filler-word cuts turned a source second
into ``round(seconds * fps)`` frames of ``round(2400 / fps)`` ticks. At 29.97
that is 80 ticks for a frame that is 80.08, so every cut came early by one
part in a thousand: 0.6s ten minutes into a clip, and more the further in.

Truth here is this file's own arithmetic on the rates written below. Nothing
is read back through the module under test except the XML it wrote.
"""

import asyncio
import hashlib
import json
import re
from fractions import Fraction

import pytest

import server
from fcpxml.models import Timecode

RATES = {
    "23.976": Fraction(24000, 1001), "24": Fraction(24), "25": Fraction(25),
    "29.97": Fraction(30000, 1001), "30": Fraction(30),
    "59.94": Fraction(60000, 1001), "60": Fraction(60),
}
EVENT = (Fraction(600), Fraction(602))
LENGTH = 610
# A tmcd clock of 01:00:00:00 non-drop at 29.97 is 3603.6s of real time.
ORIGINS = {"file clock": Fraction(0), "timecode clock": Fraction(18018, 5)}


def _attr(value):
    return f"{value.numerator}/{value.denominator}s" if value.denominator != 1 else f"{value.numerator}s"


def _seconds(text):
    return Fraction(text[:-1])


def _source(folder, rate, origin):
    """One clip of LENGTH seconds (whole frames), the event 600s into it."""
    frame = 1 / rate
    start = round(origin / frame) * frame
    length = _attr(int(LENGTH * rate) * frame)
    media = folder / "talk.wav"
    media.write_bytes(b"the detector and the transcript stand in for this file")
    path = folder / "talk.fcpxml"
    path.write_text(f'''<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE fcpxml>
<fcpxml version="1.13"><resources>
<format id="r1" frameDuration="{_attr(frame)}" width="1920" height="1080"/>
<asset id="a1" name="Talk" start="{_attr(start)}" duration="{length}" hasAudio="1" hasVideo="1" format="r1"><media-rep kind="original-media" src="file://{media}"/></asset>
</resources><library><event name="E"><project name="P"><sequence format="r1" duration="{length}" tcStart="0s"><spine>
<asset-clip ref="a1" offset="0s" name="Talk" start="{_attr(start)}" duration="{length}" format="r1"/>
</spine></sequence></project></event></library></fcpxml>''')
    return path, media, start


def _run(tool, folder, monkeypatch, rate, origin=Fraction(0), event=EVENT, clip=None):
    """Cut *event* with *tool*; the written clips as (offset, start, duration), file time."""
    monkeypatch.setenv("FCP_MCP_INDEX", "off")
    folder.mkdir(exist_ok=True)
    source, media, start = _source(folder, rate, origin)
    lo, hi = (float(t) for t in event)
    args = {"filepath": str(source), "output_path": str(folder / "out.fcpxml"), "padding": 0}
    if tool == "remove_media_silence":
        monkeypatch.setattr(server, "detect_silence", lambda *a, **k: [(lo, hi)])
        group = "edit"
    else:
        word = "um" if tool == "remove_filler_words" else "banana"
        words = [{"word": "hello", "start": 1.0, "end": 1.5}, {"word": word, "start": lo, "end": hi}]
        (folder / f"{media.stem}_transcript.json").write_text(
            json.dumps({"text": f"hello {word}", "words": words, "segments": []}))
        group = "transcript"
        if tool == "edit_by_transcript":
            args |= {"phrases": ["banana"], "mode": "remove"}
    reply = asyncio.run(server.call_tool(group, {"action": tool, **args}))[0].text
    out = folder / "out.fcpxml"
    assert out.is_file(), reply
    clips = []
    for tag in re.findall(r"<asset-clip\b[^>]*>", out.read_text()):
        offset, begin, length = (_seconds(re.search(rf'\b{k}="([^"]*)"', tag)[1])
                                 for k in ("offset", "start", "duration"))
        clips.append((offset, begin - start, length))
    return clips, out.read_text()


TOOLS = ["remove_media_silence", "edit_by_transcript", "remove_filler_words"]


@pytest.mark.parametrize("clock", ORIGINS)
@pytest.mark.parametrize("name", RATES)
@pytest.mark.parametrize("tool", TOOLS)
def test_a_cut_ten_minutes_in_lands_on_its_event(tool, name, clock, tmp_path, monkeypatch):
    rate = RATES[name]
    clips, _ = _run(tool, tmp_path / "p", monkeypatch, rate, ORIGINS[clock])
    assert len(clips) == 2
    (first_at, first_in, first_len), (second_at, second_in, second_len) = clips
    half = 1 / rate / 2
    assert abs(first_in + first_len - EVENT[0]) <= half
    assert abs(second_in - EVENT[1]) <= half
    # nothing else moved: head and tail kept, no hole at the join
    assert (first_at, first_in) == (0, 0)
    assert second_at == first_len
    assert second_in + second_len == int(LENGTH * rate) / rate
    # and every written time is a whole frame of the sequence
    for value in (first_len, second_at, second_in, second_len):
        assert (value * rate).denominator == 1


@pytest.mark.parametrize("name", ["23.976", "29.97", "59.94"])
def test_the_error_does_not_grow_along_the_clip(name, tmp_path, monkeypatch):
    rate = RATES[name]
    for at in (1, 37, 299, 451, 608):
        event = (Fraction(at), Fraction(at) + Fraction(1, 2))
        clips, _ = _run("remove_media_silence", tmp_path / f"at{at}", monkeypatch, rate, event=event)
        cut = clips[0][1] + clips[0][2], clips[1][1]
        assert all(abs(got - want) <= 1 / rate / 2 for got, want in zip(cut, event)), (at, cut)


def test_a_rate_spelled_2997_over_100_is_read_as_the_exact_one():
    """Some tools write frameDuration="100/2997s". Counting frames at 29.97 and
    timing them at 30000/1001 is half a frame out after five hours."""
    from tools.media import _frame_time

    for hours in (1, 5, 12, 20):
        want = Fraction(hours * 3600)
        got = _frame_time(float(want), 2997 / 100)
        assert abs(Fraction(got.numerator, got.denominator) - want) <= Fraction(1001, 60000)


# sha256 of what the released 0.44.0 wrote for the cuts below, recorded by
# running this module's _run on that version's own code.
# The three tools make the same cuts, so they share a digest.
RECORDED = {
    "24": "5650315863b68d9a3f579af5a450632491d6792ef211f91326c82797cc986080",
    "25": "d0096c81658cb7d15c7a25671f6e4f654ade98bede97da92d89c4b7e6d9e23cb",
    "30": "10f259e8c79f1028e60760e05a9100face17537d1f3554c20da6662043b57934",
    "60": "6733d13dbf6633bffefbc96e0cdccd727c86ca8399cf8865024cdf1b3e0867e0",
}

# Awkward on purpose: 0.55s and 1.15s sit on a half frame at some of these
# rates, where rounding a float product and rounding an exact one disagree.
AWKWARD = [(Fraction(55, 100), Fraction(115, 100)), (Fraction(6001234, 10000), Fraction(6023, 10)),
           (Fraction(3335, 100), Fraction(47123, 1000)), EVENT]


def _digest(tool, name, folder, monkeypatch):
    digest = hashlib.sha256()
    for i, event in enumerate(AWKWARD):
        for clock, origin in ORIGINS.items():
            place = folder / f"{i}{clock[0]}"
            _, text = _run(tool, place, monkeypatch, RATES[name], origin, event)
            digest.update(text.replace(str(place), "").encode())
    return digest.hexdigest()


@pytest.mark.parametrize("name", ["24", "25", "30", "60"])
@pytest.mark.parametrize("tool", TOOLS)
def test_integer_rates_write_the_bytes_they_always_did(tool, name, tmp_path, monkeypatch):
    assert _digest(tool, name, tmp_path, monkeypatch) == RECORDED[name]


# --- the reports that count frames ------------------------------------------


class _Clip:
    def __init__(self, name, start, length, rate):
        self.name, self.enabled = name, True
        self.start, self.duration = Timecode(start, float(rate)), Timecode(length, float(rate))
        self.end = Timecode(start + length, float(rate))


class _Timeline:
    def __init__(self, rate, clips):
        self.frame_rate, self.clips = float(rate), clips
        self.connected_clips, self.origin_seconds = [], 0.0


@pytest.mark.parametrize("name", RATES)
def test_flash_and_gap_reports_count_the_frames_that_are_there(name):
    rate = RATES[name]
    for frames in range(1, 260):
        timeline = _Timeline(rate, [_Clip("a", 0, frames, rate), _Clip("b", 3 * frames, 9999, rate)])
        flash = server._detect_flash_frames(timeline, warning_threshold=frames + 1)
        assert [(f.clip_name, f.duration_frames) for f in flash] == [("a", frames)]
        assert not server._detect_flash_frames(timeline, warning_threshold=frames)
        gap, = server._detect_gaps(timeline, min_gap_frames=2 * frames)
        assert (gap.start.frames, gap.duration_frames) == (frames, 2 * frames)
        assert not server._detect_gaps(timeline, min_gap_frames=2 * frames + 1)


@pytest.mark.parametrize("name", RATES)
def test_snap_to_beats_reports_the_shift_it_made(name, tmp_path):
    """A cut moved five frames was reported as moved four when the product
    of two floats fell just short of five."""
    frame = 1 / RATES[name]
    for cut in range(301, 700, 57):
        path = tmp_path / f"{cut}.fcpxml"
        path.write_text(f'''<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE fcpxml>
<fcpxml version="1.13"><resources>
<format id="r1" frameDuration="{_attr(frame)}" width="1920" height="1080"/>
<asset id="a1" name="Talk" start="0s" duration="{_attr(9000 * frame)}" hasVideo="1" format="r1"><media-rep kind="original-media" src="file:///talk.mov"/></asset>
</resources><library><event name="E"><project name="P"><sequence format="r1" duration="{_attr(3 * cut * frame)}" tcStart="0s"><spine>
<asset-clip ref="a1" offset="0s" name="A" start="0s" duration="{_attr(cut * frame)}"/>
<asset-clip ref="a1" offset="{_attr(cut * frame)}" name="B" start="{_attr(100 * frame)}" duration="{_attr(2 * cut * frame)}"><marker start="{_attr(105 * frame)}" duration="{_attr(frame)}" value="beat"/></asset-clip>
</spine></sequence></project></event></library></fcpxml>''')
        reply = asyncio.run(server.handle_snap_to_beats({
            "filepath": str(path), "output_path": str(tmp_path / f"{cut}_out.fcpxml")}))[0].text
        assert re.search(r"\*\*Average Shift\*\*: 5\.0 frames", reply), (cut, reply)
