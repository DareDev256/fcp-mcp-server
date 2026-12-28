"""Caption round-trip actions for the transcript group."""

import os
import re
import shutil
from collections.abc import Callable
from pathlib import Path
from tempfile import TemporaryDirectory

from fcpxml import captions
from fcpxml.rational import frame_duration_from_attr, parse_seconds
from fcpxml.transcribe import segments_to_srt
from fcpxml.words import plural
from fcpxml.writer import FCPXMLModifier, _active_story_item
from tools import _common
from tools.find import _transcript_for
from tools.media import _transcript_json_path

_FORMATS = {"ITT": "iTT", "SRT": "SRT"}
_LANGUAGE = re.compile(r"[A-Za-z]{2,8}(?:-[A-Za-z0-9]{1,8})*")


def _project(arguments: dict):
    srv = _common.tools.server_module()
    source = Path(srv._validate_filepath(arguments["filepath"], (".fcpxml", ".fcpxmld")))
    modifier = FCPXMLModifier(str(source))
    sequence = modifier.root.find(".//project/sequence")
    if sequence is None or sequence.find("spine") is None:
        raise srv._NoTimelineError()
    return source, modifier, sequence


def _publish(source: Path, requested: str | None, default: Path,
             write: Callable[[Path], object]) -> Path:
    """Stage the output and journal it after publishing a new file or bundle."""
    srv = _common.tools.server_module()
    output = Path(srv._validate_output_path(
        requested or str(default), anchor_dir=str(source.parent), note_output=False,
    ))
    if output.suffix.lower() != default.suffix.lower():
        raise ValueError(f"Output must use {default.suffix}")
    if any(parent.suffix.lower() == ".fcpxmld" for parent in output.parents):
        raise ValueError("Output must be outside existing FCPXML bundles")
    if os.path.lexists(requested or default) or output.exists():
        raise ValueError("Output already exists; choose a new output_path")

    with TemporaryDirectory(prefix=".captions-", dir=output.parent) as staging:
        staged = Path(staging) / output.name
        write(staged)
        try:
            if staged.is_dir():
                output.mkdir()
                try:
                    shutil.copytree(staged, output, dirs_exist_ok=True)
                except BaseException:
                    shutil.rmtree(output)
                    raise
            else:
                os.link(staged, output)
        except FileExistsError as exc:
            raise ValueError("Output already exists; choose a new output_path") from exc
    srv._journal.note_output(str(output))
    return output


async def handle_transcript_to_captions(arguments: dict) -> list:
    """Write cached words as iTT or SRT captions on the primary storyline."""
    requested_format = arguments.get("format", "iTT")
    if not isinstance(requested_format, str) or requested_format.upper() not in _FORMATS:
        raise ValueError("format must be iTT or SRT")
    format_code = requested_format.upper()
    language = arguments.get("language", "en")
    if not isinstance(language, str) or not _LANGUAGE.fullmatch(language):
        raise ValueError("language must be a language tag such as en or fr-CA")
    role = f"{_FORMATS[format_code]}?captionFormat={format_code}.{language}"

    source, modifier, sequence = _project(arguments)
    srv = _common.tools.server_module()
    existing = sum(captions.caption_track(cue.role)[1] == language.lower()
                   for cue in captions.timeline_cues(sequence, modifier.resources))
    if existing:
        raise ValueError(
            f"This project already has {plural(existing, 'caption')} in {language!r}. "
            "Adding more would stack two sets on the same words; start from the file without them."
        )
    fmt = modifier.formats.get(sequence.get("format"), {}).get("element")
    frame = frame_duration_from_attr(fmt.get("frameDuration") if fmt is not None else None)
    cache = {}
    ids = {node.get("id") for node in modifier.root.iter() if node.get("id")}
    count = style_number = 0
    skipped = []
    for child in sequence.find("spine"):
        host = _active_story_item(child)
        if host.tag not in {"asset-clip", "clip", "audio", "video", "ref-clip", "sync-clip", "mc-clip"}:
            continue
        if child.get("enabled") == "0" or host.get("enabled") == "0":
            continue
        asset = modifier.resources.get(host.get("ref"), {})
        name = host.get("name") or asset.get("name") or host.tag
        conformed = any(node.get("scaleEnabled") != "0" for node in host.findall("conform-rate"))
        if not asset.get("src") or host.find("timeMap") is not None or conformed:
            skipped.append((name, "no direct source clock for captions"))
            continue
        media = srv._validate_media_src(asset["src"], project_media=True)
        srv._enforce_read_roots(str(_transcript_json_path(media)), "Transcript cache")
        if media not in cache:
            cache[media] = _transcript_for(media)
        data = cache[media]
        if not data or not data.get("words"):
            skipped.append((name, "no cached transcript words"))
            continue

        in_point = captions.item_start(host, asset) - parse_seconds(asset.get("start"))
        try:
            cues = captions.group_words(
                data["words"], in_point, captions.item_duration(host, modifier.resources), frame,
            )
        except ValueError as exc:
            # A half-second clip in a long cut must not cost every other clip its captions.
            skipped.append((name, str(exc)))
            continue
        for cue in cues:
            style_number += 1
            while f"caption-style-{style_number}" in ids:
                style_number += 1
            captions.insert_caption(host, cue, role, f"caption-style-{style_number}", frame, asset=asset)
            count += 1

    notes = "\n\n## Skipped Clips\n" + srv._markdown_table(["Clip", "Reason"], skipped) if skipped else ""
    if not count:
        return _common.text_result(
            "No cached transcript words could be placed on the spine clips. "
            "Run transcript transcribe_media to cache the source transcripts first." + notes
        )
    default = source.with_name(f"{source.stem}_captions{source.suffix}")
    output = _publish(source, arguments.get("output_path"), default,
                      lambda path: modifier.save(str(path)))
    return _common.text_result(f"Wrote {plural(count, 'caption')} to {output}" + notes)


async def handle_captions_to_srt(arguments: dict) -> list:
    """Write the project's captions as a zero-based SRT."""
    source, modifier, sequence = _project(arguments)
    language = arguments.get("language")
    if language is not None and not isinstance(language, str):
        raise ValueError("language must be a language tag such as en or fr-CA")
    kind = arguments.get("format")
    if kind is not None and not isinstance(kind, str):
        raise ValueError("format must be a caption format on the timeline, such as iTT or SRT")

    def listed(tracks) -> str:
        return ", ".join(f"{_FORMATS.get(code.upper(), code)} {tag}".strip() for code, tag in sorted(tracks))

    cues = captions.timeline_cues(sequence, modifier.resources)
    present = {captions.caption_track(cue.role) for cue in cues} - {("", "")}
    chosen = {track for track in present
              if (language is None or track[1] == language.lower())
              and (kind is None or track[0] == kind.lower())}
    if len(chosen) > 1:
        raise ValueError(
            f"The timeline has more than one set of captions ({listed(chosen)}). "
            "Pass language, format or both to choose one."
        )
    # A caption with no role belongs to the only set there is, when nothing was asked for.
    asked = language is not None or kind is not None
    cues = [cue for cue in cues
            if (track := captions.caption_track(cue.role)) in chosen or (track == ("", "") and not asked)]
    if not cues:
        wanted = f" for that choice; it has {listed(present)}" if present else ""
        return _common.text_result(f"No captions found on the timeline{wanted}.")
    srt = segments_to_srt([{"start": cue.start, "end": cue.end, "text": cue.text} for cue in cues])
    output = _publish(source, arguments.get("output_path"), source.with_suffix(".srt"),
                      lambda path: path.write_text(srt, encoding="utf-8"))
    return _common.text_result(f"Wrote {plural(len(cues), 'caption')} to {output}")
