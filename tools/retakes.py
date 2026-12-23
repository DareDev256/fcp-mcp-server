"""The transcript group's cache-only retake preview and ripple edit."""

import json
from fractions import Fraction
from types import SimpleNamespace

from mcp.types import TextContent

from fcpxml import clip_edits, index
from fcpxml.media_clock import smpte_label
from fcpxml.media_intel import media_src_to_path
from fcpxml.models import TimeValue
from fcpxml.rational import frame_duration_from_attr, parse_seconds, to_frames
from fcpxml.retakes import find_retakes
from fcpxml.writer import FCPXMLModifier
from tools import _common, keyframes, media


def _cached_words(path):
    data = media._read_transcript_sidecar(media._transcript_json_path(path))
    if data is None:
        db = index.Index.open(read_only=True)
        if db is not None:
            with db:
                data = db.get_transcript(path)
    return data["words"] if data is not None else None


def _plan(modifier, clip_name, window):
    spine = modifier._get_spine()
    sequence = modifier._sequence_of(spine)
    fmt = modifier.formats.get(sequence.get("format")) if sequence is not None else None
    frame = frame_duration_from_attr(fmt["element"].get("frameDuration") if fmt else None)
    drop = sequence is not None and sequence.get("tcFormat") == "DF"
    cache = {}
    cuts = []
    ranges = {}
    clips = list(modifier._iter_spine_clips())
    names = sorted({clip.get("name", "") for _, clip in clips})
    if clip_name is not None and clip_name not in names:
        raise ValueError(f"No clip named {clip_name!r} on the primary storyline. It has: {', '.join(names[:12])}")
    for slot, clip in clips:
        name = clip.get("name", "")
        if clip_name is not None and name != clip_name:
            continue
        asset = modifier.resources.get(clip.get("ref"), {})
        path = media_src_to_path(asset.get("src", ""))
        if path and path not in cache:
            cache[path] = _cached_words(path)
        words = cache.get(path)
        if words is None:
            raise ValueError(f"{name!r} has no cached transcript. Run transcript.transcribe_media first.")
        if clip.find("timeMap") is not None:
            raise ValueError(f"{name!r} is retimed. Remove retakes before changing the clip's speed.")
        if any(node.get("scaleEnabled") != "0" for node in clip.findall("conform-rate")):
            raise ValueError(f"{name!r} does not play at its file's own speed: its frame rate is conformed to the "
                             "sequence. Its transcript times cannot place a cut.")

        clip_in = parse_seconds(clip.get("start", asset.get("start"))) - parse_seconds(asset.get("start"))
        duration = parse_seconds(clip.get("duration"))
        offset = parse_seconds(clip.get("offset"))

        def on_timeline(time):
            return smpte_label(to_frames(offset + time, frame), 1 / frame, drop)

        previous_end = Fraction(0)
        for retake in find_retakes(words, clip_in, clip_in + duration, window):
            # Report shared frames only once, as the blade would remove them.
            cut_in = max(previous_end, to_frames(retake.earlier[0].start - clip_in, frame) * frame)
            cut_out = min(duration, to_frames(retake.earlier[-1].end - clip_in, frame) * frame)
            kept_start = retake.kept[0].start - clip_in
            if cut_out > kept_start:
                cut_out = (kept_start // frame) * frame
            if cut_out <= cut_in:
                continue
            previous_end = cut_out
            ranges.setdefault(clip, []).append((TimeValue(cut_in.numerator, cut_in.denominator),
                                                TimeValue(cut_out.numerator, cut_out.denominator)))
            cuts.append({
                "clip": name, "spine_index": slot,
                "earlier_take": {"start": on_timeline(cut_in), "end": on_timeline(cut_out),
                                 "text": " ".join(word.text for word in retake.earlier)},
                "kept_take": {"start": on_timeline(kept_start),
                              "end": on_timeline(retake.kept[-1].end - clip_in),
                              "text": " ".join(word.text for word in retake.kept)},
                "similarity": retake.similarity,
            })
    return cuts, ranges


def _check_existing_edits(clip):
    if ("audioStart" in clip.attrib or "audioDuration" in clip.attrib
            or any("lane" in child.attrib for child in clip)):
        raise ValueError(f"{clip.get('name')!r} has split audio or connected clips. "
                         "Remove retakes before adding these edits.")


def _apply(modifier, ranges, split, frames):
    spine = modifier._get_spine()
    joins = []
    for clip, spans in ranges.items():
        _check_existing_edits(clip)
        before = list(spine)
        first = before.index(clip)
        modifier.cut_clip_ranges(clip, spans)
        if split:
            after = list(spine)
            end = first + len(after) - len(before) + 1
            # Each surviving piece after a removed range starts at a new join.
            # A cut at the original head joins the very first piece instead.
            if spans[0][0] > TimeValue.zero():
                first += 1
            joins.extend(after[first:end])

    if not joins:
        return
    paths, _ = clip_edits.paths(modifier.root)
    path_for = {element: path for path, element in paths.items()}
    neighbours = [el for el in spine if el.tag != "transition" and el.get("lane") is None]
    for right in joins:
        if split == "j":
            clip_edits.set_split_edit(modifier.root, path_for[right], audio_lead=frames)
        else:
            i = neighbours.index(right)
            if i == 0:
                raise ValueError("An L split needs an outgoing clip before the new join.")
            outgoing = neighbours[i - 1]
            _check_existing_edits(outgoing)
            clip_edits.set_split_edit(modifier.root, path_for[outgoing], audio_lag=frames)


async def handle_remove_retakes(arguments: dict) -> list[TextContent]:
    srv = _common.tools.server_module()
    apply = arguments.get("apply", False)
    if not isinstance(apply, bool):
        raise ValueError("apply must be a boolean")
    split = arguments.get("split")
    if split not in (None, "none", "j", "l"):
        raise ValueError("split must be 'j', 'l' or 'none'")
    split = None if split == "none" else split
    frames = arguments.get("frames", 6)
    if split and (type(frames) is not int or not 1 <= frames <= 300):
        raise ValueError("frames must be a whole number, 1..300")
    try:
        window = Fraction(str(arguments.get("window_seconds", 30)))
    except (ValueError, ZeroDivisionError):
        raise ValueError("window_seconds must be a positive number") from None
    if window <= 0:
        raise ValueError("window_seconds must be a positive number")

    filepath = srv._validate_filepath(arguments["filepath"], (".fcpxml", ".fcpxmld"))
    modifier = FCPXMLModifier(filepath)
    cuts, ranges = _plan(modifier, arguments.get("clip_name"), window)
    result = {"applied": False, "cuts": cuts}
    if apply and ranges:
        _apply(modifier, ranges, split, frames)
        output = keyframes._output_path(filepath, arguments.get("output_path"), suffix="_retakes_removed")
        keyframes._publish(SimpleNamespace(modifier=modifier), filepath, output)
        result.update(applied=True, output_path=str(output))
    return srv._text_result(json.dumps(result, ensure_ascii=False))
