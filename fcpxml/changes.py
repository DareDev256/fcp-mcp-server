"""What changed between two versions of a cut, one fixed sentence per change.

``compare(path_a, path_b)`` answers with the ``fcp-changes/1`` document that
other programs read; ``render`` turns that document into Markdown. The older
``fcpxml.diff`` (``diff_timelines``, ``watch_pull``) keeps its own output.

This module reads the XML itself and keeps every time a ``Fraction``: the
timeline model floors to whole frames, which is right for a player and wrong
for telling a one-frame trim from none.

How clips are matched, strongest evidence first: the same media at the same
in-point and length; the same media in the same place on its lane, sharing an
in-point, an out-point or some frames; the same name in the same place.
``matched_by`` says which: ``id`` (the media carries the same Final Cut uid),
``source+in`` (the same file, overlapping frames) or ``name``. A change with
nothing to match (added, removed, transitions, format) carries ``name``, the
last rule tried.

What "moved" means: on the main storyline, the clip changed its place in the
order. A connected clip moved when its place against the clip it hangs from
changed and its place on the timeline changed too. Everything else that ends
up at another time only slid, and is counted in the summary, not listed; so
``shifted_only`` is false on every change that is listed.

A gap is an item like a clip: it can be added, removed or change length.

Nothing that differs is passed over in silence. What this module does not
judge (effects, keyframes, multicam angles, captions, ...) is compared as a
whole and named in ``not_compared`` when it differs. Bookkeeping that is not
part of a cut is ignored: resource ids and their order, the FCPXML version,
modification dates, security bookmarks, project ids, the library's location,
import options, the written ``offset`` of a main-storyline item (its order and
the lengths before it place it, as in the parser) and the written ``duration``
of the sequence (the items' lengths add up to it; a speed change can leave the
written one stale). ``duration`` in the document is the added-up one.

Idea credit: reporting a cut's changes as an editor would say them, with the
clips that only slid kept apart, is an idea seen in Cutline. No code from it
was read or used.
"""

from __future__ import annotations

import hashlib
import re
import xml.etree.ElementTree as ET
from bisect import bisect_left
from collections import Counter, defaultdict
from decimal import Decimal, InvalidOperation
from fractions import Fraction
from pathlib import Path
from typing import Callable, Optional

from .journal import file_hash
from .media_intel import media_src_to_path
from .models import Timecode
from .parser import _MAX_FILE_SIZE_BYTES, original_media_rep
from .rational import fcp_frame_rate_name, format_exact_seconds, parse_seconds, rational_fps
from .safe_xml import safe_parse
from .words import plural

SCHEMA = "fcp-changes/1"

KINDS = (
    "added", "removed", "moved", "trimmed", "replaced", "retimed", "adjusted",
    "enabled", "disabled", "title_changed", "marker_added", "marker_removed",
    "marker_moved", "transition_added", "transition_removed",
    "transition_changed", "format",
)

_MARKERS = ("marker", "chapter-marker")
_STORYLINES = ("spine", "storyline")
_CLIP_TAGS = ("asset-clip", "clip", "video", "audio", "title", "mc-clip", "sync-clip", "ref-clip", "audition", "gap")
_IGNORED_ATTRS = {"id", "modDate", "uid"}
_PLACED_ATTRS = {"offset", "start", "duration", "name", "ref", "lane", "enabled", "modDate"}
_ATTR_DEFAULTS = {"tcFormat": "NDF", "srcEnable": "all"}
_ATTR_LABELS = {
    "audioRole": "roles", "videoRole": "roles", "role": "roles",
    "audioStart": "split audio edits", "audioDuration": "split audio edits",
    "srcEnable": "picture-only or sound-only use",
    "format": "clip format", "tcFormat": "timecode display",
}
_CHILD_LABELS = {
    "keyword": "keywords", "rating": "ratings", "note": "notes", "metadata": "metadata",
    "filter-video": "colour and effect settings", "filter-video-mask": "colour and effect settings",
    "filter-audio": "colour and effect settings", "adjust-colorConform": "colour conform",
    "mc-source": "multicam angles", "caption": "captions", "conform-rate": "frame rate conform",
    "audio-channel-source": "audio channel settings", "audio-role-source": "audio channel settings",
    "sync-source": "audio channel settings", "adjust-crop": "crop", "adjust-conform": "spatial conform",
    "adjust-transform": "rotation, anchor and other transform settings", "adjust-blend": "blend mode",
    "adjust-volume": "other volume settings", "text": "title styling", "text-style-def": "title styling",
    "param": "title and generator settings", "timeMap": "speed map settings",
}
_UNORDERED = {"keyword", "rating", "caption", "mc-source", "marker", "chapter-marker"}
_TIME = re.compile(r"-?\d+(?:\.\d+)?(?:/\d+)?s\Z")


# -- small readers -------------------------------------------------------------

def _seconds(value: Optional[str], default: Fraction = Fraction(0)) -> Fraction:
    if value is None:
        return default
    try:
        return parse_seconds(value)
    except (ValueError, ZeroDivisionError):
        return default


def _number(text: str) -> str:
    """"-6.0" -> "-6": one spelling per value; anything unreadable as written."""
    try:
        value = Decimal(text)
    except InvalidOperation:
        return text
    if not value.is_finite():
        return text
    return format(value.normalize(), "f") if value else "0"


def _numbers(text: str, pair: bool = False) -> str:
    parts = [_number(p) for p in text.split()]
    if pair and len(parts) == 1:
        parts *= 2
    return " ".join(parts)


def _decibels(text: str) -> str:
    bare = text.strip()
    if bare.lower().endswith("db"):
        bare = bare[:-2].strip()
    return _number(bare) + "dB"


def _style_names(elem: ET.Element) -> dict:
    """A title's style ids are only names inside it: number them instead."""
    return {d.get("id"): f"style {i}" for i, d in enumerate(elem.findall("text-style-def"))}


def _digest(value) -> str:
    return hashlib.sha256(repr(value).encode("utf-8")).hexdigest()


# -- the document --------------------------------------------------------------

class _Resources:
    """Resources by id, and content digests that do not depend on ids."""

    def __init__(self, root: ET.Element):
        holder = root.find("resources")
        self.by_id = {e.get("id"): e for e in (holder if holder is not None else []) if e.get("id")}
        self._digests: dict[str, str] = {}
        self._open: set[str] = set()
        self.used: set[str] = set()

    def digest(self, ref: str) -> str:
        """The content of a resource, everything it refers to included."""
        if ref in self._digests:
            return self._digests[ref]
        if ref in self._open or ref not in self.by_id:
            return ref
        self._open.add(ref)
        value = _digest(self.canon(self.by_id[ref]))
        self._open.discard(ref)
        self._digests[ref] = value
        return value

    def canon(self, elem: ET.Element, styles: Optional[dict] = None):
        """An element as plain data: attribute order, spelling of a time, ids
        and white space do not count; everything else does."""
        if elem.find("text-style-def") is not None:
            styles = _style_names(elem)
        attrs = []
        for name, value in elem.attrib.items():
            if name in ("id", "modDate"):
                continue
            if name == "ref" and elem.tag == "text-style" and styles:
                value = styles.get(value, value)
            elif name in ("ref", "format", "effectID") and value in self.by_id:
                value = "resource " + self.digest(value)
            elif _TIME.match(value):
                value = str(_seconds(value))
            attrs.append((name, value))
        children = [self.canon(c, styles) for c in elem if c.tag != "bookmark"]
        return (elem.tag, sorted(attrs), (elem.text or "") if elem.tag == "text-style" else (elem.text or "").strip(),
                children)

    def reach(self, elem: ET.Element) -> None:
        """Note every resource *elem* uses, directly or through another."""
        stack = [elem]
        while stack:
            for node in stack.pop().iter():
                for name in ("ref", "format"):
                    ref = node.get(name)
                    if ref in self.by_id and ref not in self.used:
                        self.used.add(ref)
                        stack.append(self.by_id[ref])

    def source(self, asset: ET.Element) -> str:
        rep = original_media_rep(asset)
        src = asset.get("src") or (rep.get("src", "") if rep is not None else "")
        return media_src_to_path(src)


class _Item:
    """One thing that takes time on a lane: a clip, a title, a compound, a gap."""

    __slots__ = (
        "kind", "name", "lane", "at", "length", "start", "origin", "src_in", "src_out", "speed", "smooth",
        "source", "key", "uid", "enabled", "props", "text", "rest", "host", "offset", "track", "pos",
        "markers", "index", "shows", "slack", "mapped",
    )

    @property
    def file_in(self) -> Fraction:
        return self.src_in - self.origin

    @property
    def file_out(self) -> Fraction:
        return self.src_out - self.origin

    def strong(self):
        return (self.kind, self.key, self.name, self.text, self.file_in, self.file_out, self.length)

    def full(self):
        return (*self.strong(), self.enabled, tuple(sorted(self.props.items())), self.speed,
                tuple(sorted(self.rest.items())))


class _Track:
    """The main storyline, or one connected storyline."""

    def __init__(self, lane: int, host: Optional[_Item] = None, offset: Fraction = Fraction(0),
                 at: Fraction = Fraction(0)):
        self.lane, self.host, self.offset, self.at = lane, host, offset, at
        self.items: list[_Item] = []
        self.transitions: list[_Transition] = []


class _Transition:
    __slots__ = ("name", "length", "lead", "cut", "left", "right", "lane", "rest", "index")


class _Marker:
    __slots__ = ("name", "start", "length", "at", "host", "rest", "index")

    @property
    def file_start(self) -> Fraction:
        return self.start - (self.host.origin if self.host else 0)


class _Cut:
    """One file's cut, flattened."""

    def __init__(self, path: str):
        self.path = path
        target = Path(path)
        target = target / "Info.fcpxml" if target.is_dir() else target
        if target.stat().st_size > _MAX_FILE_SIZE_BYTES:
            raise ValueError(f"{Path(path).name} is too large to compare")
        root = safe_parse(str(target)).getroot()
        self.res = _Resources(root)
        project = next((p for event in root.findall(".//library/event") for p in event.findall("project")
                        if p.find("sequence") is not None), None)
        if project is None:
            project = next((p for p in root.findall(".//project") if p.find("sequence") is not None), None)
        if project is None:
            raise ValueError(f"{Path(path).name} has no timeline to compare")
        self.name = project.get("name", "Untitled")
        sequence = project.find("sequence")
        self._read_format(sequence)

        self.items: list[_Item] = []
        self.tracks: list[_Track] = []
        self.markers: list[_Marker] = []
        self.extras: dict[str, list] = defaultdict(list)
        self._keys: set[str] = set()
        spine = sequence.find("spine")
        main = _Track(0)
        self.tracks.append(main)
        self._read_track(spine if spine is not None else ET.Element("spine"), main)
        self.length = sum((i.length for i in main.items), Fraction(0))
        for child in sequence:
            if child.tag in _MARKERS:
                self._read_marker(child, None)
        self._index()
        self._read_the_rest(root, project, sequence, spine)
        self.sidecars = self._read_sidecars(Path(path))

    # -- header

    def _read_format(self, sequence: ET.Element) -> None:
        fmt = self.res.by_id.get(sequence.get("format", ""))
        fmt = fmt if fmt is not None else ET.Element("format")
        self.frame = _seconds(fmt.get("frameDuration"), Fraction(1, 24)) or Fraction(1, 24)
        rate = rational_fps(1 / self.frame)
        rate_text = str(rate.numerator) if rate.denominator == 1 else f"{float(rate):.3f}".rstrip("0").rstrip(".")
        known = {"width", "height", "frameDuration", "id", "name"}
        others = sorted((k, v) for k, v in fmt.attrib.items() if k not in known)
        self.format = {
            "size": f"{fmt.get('width', '?')}x{fmt.get('height', '?')}",
            "frame rate": f"{rate_text} fps",
            "colour space": fmt.get("colorSpace", "not stated"),
            "start timecode": format_exact_seconds(_seconds(sequence.get("tcStart"))),
            "timecode display": sequence.get("tcFormat", "NDF"),
            "audio layout": sequence.get("audioLayout", "not stated"),
            "audio rate": sequence.get("audioRate", "not stated"),
        }
        self.format_rest = _digest([o for o in others if o[0] != "colorSpace"])
        # FFVideoFormat1080p24 and "" say the same thing twice; the numbers above decide.

    # -- items

    def _read_track(self, elem: ET.Element, track: _Track) -> None:
        running = Fraction(0)
        previous: Optional[_Item] = None
        raw_cut: Optional[Fraction] = None
        pending: list[_Transition] = []
        for child in elem:
            if child.tag == "transition":
                item = self._read_transition(child, track, previous, running, raw_cut)
                track.transitions.append(item)
                pending.append(item)
                continue
            if track.lane and child.tag == "caption":
                self.extras["captions"].append(_digest(self.res.canon(child)))
                continue
            if child.tag in _MARKERS or child.get("duration") is None and child.tag not in _CLIP_TAGS:
                self.extras["other storyline contents"].append(_digest(self.res.canon(child)))
                continue
            local = running if not track.lane else _seconds(child.get("offset"), running)
            item = self._read_item(child, track.lane, track.at + local, track.host, track.offset + local, track)
            item.slack = local - running  # a storyline item written away from the end of the one before it
            for t in pending:
                t.right = item
            pending = []
            previous = item
            running = local + item.length
            raw_cut = _seconds(child.get("offset")) + item.length if child.get("offset") is not None else None

    def _read_item(self, elem: ET.Element, lane: int, at: Fraction, host: Optional[_Item],
                   offset: Fraction, track: Optional[_Track]) -> _Item:
        item = _Item()
        item.rest = {}
        labels: dict[str, list] = defaultdict(list)
        if elem.tag == "audition" and len(elem):
            labels["audition alternates"] = [self.res.canon(c) for c in elem[1:]]
            elem = elem[0]  # the pick; Final Cut writes it first
        item.lane, item.at, item.host, item.offset, item.track = lane, at, host, offset, track
        item.markers, item.index, item.pos = [], 0, 0
        item.text, item.slack = None, Fraction(0)
        resource = self._describe_media(elem, item, labels)

        default_start = item.origin if elem.tag in ("asset-clip", "video", "audio") else Fraction(0)
        item.start = _seconds(elem.get("start"), default_start)
        item.length = _seconds(elem.get("duration"), self._resource_length(resource))
        item.name = elem.get("name") or (resource.get("name") if resource is not None else "") or (
            "Gap" if elem.tag == "gap" else "Untitled")
        item.enabled = elem.get("enabled", "1") != "0"
        if item.kind == "gap":
            item.src_in, item.src_out = item.start, item.start + item.length
            item.speed, item.smooth, item.mapped = Fraction(1), False, False
        else:
            self._read_speed(elem, item, labels)
        self._read_settings(elem, item, labels)

        if track is not None:
            item.pos = len(track.items)
            track.items.append(item)
        self.items.append(item)
        self._read_children(elem, item, labels)
        for label, found in labels.items():
            found = [f for f in found if f]
            if found:
                item.rest[label] = _digest(found)
        return item

    def _describe_media(self, elem: ET.Element, item: _Item, labels: dict) -> Optional[ET.Element]:
        """What the item plays: its kind, media path, matching key and clock."""
        item.source, item.uid, item.origin, item.key, item.shows = "", "", Fraction(0), "", ""
        if elem.tag == "gap":
            item.kind = "gap"
            return None
        item.kind = "title" if elem.tag == "title" else "clip"
        resource = self.res.by_id.get(elem.get("ref", ""))
        if resource is None and elem.tag not in ("title", "gap"):
            for inner in elem.iter():
                if inner is not elem and inner.get("lane") is None and inner.get("ref") in self.res.by_id \
                        and self.res.by_id[inner.get("ref")].tag == "asset":
                    resource = self.res.by_id[inner.get("ref")]
                    break
        if resource is None:
            item.key = "unknown " + elem.get("ref", "")
            return None
        if resource.tag == "asset":
            item.uid = resource.get("uid", "")
            item.source = self.res.source(resource)
            item.key = "file " + (item.source or resource.get("name", ""))
            item.shows = Path(item.source).name or resource.get("name", "")
            if elem.tag != "sync-clip":
                item.origin = _seconds(resource.get("start"))
            labels["media details"].append(self.res.canon(resource))
        else:
            identity = resource.get("uid") or resource.get("name", "")
            if resource.tag == "effect":
                item.kind = "title"
                labels["title template details"].append(self.res.canon(resource))
            else:
                item.uid = resource.get("uid", "")
                nested = resource.find("multicam") is not None
                labels["multicam contents" if nested else "compound clip contents"].append(self.res.canon(resource))
            item.key = f"{resource.tag} {identity}"
            item.shows = resource.get("name", "") or identity
        return resource

    def _resource_length(self, resource: Optional[ET.Element]) -> Fraction:
        if resource is None:
            return Fraction(0)
        if resource.get("duration") is not None:
            return _seconds(resource.get("duration"))
        inner = resource.find("sequence")
        return _seconds(inner.get("duration")) if inner is not None else Fraction(0)

    def _read_speed(self, elem: ET.Element, item: _Item, labels: dict) -> None:
        """``speed`` is a ratio, or the tuple of a varying map's points; the
        source range is what the item plays, on its asset's clock."""
        start, end = item.start, item.start + item.length
        item.speed, item.smooth = Fraction(1), False
        item.src_in, item.src_out = start, end
        node = elem.find("timeMap")
        item.mapped = node is not None
        if node is None:
            return
        points = sorted((_seconds(p.get("time")), _seconds(p.get("value"))) for p in node.findall("timept"))
        labels["timeMap"].append(sorted(node.attrib.items()))
        labels["speed point settings"].append([sorted((k, v) for k, v in p.attrib.items() if k not in ("time", "value"))
                                               for p in node.findall("timept")])
        slopes = [(v1 - v0) / (t1 - t0) for (t0, v0), (t1, v1) in zip(points, points[1:]) if t1 > t0]
        if not slopes:
            item.speed = tuple(points)
            return
        item.smooth = any(p.get("interp", "smooth2") != "linear" for p in node.findall("timept")) and len(points) > 2
        constant = len(set(slopes)) == 1
        covered = points[0][0] <= start and end <= points[-1][0]
        if constant:
            item.speed = slopes[0]
            if covered:
                a, b = (points[0][1] + (t - points[0][0]) * slopes[0] for t in (start, end))
            else:
                # A map written from 0 for a clip that starts later on its
                # media's clock (change_speed does): the in-point is the clip's.
                a, b = start, start + item.length * slopes[0]
            item.src_in, item.src_out = min(a, b), max(a, b)
            return
        item.speed = tuple((t, v, p.get("interp", "smooth2")) for (t, v), p in zip(
            points, sorted(node.findall("timept"), key=lambda p: _seconds(p.get("time")))))
        lo, hi = max(start, points[0][0]), min(end, points[-1][0])
        if hi > lo:
            values = [v for t, v in points if lo <= t <= hi]
            for (t0, v0), (t1, v1) in zip(points, points[1:]):
                values += [v0 + (v1 - v0) * (t - t0) / (t1 - t0) for t in (lo, hi) if t0 <= t <= t1 and t1 > t0]
            item.src_in, item.src_out = min(values), max(values)

    def _read_settings(self, elem: ET.Element, item: _Item, labels: dict) -> None:
        """The five settings that are compared by value; the rest of each
        element is kept for not_compared."""
        item.props = {"volume": "0dB", "scale": "1 1", "position": "0 0", "opacity": "1"}
        compared = {
            "adjust-volume": (("volume", "amount", _decibels),),
            "adjust-transform": (("scale", "scale", lambda t: _numbers(t, pair=True)),
                                 ("position", "position", lambda t: _numbers(t, pair=True))),
            "adjust-blend": (("opacity", "amount", _numbers),),
        }
        for child in elem:
            if child.tag not in compared:
                continue
            off = child.get("enabled", "1") == "0"
            taken = set()
            for prop, attr, read in compared[child.tag]:
                if not off and child.get(attr) is not None:
                    item.props[prop] = read(child.get(attr))
                    taken.add(attr)
            rest = [(k, _numbers(v)) for k, v in sorted(child.attrib.items()) if k not in taken]
            rest = [r for r in rest if r not in (("enabled", "1"), ("mode", "0"), ("rotation", "0"), ("anchor", "0 0"))]
            if rest:
                labels[child.tag].append(rest)
            for param in child:
                self._keep(param, child.tag, labels)

    def _keep(self, elem: ET.Element, label: str, labels: dict) -> None:
        """File one uncompared element under its label; anything animated is
        filed under keyframes instead."""
        moving = any(n.tag in ("keyframeAnimation", "fadeIn", "fadeOut") for n in elem.iter())
        labels["keyframes and fades" if moving else label].append(self.res.canon(elem))

    def _read_children(self, elem: ET.Element, item: _Item, labels: dict) -> None:
        for name, value in sorted(elem.attrib.items()):
            if name in _PLACED_ATTRS or _ATTR_DEFAULTS.get(name) == value:
                continue
            if name == "format" and value in self.res.by_id:
                value = self.res.digest(value)
            elif _TIME.match(value):
                value = str(_seconds(value))
            labels[_ATTR_LABELS.get(name, f"clip setting {name}")].append((name, value))
        styles = _style_names(elem)
        for child in elem:
            if child.tag in ("adjust-volume", "adjust-transform", "adjust-blend", "timeMap"):
                continue
            if child.tag in _MARKERS:
                self._read_marker(child, item)
            elif child.tag in _STORYLINES and (child.get("lane") is not None or child.tag == "storyline"):
                offset = _seconds(child.get("offset"))
                track = _Track(int(child.get("lane", "1")), item, offset, item.at + offset - item.start)
                self.tracks.append(track)
                self._read_track(child, track)
                rest = [(k, v) for k, v in sorted(child.attrib.items()) if k not in ("lane", "offset")]
                if rest:
                    labels["connected storyline settings"].append(rest)
            elif child.get("lane") is not None and child.tag != "caption":
                offset = _seconds(child.get("offset"))
                self._read_item(child, int(child.get("lane")), item.at + offset - item.start, item, offset, None)
            elif child.tag == "text":
                item.text = "\n".join(filter(None, (item.text, "".join(child.itertext()).strip())))
                labels["text"].append((sorted(child.attrib.items()), [self.res.canon(s, styles)[1] for s in child]))
            elif child.tag == "conform-rate":
                if not self._own_rate(child):
                    labels[child.tag].append(self.res.canon(child))
            elif child.tag in _CHILD_LABELS:
                self._keep(child, child.tag, labels)
            elif child.tag.startswith("adjust-") or child.tag in ("analysis-marker", "object-tracker",
                                                                 "hidden-clip-marker", "reserved"):
                self._keep(child, child.tag.replace("adjust-", "").replace("-", " ") + " settings", labels)
            else:
                labels["nested clip contents"].append(self.res.canon(child))
        for tag in _UNORDERED & set(labels):
            labels[tag].sort(key=repr)

    def _own_rate(self, conform: ET.Element) -> bool:
        """A conform to the timeline's own rate changes nothing."""
        plain = {"scaleEnabled": "1", "srcFrameRate": fcp_frame_rate_name(1 / self.frame)}
        return all(plain.get(k) == v for k, v in conform.attrib.items())

    def _read_marker(self, elem: ET.Element, host: Optional[_Item]) -> None:
        m = _Marker()
        m.name, m.host = elem.get("value", ""), host
        m.start = _seconds(elem.get("start"))
        m.length = _seconds(elem.get("duration"), self.frame)
        m.at = m.start if host is None else host.at + m.start - host.start
        m.index = host.index if host else 0
        m.rest = _digest((elem.tag, m.length, sorted(
            (k, str(_seconds(v)) if _TIME.match(v) else v)
            for k, v in elem.attrib.items() if k not in ("value", "start", "duration"))))
        self.markers.append(m)
        if host is not None:
            host.markers.append(m)

    def _read_transition(self, elem, track, previous, running, raw_cut) -> _Transition:
        t = _Transition()
        t.name = elem.get("name") or "Transition"
        t.length = _seconds(elem.get("duration"), Fraction(1))
        t.left, t.right, t.lane = previous, None, track.lane
        t.cut = track.at + running
        t.lead = t.length / 2
        if track.lane:
            raw_cut = running
        if raw_cut is not None and elem.get("offset") is not None:
            before = raw_cut - _seconds(elem.get("offset"))
            if 0 <= before <= t.length:
                t.lead = before
        t.rest = _digest([self.res.canon(c) for c in elem])
        return t

    # -- the whole document

    def _index(self) -> None:
        lanes: dict[int, list[_Item]] = defaultdict(list)
        for item in self.items:
            lanes[item.lane].append(item)
        for lane, items in lanes.items():
            if lane:  # connected clips play by time, whatever order the file lists them in
                items.sort(key=lambda i: (i.at, repr(i.strong())))
            for n, item in enumerate(items):
                item.index = n
        self.lanes = lanes
        for m in self.markers:
            m.index = m.host.index if m.host else 0
        for track in self.tracks:
            for t in track.transitions:
                t.index = t.right.index if t.right else t.left.index + 1 if t.left else 0

    def _read_the_rest(self, root, project, sequence, spine) -> None:
        known = {"format", "duration", "tcStart", "tcFormat", "audioLayout", "audioRate", "id", "modDate"}
        self.extras["timeline settings"] = [
            *sorted((k, v) for k, v in sequence.attrib.items() if k not in known),
            *(self.res.canon(c) for c in sequence if c is not spine and c.tag not in _MARKERS),
            *sorted((k, v) for k, v in project.attrib.items() if k not in _IGNORED_ATTRS | {"name"}),
            *(self.res.canon(c) for c in project if c is not sequence),
        ]

        def outside(elem: ET.Element):
            if elem is project:
                return "the compared timeline"
            attrs = [(k, v) for k, v in sorted(elem.attrib.items()) if k not in _IGNORED_ATTRS | {"location", "version"}]
            if elem.tag in ("fcpxml", "library", "event"):
                return (elem.tag, attrs, [outside(c) for c in elem if c.tag not in ("resources", "import-options")])
            return self.res.canon(elem)

        self.extras["events, library clips and other projects"] = [outside(root)]
        for elem in root:
            if elem.tag != "resources":
                self.res.reach(elem)
        self.extras["media that no clip uses"] = sorted(
            self.res.digest(ref) for ref in self.res.by_id if ref not in self.res.used
            and self.res.by_id[ref].tag != "format")

    @staticmethod
    def _read_sidecars(path: Path) -> list:
        if not path.is_dir():
            return []
        return sorted((str(p.relative_to(path)), file_hash(str(p))) for p in path.rglob("*")
                      if p.is_file() and p.name not in ("Info.fcpxml", ".DS_Store"))

    # -- output helpers

    def header(self) -> dict:
        return {"path": self.path, "sha256": file_hash(self.path), "name": self.name,
                "duration": format_exact_seconds(self.length)}

    def identity(self) -> str:
        """Orders two cuts the same way whichever is given first."""
        return _digest((
            [(i.lane, i.at, i.full()) for lane in sorted(self.lanes) for i in self.lanes[lane]],
            sorted((m.at, m.name, m.start, m.rest) for m in self.markers),
            sorted((t.lane, t.cut, t.name, t.length, t.lead, t.rest) for k in self.tracks for t in k.transitions),
            sorted(self.format.items())))


# -- matching ------------------------------------------------------------------

def _in_order(pairs: list, first: Callable, second: Callable, weight: Callable) -> set:
    """The ids of the pairs that keep their order: the most pairs, then the
    most screen time (longest increasing subsequence, weighted)."""
    pairs = sorted(pairs, key=first)
    ranks = sorted(second(p) for p in pairs)
    best: list = [None] * (len(ranks) + 1)  # Fenwick tree of (count, weight, node)
    for p in pairs:
        rank = bisect_left(ranks, second(p))
        top, i = (0, Fraction(0), None), rank
        while i > 0:
            if best[i] is not None and best[i][:2] > top[:2]:
                top = best[i]
            i -= i & -i
        mine = (top[0] + 1, top[1] + weight(p), (p, top[2]))
        i = rank + 1
        while i <= len(ranks):
            if best[i] is None or mine[:2] > best[i][:2]:
                best[i] = mine
            i += i & -i
    top, i = (0, Fraction(0), None), len(ranks)
    while i > 0:
        if best[i] is not None and best[i][:2] > top[:2]:
            top = best[i]
        i -= i & -i
    kept, node = set(), top[2]
    while node is not None:
        kept.add(id(node[0]))
        node = node[1]
    return kept


def _same_media(a: _Item, b: _Item) -> bool:
    return a.kind == b.kind and (a.key == b.key or bool(a.uid) and a.uid == b.uid)


def _overlap(a: _Item, b: _Item) -> Fraction:
    return min(a.file_out, b.file_out) - max(a.file_in, b.file_in)


class _Pairs:
    """Which item of one cut is which item of the other."""

    def __init__(self, a: _Cut, b: _Cut):
        self.a, self.b = a, b
        self.other: dict[int, _Item] = {}
        self.pairs: list[tuple[_Item, _Item]] = []
        self.free_a = [i for lane in sorted(a.lanes) for i in a.lanes[lane] if i.kind != "gap"]
        self.free_b = [i for lane in sorted(b.lanes) for i in b.lanes[lane] if i.kind != "gap"]

        # The same clip, untouched or nearly: only where the counts agree, so
        # one of two identical clips going missing is settled by its neighbours.
        self._take(lambda i: (i.lane, i.full()), settled=True)
        self._take(lambda i: (i.lane, i.strong()), settled=True)
        self._find_slots()
        self._take(lambda i: (self._slot(i), i.full()))
        self._take(lambda i: (self._slot(i), i.strong()))
        self._take(lambda i: (i.lane, i.full()))
        self._take(lambda i: (i.lane, i.strong()))
        self._find_slots()
        self._take(lambda i: (self._perch(i), i.kind, i.key, i.file_in, i.length))
        self._best(self._alike, here=True)
        self._take(lambda i: i.strong())
        self._best(self._alike, here=False)
        self._find_slots()
        self._take(lambda i: (self._perch(i), i.name))
        self._best(self._renamed_media, here=True)
        self._gaps()

    def _join(self, x: _Item, y: _Item) -> None:
        self.pairs.append((x, y))
        self.other[id(x)], self.other[id(y)] = y, x

    def _sweep(self) -> None:
        self.free_a = [i for i in self.free_a if id(i) not in self.other]
        self.free_b = [i for i in self.free_b if id(i) not in self.other]

    def _take(self, key: Callable, settled: bool = False) -> None:
        sides = (defaultdict(list), defaultdict(list))
        for side, items in zip(sides, (self.free_a, self.free_b)):
            for item in items:
                side[key(item)].append(item)
        for k, mine in sides[0].items():
            theirs = sides[1].get(k, []) if k[0] is not None else []
            if settled and len(mine) != len(theirs):
                continue
            for x, y in zip(mine, theirs):
                self._join(x, y)
        self._sweep()

    def _find_slots(self) -> None:
        """A slot is the space between two clips that kept their order."""
        self.anchors: dict[tuple[int, int], list[int]] = defaultdict(list)
        by_lane = defaultdict(list)
        for p in self.pairs:
            if p[0].lane == p[1].lane:
                by_lane[p[0].lane].append(p)
        for lane, pairs in by_lane.items():
            kept = _in_order(pairs, lambda p: p[0].index, lambda p: p[1].index, lambda p: p[0].length)
            for side in (0, 1):
                self.anchors[side, lane] = sorted(p[side].index for p in pairs if id(p) in kept)
        self._side = {id(i): 0 for i in self.a.items} | {id(i): 1 for i in self.b.items}

    def _slot(self, item: _Item) -> tuple[int, int]:
        return item.lane, bisect_left(self.anchors[self._side[id(item)], item.lane], item.index)

    def _perch(self, item: _Item) -> Optional[tuple]:
        """Where a connected clip hangs on a host that was itself recognised:
        a title still at the same spot of the same clip is that title, however
        far the clip went and whatever the title now says."""
        host = item.host
        if host is None or id(host) not in self.other:
            return None
        mine = host if self._side[id(item)] == 0 else self.other[id(host)]
        return item.lane, id(mine), item.offset - host.start if host.kind == "gap" else item.offset - host.origin

    def _best(self, score: Callable, here: bool) -> None:
        """Join the best-scoring free pairs first."""
        found = []
        groups = defaultdict(list)
        for n, y in enumerate(self.free_b):
            groups[self._slot(y) if here else 0].append((n, y))
        for m, x in enumerate(self.free_a):
            for n, y in groups.get(self._slot(x) if here else 0, ()):
                s = score(x, y, here)
                if s is not None:
                    found.append((s, -m, -n, x, y))
        for _, _, _, x, y in sorted(found, key=lambda f: f[:3], reverse=True):
            if id(x) not in self.other and id(y) not in self.other:
                self._join(x, y)
        self._sweep()

    @staticmethod
    def _alike(x: _Item, y: _Item, here: bool):
        if not _same_media(x, y):
            return None
        same_lane = x.lane == y.lane
        if x.kind == "title":
            told = bool(x.text) and x.text == y.text
            placed = x.file_in == y.file_in and x.length == y.length
            if not (told and x.name == y.name or here and (told or x.name == y.name or placed)):
                return None
            return (same_lane, told, placed, x.name == y.name, x.length == y.length, Fraction(0))
        shared = _overlap(x, y)
        same_in, same_out = x.file_in == y.file_in, x.file_out == y.file_out
        if shared <= 0 and not (here and x.length == y.length and x.name == y.name):
            return None
        if not here and not (same_in or same_out or 2 * shared >= min(x.file_out - x.file_in, y.file_out - y.file_in)):
            return None
        return (same_lane, same_in, same_out, shared > 0, x.name == y.name, shared)

    @staticmethod
    def _renamed_media(x: _Item, y: _Item, here: bool):
        if x.name != y.name or _same_media(x, y):
            return None
        return (x.length == y.length, x.file_in == y.file_in, x.kind == y.kind)

    def _gaps(self) -> None:
        self._find_slots()
        slots = (defaultdict(list), defaultdict(list))
        for side, cut in zip(slots, (self.a, self.b)):
            for lane in sorted(cut.lanes):
                for item in cut.lanes[lane]:
                    if item.kind == "gap":
                        side[self._slot(item)].append(item)
        for slot, mine in slots[0].items():
            theirs = slots[1].get(slot, [])
            for x in mine:
                y = next((y for y in theirs if y.length == x.length and id(y) not in self.other), None)
                if y is not None:
                    self._join(x, y)
            rest = ([i for i in side if id(i) not in self.other] for side in (mine, theirs))
            for x, y in zip(*rest):
                self._join(x, y)

    # -- moved or slid

    def moved(self) -> set:
        """The ids of the pairs that were moved, not only carried along."""
        out = set()
        main, stories = [], defaultdict(list)
        for p in self.pairs:
            x, y = p
            if x.kind == "gap":
                continue
            if x.lane != y.lane:
                out.add(id(p))
            elif x.lane == 0:
                main.append(p)
            elif x.track is not None and y.track is not None:
                stories[id(x.track), id(y.track)].append(p)
            elif not self._carried(x, y):
                out.add(id(p))
        kept = _in_order(main, lambda p: p[0].index, lambda p: p[1].index, lambda p: p[0].length)
        out |= {id(p) for p in main if id(p) not in kept}

        taken: set = set()
        for (ta, tb), pairs in sorted(stories.items(), key=lambda kv: -len(kv[1])):
            if ta in taken or tb in taken:  # one storyline split in two: judge each clip alone
                out |= {id(p) for p in pairs if not self._carried(*p)}
                continue
            taken |= {ta, tb}
            kept = _in_order(pairs, lambda p: p[0].pos, lambda p: p[1].pos, lambda p: p[0].length)
            out |= {id(p) for p in pairs if p[0].at != p[1].at and (id(p) not in kept or p[0].slack != p[1].slack)}
            first = min((p for p in pairs if id(p) in kept), key=lambda p: p[0].pos)
            if not self._track_carried(first[0].track, first[1].track) and first[0].at != first[1].at:
                out.add(id(first))  # the storyline moved as one; its other clips came with it
        return out

    def _carried(self, x: _Item, y: _Item) -> bool:
        return self._place_kept(x.host, x.offset, x.at, y.host, y.offset, y.at)

    def _track_carried(self, x: _Track, y: _Track) -> bool:
        return self._place_kept(x.host, x.offset, x.at, y.host, y.offset, y.at)

    def _place_kept(self, hx, ox, ax, hy, oy, ay) -> bool:
        """True when the place on the timeline is the same, or when the change
        is the host's: the same spot on the host's clock, or the same step."""
        if ax == ay:
            return True
        if hx is None or hy is None:
            return False
        if ox - hx.origin == oy - hy.origin and hx.kind == hy.kind and (
                self.other.get(id(hx)) is hy or hx.kind != "gap" and _same_media(hx, hy)):
            return True
        for h in (hx, hy):
            o = self.other.get(id(h))
            if o is not None:
                step = o.at - h.at if h is hx else h.at - o.at
                if step == ay - ax:
                    return True
        return False


def _match_markers(pairs: _Pairs) -> tuple[list, list, list]:
    """(pairs as (a, b, moved), left in a, left in b)."""
    other = pairs.other
    left = list(pairs.a.markers), list(pairs.b.markers)
    joined: list = []

    def host_of(m, side):
        if m.host is None:
            return "timeline"
        if side == 0:
            return id(m.host) if id(m.host) in other else None
        mate = other.get(id(m.host))
        return id(mate) if mate is not None else None

    def place(m, side):
        return m.host and (m.host.key, m.file_start)

    def take(key, moved):
        nonlocal left
        sides = [defaultdict(list), defaultdict(list)]
        for n in (0, 1):
            for m in sorted(left[n], key=lambda m: (m.at, m.name, m.rest)):
                k = key(m, n)
                if None not in k:
                    sides[n][k].append(m)
        used = set()
        for k, mine in sides[0].items():
            for x, y in zip(mine, sides[1].get(k, [])):
                shifted = moved and not (x.at == y.at or _marker_carried(x, y, other))
                joined.append((x, y, shifted))
                used |= {id(x), id(y)}
        left = tuple([m for m in side if id(m) not in used] for side in left)

    take(lambda m, s: (host_of(m, s), m.name, m.start, m.rest), False)
    take(lambda m, s: (host_of(m, s), m.name, m.start), False)
    take(lambda m, s: (place(m, s), m.name), False)
    take(lambda m, s: (m.name, m.at), False)
    take(lambda m, s: (host_of(m, s), m.name), True)
    take(lambda m, s: (m.name or None,), True)
    return joined, left[0], left[1]


def _marker_carried(x: _Marker, y: _Marker, other: dict) -> bool:
    if x.host is None or y.host is None or other.get(id(x.host)) is not y.host:
        return False
    return x.at - x.host.at == y.at - y.host.at


def _match_transitions(pairs: _Pairs) -> tuple[list, list, list]:
    other = pairs.other
    left = ([t for k in pairs.a.tracks for t in k.transitions], [t for k in pairs.b.tracks for t in k.transitions])
    joined: list = []

    def edge(item, side):
        if item is None:
            return "edge"
        if side == 0:
            return id(item) if id(item) in other else None
        mate = other.get(id(item))
        return id(mate) if mate is not None else None

    def take(key):
        nonlocal left
        theirs = defaultdict(list)
        for t in left[1]:
            k = key(t, 1)
            if None not in k:
                theirs[k].append(t)
        used = set()
        for t in left[0]:
            k = key(t, 0)
            if None not in k and theirs[k]:
                mate = theirs[k].pop(0)
                joined.append((t, mate))
                used |= {id(t), id(mate)}
        left = tuple([t for t in side if id(t) not in used] for side in left)

    take(lambda t, s: (t.lane, edge(t.left, s), edge(t.right, s)))
    take(lambda t, s: (t.lane, edge(t.left, s) if t.left else None))
    take(lambda t, s: (t.lane, edge(t.right, s) if t.right else None))
    return joined, left[0], left[1]


# -- judging -------------------------------------------------------------------

class _Change:
    """One change before it is worded: *a* and *b* are items, markers or
    transitions, or None."""

    __slots__ = ("kind", "a", "b", "edge", "matched_by", "facts")

    def __init__(self, kind, a, b, edge=None, matched_by="name", **facts):
        self.kind, self.a, self.b, self.edge, self.matched_by, self.facts = kind, a, b, edge, matched_by, facts

    _FLIP = {"added": "removed", "removed": "added", "enabled": "disabled", "disabled": "enabled",
             "marker_added": "marker_removed", "marker_removed": "marker_added",
             "transition_added": "transition_removed", "transition_removed": "transition_added"}

    def flipped(self) -> "_Change":
        facts = {k: (v[1], v[0]) if isinstance(v, tuple) else
                 [{"name": p["name"], "before": p["after"], "after": p["before"]} for p in v] if isinstance(v, list) else v
                 for k, v in self.facts.items()}
        return _Change(self._FLIP.get(self.kind, self.kind), self.b, self.a, self.edge, self.matched_by, **facts)

    _RANK = {"removed": "added", "disabled": "enabled", "marker_removed": "marker_added",
             "transition_removed": "transition_added"}

    def rank(self):
        """An order that does not depend on which cut came first."""
        ends = [e for e in (self.a, self.b) if e is not None]
        return (min((_at(e) for e in ends), default=Fraction(-1)), min((_lane(e) for e in ends), default=0),
                KINDS.index(self._RANK.get(self.kind, self.kind)), min((e.name for e in ends), default=""),
                min((e.length for e in ends), default=Fraction(0)))


def _at(e) -> Fraction:
    return e.cut - e.lead if isinstance(e, _Transition) else e.at


def _lane(e) -> int:
    if isinstance(e, _Marker):
        return e.host.lane if e.host else 0
    return e.lane


def _matched_by(x: _Item, y: _Item) -> str:
    if x.uid and x.uid == y.uid:
        return "id"
    if x.source and x.source == y.source and _overlap(x, y) > 0:
        return "source+in"
    return "name"


def _trim_edge(x: _Item, y: _Item, frame: Fraction) -> Optional[str]:
    if x.kind == "gap":
        return "end" if x.length != y.length else None
    if not _same_media(x, y):
        if x.length == y.length:
            return None
        start, end = x.file_in != y.file_in, x.file_out != y.file_out
        return "both" if start and end else "start" if start else "end"
    slack = Fraction(0)
    if x.speed != y.speed:
        # A retimed length is rounded to a frame, so the source range it
        # plays may end up to a frame's worth of source away.
        fastest = max([abs(s) for s in (x.speed, y.speed) if isinstance(s, Fraction)] + [Fraction(1)])
        slack = frame * fastest
    start = abs(x.file_in - y.file_in) > slack
    end = abs(x.file_out - y.file_out) > slack
    if not start and not end and x.speed == y.speed and x.length != y.length:
        end = True
    return "both" if start and end else "start" if start else "end" if end else None


def _find_changes(a: _Cut, b: _Cut) -> tuple[list[_Change], list[str], int]:
    pairs = _Pairs(a, b)
    moved = pairs.moved()
    changes: list[_Change] = []
    unjudged: dict[str, set] = defaultdict(set)
    slid = 0

    for p in pairs.pairs:
        x, y = p
        by = _matched_by(x, y)
        same = _same_media(x, y)

        def add(kind, edge=None, **facts):
            changes.append(_Change(kind, x, y, edge, by, **facts))

        if id(p) in moved:
            add("moved")
        elif x.at != y.at and x.kind != "gap":
            slid += 1
        if not same:
            add("replaced")
        elif x.source != y.source:
            add("replaced")  # the same media by its uid, now at another path
        curved = x.speed != y.speed and (x.smooth or y.smooth)
        if curved:
            unjudged["trims on clips with a smooth speed curve"].add(min(x.name, y.name))
        elif edge := _trim_edge(x, y, a.frame):
            add("trimmed", edge)
        if x.speed != y.speed:
            add("retimed")
        props = [{"name": n, "before": x.props[n], "after": y.props[n]}
                 for n in ("volume", "scale", "position", "opacity") if x.props[n] != y.props[n]]
        if props:
            add("adjusted", properties=props)
        if x.enabled != y.enabled:
            add("enabled" if y.enabled else "disabled")
        if (x.text or "") != (y.text or ""):
            add("title_changed", text=(x.text or "", y.text or ""), what="text")
        elif x.name != y.name:
            add("title_changed", text=(x.name, y.name), what="name")
        for label in set(x.rest) | set(y.rest):
            if x.rest.get(label) != y.rest.get(label) and not (label == "media details" and (
                    not same or x.source != y.source)) and not (
                    label == "timeMap" and x.mapped != y.mapped) and not (
                    label == "speed point settings" and x.speed != y.speed):
                unjudged[_CHILD_LABELS.get(label, label)].add(min(x.name, y.name))

    markers, gone, new = _match_markers(pairs)
    for x, y, shifted in markers:
        if shifted:
            changes.append(_Change("marker_moved", x, y, text=(x.name, y.name)))
        if x.rest != y.rest:
            unjudged["marker notes, types and lengths"].add(x.name)
    for side, kind, items in ((gone, "removed", a.items), (new, "added", b.items)):
        with_clip = Counter(id(m.host) for m in side if m.host and id(m.host) not in pairs.other)
        for m in side:
            if id(m.host) not in with_clip:
                ends = (m, None) if kind == "removed" else (None, m)
                changes.append(_Change(f"marker_{kind}", *ends, text=tuple(e and e.name for e in ends)))
        for item in items:
            if id(item) not in pairs.other:
                ends = (item, None) if kind == "removed" else (None, item)
                changes.append(_Change(kind, *ends, markers=with_clip[id(item)]))

    transitions, gone, new = _match_transitions(pairs)
    for x, y in transitions:
        if (x.name, x.length, x.lead) != (y.name, y.length, y.lead):
            changes.append(_Change("transition_changed", x, y))
        if x.rest != y.rest:
            unjudged["transition settings"].add(min(x.name, y.name))
    changes += [_Change("transition_removed", t, None) for t in gone]
    changes += [_Change("transition_added", None, t) for t in new]

    if a.format != b.format:
        changes.append(_Change("format", None, None, formats=(a.format, b.format)))

    whole = [label for label in sorted(set(a.extras) | set(b.extras)) if a.extras.get(label, []) != b.extras.get(label, [])]
    if a.format_rest != b.format_rest:
        whole.append("other format settings")
    if a.name != b.name:
        whole.append("project name")
    if a.sidecars != b.sidecars:
        whole.append("other files in the bundle")
    return changes, sorted(whole + [f"{label} ({_names(names)})" for label, names in unjudged.items()]), slid


def _names(names: set) -> str:
    listed = sorted(_plain(n) for n in names)
    more = f" and {len(listed) - 3} more" if len(listed) > 3 else ""
    return ", ".join(listed[:3]) + more


# -- wording -------------------------------------------------------------------

def _plain(text: str) -> str:
    return " ".join(str(text).split())


def _q(name: str) -> str:
    return f'"{_plain(name)}"'


def _clock(seconds: Fraction, frame: Fraction) -> str:
    frames = abs(seconds) // frame
    sign = "-" if seconds < 0 else ""
    return sign + Timecode(frames=int(frames), frame_rate=1 / frame).to_smpte()


def _where(lane: int) -> str:
    return f"lane {lane}" if lane else "the main storyline"


def _percent(speed) -> str:
    if not isinstance(speed, Fraction):
        return "a varying speed"
    value = f"{float(speed * 100):.2f}".rstrip("0").rstrip(".")
    return f"{value}%"


class _Words:
    """The one sentence for each kind of change."""

    def __init__(self, a: _Cut, b: _Cut):
        self.a, self.b = a, b

    def two(self, x: Fraction, y: Fraction) -> tuple[str, str]:
        """Both as timecode; exact seconds when timecode cannot tell them apart."""
        shown = _clock(x, self.a.frame), _clock(y, self.b.frame)
        return shown if shown[0] != shown[1] or x == y else (format_exact_seconds(x), format_exact_seconds(y))

    def one(self, c: _Change, value: Callable) -> str:
        return _clock(value(c.b if c.b is not None else c.a), (self.b if c.b is not None else self.a).frame)

    def say(self, c: _Change) -> str:
        return getattr(self, "_" + c.kind)(c)

    def _came_or_went(self, c: _Change, verb: str) -> str:
        e = c.b or c.a
        extra = f", with {plural(c.facts['markers'], 'marker')}" if c.facts.get("markers") else ""
        return (f"{_q(e.name)} was {verb} {_where(e.lane)} at {self.one(c, _at)}, "
                f"length {self.one(c, lambda i: i.length)}{extra}.")

    def _added(self, c):
        return self._came_or_went(c, "added on")

    def _removed(self, c):
        return self._came_or_went(c, "removed from")

    def _moved(self, c):
        x, y = c.a, c.b
        if x.lane != y.lane:
            t0, t1 = _clock(x.at, self.a.frame), _clock(y.at, self.b.frame)
            return f"{_q(y.name)} moved from {_where(x.lane)} at {t0} to {_where(y.lane)} at {t1}."
        if x.at == y.at:
            return (f"{_q(y.name)} moved on {_where(y.lane)} from place {x.index + 1} to place {y.index + 1}, "
                    f"still at {_clock(y.at, self.b.frame)}.")
        t0, t1 = self.two(x.at, y.at)
        return f"{_q(y.name)} moved on {_where(y.lane)} from {t0} to {t1}."

    def _trimmed(self, c):
        x, y = c.a, c.b
        if x.length == y.length and x.speed == y.speed:
            t0, t1 = self.two(x.src_in, y.src_in)
            return f"{_q(y.name)} was slipped: same length, source in-point {t0} to {t1}."
        t0, t1 = self.two(x.length, y.length)
        edge = {"start": "the start", "end": "the end", "both": "both ends"}[c.edge]
        return f"{_q(y.name)} was trimmed at {edge}, length {t0} to {t1}."

    def _replaced(self, c):
        x, y = c.a, c.b
        was, now = x.shows or "nothing", y.shows or "nothing"
        if was == now:
            was, now = x.source or x.key, y.source or y.key
        return f"{_q(y.name)} has new media: {_plain(now)} instead of {_plain(was)}."

    def _retimed(self, c):
        x, y = c.a, c.b
        was, now = _percent(x.speed), _percent(y.speed)
        t0, t1 = self.two(x.length, y.length)
        if was == now:
            how = "has a different speed curve" if not isinstance(y.speed, Fraction) else f"changed speed slightly, still about {now}"
        else:
            how = f"changed speed from {was} to {now}"
        return f"{_q(y.name)} {how}, length {t0} to {t1}."

    def _adjusted(self, c):
        said = ", ".join(f"{p['name']} {p['before']} to {p['after']}" for p in c.facts["properties"])
        return f"{_q(c.b.name)} was adjusted: {said}."

    def _enabled(self, c):
        return f"{_q(c.b.name)} was turned on."

    def _disabled(self, c):
        return f"{_q(c.b.name)} was turned off."

    def _title_changed(self, c):
        was, now = c.facts["text"]
        if c.facts["what"] == "name":
            return f"{_q(was)} was renamed to {_q(now)}."
        return f"The text of {_q(c.b.name)} changed from {_q(was)} to {_q(now)}."

    def _marker_host(self, m: _Marker, cut: _Cut) -> str:
        return _q(m.host.name) if m.host else "the timeline"

    def _marker_added(self, c):
        return f"Marker {_q(c.b.name)} was added on {self._marker_host(c.b, self.b)} at {self.one(c, _at)}."

    def _marker_removed(self, c):
        return f"Marker {_q(c.a.name)} was removed from {self._marker_host(c.a, self.a)} at {self.one(c, _at)}."

    def _marker_moved(self, c):
        t0, t1 = self.two(c.a.at, c.b.at)
        return f"Marker {_q(c.b.name)} on {self._marker_host(c.b, self.b)} moved from {t0} to {t1}."

    @staticmethod
    def _cut_place(t: _Transition) -> str:
        if t.left is not None and t.right is not None:
            return f"between {_q(t.left.name)} and {_q(t.right.name)}"
        if t.right is not None:
            return f"at the start of {_q(t.right.name)}"
        return f"at the end of {_q(t.left.name)}" if t.left is not None else "on an empty storyline"

    def _transition_added(self, c):
        return f"{_plain(c.b.name)} was added {self._cut_place(c.b)}, length {self.one(c, lambda t: t.length)}."

    def _transition_removed(self, c):
        return f"{_plain(c.a.name)} was removed {self._cut_place(c.a)}, length {self.one(c, lambda t: t.length)}."

    def _transition_changed(self, c):
        x, y = c.a, c.b
        if (x.name, x.length) == (y.name, y.length):
            t0, t1 = self.two(x.lead, y.lead)
            return f"{_plain(y.name)} {self._cut_place(y)} was shifted on its cut: {t0} to {t1} before it."
        t0, t1 = self.two(x.length, y.length)
        return (f"The transition {self._cut_place(y)} changed from {_plain(x.name)}, length {t0}, "
                f"to {_plain(y.name)}, length {t1}.")

    def _format(self, c):
        was, now = c.facts["formats"]
        said = ", ".join(f"{k} {was[k]} to {now[k]}" for k in was if was[k] != now[k])
        return f"The timeline format changed: {said}."


def _spot(e) -> Optional[dict]:
    """The before/after object of the contract."""
    if e is None:
        return None
    if isinstance(e, _Marker):
        source_in, source = e.start, e.host.source if e.host else ""
    elif isinstance(e, _Transition):
        source_in, source = Fraction(0), ""
    else:
        source_in, source = e.src_in, e.source
    return {"at": format_exact_seconds(_at(e)), "length": format_exact_seconds(e.length),
            "source_in": format_exact_seconds(source_in), "source": source, "index": e.index}


def _write(c: _Change, words: _Words) -> dict:
    e = c.b if c.b is not None else c.a
    if e is None:
        name, lane = words.b.name, 0
    elif isinstance(e, _Marker):
        name, lane = (e.host.name if e.host else words.b.name if c.b is not None else words.a.name), _lane(e)
    elif isinstance(e, _Transition):
        name, lane = (e.left or e.right).name if (e.left or e.right) else e.name, e.lane
    else:
        name, lane = e.name, e.lane
    out = {
        "kind": c.kind, "clip": name, "lane": lane, "before": _spot(c.a), "after": _spot(c.b),
        "edge": c.edge, "shifted_only": False, "matched_by": c.matched_by, "text": words.say(c),
    }
    if "text" in c.facts:
        out["text_before"], out["text_after"] = c.facts["text"]
    if c.kind == "adjusted":
        out["properties"] = c.facts["properties"]
    if c.kind == "retimed":
        out["properties"] = [{"name": "speed", "before": _percent(c.a.speed), "after": _percent(c.b.speed)}]
    return out


_COUNTED = {
    "added": ("clip", "added"), "removed": ("clip", "removed"), "moved": ("clip", "moved"),
    "trimmed": ("clip", "trimmed"), "replaced": ("clip", "replaced"), "retimed": ("clip", "retimed"),
    "adjusted": ("clip", "adjusted"), "enabled": ("clip", "turned on"), "disabled": ("clip", "turned off"),
    "title_changed": ("title", "changed"), "marker_added": ("marker", "added"),
    "marker_removed": ("marker", "removed"), "marker_moved": ("marker", "moved"),
    "transition_added": ("transition", "added"), "transition_removed": ("transition", "removed"),
    "transition_changed": ("transition", "changed"),
}


def _summary(changes: list[_Change], not_compared: list[str], slid: int) -> str:
    left_out = f"; not compared: {', '.join(not_compared)}" if not_compared else ""
    only_slid = f"; {plural(slid, 'clip')} only slid along" if slid else ""
    if not changes:
        if not_compared:
            return f"no change found in what was compared{only_slid}{left_out}"
        return "no change: the two cuts are identical"
    gaps = Counter(c.kind for c in changes if getattr(c.b or c.a, "kind", "") == "gap")
    counts = Counter(c.kind for c in changes)
    parts = []
    for kind in KINDS:
        if kind == "format":
            parts += ["format changed"] if counts[kind] else []
            continue
        word, verb = _COUNTED[kind]
        gap = gaps[kind]
        if counts[kind] - gap:
            parts.append(f"{plural(counts[kind] - gap, word)} {verb}")
        if gap:
            parts.append(f"{plural(gap, 'gap')} {verb}")
    return f"{plural(len(changes), 'change')}: {', '.join(parts)}{only_slid}{left_out}"


# -- the two public functions --------------------------------------------------

def compare(path_a: str, path_b: str) -> dict:
    """What changed from the cut at *path_a* to the cut at *path_b*.

    Returns the ``fcp-changes/1`` document. The same two files always give the
    same document, and swapping them gives its mirror image.
    """
    a, b = _Cut(str(path_a)), _Cut(str(path_b))
    # Judged in one direction whichever way round the files came, then turned
    # round: a tie can then never be broken one way for A, B and another for B, A.
    flip = a.identity() > b.identity()
    found, not_compared, slid = _find_changes(b, a) if flip else _find_changes(a, b)
    found.sort(key=_Change.rank)
    if flip:
        found = [c.flipped() for c in found]
    words = _Words(a, b)
    changes = [_write(c, words) for c in found]
    head_a, head_b = a.header(), b.header()
    return {
        "schema": SCHEMA, "baseline": head_a, "current": head_b,
        "identical": not changes and not not_compared,
        "changes": changes, "not_compared": not_compared,
        "summary": _summary(found, not_compared, slid),
    }


_MD_SPECIAL = re.compile(r"([\\`*{}\[\]<>|#~&]|(?<![^\W_])_|_(?![^\W_]))")


def md_text(value) -> str:
    """Text from a file made safe inside Markdown, on one line."""
    return _MD_SPECIAL.sub(r"\\\1", _plain(value))


def md_code(value, cell: bool = False) -> str:
    """A path as inline code, exactly as it is: the fence is longer than any
    run of backticks inside. Only a table cell needs its bars escaped."""
    text = str(value).replace("\r", " ").replace("\n", " ")
    fence = "`" * (max((len(run) for run in re.findall(r"`+", text)), default=0) + 1)
    pad = " " if text.startswith("`") or text.endswith("`") else ""
    return fence + pad + (text.replace("|", "\\|") if cell else text) + pad + fence


def render(result: dict) -> str:
    """The document as Markdown for a person."""
    lines = ["# What changed", ""]
    for label, side in (("From", result["baseline"]), ("To", result["current"])):
        lines.append(f"- **{label}**: {md_text(side['name'])}, {md_code(side['path'])}, sha256 {side['sha256']}")
    lines += ["", f"**{md_text(result['summary'])}**", ""]
    lines += [f"- {md_text(c['text'])}" for c in result["changes"]]
    if result["not_compared"]:
        lines += ["", "Different, but not judged here:", ""]
        lines += [f"- {md_text(n)}" for n in result["not_compared"]]
    return "\n".join(lines).rstrip() + "\n"
