"""generate · multicam_interview: cameras lined up by sound, cut to whoever is
speaking, written as a real multicam.

The shoot is made here, so the truth is known: when each file started, who
talked when, and what colour each camera is. Every claim is checked against
that, on the written XML and on frames and sound of the rendered preview.
"""

from __future__ import annotations

import asyncio
import json
import math
import random
import shutil
import subprocess
import wave
import xml.etree.ElementTree as ET
from array import array
from fractions import Fraction
from pathlib import Path

import pytest

import server
from fcpxml import audio_sync, multicam
from fcpxml.audio_sync import RATE, SyncError, match, sound_of
from fcpxml.dtd import find_apple_dtd, validate_against_dtd
from fcpxml.media_clock import MediaClock
from fcpxml.media_intel import file_in_point
from fcpxml.multicam import BOTH, QUIET, STEP, Angle, MulticamError, Voices, hear, shots, turns
from fcpxml.parser import FCPXMLParser
from fcpxml.rational import parse_seconds

needs_ffmpeg = pytest.mark.skipif(not (shutil.which("ffmpeg") and shutil.which("ffprobe")), reason="ffmpeg not installed")
NTSC = Fraction(30000, 1001)

# --- a talk with a known truth ------------------------------------------------

LENGTH = 32
TALK = [("Ana", 1.0, 6.0), ("Ben", 6.4, 13.0), ("Ana", 13.2, 13.8), ("Ben", 14.0, 19.0),
        ("Ana", 19.4, 25.0), ("Ben", 25.4, 31.0)]


def voice(seconds: float, seed: int) -> list:
    """Speech-shaped noise: syllables of changing loudness."""
    rng = random.Random(seed)
    out, level = [], 0.0
    for n in range(int(seconds * RATE)):
        if n % 480 == 0:
            level = rng.choice((0.05, 0.4, 0.7, 1.0))
        out.append(level * rng.gauss(0, 0.33))
    return out


@pytest.fixture(scope="module")
def room() -> dict:
    """What each person sounds like at the source, over the whole talk."""
    said = {name: [0.0] * (LENGTH * RATE) for name in ("Ana", "Ben")}
    for seed, (name, start, end) in enumerate(TALK):
        at = int(start * RATE)
        for n, value in enumerate(voice(end - start, seed)):
            said[name][at + n] = value
    return said


def record(room: dict, gains: dict, start: float, end: float, noise: float = 0.002, seed: int = 99) -> array:
    rng = random.Random(seed)
    low, high = round(start * RATE), round(end * RATE)
    parts = [(gain, room[name]) for name, gain in gains.items()]
    return array("h", (max(-32000, min(32000, int(12000 * (sum(g * s[n] for g, s in parts) + rng.gauss(0, noise)))))
                       for n in range(low, high)))


FILES = {  # start, end, gains, colour
    "ana_cam": (0.0, 32.0, {"Ana": .5, "Ben": .3}, "0x2030c0"),
    "ben_cam": (1.734, 31.6, {"Ana": .3, "Ben": .5}, "0xc02020"),
    "wide": (0.901, 32.0, {"Ana": .2, "Ben": .2}, "0x20a040"),
    "ana_mic": (0.45525, 32.0, {"Ana": .9, "Ben": .08}, None),
    "ben_mic": (0.2, 31.9, {"Ana": .07, "Ben": .9}, None),
}


@pytest.fixture(scope="module")
def shoot(tmp_path_factory, room) -> Path:
    folder = tmp_path_factory.mktemp("My shoot")
    for seed, (name, (start, end, gains, colour)) in enumerate(FILES.items()):
        wav = folder / f"{name}.wav"
        with wave.open(str(wav), "wb") as out:
            out.setnchannels(1)
            out.setsampwidth(2)
            out.setframerate(RATE)
            out.writeframes(record(room, gains, start, end, seed=seed).tobytes())
        if colour:
            timecode = ["-timecode", "01:00:00:00"] if name == "ben_cam" else []
            subprocess.run(
                ["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i",
                 f"color=c={colour}:s=320x180:r=30000/1001:d={end - start}", "-i", str(wav), "-ar", "48000",
                 "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "pcm_s16le", *timecode,
                 str(folder / f"{name}.mov")], check=True, timeout=60)
            wav.unlink()
    return folder


def call(group: str, action: str, **args) -> str:
    reply = asyncio.run(server.call_tool(group, {"action": action, "args": args}))
    return "\n".join(getattr(part, "text", "") for part in getattr(reply, "content", reply))


def asked(shoot: Path, **more) -> dict:
    return {"cameras": [{"path": str(shoot / "ana_cam.mov"), "speaker": "Ana"},
                        {"path": str(shoot / "ben_cam.mov"), "speaker": "Ben"}, str(shoot / "wide.mov")],
            "mics": [{"path": str(shoot / "ana_mic.wav"), "speaker": "Ana"},
                     {"path": str(shoot / "ben_mic.wav"), "speaker": "Ben"}], **more}


@pytest.fixture(scope="module")
def built(shoot) -> tuple:
    out = shoot / "cut.fcpxml"
    return out, call("generate", "multicam_interview", **asked(shoot, output_path=str(out), name="Talk"))


# --- lining up ------------------------------------------------------------------

def test_two_recordings_line_up_either_way_round(room):
    a = sound_of(record(room, {"Ana": .5, "Ben": .3}, 0, 32))
    b = sound_of(record(room, {"Ana": .05, "Ben": .8}, 1.734, 30, noise=.02, seed=5))
    there, back = match(a, b), match(b, a)
    assert abs(there.offset - 1.734) < 0.001 and abs(back.offset + 1.734) < 0.001
    assert there.votes >= 5 and abs(there.drift) < 5e-6


def test_a_recording_of_something_else_is_refused_even_with_the_same_hum(room):
    """Both rooms hum at 200 Hz: the hum lines up everywhere and says nothing."""
    other = {"Ana": voice(LENGTH, 900)}
    hum = [0.3 * math.sin(2 * math.pi * 200 * n / RATE) for n in range(LENGTH * RATE)]
    a = sound_of(record({**room, "hum": hum}, {"Ana": .5, "Ben": .5, "hum": 1}, 0, 32))
    b = sound_of(record({**other, "hum": hum}, {"Ana": .5, "hum": 1}, 0, 30, seed=3))
    with pytest.raises(SyncError, match="does not match"):
        match(a, b)


def test_stretches_that_name_different_offsets_are_not_a_match(room, monkeypatch):
    a = sound_of(record(room, {"Ana": .5, "Ben": .3}, 0, 32))
    wander = [0, 900, 100, 600, 1500, 300, 1200]
    monkeypatch.setattr(audio_sync, "_stretch", lambda a, b, shift, low, high, search: (low, wander[low * 7 // (32 * RATE)]))
    with pytest.raises(SyncError, match="of 7 stretches agreed"):
        match(a, a)


def test_too_little_shared_sound_is_refused(room):
    with pytest.raises(SyncError, match="at least 13 seconds"):
        match(sound_of(record(room, {"Ana": 1}, 0, 32)), sound_of(record(room, {"Ana": 1}, 2, 8)))


def test_a_long_take_leaves_room_for_its_drift():
    """Two clocks 60 ppm apart move 0.43 s in two hours: the ends are past the
    quarter second an hour needs."""
    said = {"Ana": voice(60, 21)}
    a = sound_of(record(said, {"Ana": .6}, 0, 60))
    late = sound_of(array("h", [0] * round(.4 * RATE)) + a.samples)
    assert audio_sync._stretch(a, late, 0, 0, 20 * RATE, 1000) is None
    assert audio_sync._stretch(a, late, 0, 0, 20 * RATE, 2880)[1] == -round(.4 * RATE)


def test_a_clock_that_runs_fast_is_measured_and_split_between_the_ends():
    """150 parts per million over four minutes is 36 ms: a frame."""
    said = {"Ana": voice(240, 11)}
    a = sound_of(record(said, {"Ana": .6}, 0, 240))
    slow = array("h", (a.samples[min(len(a.samples) - 1, round(n * (1 + 150e-6)))] for n in range(238 * RATE)))
    found = match(a, sound_of(slow))
    assert abs(abs(found.drift) - 150e-6) < 15e-6 and found.votes == found.stretches
    middle = 119.0
    assert abs(found.offset - middle * 150e-6) < 0.002, "lined up mid-take, so each end is out by half"
    angle = Angle("b.mov", "Ben", True, match=found)
    assert "1.1 frames" in multicam.drift_note(angle, 1 / NTSC)
    assert multicam.drift_note(Angle("b", "b", True, match=match(a, a)), 1 / NTSC) is None


@needs_ffmpeg
def test_a_sound_track_that_starts_late_keeps_its_place_in_the_file(tmp_path, shoot):
    late = tmp_path / "late.mov"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(shoot / "wide.mov"), "-itsoffset", "0.5",
                    "-i", str(shoot / "wide.mov"), "-map", "0:v", "-map", "1:a", "-c", "copy", str(late)],
                   check=True, timeout=60)
    plain = audio_sync.decode(str(shoot / "wide.mov"))
    moved = audio_sync.decode(str(late))
    assert abs(match(plain, moved).offset + 0.5) < 0.001


@needs_ffmpeg
def test_a_file_with_no_sound_is_named(tmp_path):
    mute = tmp_path / "mute.mov"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "color=s=64x36:d=1", str(mute)], check=True)
    with pytest.raises(SyncError, match="no sound to line up by"):
        audio_sync.decode(str(mute))


# --- who is talking ---------------------------------------------------------------

def curves(spoken: list, spill: float, boost: dict, seconds: int = 60, floor: float = 20.0) -> list:
    """dB per STEP for each of N mics; *spoken* is [(who, from, to)]."""
    rng = random.Random(4)
    people = 1 + max(who for who, _, _ in spoken)
    out = [[floor + boost.get(m, 0) + rng.uniform(-1, 1) for _ in range(int(seconds / STEP))] for m in range(people)]
    for who, low, high in spoken:
        for k in range(int(low / STEP), int(high / STEP)):
            loud = 60 + rng.uniform(-4, 4)
            for m in range(people):
                heard = loud + boost.get(m, 0) - (0 if m == who else spill)
                out[m][k] = max(out[m][k], heard)
    return out


def majority(voices: Voices, low: float, high: float) -> int:
    part = voices.labels[int(low / STEP):int(high / STEP)]
    return max(set(part), key=part.count)


@pytest.mark.parametrize("boost", [{}, {0: 20}, {1: -15}, {0: 12, 1: -9}], ids=str)
def test_mics_set_to_different_levels_do_not_change_who_is_talking(boost):
    found = hear(["Ana", "Ben"], curves([(0, 1, 20), (1, 21, 40), (0, 41, 58)], 16, boost))
    assert [majority(found, *w) for w in ((2, 19), (22, 39), (42, 57))] == [0, 1, 0]
    assert found.clear and abs(found.apart - 16) < 2


def test_someone_who_says_one_thing_is_still_heard():
    found = hear(["Host", "Guest"], curves([(1, 0.5, 40), (0, 41, 43), (1, 44, 59)], 15, {}))
    assert majority(found, 41.2, 42.8) == 0 and majority(found, 5, 35) == 1
    # two seconds in five minutes: most of what that mic holds is the guest
    long = [(1, 0.5, 140), (0, 141, 143), (1, 144, 299)]
    found = hear(["Host", "Guest"], curves(long, 15, {}, seconds=300))
    assert majority(found, 141.2, 142.8) == 0 and majority(found, 5, 135) == 1 and found.clear


def test_three_people_silence_and_two_at_once():
    found = hear(["A", "B", "C"], curves(
        [(0, 1, 12), (1, 13, 24), (2, 25, 36), (0, 45, 50), (1, 45, 50)], 18, {2: 8}))
    assert [majority(found, *w) for w in ((2, 11), (14, 23), (26, 35), (38, 44), (45.2, 49.8))] == [0, 1, 2, QUIET, BOTH]


@pytest.mark.parametrize("level", [0.0, 35.0])
def test_a_dead_channel_neither_talks_nor_hides_the_pauses(level):
    live = curves([(0, 1, 20), (1, 21, 40), (0, 48, 58)], 16, {})
    found = hear(["Ana", "Dead", "Ben"], [live[0], [level] * len(live[0]), live[1]])
    assert [majority(found, *w) for w in ((2, 19), (22, 39), (41, 47), (49, 57))] == [0, 2, QUIET, 0]
    assert found.share("Dead") == 0
    alone = hear(["Ana"], [[level] * 1000])
    assert set(alone.labels) == {QUIET}


def test_a_mic_that_starts_late_does_not_count_as_silence_before_it(room):
    """Ben's camera rolls from 5 s: before that it says nothing about Ben."""
    ana = sound_of(record(room, {"Ana": .5, "Ben": .1}, 0, 32))
    ben = sound_of(record(room, {"Ana": .1, "Ben": .5}, 5, 32))
    found = multicam.listen([("Ana", ana, Fraction(0)), ("Ben", ben, Fraction(5))], Fraction(0), Fraction(32))
    assert majority(found, 1.5, 4.8) == 0 and majority(found, 7, 12.5) == 1
    assert BOTH not in found.labels[int(1.5 / STEP):int(4.5 / STEP)]
    curve = multicam._loudness(ben, 5.0, 0.0, 800)
    assert curve[0] == pytest.approx(multicam._at(curve[150:], 0.05), abs=1.5)


def test_mics_that_hear_everyone_alike_are_not_clear():
    found = hear(["Ana", "Ben"], curves([(0, 1, 20), (1, 21, 40)], 1, {}))
    assert not found.clear


# --- which shot -------------------------------------------------------------------

def angle(name: str, speaker=None, offset=0, length=100) -> Angle:
    return Angle(f"/{name}.mov", name, True, speaker, fps=NTSC, width=1920, height=1080,
                 offset=Fraction(offset), length=Fraction(length))


def labelled(*runs) -> Voices:
    return Voices(["Ana", "Ben"], [who for who, seconds in runs for _ in range(round(seconds / STEP))], 20.0)


def cut_of(voices: Voices, cameras: list, min_shot: float = 2.0) -> list:
    end = math.floor(len(voices.labels) * STEP * NTSC)
    cut = shots(turns(voices, min_shot), voices, cameras, 0, end, 1 / NTSC)
    assert cut[0].start == 0 and cut[-1].end == end
    assert all(p.end == q.start and p.angle is not q.angle for p, q in zip(cut, cut[1:]))
    return cut


CAMERAS = [angle("ana", "Ana"), angle("ben", "Ben"), angle("wide")]


@pytest.mark.parametrize("runs,want", [
    ([(0, 10), (1, .6), (0, 8)], ["ana"]),                                   # "right."
    ([(0, 10), (1, 5), (0, 8)], ["ana", "ben", "ana"]),
    ([(0, 10), (QUIET, 2), (0, 8)], ["ana"]),                                # a breath
    ([(0, 10), (QUIET, 5), (1, 8)], ["ana", "wide", "ben"]),                 # a silence
    ([(0, 10), (BOTH, .5), (1, 8)], ["ana", "ben"]),
    ([(0, 10), (BOTH, 3), (1, 8)], ["ana", "wide", "ben"]),                  # over each other
    ([(0, 9)] + [(1, 1.2), (0, 1.2)] * 4 + [(1, 9)], ["ana", "wide", "ben"]),  # back and forth
])
def test_the_shots_an_editor_would_defend(runs, want):
    assert [s.angle.name for s in cut_of(labelled(*runs), CAMERAS)] == want


def test_a_cut_lands_just_before_the_first_word():
    cut = cut_of(labelled((0, 10), (1, 8)), CAMERAS)
    assert 0.05 < 10 - float(cut[1].start / NTSC) < 0.2


def test_without_a_wide_the_shot_holds():
    assert [s.angle.name for s in cut_of(labelled((0, 10), (QUIET, 6), (1, 8)), CAMERAS[:2])] == ["ana", "ben"]


def test_someone_with_no_camera_gets_the_wide():
    assert [s.angle.name for s in cut_of(labelled((0, 10), (1, 8)), [CAMERAS[0], CAMERAS[2]])] == ["ana", "wide"]


def test_a_camera_is_never_used_past_its_end():
    short = angle("ben", "Ben", length=14)
    cut = cut_of(labelled((0, 10), (1, 8)), [CAMERAS[0], short, CAMERAS[2]])
    assert [s.angle.name for s in cut] == ["ana", "ben", "wide"]
    assert cut[1].end == math.floor(14 * NTSC)


@pytest.mark.parametrize("length,after,want", [(17.7, [], ["ana", "ben"]), (17.7, [(0, 8)], ["ana", "ben", "ana"])])
def test_a_camera_that_stops_just_before_a_cut_leaves_no_flash(length, after, want):
    voices = labelled((0, 10), (1, 8), *after)
    cameras = [CAMERAS[0], angle("ben", "Ben", length=length), CAMERAS[2]]
    end = math.floor(len(voices.labels) * STEP * NTSC)
    cut = shots(turns(voices, 2.0), voices, cameras, 0, end, 1 / NTSC)
    assert [s.angle.name for s in cut] == want
    assert cut[1].end == math.floor(Fraction(length) * NTSC)


def test_a_moment_no_camera_filmed_is_refused():
    with pytest.raises(MulticamError, match="No camera was recording 14.0s"):
        cut_of(labelled((0, 10), (1, 8)), [angle("ana", "Ana", length=14)])


# --- where a file sits --------------------------------------------------------------

@pytest.mark.parametrize("fps", [Fraction(24000, 1001), Fraction(24), Fraction(25), NTSC, Fraction(60000, 1001)], ids=str)
@pytest.mark.parametrize("clock", [Fraction(0), Fraction(36036, 10), Fraction(107999892, 30000)], ids=str)
@pytest.mark.parametrize("offset", ["0", "1.734", "0.0001", "12.51"])
def test_pictures_land_within_half_a_frame_and_sound_within_a_blink(fps, clock, offset):
    frame = 1 / fps
    for camera, most in ((True, frame / 2), (False, Fraction(1, 20000))):
        a = Angle("/x.mov", "x", camera, fps=fps, offset=Fraction(offset), length=Fraction(20),
                  clock=MediaClock(origin=clock, source="tmcd"))
        at, start, length, _ = multicam.placement(a, frame)
        into = parse_seconds(start) - clock
        assert 0 <= into < frame, "never before the file begins"
        assert abs(at * frame - into - a.offset) <= most
        assert a.held - 2 * frame < into + length * frame <= a.held, "all of the file, never past its end"


@pytest.mark.parametrize("nominal,average,want", [
    ("30000/1001", "30000/1001", NTSC), ("30/1", "29.98", Fraction(30)), ("120/1", "29.83", Fraction(30)),
    ("600/1", "24000/1001", Fraction(24000, 1001)), ("60/1", "59.7", Fraction(60)), ("25/1", None, Fraction(25)),
    (None, "2997/100", NTSC),
])
def test_an_uneven_phone_file_gets_the_rate_it_plays_at(nominal, average, want):
    assert multicam.picture_rate(nominal and Fraction(nominal), average and Fraction(average)) == want


@pytest.mark.parametrize("data", [{"side_data_list": [{"rotation": "-90.0"}]}, {"side_data_list": [{"rotation": 90}]},
                                  {"tags": {"rotate": "270"}}, {"side_data_list": [{"rotation": 180}]}], ids=str)
def test_a_phone_held_upright_is_an_upright_picture(monkeypatch, data):
    stream = {"codec_type": "video", "width": 1920, "height": 1080, "r_frame_rate": "30/1", "avg_frame_rate": "30/1", **data}
    reply = json.dumps({"streams": [stream], "format": {"format_name": "mov,mp4", "duration": "5"}})
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 0, reply, ""))
    facts = multicam.probe("/phone.mov")
    assert facts["size"] == ((1920, 1080) if "180" in str(data) else (1080, 1920))


def test_shots_and_clips_agree_on_the_first_and_last_frame():
    """A camera that starts between frames is black for the part of a frame
    before its clip: the cut must use the clip's frames, not the file's."""
    frame = 1 / NTSC
    for part in (Fraction(1, 10), Fraction(4, 10), Fraction(6, 10), Fraction(9, 10)):
        ben = angle("ben", "Ben", offset=300 * frame + part * frame, length=Fraction(100) * frame + part * frame)
        at, _, length, _ = multicam.placement(ben, frame)
        cut = cut_of(labelled((1, 20)), [ben, CAMERAS[2]])
        used = [s for s in cut if s.angle is ben]
        assert all(at <= s.start and s.end <= at + length for s in used)


def test_a_clip_never_outruns_its_asset():
    """29.97 in a 24 fps take: 1.0 s is 29 whole frames of file, 23 of the take."""
    a = angle("a", "Ana", length=1)
    _, start, length, _ = multicam.placement(a, Fraction(1, 24))
    assert a.held == Fraction(29) / NTSC and length * Fraction(1, 24) <= a.held


def test_one_angle_named_once_for_each_half_is_the_whole_angle():
    from fcpxml.parser import angle_origins

    multi = ET.fromstring('<multicam><mc-angle angleID="a"><asset-clip ref="r1" offset="0s" duration="4s"/>'
                          '<asset-clip ref="r2" offset="4s" start="10s" duration="9s"/></mc-angle></multicam>')
    clip = ET.fromstring('<mc-clip start="5s" duration="2s"><mc-source angleID="a" srcEnable="video"/>'
                         '<mc-source angleID="a" srcEnable="audio"/></mc-clip>')
    assets = {"r1": {"start": "0s"}, "r2": {"start": "3s"}}
    assert angle_origins(clip, multi, assets) == [("all", "r2", Fraction(-3))], "5 s in is 11 s on r2's clock: 8 s of file"


# --- the whole thing ----------------------------------------------------------------

@needs_ffmpeg
def test_the_written_multicam(built, shoot):
    out, reply = built
    root = ET.parse(out).getroot()
    if find_apple_dtd("1.13"):
        assert validate_against_dtd(str(out))[0] is True
    names = {a.get("angleID"): a.get("name") for a in root.iter("mc-angle")}
    assert list(names.values()) == ["Ana", "Ben", "wide", "ana_mic", "ben_mic"]
    # every file at its true place in the take
    assets = {a.get("id"): a for a in root.iter("asset")}
    for holder, (start, *_), camera in zip(root.iter("mc-angle"), FILES.values(), (1, 1, 1, 0, 0)):
        clip = holder.find("asset-clip")
        into = parse_seconds(clip.get("start")) - parse_seconds(assets[clip.get("ref")].get("start"))
        placed = parse_seconds(clip.get("offset")) - into
        assert abs(float(placed) - start) <= (0.0168 if camera else 0.0003), holder.get("name")
    # the picture changes; the sound never does
    spine = list(root.find(".//spine"))
    shown = []
    for clip in spine:
        live = {names[s.get("angleID")]: s.get("srcEnable") for s in clip.findall("mc-source")}
        assert {n for n, part in live.items() if part == "audio"} == {"ana_mic", "ben_mic"}
        shown.append(next(n for n, part in live.items() if part == "video"))
    assert shown == ["Ana", "Ben", "Ana", "Ben"], "'right.' at 13.2s earned no cut"
    zero = parse_seconds(spine[0].get("start"))
    for clip, turn in zip(spine[1:], (6.4, 19.4, 25.4)):
        said = float(parse_seconds(clip.get("start")))
        assert turn - 0.35 < said <= turn, f"cut at {said} for words at {turn}"
        assert parse_seconds(clip.get("offset")) == parse_seconds(clip.get("start")) - zero
    assert {c.get("role") for c in root.iter("audio-channel-source")} == {"dialogue.Ana", "dialogue.Ben"}
    assert root.find(".//event/mc-clip") is not None, "the multicam is in the browser too"
    assert "4 shots" in reply and "Talking: Ana" in reply and "01:00:00:00" in reply


def _mean(command: list) -> bytes:
    return subprocess.run(["ffmpeg", "-v", "error", *command, "-"], capture_output=True, check=True, timeout=60).stdout


@needs_ffmpeg
def test_the_preview_shows_that_camera_over_those_mics(built, shoot):
    """The angle files are read where they sit in the multicam (0.52 read them
    at multicam time and played no sound at all)."""
    out, _ = built
    video = shoot / "preview.mp4"
    reply = call("preview", "preview_render", filepath=str(out), output_path=str(video))
    assert "UNVERIFIED" not in reply
    for at, channel in ((3.0, 2), (9.0, 0), (22.0, 2), (28.0, 0)):       # rgb: Ana blue, Ben red
        rgb = _mean(["-ss", str(at), "-i", str(video), "-frames:v", "1", "-vf", "scale=1:1", "-f", "rawvideo",
                     "-pix_fmt", "rgb24"])[:3]
        assert max(range(3), key=rgb.__getitem__) == channel, (at, tuple(rgb))
    # in step with the mics, to a couple of milliseconds, over the whole cut
    zero = float(parse_seconds(ET.parse(out).getroot().find(".//spine/mc-clip").get("start")))
    heard = match(audio_sync.decode(str(shoot / "ana_mic.wav")), audio_sync.decode(str(video)))
    assert abs(heard.offset - (zero - FILES["ana_mic"][0])) < 0.03


@needs_ffmpeg
def test_readers_find_the_frame_inside_the_angle(built):
    out, _ = built
    clips = FCPXMLParser().parse_file(str(out)).primary_timeline.clips
    spine = ET.parse(out).getroot().find(".//spine")
    for clip, elem in zip(clips, spine):
        name = "ana_cam" if "ana_cam" in clip.media_path else "ben_cam"
        want = float(parse_seconds(elem.get("start"))) - FILES[name][0]
        assert abs(float(file_in_point(clip)) - want) < 0.0168
        assert [a.path.rsplit("/", 1)[-1] for a in clip.angles if a.sound] == ["ana_mic.wav", "ben_mic.wav"]


@needs_ffmpeg
def test_two_people_on_one_recorder_are_one_angle(shoot, tmp_path):
    pair = tmp_path / "recorder.wav"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(shoot / "ana_mic.wav"), "-i", str(shoot / "ben_mic.wav"),
                    "-filter_complex", "[1]atrim=start=0.25525,asetpts=PTS-STARTPTS[b];[0][b]amerge=inputs=2",
                    "-ar", "48000", str(pair)], check=True, timeout=60)
    out = shoot / "pair.fcpxml"
    ask = asked(shoot, output_path=str(out))
    ask["mics"] = [{"path": str(pair), "speaker": "Ana", "channel": 1}, {"path": str(pair), "speaker": "Ben", "channel": 2}]
    call("generate", "multicam_interview", **ask)
    root = ET.parse(out).getroot()
    assert len(root.findall(".//mc-angle")) == 4
    assert [(c.get("srcCh"), c.get("role")) for c in root.iter("audio-channel-source")] == [
        ("1", "dialogue.Ana"), ("2", "dialogue.Ben")]
    assert len(root.find(".//spine")) == 4
    ask["mics"][1].pop("channel")
    ask["output_path"] = str(shoot / "no.fcpxml")
    assert "different channel" in call("generate", "multicam_interview", **ask)


@needs_ffmpeg
def test_unnamed_cameras_are_lined_up_and_left_uncut(shoot, tmp_path):
    out = shoot / "plain.fcpxml"
    reply = call("generate", "multicam_interview", output_path=str(out),
                 cameras=[str(shoot / "ana_cam.mov"), str(shoot / "ben_cam.mov")])
    assert "NOT CUT: nobody was named" in reply
    (only,) = ET.parse(out).getroot().find(".//spine")
    assert [s.get("srcEnable") for s in only.findall("mc-source")] == ["all"]


@needs_ffmpeg
def test_mics_that_cannot_tell_people_apart_leave_one_shot(shoot, tmp_path):
    copy = tmp_path / "same.wav"
    shutil.copy(shoot / "ana_mic.wav", copy)
    ask = asked(shoot, output_path=str(shoot / "same.fcpxml"))
    ask["mics"][1]["path"] = str(copy)
    reply = call("generate", "multicam_interview", **ask)
    assert "NOT CUT: I could not tell who was talking" in reply
    assert len(ET.parse(shoot / "same.fcpxml").getroot().find(".//spine")) == 1


@needs_ffmpeg
def test_a_file_from_another_day_stops_everything(shoot, tmp_path):
    other = tmp_path / "other.wav"
    with wave.open(str(other), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(RATE)
        out.writeframes(record({"Ana": voice(LENGTH, 77)}, {"Ana": .8}, 0, 30).tobytes())
    ask = asked(shoot, output_path=str(shoot / "no.fcpxml"))
    ask["cameras"] = ask["cameras"][:1]
    ask["mics"] = [{"path": str(other), "speaker": "Ana"}]
    reply = call("generate", "multicam_interview", **ask)
    assert "Could not line up other" in reply and "Nothing was written" in reply
    assert not (shoot / "no.fcpxml").exists()


@needs_ffmpeg
@pytest.mark.parametrize("change,says", [
    ({"cameras": []}, "cameras is required"),
    ({"cameras": [{"path": "x.mov", "angle": 2}]}, "does not take angle"),
    ({"mics": [{"path": "ana_mic.wav"}]}, "who wore it"),
    ({"mics": [{"path": "ana_mic.wav", "speaker": "Ana", "channel": 2}]}, "channel must be 1 to 1"),
    ({"mics": [{"path": "ana_mic.wav", "speaker": "Ana"}, {"path": "ben_mic.wav", "speaker": "Ana"}]}, "two mics"),
    ({"cameras": ["ana_mic.wav"]}, "has no picture"),
    ({"cameras": ["wide.mov", "wide.mov"]}, "listed twice"),
    ({"min_shot": 0}, "min_shot must be"),
    ({"wide": "wide.mov"}, "does not take wide"),
], ids=lambda v: v if isinstance(v, str) else "")
def test_what_it_will_not_guess(shoot, tmp_path, change, says):
    change = json.loads(json.dumps(change))
    for key in ("cameras", "mics"):
        change[key] = [str(shoot / i) if isinstance(i, str) else {**i, "path": str(shoot / i["path"])}
                       for i in change.get(key, [])] if key in change else asked(shoot)[key]
    assert says in call("generate", "multicam_interview", output_path=str(shoot / "no.fcpxml"), **change)
    assert not (shoot / "no.fcpxml").exists()


@needs_ffmpeg
def test_it_never_writes_over_a_file_or_reads_outside_the_roots(built, shoot, tmp_path, monkeypatch):
    out, _ = built
    before = out.read_bytes()
    heard: list = []
    monkeypatch.setattr(audio_sync, "decode", lambda *a: heard.append(a))
    assert "already exists" in call("generate", "multicam_interview", **asked(shoot, output_path=str(out)))
    assert out.read_bytes() == before
    assert not heard, "refused before minutes of listening"
    monkeypatch.undo()
    monkeypatch.setattr(server, "READ_ROOTS", [str(tmp_path)])
    assert "roots" in call("generate", "multicam_interview", **asked(shoot, output_path=str(shoot / "x.fcpxml")))
    monkeypatch.undo()
    monkeypatch.setattr(audio_sync, "decode", lambda *a: heard.append(a))
    assert "escapes" in call("generate", "multicam_interview", **asked(shoot, output_path=str(tmp_path / "x.fcpxml")))
    assert not heard, "refused before minutes of listening"
