"""``generate · multicam_interview``: several cameras of one talk, lined up by
sound and cut to whoever is speaking (see fcpxml/multicam.py)."""

import asyncio
import math
from pathlib import Path

from fcpxml import audio_sync, multicam
from fcpxml import progress as _progress
from fcpxml.media_clock import clock_lines, smpte_label
from fcpxml.multicam import Angle, MulticamError
from fcpxml.words import plural
from tools import _common, captions

_CAMERA, _MIC = {"path", "name", "speaker"}, {"path", "speaker", "channel"}
_ARGS = {"action", "filepath", "cameras", "mics", "min_shot", "name", "output_path"}
_USAGE = ('cameras: [{"path": "a.mov", "speaker": "Ana"}, {"path": "b.mov", "speaker": "Ben"}, {"path": "wide.mov"}] '
          '(no speaker = a wide shot), mics: [{"path": "ana.wav", "speaker": "Ana"}, ...]')


def _entries(value, allowed: set, what: str) -> list:
    if value is None:
        value = []
    if not isinstance(value, list) or len(value) > 16:
        raise ValueError(f"{what} must be a list of up to 16 files. {_USAGE}")
    out = []
    for item in value:
        item = {"path": item} if isinstance(item, str) else item
        if not isinstance(item, dict) or not item.get("path"):
            raise ValueError(f"Each of {what} needs a path. {_USAGE}")
        extra = set(item) - allowed
        if extra:
            raise ValueError(f"{what} does not take {', '.join(sorted(extra))}. {_USAGE}")
        for key in ("name", "speaker"):
            if item.get(key) is not None and (not isinstance(item[key], str) or not item[key].strip()):
                raise ValueError(f"{key} must be a nonempty name")
        out.append(dict(item))
    return out


def _angle(path: str, camera: bool, item: dict) -> Angle:
    facts = multicam.probe(path)
    name = Path(path).name
    if camera and (not facts["picture"] or not facts["fps"]):
        raise MulticamError(f"{name} has no picture: list it under mics")
    if not facts["sound"]:
        raise MulticamError(f"{name} has no sound, and the files are lined up by sound. Leave it out and add it by hand.")
    return Angle(
        path=path, name=(item.get("name") or item.get("speaker") or Path(path).stem) if camera else Path(path).stem,
        camera=camera, speaker=item.get("speaker"), fps=facts["fps"],
        width=facts["size"][0], height=facts["size"][1],
        length=facts["picture_seconds"] if camera else facts["sound_seconds"], sound=facts["sound"],
        channels=facts["channels"], sample_rate=facts["sample_rate"], clock=facts["clock"],
    )


def _plan(arguments: dict) -> tuple:
    """(angles, mic files) from the arguments, everything checked that can be
    checked before any sound is read."""
    srv = _common.tools.server_module()
    unknown = set(arguments) - _ARGS
    if unknown:
        raise ValueError(f"multicam_interview does not take {', '.join(sorted(unknown))}. {_USAGE}")
    cameras = _entries(arguments.get("cameras"), _CAMERA, "cameras")
    mics = _entries(arguments.get("mics"), _MIC, "mics")
    if not cameras:
        raise ValueError(f"cameras is required. {_USAGE}")
    seen: dict = {}
    for item in [*cameras, *mics]:
        item["path"] = str(Path(srv._validate_media_src(item["path"])).resolve())
        if not Path(item["path"]).is_file():
            raise ValueError(f"File not found: {item['path']}")
    angles = []
    for item in cameras:
        if item["path"] in seen:
            raise ValueError(f"{Path(item['path']).name} is listed twice")
        seen[item["path"]] = _angle(item["path"], True, item)
        angles.append(seen[item["path"]])
    recorders = []
    for item in mics:
        if not item.get("speaker"):
            raise ValueError(f"Each mic needs the speaker who wore it. {_USAGE}")
        if any(item["speaker"] == name for a in recorders for name, _ in a.voices):
            raise ValueError(f"{item['speaker']} has two mics; give the better one")
        channel = item.get("channel")
        angle = seen.get(item["path"])
        if angle is None:
            angle = seen[item["path"]] = _angle(item["path"], False, item)
            angles.append(angle)
        if channel is not None and (not isinstance(channel, int) or isinstance(channel, bool)
                                    or not 1 <= channel <= angle.channels):
            raise ValueError(f"channel must be 1 to {angle.channels} for {Path(item['path']).name}")
        if angle.voices and (channel is None or any(c in (None, channel) for _, c in angle.voices)):
            raise ValueError(f"Two people on {Path(item['path']).name}: give each a different channel (1, 2)")
        angle.voices.append((item["speaker"], channel))
        if angle not in recorders:
            recorders.append(angle)
    names = [a.name for a in angles]
    for angle in angles:            # two angles called the same cannot be told apart in Final Cut
        if names.count(angle.name) > 1:
            angle.name = f"{angle.name} ({Path(angle.path).stem})"
    return angles, recorders


async def handle_multicam_interview(arguments: dict) -> list:
    """Line up the cameras of one talk by sound, cut to whoever is speaking,
    and write a real Final Cut multicam."""
    min_shot = arguments.get("min_shot", 2.0)
    if isinstance(min_shot, bool) or not isinstance(min_shot, (int, float)) or not 0.5 <= min_shot <= 60:
        raise ValueError("min_shot must be 0.5 to 60 seconds")
    name = arguments.get("name") or "Interview"
    if not isinstance(name, str) or len(name) > 200:
        raise ValueError("name must be up to 200 characters")
    angles, recorders = _plan(arguments)
    cameras = [a for a in angles if a.camera]
    source = Path(cameras[0].path)
    default = source.with_name(f"{source.stem}_multicam.fcpxml")
    # Refused before minutes of listening, not after.
    target = _common.tools.server_module()._validate_output_path(
        str(arguments.get("output_path") or default), anchor_dir=str(source.parent), note_output=False)
    if Path(target).exists():
        raise ValueError("Output already exists; choose a new output_path")

    voiced = recorders
    if not voiced:
        voiced = []
        for camera in cameras:
            if camera.speaker and all(camera.speaker != v.speaker for v in voiced):
                camera.voices = [(camera.speaker, None)]
                voiced.append(camera)

    prog = _progress.start(total=len(angles) + 2)
    sounds: dict = {}
    try:
        for angle in angles:
            sounds[angle.path] = await asyncio.to_thread(
                audio_sync.decode, angle.path)
            await prog.step(f"listened to {Path(angle.path).name}")
        await asyncio.to_thread(multicam.place, angles, sounds)
        await prog.step("lined up")
        voices = []
        for angle in voiced:
            for speaker, channel in angle.voices:
                sound = sounds[angle.path] if channel is None else await asyncio.to_thread(
                    audio_sync.decode, angle.path, channel)
                voices.append((speaker, sound, angle.offset))
        heard = recorders or [next((c for c in cameras if c.speaker is None), cameras[0])]
        frame = 1 / multicam.base_rate(cameras)
        low = max(min(c.offset for c in cameras), *(a.offset for a in heard))
        high = min(max(c.end for c in cameras), *(a.end for a in heard))
        start, end = math.ceil(low / frame), math.floor(high / frame)
        if end - start < 1 / frame:
            raise MulticamError("Less than a second is covered by both a camera and every mic. Nothing was written.")
        start_at, end_at = start * frame, end * frame
        found = await asyncio.to_thread(multicam.listen, voices, start_at, end_at) if voices else None
    except audio_sync.SyncError as exc:
        raise MulticamError(f"{exc}. Nothing was written.") from exc

    uncut = None
    if found is None:
        uncut = "nobody was named on a camera or a mic, so there was nobody to cut to"
    elif len(found.names) > 1 and not found.clear:
        uncut = (f"I could not tell who was talking: the voices are only {found.apart:.1f} dB apart on these mics. "
                 "Give each person's own clip-on mic under mics")
    if uncut:
        wide = next((c for c in cameras if c.speaker is None), cameras[0])
        found = multicam.Voices(["-"], [multicam.QUIET] * max(1, int(float(end_at - start_at) / multicam.STEP)), 0)
        order = [wide, *(c for c in cameras if c is not wide)]
        cut = multicam.shots([(multicam.QUIET, 0, len(found.labels))], found, order, start, end, frame)
    else:
        cut = multicam.shots(multicam.turns(found, float(min_shot)), found, cameras, start, end, frame)

    end = cut[-1].end
    end_at = end * frame
    tree = multicam.document(angles, cut, heard, name.strip())
    placed = [multicam.placement(a, frame) for a in angles]

    def write(staged: Path) -> None:
        from fcpxml import dtd

        with open(staged, "wb") as out:
            out.write(b'<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE fcpxml>\n\n')
            tree.write(out, encoding="UTF-8", xml_declaration=False)
        ok, detail = dtd.validate_against_dtd(str(staged))
        if ok is False:
            raise ValueError(f"Apple DTD validation failed; nothing written: {detail}")

    output = captions._publish(source, arguments.get("output_path"), default, write)

    srv = _common.tools.server_module()
    rate = 1 / frame

    def stamp(frames: int) -> str:
        return smpte_label(frames, rate)

    rows = []
    for angle, (at, _, _, _) in zip(angles, placed):
        used = sum(s.end - s.start for s in cut if s.angle is angle)
        matched = "first to be placed" if angle.match is None else f"{angle.match.votes} of {angle.match.stretches}"
        role = ("heard throughout" if angle in heard and not angle.camera else
                f"{plural(sum(s.angle is angle for s in cut), 'shot')}, {100 * used // (end - start)}%"
                + (", heard throughout" if angle in heard else ""))
        rows.append((angle.name, Path(angle.path).name, stamp(at), matched, role))
    lines = [
        f"# Multicam interview: {name.strip()}", "",
        f"Wrote {output}",
        f"{plural(len(cut), 'shot')} over {stamp(end - start)} at {float(rate):.4g} fps, "
        f"{plural(len(angles), 'angle')} in one multicam.", "",
        srv._markdown_table(["Angle", "File", "Starts at", "Stretches that agree", "In the cut"], rows),
    ]
    if uncut:
        lines += ["", f"NOT CUT: {uncut}. The angles are in sync and the whole take is one shot; "
                      "cut it in Final Cut's angle viewer."]
    else:
        lines += ["", "Talking: " + ", ".join(f"{n} {round(100 * found.share(n))}%" for n in found.names)
                  + ". A name far from what you remember means the mics are swapped or one was off."]
        silent = [n for n in found.names if found.share(n) == 0]
        if silent:
            lines.append(f"NEVER HEARD: {', '.join(silent)}. Check that mic.")
        filmed = {c.speaker for c in cameras}
        unfilmed = [n for n in found.names if n not in filmed]
        if unfilmed:
            shown = "the wide shot" if None in filmed else "whoever was on screen"
            lines.append(f"No camera on {', '.join(unfilmed)}: {shown} will stay up while they talk.")
        if not recorders and len(found.names) > 1:
            lines.append("No mics were given, so who is talking was read from the cameras' own sound. Check the cuts.")
    notes = [n for n in (multicam.drift_note(a, frame) for a in angles) if n]
    mixed = sorted({f"{float(c.fps):.4g}" for c in cameras})
    if len(mixed) > 1:
        notes.append(f"The cameras run at different rates ({', '.join(mixed)} fps); the cut is at the slowest, "
                     f"{float(rate):.4g}, and the others play in real time.")
    first = min(a.offset for a in angles)
    trimmed = float(start_at - first), float(max(a.end for a in angles) - end_at)
    if max(trimmed) >= 1:
        notes.append(f"{trimmed[0]:.1f}s at the head and {trimmed[1]:.1f}s at the tail are left out of the cut "
                     "(not every mic and a camera were rolling); they are still in the multicam.")
    notes += clock_lines([{"source": a.path, "clock": a.clock} for a in angles])
    if notes:
        lines += ["", *(f"- {n}" for n in notes)]
    lines += ["", "See it with preview.preview_render, then send it with deliver.push_to_fcp. To change a shot in "
                  "Final Cut, click the clip and pick another angle: the sound does not move."]
    return _common.text_result("\n".join(lines))
