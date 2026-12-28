"""An interview filmed on several cameras, as a real Final Cut multicam.

Three steps, each usable alone and each refusing instead of guessing:

``place()``   lines every file up by its sound (:mod:`fcpxml.audio_sync`).
``listen()``  says who is talking from how loud each person's own mic is.
``shots()``   turns that into camera choices an editor would defend.

``write()`` then makes one ``<multicam>`` with an angle per file and a
storyline of ``<mc-clip>`` that all share the same sound, so the picture can be
re-cut in Final Cut's angle viewer without touching what is heard.

What Final Cut 13.0.1 was seen to do with this shape (docs/multicam.md): it
keeps several ``<mc-source srcEnable="audio">`` live under one
``srcEnable="video"``, and it keeps a sound-only angle's start BETWEEN frames,
which is what stops two mics of one voice from echoing.
"""

from __future__ import annotations

import math
import uuid
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import datetime
from fractions import Fraction
from pathlib import Path
from statistics import median
from typing import Optional

from fcpxml import audio_sync, media_input
from fcpxml.audio_sync import Sound, SyncError
from fcpxml.media_clock import MediaClock, exact_rate, media_url
from fcpxml.rational import fcp_frame_rate_name, format_seconds
from fcpxml.words import plural

STEP = 0.04                 # seconds per reading of who is talking
SMOOTH = 5                  # readings either side averaged: 0.2 s, no lag
BOTH_FOR = 1.0              # talking over each other this long is worth a wide shot
QUIET_FOR = 3.0             # and so is a silence this long
APART_DB = 3.0              # a person's own mic must beat the others' by this to cut on it
DEAD_DB = 3.0               # a mic whose sound never moves this much heard nobody
CROSS_DB = 6.0              # and by this before two at once can be told from spill
LEAD = 0.12                 # seconds a cut lands before the first word
SLIVER = 1.0                # a camera that stops this close to a cut ends the shot early
BOTH, QUIET = -1, -2


class MulticamError(ValueError):
    """The interview cannot be built as asked, with what to do about it."""


@dataclass
class Angle:
    """One file: a camera, or a sound recording."""
    path: str
    name: str
    camera: bool
    speaker: Optional[str] = None
    voices: list = field(default_factory=list)      # [(speaker, channel or None)] this file's mics
    fps: Optional[Fraction] = None
    width: int = 0
    height: int = 0
    length: Fraction = Fraction(0)                  # of the picture, or of the sound when there is none
    sound: bool = True
    channels: int = 1
    sample_rate: int = 48000
    clock: MediaClock = field(default_factory=MediaClock)
    offset: Fraction = Fraction(0)                  # seconds into the take at which the file starts
    match: Optional[audio_sync.Match] = None

    @property
    def end(self) -> Fraction:
        return self.offset + self.length

    @property
    def held(self) -> Fraction:
        """The length written on the asset: whole frames, or whole samples."""
        rate = self.fps if self.camera and self.fps else self.sample_rate
        return math.floor(self.length * rate) / Fraction(rate)


# --- 1. line the files up -------------------------------------------------

def place(angles: list, sounds: dict) -> None:
    """Set every angle's ``offset`` on one clock whose zero is the first to roll.

    The longest camera is the reference. A file it cannot hear (a clip-on mic
    across the room) is tried against each file already placed.
    """
    if len(angles) < 2:
        raise MulticamError("A multicam needs at least two recordings of the same take")
    first = max((a for a in angles if a.camera), key=lambda a: a.length)
    first.offset = Fraction(0)
    placed, waiting = [first], [a for a in angles if a is not first]
    reasons: dict = {}
    progress = True
    while waiting and progress:
        progress = False
        for angle in list(waiting):
            for known in placed:
                try:
                    found = audio_sync.match(sounds[known.path], sounds[angle.path])
                except SyncError as exc:
                    reasons.setdefault(angle.path, str(exc))
                    continue
                # Quarter-millisecond samples, medianed: exact at twice the rate.
                angle.offset = known.offset + Fraction(round(found.offset * 48000), 48000)
                angle.match = found
                placed.append(angle)
                waiting.remove(angle)
                progress = True
                break
    if waiting:
        raise MulticamError(
            "Could not line up " + "; ".join(f"{a.name}: {reasons[a.path]}" for a in waiting)
            + ". Nothing was written. Leave the file out, or check that it was recorded in the same "
            "room at the same time with its own sound on."
        )
    zero = min(a.offset for a in angles)
    for angle in angles:
        angle.offset -= zero


# --- 2. who is talking ----------------------------------------------------

@dataclass(frozen=True)
class Voices:
    """Who was talking at each STEP of the take."""
    names: list
    labels: list            # index into names, BOTH or QUIET, one per STEP
    apart: float            # dB between a person's own mic and the next one while they talk

    @property
    def clear(self) -> bool:
        return len(self.names) < 2 or self.apart >= APART_DB

    def share(self, name: str) -> float:
        spoken = [v for v in self.labels if v != QUIET] or [QUIET]
        return spoken.count(self.names.index(name)) / len(spoken)


def _loudness(sound: Sound, offset: float, start: float, count: int) -> list:
    """dB at each STEP of the take, averaged evenly either side. Where the file
    was not running it reads as that file's own quiet, not as silence below it."""
    per = audio_sync.HOP / audio_sync.RATE
    totals = [0.0]
    for level in sound.levels:
        totals.append(totals[-1] + level)
    last = len(sound.levels)
    out = []
    for k in range(count):
        middle = start + (k + 0.5) * STEP - offset
        low = min(last, max(0, round((middle - SMOOTH * STEP) / per)))
        high = min(last, max(low, round((middle + SMOOTH * STEP) / per)))
        out.append(audio_sync.decibels((totals[high] - totals[low]) / (high - low)) if high > low else None)
    ran = [v for v in out if v is not None]
    quiet = _at(ran, 0.05) if ran else 0.0
    return [quiet if v is None else v for v in out]


def _at(values: list, share: float) -> float:
    return sorted(values)[min(len(values) - 1, int(len(values) * share))]


def _level_gains(levels: list, gains: list) -> list:
    """Settle each mic's gain so its own speaker talks at 0 dB on it."""
    count = len(levels[0])
    for _ in range(12):
        tops = [max(lv[k] + g for lv, g in zip(levels, gains)) for k in range(count)]
        gate = _at(tops, 0.4)
        own: list = [[] for _ in levels]
        for k in range(count):
            if tops[k] >= gate:
                who = max(range(len(levels)), key=lambda i: levels[i][k] + gains[i])
                own[who].append(levels[who][k])
        heard = [median(v) if v else None for v in own]
        loudest = max(v for v in heard if v is not None)
        fresh = [-(v if v is not None else loudest) for v in heard]
        if max(abs(p - q) for p, q in zip(fresh, gains)) < 0.05:
            return fresh
        gains = fresh
    return gains


def _margin(levels: list, gains: list) -> float:
    """How far the loudest mic usually leads the next while someone talks."""
    rows = [sorted((lv[k] + g for lv, g in zip(levels, gains)), reverse=True) for k in range(len(levels[0]))]
    gate = _at([r[0] for r in rows], 0.4)
    return median(r[0] - r[1] for r in rows if r[0] >= gate)


def hear(names: list, levels: list) -> Voices:
    """Who is talking, from each person's own loudness curve (dB per STEP).

    Mics are never set to the same level, so each one's gain is found from the
    curves: a person's own mic is the one that beats the others while they
    talk. The search starts with every mic's loudest speech made equal: from
    the gains as recorded, a hot mic wins everything and stays there.
    """
    count = len(levels[0])
    # A dead channel sits at one level: made "even" it would win every pause.
    alive = [i for i, lv in enumerate(levels) if _at(lv, 0.95) - _at(lv, 0.05) >= DEAD_DB]
    if len(alive) < len(levels):
        if not alive:
            return Voices(list(names), [QUIET] * count, math.inf)
        some = hear([names[i] for i in alive], [levels[i] for i in alive])
        return Voices(list(names), [alive[v] if v >= 0 else v for v in some.labels], some.apart)
    if len(names) == 1:
        gains = [-_at(levels[0], 0.7)]
        apart = math.inf
    else:
        gains = _level_gains(levels, [-_at(lv, 0.95) for lv in levels])
        apart = _margin(levels, gains)
    even = [[v + g for v in lv] for lv, g in zip(levels, gains)]
    tops = [max(lv[k] for lv in even) for k in range(count)]
    gate = min(-4.0, max(-25.0, _at(tops, 0.03) / 2))
    lead = [max(range(len(even)), key=lambda i: even[i][k]) for k in range(count)]
    # How loud each mic usually is while someone ELSE talks.
    spill = {}
    for i in range(len(even)):
        own = [k for k in range(count) if lead[k] == i and tops[k] >= gate]
        for j in range(len(even)):
            if i != j:
                spill[i, j] = median(even[j][k] for k in own) if own else -math.inf
    labels = []
    for k in range(count):
        i = lead[k]
        if tops[k] < gate:
            labels.append(QUIET)
        elif apart >= CROSS_DB and any(even[j][k] > max(gate, spill[i, j] / 2, -CROSS_DB)
                                       for j in range(len(even)) if j != i):
            labels.append(BOTH)
        else:
            labels.append(i)
    return Voices(list(names), labels, apart)


def listen(voices: list, start: Fraction, end: Fraction) -> Voices:
    """:func:`hear` over [start, end) of the take, from
    ``[(speaker, Sound, the file's offset)]``."""
    count = int(float(end - start) / STEP)
    if count < 1:
        raise MulticamError("The recordings do not overlap")
    names = [name for name, _, _ in voices]
    return hear(names, [_loudness(s, float(off), float(start), count) for _, s, off in voices])


# --- 3. which shot --------------------------------------------------------

def _runs(labels: list) -> list:
    runs: list = []
    for label in labels:
        if runs and runs[-1][0] == label:
            runs[-1][1] += 1
        else:
            runs.append([label, 1])
    return runs


def _absorb(runs: list, short) -> list:
    """Fold each run *short* says is too short into its neighbour, shortest
    first: "right." and "mm-hm" never earn a cut."""
    while len(runs) > 1:
        picks = [i for i, run in enumerate(runs) if short(run)]
        if not picks:
            break
        i = min(picks, key=lambda n: runs[n][1])
        runs[i - 1 if i else 1][1] += runs[i][1]
        del runs[i]
        joined: list = []
        for run in runs:
            if joined and joined[-1][0] == run[0]:
                joined[-1][1] += run[1]
            else:
                joined.append(run)
        runs = joined
    return runs


def turns(voices: Voices, min_shot: float) -> list:
    """[(label, from, to)] in STEPs: speaker index, BOTH or QUIET, none
    shorter than *min_shot* seconds."""
    runs = _runs(voices.labels)
    runs = _absorb(runs, lambda r: r[0] == QUIET and r[1] * STEP < max(QUIET_FOR, min_shot))
    runs = _absorb(runs, lambda r: r[0] == BOTH and r[1] * STEP < BOTH_FOR)
    runs = _absorb(_volleys(runs, min_shot), lambda r: r[1] * STEP < min_shot)
    out, at = [], 0
    for label, length in runs:
        out.append((label, at, at + length))
        at += length
    return out


def _volleys(runs: list, min_shot: float) -> list:
    """Quick back and forth as one BOTH run: three or more turns in a row too
    short to cut to, together long enough for a shot. Folded one by one they
    would all land on whoever spoke last before it."""
    out: list = []
    short: list = []
    for run in [*runs, None]:
        if run is not None and run[0] >= 0 and run[1] * STEP < min_shot:
            short.append(run)
            continue
        length = sum(r[1] for r in short)
        if len(short) >= 3 and length * STEP >= 2 * min_shot:
            short = [[BOTH, length]]
        out += short
        short = []
        if run is not None:
            out.append(run)
    return out


@dataclass(frozen=True)
class Shot:
    start: int              # frames into the take
    end: int
    angle: Angle
    why: str


def shots(found: list, voices: Voices, cameras: list, start: int, end: int, frame: Fraction) -> list:
    """The camera for every frame of [start, end), as whole-frame shots.

    A person's own camera while they talk; the wide for a silence, for two at
    once, and for someone with no camera. Without a wide the shot holds. A
    camera is only used while it was recording; the cut may end up to SLIVER
    early when the last one stops.
    """
    wides = [c for c in cameras if c.speaker is None]
    # The frames the camera's clip fills in the multicam: past them is black.
    spans = {}
    for camera in cameras:
        first, _, length, _ = placement(camera, frame)
        spans[id(camera)] = (first, first + length)
    out: list = []
    for n, (label, _, high) in enumerate(found):
        at = out[-1].end if out else start
        if n + 1 < len(found):
            lead = LEAD if found[n + 1][0] >= 0 else 0.0
            stop = start + round(Fraction(high * STEP - lead).limit_denominator(100000) / frame)
        else:
            stop = end
        stop = max(at, min(end, stop))
        speaker = voices.names[label] if label >= 0 else None
        own = [c for c in cameras if speaker is not None and c.speaker == speaker]
        why = speaker or ("both talking" if label == BOTH else "silence")
        opened = at
        while at < stop:
            if at > opened and (stop - at) * frame < SLIVER:
                break           # the next shot comes early (or the cut ends) over a flash of another camera
            held = [out[-1].angle] if out else []
            choice = next((c for c in [*own, *wides, *held, *cameras]
                           if spans[id(c)][0] <= at < spans[id(c)][1]), None)
            if choice is None:
                raise MulticamError(
                    f"No camera was recording {float(at * frame):.1f}s into the take. "
                    "Nothing was written: leave out the file that runs past the cameras.")
            until = min(stop, spans[id(choice)][1])
            if out and out[-1].angle is choice:
                out[-1] = Shot(out[-1].start, until, choice, out[-1].why)
            else:
                out.append(Shot(at, until, choice, why))
            at = until
    return out


# --- 4. the document ------------------------------------------------------

def base_rate(cameras: list) -> Fraction:
    """The slowest camera's rate: no camera then has to invent frames."""
    return min(c.fps for c in cameras)


_STANDARD = tuple(Fraction(n * 1000, 1001) for n in (24, 30, 60)) + tuple(map(Fraction, (24, 25, 30, 50, 60)))


def picture_rate(nominal: Optional[Fraction], average: Optional[Fraction]) -> Optional[Fraction]:
    """The rate Final Cut plays a file at. A phone's frames are not evenly
    spaced: its nominal rate can read 120 or 600 for a 30 fps clip, so when
    the two disagree it is the standard rate nearest the average."""
    if nominal and average and abs(nominal - average) > average / 50:
        near = [r for r in _STANDARD if abs(r - average) <= average / 20]
        # 23.976 is 23.976; 29.83 under a nominal 120 is a 30 that dropped a few.
        near.sort(key=lambda r: (abs(r - average) > Fraction(1, 100), bool(nominal % r), abs(r - average)))
        return near[0] if near else exact_rate(average)
    rate = nominal or average
    return exact_rate(rate) if rate else None


def _format(resources: ET.Element, made: dict, fps: Fraction, width: int, height: int) -> str:
    key = (fps, width, height)
    if key not in made:
        made[key] = f"r{len(resources) + 1}"
        rate = f"{float(fps):.2f}".replace(".", "") if fps.denominator != 1 else str(fps)
        named = {(1280, 720): "720", (1920, 1080): "1080", (3840, 2160): "3840x2160", (4096, 2160): "4096x2160"}
        attrs = {"id": made[key]}
        if (width, height) in named and fps in _STANDARD:
            attrs["name"] = f"FFVideoFormat{named[width, height]}p{rate}"
        ET.SubElement(resources, "format", **attrs, frameDuration=f"{fps.denominator}/{fps.numerator}s",
                      width=str(width), height=str(height))
    return made[key]


def placement(angle: Angle, frame: Fraction) -> tuple:
    """(frame of the take the clip sits on, ``start``, frames long, seconds off).

    A picture can only start on a frame, so it lands within half of one. A
    sound-only file starts between frames and lands exactly.
    """
    origin = angle.clock.origin
    if angle.camera:
        start = angle.clock.clip_start(Fraction(0), frame)
        into = start - origin
        at = max(0, math.floor((angle.offset + into) / frame + Fraction(1, 2)))
        text = format_seconds(start, frame)
    else:
        at = math.ceil(angle.offset / frame)
        # Final Cut keeps this start on the take's own timebase (read back
        # from 13.0.1 as 364/30000s): written there, it is kept as written.
        scale = frame.denominator if frame.denominator >= 24000 else 48000
        ticks = math.ceil(origin * scale) + round((at * frame - angle.offset) * scale)
        into = Fraction(ticks, scale) - origin
        text = f"{ticks}/{scale}s" if ticks else "0s"
    length = math.floor((angle.held - into) / frame)
    return at, text, length, float(at * frame - (angle.offset + into))


def _roles(clip: ET.Element, angle: Angle) -> None:
    """Each person's mic on their own dialogue subrole, so their sound can be
    soloed or sent out by name. Final Cut drops a subrole written on the
    angle's clip and keeps it on the clip's channels."""
    worn = {channel: name for name, channel in angle.voices}
    channels = range(1, angle.channels + 1)
    groups = [(", ".join(map(str, channels)), worn[None])] if None in worn else [(str(c), worn.get(c)) for c in channels]
    for source, name in groups:
        safe = " ".join("".join(" " if c in ".?" else c for c in name).split()) if name else ""
        attrs = {"srcCh": source, "role": f"dialogue.{safe}" if safe else "dialogue"}
        if name is None:
            attrs["enabled"] = "0"      # a channel nobody was said to wear
        ET.SubElement(clip, "audio-channel-source", **attrs)


def document(angles: list, cut: list, heard: list, name: str) -> ET.ElementTree:
    """The FCPXML: *cut* is a list of :class:`Shot`, *heard* the angles whose
    sound plays under all of it."""
    from fcpxml.writer import _create_asset_element

    cameras = [a for a in angles if a.camera]
    fps = base_rate(cameras)
    frame = 1 / fps
    root = ET.Element("fcpxml", version="1.13")
    resources = ET.SubElement(root, "resources")
    formats: dict = {}
    lead = next(c for c in cameras if c.fps == fps)
    main = _format(resources, formats, fps, lead.width, lead.height)
    ids: dict = {}
    multicam_parts = []
    for number, angle in enumerate(angles, start=1):
        fmt = _format(resources, formats, angle.fps, angle.width, angle.height) if angle.camera else None
        ref = f"r{len(resources) + 1}"
        if angle.camera:
            length = format_seconds(angle.held, 1 / angle.fps)
        else:
            length = f"{int(angle.held * angle.sample_rate)}/{angle.sample_rate}s"
        asset = _create_asset_element(
            resources, ref, Path(angle.path).stem, media_url(angle.path), duration=length,
            start=angle.clock.start_attr, has_video="1" if angle.camera else "0",
            has_audio="1" if angle.sound else "0",
        )
        if fmt:
            asset.set("format", fmt)
            asset.set("videoSources", "1")
        else:
            del asset.attrib["hasVideo"]
        if angle.sound:
            asset.set("audioSources", "1")
            asset.set("audioChannels", str(angle.channels))
            asset.set("audioRate", str(angle.sample_rate))
        ids[id(angle)] = f"angle-{number}"
        multicam_parts.append((angle, ref, fmt))

    media_id = f"r{len(resources) + 1}"
    media = ET.SubElement(resources, "media", id=media_id, name=name)
    multicam = ET.SubElement(media, "multicam", format=main, tcStart="0s", tcFormat="NDF")
    last = 0
    for angle, ref, fmt in multicam_parts:
        at, start, length, _ = placement(angle, frame)
        last = max(last, at + length)
        holder = ET.SubElement(multicam, "mc-angle", name=angle.name, angleID=ids[id(angle)])
        if at:
            ET.SubElement(holder, "gap", name="Gap", offset="0s", start="0s", duration=format_seconds(at * frame, frame))
        attrs = {"ref": ref, "name": angle.name, "offset": format_seconds(at * frame, frame),
                 "start": start, "duration": format_seconds(length * frame, frame), "tcFormat": "NDF"}
        if fmt:
            attrs["format"] = fmt
        if angle.sound:
            attrs["audioRole"] = "dialogue"
        clip = ET.SubElement(holder, "asset-clip", **attrs)
        if angle.camera and angle.fps != fps and (angle.fps / fps).denominator != 1:
            # Real time, not stretched: a 30p phone in a 29.97 take would
            # otherwise slip three and a half seconds an hour.
            ET.SubElement(clip, "conform-rate", scaleEnabled="0", srcFrameRate=fcp_frame_rate_name(angle.fps))
        if angle in heard and not angle.camera:
            _roles(clip, angle)

    library = ET.SubElement(root, "library")
    event = ET.SubElement(library, "event", name=name)
    # The multicam itself, in the browser: opened there to fix an angle by hand.
    ET.SubElement(event, "mc-clip", ref=media_id, name=name, duration=format_seconds(last * frame, frame))
    project = ET.SubElement(event, "project", name=f"{name} cut", uid=str(uuid.uuid4()).upper(),
                            modDate=datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S %z"))
    zero = cut[0].start
    sequence = ET.SubElement(project, "sequence", format=main,
                             duration=format_seconds((cut[-1].end - zero) * frame, frame),
                             tcStart="0s", tcFormat="NDF", audioLayout="stereo", audioRate="48k")
    spine = ET.SubElement(sequence, "spine")
    for shot in cut:
        clip = ET.SubElement(
            spine, "mc-clip", ref=media_id, name=name, offset=format_seconds((shot.start - zero) * frame, frame),
            start=format_seconds(shot.start * frame, frame),
            duration=format_seconds((shot.end - shot.start) * frame, frame))
        both = shot.angle in heard
        ET.SubElement(clip, "mc-source", angleID=ids[id(shot.angle)], srcEnable="all" if both else "video")
        for angle in heard:
            if angle is not shot.angle:
                ET.SubElement(clip, "mc-source", angleID=ids[id(angle)], srcEnable="audio")
    ET.indent(root, "    ")
    return ET.ElementTree(root)


def probe(path: str) -> dict:
    """What a file really holds, read once with ffprobe. Raises MulticamError
    when it cannot be read."""
    import json
    import subprocess

    from fcpxml.media_clock import clock_from_probe

    try:
        done = media_input.run(["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)],
                              capture_output=True, text=True, timeout=60)
        data = json.loads(done.stdout or "{}") if done.returncode == 0 else {}
    except media_input.OutsideReadRootsError as exc:
        raise MulticamError(str(exc)) from exc
    except (OSError, subprocess.TimeoutExpired, ValueError):
        data = {}
    streams = data.get("streams") or []
    form = data.get("format") or {}
    picture = next((s for s in streams if s.get("codec_type") == "video"
                    and not (s.get("disposition") or {}).get("attached_pic")), None)
    sound = next((s for s in streams if s.get("codec_type") == "audio"), None)
    if not picture and not sound:
        raise MulticamError(f"{Path(path).name}: ffprobe could not read it (is ffmpeg installed?)")

    def exact(text) -> Optional[Fraction]:
        try:
            return Fraction(str(text))
        except (ValueError, ZeroDivisionError):
            return None

    whole = exact(form.get("duration"))
    fps = picture_rate(exact(picture.get("r_frame_rate")), exact(picture.get("avg_frame_rate"))) if picture else None
    clock = clock_from_probe(data)
    turns_ = [d["rotation"] for d in (picture or {}).get("side_data_list", []) if "rotation" in d]
    turns_ += [v for k, v in ((picture or {}).get("tags") or {}).items() if k.lower() == "rotate"]
    turned = round(float(exact(turns_[0]) or 0)) % 180 if turns_ else 0
    size = (int((picture or {}).get("width") or 0), int((picture or {}).get("height") or 0))
    return {
        "picture": picture is not None, "sound": sound is not None, "fps": fps,
        "size": size[::-1] if turned == 90 else size,
        "picture_seconds": (exact((picture or {}).get("duration")) or whole or Fraction(0)),
        "sound_seconds": (exact((sound or {}).get("duration")) or whole or Fraction(0)),
        "channels": int((sound or {}).get("channels") or 1),
        "sample_rate": int((sound or {}).get("sample_rate") or 48000),
        "clock": clock,
    }


def drift_note(angle: Angle, frame: Fraction) -> Optional[str]:
    """What an hour of two clocks running apart costs, when it can be seen."""
    if angle.match is None or angle.match.drifted / 2 <= float(frame) / 2:
        return None
    frames = angle.match.drifted / float(frame)
    return (f"{angle.name}: drifts {frames:.1f} frames against the others over the take (its clock runs at a slightly "
            f"different speed). It is lined up in the middle, so it is up to {plural(max(1, round(frames / 2)), 'frame')} "
            "out at each end.")
