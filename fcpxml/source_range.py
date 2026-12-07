"""Clips that ask for media their asset does not hold.

A clip's ``start`` is on its asset's clock, which covers ``<asset start>`` to
``start + duration``. A range outside that has no media behind it, whatever
the file on disk looks like: ``start="999999s"`` on a 3.4 s asset passed
every other check. Judged from the document alone, on every element that
plays an ``<asset>``: spine, connected, storyline and contained clips.

Not judged, because the document does not say enough: stills and assets of
duration 0, titles, generators, ``mc-clip`` / ``ref-clip`` (their clock is a
``<media>``'s), and a time map that cannot be read.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from dataclasses import dataclass
from fractions import Fraction
from typing import Optional

from .rational import parse_seconds, rational_fps

_ASSET_TAGS = ('asset-clip', 'video', 'audio')
_CONTAINER_TAGS = ('clip', 'sync-clip')
_TIMED_TAGS = _ASSET_TAGS + _CONTAINER_TAGS + (
    'gap', 'title', 'caption', 'mc-clip', 'ref-clip', 'audition', 'live-drawing')


@dataclass(frozen=True)
class RangeFault:
    """One use of an asset that reaches outside the asset's media. Times are
    exact seconds; ``position`` is on the timeline, the rest on the asset's
    clock. ``part`` is "audio" for a split edit's audio range, else ""."""
    name: str
    asset_name: str
    position: Fraction
    used_start: Fraction
    used_end: Fraction
    asset_start: Fraction
    asset_end: Fraction
    enabled: bool = True
    part: str = ""
    one_frame: bool = False  # no more than one sequence frame outside


def _time(element: ET.Element, attr: str, default: Optional[Fraction] = None) -> Optional[Fraction]:
    text = element.get(attr)
    if text is None:
        return default
    try:
        return parse_seconds(text)
    except (ValueError, ZeroDivisionError):
        return default


def _time_map(element: ET.Element) -> Optional[list]:
    """The element's time map as sorted (local, source) points; [] without
    one; None when it cannot be read."""
    node = element.find('timeMap')
    if node is None:
        return []
    points = [(_time(p, 'time'), _time(p, 'value')) for p in node.findall('timept')]
    if len(points) < 2 or any(t is None or v is None for t, v in points):
        return None
    return sorted(points, key=lambda p: p[0])


def _mapped(points: list, a: Fraction, b: Fraction) -> Optional[tuple]:
    """The lowest and highest source time shown over local [a, b]. Reverse and
    freeze are fine; nothing is extrapolated past the map's own points. Smooth
    segments are read as straight lines between their points."""
    if not points:
        return a, b
    a, b = max(a, points[0][0]), min(b, points[-1][0])
    if b <= a:
        return None
    values = [v for t, v in points if a <= t <= b]
    for (t0, v0), (t1, v1) in zip(points, points[1:]):
        for t in (a, b):
            if t1 > t0 and t0 <= t <= t1:
                values.append(v0 + (v1 - v0) * (t - t0) / (t1 - t0))
    return min(values), max(values)


class _Walk:
    def __init__(self, resources: dict, formats: dict, frame: Fraction, still_extensions: tuple):
        self.resources, self.formats, self.frame = resources, formats, frame
        self.still_extensions = still_extensions
        self.faults: list = []

    def _conform_factor(self, element: ET.Element, inherited: Fraction) -> Fraction:
        """Source rate over sequence rate where Final Cut rescales the clip's
        time (``<conform-rate>`` not switched off); else what the host has."""
        node = element.find('conform-rate')
        if node is None:
            return inherited
        if node.get('scaleEnabled', '1') == '0':
            return Fraction(1)
        asset = self.resources.get(element.get('ref', '')) or {}
        duration = (self.formats.get(asset.get('format', '')) or {}).get('frameDuration')
        try:
            rate = 1 / parse_seconds(duration) if duration else rational_fps(node.get('srcFrameRate'))
        except (ValueError, ZeroDivisionError, TypeError):
            return inherited
        return rate * self.frame

    def _judge(self, element, position, lo, hi, factor, part=""):
        """Compare local [lo, hi] of an asset element with its asset."""
        asset = self.resources.get(element.get('ref', ''))
        if asset is None:
            return
        try:
            origin = parse_seconds(asset.get('start', '0s'))
            length = parse_seconds(asset.get('duration', '0s'))
        except (ValueError, ZeroDivisionError):
            return
        src = asset.get('src', '').split('?', 1)[0].lower()
        if length <= 0 or (asset.get('hasVideo') and src.endswith(self.still_extensions)):
            return
        points = _time_map(element)
        if points is None:
            return
        used = _mapped(points, lo, hi)
        if used is None:
            return

        def overrun(first, last, scale):
            # With a rate conform either the written or the rescaled bounds
            # will do: never stricter than both.
            return max(min(first, first * scale) - used[0], used[1] - max(last, last * scale))

        over = overrun(origin, origin + length, factor)
        # A time map on a timecoded asset may count from the file's start.
        if points and origin:
            over = min(over, overrun(Fraction(0), length, factor))
        # Under a frame over is the sequence grid rounding a sound file's
        # length up, not missing media.
        if over < self.frame:
            return
        self.faults.append(RangeFault(
            name=element.get('name') or asset.get('name') or 'Untitled',
            asset_name=asset.get('name') or element.get('ref', ''),
            position=position, used_start=used[0], used_end=used[1],
            asset_start=origin, asset_end=origin + length,
            enabled=element.get('enabled', '1') != '0', part=part,
            one_frame=over <= self.frame))

    def element(self, element, position, window=None, factor=Fraction(1)):
        """*position* is where the element's own ``offset`` falls on the
        timeline. *window* is the (lo, hi) of that same offset clock that the
        containers around it show; None when nothing trims it."""
        tag = element.tag
        if tag == 'audition':  # only the first is in the cut
            first = next(iter(element), None)
            if first is not None:
                self.element(first, position, window, factor)
            return
        offset = _time(element, 'offset', Fraction(0))
        duration = _time(element, 'duration')
        if duration is None or duration <= 0:
            return
        asset = self.resources.get(element.get('ref', '')) if tag in _ASSET_TAGS else None
        # An omitted start is read as the asset's own: never invent a fault.
        default = Fraction(0)
        if asset is not None and element.find('timeMap') is None:
            default = _time_attr(asset.get('start'))
        start = _time(element, 'start', default)
        shown = (offset, offset + duration)
        if window is not None:
            shown = (max(shown[0], window[0]), min(shown[1], window[1]))
            if shown[1] <= shown[0]:
                return
        lo, hi = start + shown[0] - offset, start + shown[1] - offset
        factor = self._conform_factor(element, factor)
        if asset is not None:
            self._judge(element, position + shown[0] - offset, lo, hi, factor)
            if window is None and element.get('srcEnable') != 'video' and (
                    element.get('audioStart') is not None or element.get('audioDuration') is not None):
                begin = _time(element, 'audioStart', start)
                length = _time(element, 'audioDuration', duration)
                self._judge(element, position, begin, begin + length, factor, part="audio")

        # What hangs off this element is written on its local clock.
        contained = None
        if tag in _CONTAINER_TAGS:
            contained = _mapped(_time_map(element) or [], lo, hi) if element.find('timeMap') is not None else (lo, hi)
        for child in element:
            anchored = child.get('lane') not in (None, '0')
            # A sync-clip's lanes are its own synced content, trimmed with it.
            trim = contained if (tag == 'sync-clip' or not anchored) else None
            at = position + _time(child, 'offset', Fraction(0)) - start
            if child.tag in ('spine', 'storyline'):
                self.storyline(child, at, trim, factor)
            elif child.tag in _TIMED_TAGS:
                self.element(child, at, trim, factor if trim is not None else Fraction(1))

    def storyline(self, spine, position, window, factor):
        """A connected or contained storyline: its items are on its own clock."""
        base = _time(spine, 'offset', Fraction(0))
        inner = None if window is None else (window[0] - base, window[1] - base)
        running = Fraction(0)
        for item in spine:
            if item.tag not in _TIMED_TAGS:
                continue
            local = _time(item, 'offset', running)
            self.element(item, position + local, inner, factor)
            running = local + _time(item, 'duration', Fraction(0))


def _time_attr(text: Optional[str]) -> Fraction:
    try:
        return parse_seconds(text or '0s')
    except (ValueError, ZeroDivisionError):
        return Fraction(0)


def find_range_faults(sequence: ET.Element, resources: dict, formats: dict,
                      frame_rate: float, still_extensions: tuple) -> list:
    """Every :class:`RangeFault` in a ``<sequence>``, in document order."""
    spine = sequence.find('spine')
    if spine is None:
        return []
    walk = _Walk(resources, formats, 1 / rational_fps(frame_rate), still_extensions)
    running = Fraction(0)
    for item in spine:
        if item.tag not in _TIMED_TAGS:
            continue
        walk.element(item, running)
        running += _time(item, 'duration', Fraction(0))
    return walk.faults
