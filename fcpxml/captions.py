"""Turn cached source words into caption cues and read cues from a timeline."""

import re
import xml.etree.ElementTree as ET
from fractions import Fraction
from math import ceil, floor
from textwrap import wrap
from typing import NamedTuple

from .rational import format_exact_seconds, format_seconds, parse_seconds
from .transcript_pack import DEFAULT_GAP
from .writer import _active_story_item, _dtd_insert

LINE_WIDTH = 42
MAX_LINES = 2
MIN_DURATION = 1
MAX_DURATION = 6
_SENTENCE_END = re.compile(r"""[.!?…。！？]["'’”»)\]]*$""")
_INVALID_XML = re.compile(r"[^\x09\x0A\x0D\x20-\uD7FF\uE000-\uFFFD\U00010000-\U0010FFFF]")


class Cue(NamedTuple):
    start: Fraction
    end: Fraction
    text: str
    role: str = ""


def _clip_words(words: list[dict], in_point: Fraction, length: Fraction) -> list[Cue]:
    """Select the used source range and measure its words from the clip's in-point."""
    clipped = []
    for word in words:
        try:
            start = max(Fraction(0), Fraction(str(word["start"])) - in_point)
            end = min(length, Fraction(str(word["end"])) - in_point)
            text = " ".join(_INVALID_XML.sub("", word["word"]).split())
        except (KeyError, ValueError, TypeError, ZeroDivisionError):
            continue
        if not text or start >= end:
            continue
        # Very long unbroken words still respect the display width. Time each
        # chunk over its share of the original word if it needs several cues.
        lines = wrap(text, LINE_WIDTH, break_on_hyphens=False)
        parts = [" ".join(lines[i:i + MAX_LINES]) for i in range(0, len(lines), MAX_LINES)]
        if len(parts) == 1:
            parts[0] = text
        step = (end - start) / len(parts)
        clipped.extend(Cue(start + i * step, start + (i + 1) * step, part)
                       for i, part in enumerate(parts))
    return sorted(clipped, key=lambda word: word.start)


def group_words(words: list[dict], in_point: Fraction, length: Fraction,
                frame: Fraction) -> list[Cue]:
    """Wrap at words and prefer breaks after sentences or half a second of silence."""
    minimum, maximum = ceil(MIN_DURATION / frame), floor(MAX_DURATION / frame)
    limit = floor(length / frame)
    groups: list[tuple[int, int, str]] = []
    lines: list[str] = []
    text = ""
    start = end = 0
    speech_end = Fraction(0)
    pause = Fraction(str(DEFAULT_GAP))
    for word in _clip_words(words, in_point, length):
        first = floor(word.start / frame)
        last = ceil(word.end / frame)
        joined = f"{text} {word.text}" if text else word.text
        wrapped = wrap(joined, LINE_WIDTH, break_on_hyphens=False)
        preferred_break = (
            start + minimum <= first <= limit - minimum
            and (len(groups) + 2) * minimum <= limit
            and (_SENTENCE_END.search(text) or word.start - speech_end >= pause)
        )
        if lines and (last - start > maximum or len(wrapped) > MAX_LINES or preferred_break):
            groups.append((start, end, "\n".join(lines)))
            lines = []
        if not lines:
            start, end, text = first, last, word.text
            lines = wrap(text, LINE_WIDTH, break_on_hyphens=False)
            speech_end = word.end
        else:
            text, lines, end = joined, wrapped, max(last, end)
            speech_end = max(speech_end, word.end)
    if lines:
        groups.append((start, end, "\n".join(lines)))

    # Extend short cues into silence. Leave room for later cues when speech
    # runs right up to the next cut, and never overlap cues in the same clip.
    if len(groups) * minimum > limit:
        raise ValueError("The speech cannot fit in this clip with one-second captions")
    starts = []
    earliest = 0
    for i, (first, _, _) in enumerate(groups):
        latest = limit - (len(groups) - i) * minimum
        starts.append(max(earliest, min(first, latest)))
        earliest = starts[-1] + minimum

    cues = []
    for (_, last, text), start, stop in zip(groups, starts, starts[1:] + [limit]):
        end = min(stop, start + maximum, max(start + minimum, last))
        cues.append(Cue(start * frame, end * frame, text))
    return cues


def item_start(item: ET.Element, asset: dict) -> Fraction:
    return parse_seconds(item.get("start", asset.get("start")))


def insert_caption(host: ET.Element, cue: Cue, role: str, style_id: str, frame: Fraction,
                   *, asset: dict) -> None:
    position = item_start(host, asset) + cue.start
    offset = (format_seconds(position, frame) if (position / frame).denominator == 1
              else format_exact_seconds(position))
    caption = _dtd_insert(host, ET.Element(
        "caption", lane="1", role=role, name=cue.text.replace("\n", " "),
        offset=offset,
        duration=format_seconds(cue.end - cue.start, frame),
    ))
    placement = {"placement": "bottom"} if role.startswith("iTT?") else {}
    text = ET.SubElement(caption, "text", placement)
    ET.SubElement(text, "text-style", ref=style_id).text = cue.text
    definition = ET.SubElement(caption, "text-style-def", id=style_id)
    ET.SubElement(definition, "text-style")


def item_duration(item: ET.Element, resources: dict) -> Fraction:
    if item.tag == "asset-clip" and item.get("duration") is None:
        asset = resources.get(item.get("ref"), {})
        origin = parse_seconds(asset.get("start"))
        start = item_start(item, asset)
        return max(Fraction(0), parse_seconds(asset.get("duration")) - (start - origin))
    return parse_seconds(item.get("duration"))


def caption_track(role: str) -> tuple[str, str]:
    """(format, language) of a caption role: ``iTT?captionFormat=ITT.en`` is ("itt", "en").

    A role that names no format is a set of its own, under its own name; no role is ("", "")."""
    _, marker, code = role.lower().partition("captionformat=")
    kind, _, language = code.partition(".")
    return (kind, language) if marker else (role.lower(), "")


def timeline_cues(sequence: ET.Element, resources: dict) -> list[Cue]:
    """Read the enabled inline captions on the project's spine and its attached story elements."""
    cues: list[Cue] = []

    def walk(container: ET.Element, zero: Fraction, cursor: Fraction = Fraction(0)) -> None:
        serial = container.tag == "spine"
        for child in container:
            if child.tag == "transition":
                continue
            item = _active_story_item(child)
            local = parse_seconds(child.get("offset")) if child.get("offset") is not None else cursor
            position = zero + local
            length = item_duration(item, resources)
            if serial:
                cursor = local + length
            if child.get("enabled") == "0" or item.get("enabled") == "0":
                continue
            if item.tag == "caption":
                text = "\n".join(
                    line for block in item.findall("text")
                    for line in "".join(block.itertext()).strip().splitlines() if line.strip()
                )
                if text and length > 0 and position + length > 0:
                    cues.append(Cue(max(Fraction(0), position), position + length, text, item.get("role") or ""))
            elif item.tag == "spine":
                # A secondary spine starts at its anchor and runs from zero.
                walk(item, position)
            elif len(item):
                asset = resources.get(item.get("ref"), {})
                walk(item, position - item_start(item, asset))

    origin = parse_seconds(sequence.get("tcStart"))
    spine = sequence.find("spine")
    if spine is not None:
        walk(spine, -origin, origin)
    return sorted(cues, key=lambda cue: cue.start)
