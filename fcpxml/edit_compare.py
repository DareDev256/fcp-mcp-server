"""What an editor changed between a rough cut and their finished cut.

Everything is compared in SOURCE time, per media file, so blading a clip or
moving it along the timeline is not a change: only source that stopped or
started playing is. Ranges are exact ``Fraction`` seconds in FILE time (from
0, like ffmpeg and a transcript); :meth:`SourceFile.clock` puts one back on
the asset's clock for anything shown to an editor or written down.

Only clips that play one file at its own speed can be compared this way. A
retimed clip, multicam, compound, synced clip or audition is returned as
:class:`Unread`, with the source it might be playing, and that source is left
out of the comparison: "not known" must never read as "removed".

PURE: no subprocess, no file access. Which parts of a file are quiet is
passed in.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from bisect import bisect_left, bisect_right
from dataclasses import dataclass, field
from fractions import Fraction
from itertools import accumulate
from typing import Iterable, Optional

from .media_clock import smpte_label
from .media_intel import media_src_to_path
from .parser import _STILL_EXTENSIONS, original_media_rep
from .rational import frame_duration_from_attr, parse_seconds, to_frames
from .source_range import _mapped, _time_map
from .words import plural

Range = tuple[Fraction, Fraction]
ZERO = Fraction(0)
# A quiet run shorter than this is a gap between words, not a pause.
MIN_PAUSE = Fraction(1, 5)
# A removed stretch is a pause when at least this share of it is quiet; the
# rest allows a breath or a clipped word tail. Below it, something was said.
PAUSE_SHARE = Fraction(3, 4)

_UNREAD_KINDS = {
    "mc-clip": "multicam clip", "ref-clip": "compound clip",
    "sync-clip": "synchronized clip", "audition": "audition",
}
_NO_SOURCE = ("title", "caption", "live-drawing")
# What a <clip> can wrap that plays media.
_CONTENT = ("video", "audio", "asset-clip", "clip", "spine", *_UNREAD_KINDS)


# -- ranges -------------------------------------------------------------------

def merge(ranges: Iterable[Range]) -> list[Range]:
    out: list[Range] = []
    for a, b in sorted(ranges):
        if b <= a:
            continue
        if out and a <= out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], b))
        else:
            out.append((a, b))
    return out


def intersect(x: list[Range], y: list[Range]) -> list[Range]:
    """Both lists sorted and without overlaps, as :func:`merge` returns."""
    out, i, j = [], 0, 0
    while i < len(x) and j < len(y):
        a, b = max(x[i][0], y[j][0]), min(x[i][1], y[j][1])
        if b > a:
            out.append((a, b))
        if x[i][1] < y[j][1]:
            i += 1
        else:
            j += 1
    return out


def within(ranges: list[Range], r: Range) -> list[Range]:
    """The parts of ``ranges`` inside one range, found without a full walk."""
    i = max(0, bisect_left(ranges, r) - 1)
    out = []
    while i < len(ranges) and ranges[i][0] < r[1]:
        a, b = max(ranges[i][0], r[0]), min(ranges[i][1], r[1])
        if b > a:
            out.append((a, b))
        i += 1
    return out


def subtract(x: list[Range], y: list[Range]) -> list[Range]:
    out, j = [], 0
    for a, b in x:
        while j < len(y) and y[j][1] <= a:
            j += 1
        k = j
        while k < len(y) and y[k][0] < b:
            if y[k][0] > a:
                out.append((a, y[k][0]))
            a = max(a, y[k][1])
            k += 1
        if b > a:
            out.append((a, b))
    return out


def total(ranges: Iterable[Range]) -> Fraction:
    return sum((b - a for a, b in ranges), ZERO)


# -- reading a cut --------------------------------------------------------------

@dataclass
class SourceFile:
    path: str
    name: str
    origin: Fraction       # <asset start>
    duration: Fraction
    frame: Fraction        # the file's own frame, for its timecode labels
    drop: bool = False

    def clock(self, t: Fraction) -> Fraction:
        return self.origin + t

    def label(self, t: Fraction) -> str:
        return smpte_label(to_frames(self.clock(t), self.frame), 1 / self.frame, self.drop)


@dataclass(frozen=True)
class Piece:
    """One clip playing one file at its own speed. ``at`` is the running
    position on the main storyline (0 for a connected clip)."""
    file: str
    start: Fraction
    end: Fraction
    name: str
    at: Fraction = ZERO


@dataclass
class Unread:
    name: str
    reason: str
    # file -> the source it might be playing; never less than it does play.
    cover: dict[str, list[Range]] = field(default_factory=dict)


@dataclass
class Cut:
    frame: Fraction = Fraction(1, 30)
    length: Fraction = ZERO
    files: dict[str, SourceFile] = field(default_factory=dict)
    main: list[Piece] = field(default_factory=list)
    connected: list[Piece] = field(default_factory=list)
    unread: list[Unread] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    switched_off: list[str] = field(default_factory=list)
    no_source: int = 0
    split_audio: int = 0

    def left_out(self, unread: Unread) -> list[str]:
        """The files an unread clip takes out of the comparison altogether."""
        return sorted(self.files[p].name for p, ranges in unread.cover.items()
                      if total(ranges) >= self.files[p].duration - self.frame)


def _changes_speed(el: ET.Element) -> bool:
    return el.find("timeMap") is not None or any(
        r.get("scaleEnabled", "1") != "0" for r in el.findall("conform-rate"))


def _on_lane(el: ET.Element) -> bool:
    return el.get("lane") not in (None, "0")


class _Reader:
    def __init__(self, root: ET.Element):
        self.formats = {f.get("id"): f for f in root.iter("format")}
        self.assets = {a.get("id"): a for a in root.iter("asset")}
        self.media = {m.get("id"): m for m in root.iter("media")}
        self.cut = Cut()

    # -- files --

    def file_of(self, ref: Optional[str]) -> Optional[str]:
        """The path of an asset with a clock, None for a still or no asset."""
        asset = self.assets.get(ref)
        if asset is None:
            return None
        rep = original_media_rep(asset)
        src = (rep.get("src") if rep is not None else None) or asset.get("src") or ""
        path = media_src_to_path(src)
        length = parse_seconds(asset.get("duration"))
        if not path or length <= 0 or path.lower().endswith(_STILL_EXTENSIONS):
            return None
        if path not in self.cut.files:
            fmt = self.formats.get(asset.get("format"))
            rate = fmt.get("frameDuration") if fmt is not None else None
            self.cut.files[path] = SourceFile(
                path=path, name=path.replace("\\", "/").rsplit("/", 1)[-1],
                origin=parse_seconds(asset.get("start")), duration=length,
                frame=frame_duration_from_attr(rate) if rate else self.cut.frame,
            )
        return path

    def _whole(self, path: str) -> list[Range]:
        return [(ZERO, self.cut.files[path].duration)]

    def cover(self, el: ET.Element, seen: frozenset = frozenset(), own: bool = False,
              retimed: bool = False) -> dict[str, list[Range]]:
        """Every file an unread element might play, and never too little of it.
        ``own`` leaves out what is connected to it, which is read by itself.
        ``retimed``: something around it changes its speed, so the times on it
        do not say how much of its file plays."""
        out: dict[str, list[Range]] = {}

        def add(path, ranges):
            out[path] = merge(out.get(path, []) + ranges)

        ref = el.get("ref")
        inside = retimed or _changes_speed(el)
        if ref in self.media and ref not in seen:
            for path, ranges in self.cover(self.media[ref], seen | {ref}, retimed=inside).items():
                add(path, ranges)
        path = self.file_of(ref)
        if path is not None:
            add(path, self._whole(path) if retimed else self._reach(el, path))
        mine = self._content(el)[1] if own and el.tag == "clip" else []
        for child in el:
            if own and el.tag != "sync-clip" and _on_lane(child) and child not in mine:
                continue
            for path, ranges in self.cover(child, seen, retimed=inside).items():
                add(path, ranges)
        return out

    def _reach(self, el: ET.Element, path: str) -> list[Range]:
        """The source a possibly retimed clip shows; the whole file unless the
        document says enough. A time map on a timecoded file may count from
        the file's start or from its timecode, so both readings are kept."""
        info = self.cut.files[path]
        rate = el.find("conform-rate")
        points = _time_map(el)
        if points is None or (rate is not None and rate.get("scaleEnabled", "1") != "0"):
            return self._whole(path)
        start = parse_seconds(el.get("start") or f"{info.origin}s")
        end = start + parse_seconds(el.get("duration"))
        used = _mapped(points, start, end)
        # change_speed writes a map counted from the clip's head on a clip that
        # starts elsewhere: a map that misses the clip's own window says nothing.
        if used is None or (points and (points[0][0] > start or points[-1][0] < end - self.cut.frame)):
            return self._whole(path)
        readings = [(used[0] - shift, used[1] - shift) for shift in ({ZERO, info.origin} if points else {info.origin})]
        inside = [r for r in readings if r[0] >= -self.cut.frame and r[1] <= info.duration + self.cut.frame]
        return merge((max(ZERO, a), min(info.duration, b)) for a, b in inside) or self._whole(path)

    # -- clips --

    def _name(self, el: ET.Element) -> str:
        source = self.media.get(el.get("ref"))
        if source is None:
            source = self.assets.get(el.get("ref"))
        return el.get("name") or (source.get("name") if source is not None else None) or el.tag

    def _refuse(self, el: ET.Element, reason: str) -> None:
        self.cut.unread.append(Unread(self._name(el), reason, self.cover(el, own=True)))

    def clip(self, el: ET.Element, at: Optional[Fraction], shows: Optional[Range] = None) -> None:
        """One element of a storyline; ``at`` is None off the main storyline.
        ``shows`` is the part of it that plays, from its own head, when that
        can be less than its duration."""
        window = None
        if shows is not None:
            asset = self.cut.files.get(self.file_of(el.get("ref")) or "")
            begin = parse_seconds(el.get("start") or f"{asset.origin if asset else 0}s")
            window = (begin + shows[0], begin + shows[1])
        self._hanging(el, window=window)
        if el.tag in _NO_SOURCE:
            self.cut.no_source += 1
            return
        if el.get("enabled") == "0":
            self.cut.switched_off.append(self._name(el))
            return
        if el.tag in _UNREAD_KINDS:
            self._refuse(el, _UNREAD_KINDS[el.tag])
            return
        if el.tag not in ("asset-clip", "clip", "video", "audio"):
            return
        source, shift, sound = el, ZERO, []
        if el.tag == "clip":
            inner = [c for c in el if c.tag in _CONTENT and not _on_lane(c)]
            source, sound = self._content(el)
            if source is None:
                self.cut.no_source += 1
                return
            if source.tag not in ("video", "audio", "asset-clip") or any(
                    c is not source and c not in sound for c in inner):
                self._refuse(el, "clip with more than one source inside")
                return
        path = self.file_of(source.get("ref"))
        if path is None:
            self.cut.no_source += 1
            return
        nodes = [el] if source is el else [el, source, *sound]
        if any(n.find("timeMap") is not None for n in nodes):
            self._refuse(el, "speed changed")
            return
        if any(r.get("scaleEnabled", "1") != "0" for n in nodes for r in n.findall("conform-rate")):
            self._refuse(el, "frame rate converted, so it does not play at its file's speed")
            return
        info = self.cut.files[path]
        info.drop = info.drop or el.get("tcFormat") == "DF"
        start = parse_seconds(el.get("start") or (f"{info.origin}s" if source is el else "0s"))
        if source is not el:
            # The clip's window is on its own clock; its content sits on that
            # clock at `offset` and starts `start` into the asset's.
            shift = parse_seconds(source.get("start") or f"{info.origin}s") - parse_seconds(source.get("offset"))
        if el.get("audioStart") is not None or el.get("audioDuration") is not None:
            self.cut.split_audio += 1
        first = start + shift - info.origin
        last = first + parse_seconds(el.get("duration"))
        if shows is not None:
            first, last = max(first, first + shows[0]), min(last, first + shows[1])
            if last <= first:
                return
        piece = Piece(path, first, last, self._name(el), at or ZERO)
        (self.cut.connected if at is None else self.cut.main).append(piece)
        if source is not el:
            # What hangs inside the content shows only while the clip does.
            # Its sound half lines up with it, so the same window holds there.
            for half in (source, *sound):
                self._hanging(half, sound, (first + info.origin, last + info.origin))

    def _content(self, el: ET.Element) -> tuple[Optional[ET.Element], list[ET.Element]]:
        """What a <clip> wraps: its picture (or sound), and the sound half of
        that picture. The sound half is <audio> of the same media, beside the
        picture or inside it, that plays in step with it for as long as the
        clip shows. Any other <audio> is something connected."""
        inner = [c for c in el if c.tag in _CONTENT and not _on_lane(c)]
        source = next((c for c in inner if c.tag != "audio"), inner[0] if inner else None)
        path = self.file_of(source.get("ref")) if source is not None else None
        if path is None:
            return source, []
        origin, frame = self.cut.files[path].origin, self.cut.frame
        begin = parse_seconds(source.get("start") or f"{origin}s")
        on_clip = begin - parse_seconds(source.get("offset"))      # clip clock -> the asset's
        first = parse_seconds(el.get("start")) + on_clip
        last = first + parse_seconds(el.get("duration"))
        # With no start written, the picture's own clock may begin at 0 or at its timecode.
        inside = (ZERO,) if source.get("start") else (ZERO, origin)
        sound = []
        for node, shifts in ((el, (on_clip,)), (source, inside)):
            for a in node:
                if a.tag != "audio" or a is source or a.get("ref") != source.get("ref") or a.get("lane", "0")[:1] not in "0-":
                    continue
                at = parse_seconds(a.get("start") or f"{origin}s")
                step = any(abs(at - parse_seconds(a.get("offset")) - shift) < frame for shift in shifts)
                end = at + parse_seconds(a.get("duration")) if a.get("duration") else last
                if step and at < first + frame and end > last - frame:
                    sound.append(a)
        return source, sound

    def _hanging(self, el: ET.Element, sound: Iterable[ET.Element] = (), window: Optional[Range] = None) -> None:
        """Clips connected to this one: each compared off the main storyline.
        ``window`` is the part of this element's clock that shows, when it is
        inside a clip. Without one a connected clip plays in full, past the
        end of what it hangs on, as Final Cut plays it."""
        if el.tag == "sync-clip":
            return  # its lanes are its own content, covered as unread
        if el.tag == "clip":
            sound = self._content(el)[1]
        for child in el:
            if not _on_lane(child) or child in sound:
                continue
            at = parse_seconds(child.get("offset"))
            for item in child if child.tag in ("spine", "storyline") else (child,):
                if item.tag == "transition":
                    continue
                self.clip(item, None, None if window is None else (window[0] - at, window[1] - at))
                at += parse_seconds(item.get("duration"))

    def read(self, root: ET.Element) -> Cut:
        projects = list(root.iter("project"))
        sequence = next((s for p in projects for s in p.findall("sequence")), None)
        spine = sequence.find("spine") if sequence is not None else None
        if spine is None:
            raise ValueError("no project with a main storyline in this file")
        if len(projects) > 1:
            self.cut.notes.append(f"{plural(len(projects), 'project')} in the file; the first was read")
        fmt = self.formats.get(sequence.get("format"))
        self.cut.frame = frame_duration_from_attr(fmt.get("frameDuration") if fmt is not None else None)
        at = ZERO
        for el in spine:
            if el.tag == "transition":
                continue
            self.clip(el, at)
            at += parse_seconds(el.get("duration"))
        self.cut.length = at
        return self.cut


def read_cut(root: ET.Element) -> Cut:
    """The first project of an FCPXML document as pieces of source."""
    return _Reader(root).read(root)


def match_files(rough: Cut, finished: Cut) -> list[str]:
    """Give the finished cut's files the rough cut's paths, in place.

    Final Cut may copy media into its library, which changes the path. A file
    whose path is new is matched to the one rough file with the same name,
    clock and length, when there is exactly one. Returns what was matched."""
    said, renames = [], {}

    def identity(f):
        return f.name, f.origin, f.duration

    free = [f for p, f in rough.files.items() if p not in finished.files]
    new = [f for p, f in finished.files.items() if p not in rough.files]
    for f in new:
        same = [r for r in free if identity(r) == identity(f)]
        if len(same) == 1 and sum(identity(n) == identity(f) for n in new) == 1:
            renames[f.path] = same[0].path
            said.append(f"{f.name}: in a new folder in the finished cut, matched by name, timecode and length")
    if renames:
        for old, path in renames.items():
            finished.files[path] = finished.files.pop(old)
        finished.main = [_moved(p, renames) for p in finished.main]
        finished.connected = [_moved(p, renames) for p in finished.connected]
        for u in finished.unread:
            u.cover = {renames.get(p, p): r for p, r in u.cover.items()}
    return said


def _moved(piece: Piece, renames: dict[str, str]) -> Piece:
    return Piece(renames.get(piece.file, piece.file), piece.start, piece.end, piece.name, piece.at)


# -- comparing -------------------------------------------------------------------

@dataclass(frozen=True)
class Pause:
    """One quiet run and how much of it plays. ``after``/``before`` are what
    is left after the speech that ends into it and before the speech that
    follows; None where the run meets the end of a clip or nothing was cut.
    Negative when the cut goes into the speech."""
    start: Fraction
    end: Fraction
    rough: Fraction
    finished: Fraction
    change: str                      # "cut", "put back", "moved cut" or ""
    after: Optional[Fraction] = None
    before: Optional[Fraction] = None


@dataclass
class FileChange:
    file: SourceFile
    stretches: list[Range]           # the talk before pauses were cut from it
    quiet: Optional[list[Range]]     # None: no audio and no transcript
    pauses: list[Pause] = field(default_factory=list)
    trims: list[Range] = field(default_factory=list)      # pauses missing from the finished cut
    taken_out: list[Range] = field(default_factory=list)  # source with something in it
    brought_in: list[Range] = field(default_factory=list)
    lifted: list[Range] = field(default_factory=list)     # now a connected clip instead
    unknown: list[Range] = field(default_factory=list)    # might play in an unread clip
    removed: Fraction = ZERO
    restored: Fraction = ZERO
    connected_removed: Fraction = ZERO
    connected_added: Fraction = ZERO

    @property
    def edits(self) -> int:
        return sum(1 for p in self.pauses if p.change)


@dataclass(frozen=True)
class Move:
    """A block that plays elsewhere: every range of source in it, in the
    order it plays, as (file, start, end)."""
    name: str
    parts: tuple[tuple[str, Fraction, Fraction], ...]
    earlier: bool

    @property
    def length(self) -> Fraction:
        return sum((b - a for _, a, b in self.parts), ZERO)


def _by_file(pieces: list[Piece], path: str) -> list[Range]:
    return merge((p.start, p.end) for p in pieces if p.file == path)


def is_pause(r: Range, quiet: list[Range]) -> bool:
    return total(within(quiet, r)) >= PAUSE_SHARE * (r[1] - r[0])


def _stretches(rough: Cut, path: str, quiet: Optional[list[Range]]) -> list[Range]:
    """The rough cut's clips of a file, rejoined across the pauses that were
    already cut from between them: the talk as it was before that."""
    out: list[Range] = []
    previous = None
    for piece in rough.main:
        r = (piece.start, piece.end)
        joined = False
        if piece.file == path and previous is not None and previous.file == path:
            gap = (previous.end, piece.start)
            joined = gap[1] >= gap[0] and (gap[1] == gap[0] or (quiet is not None and is_pause(gap, quiet)))
        if joined:
            out[-1] = (out[-1][0], r[1])
        elif piece.file == path:
            out.append(r)
        previous = piece
    return merge(out)


def _at_least_a_frame(ranges: list[Range], frame: Fraction) -> list[Range]:
    """Less than a frame is two grids rounding, not an edit."""
    return [r for r in ranges if r[1] - r[0] >= frame]


def compare_file(rough: Cut, finished: Cut, path: str, quiet: Optional[list[Range]]) -> FileChange:
    info = rough.files.get(path) or finished.files[path]
    frame = finished.frame
    was, now = _by_file(rough.main, path), _by_file(finished.main, path)
    side_was, side_now = _by_file(rough.connected, path), _by_file(finished.connected, path)
    unknown = merge(r for cut in (rough, finished) for u in cut.unread for r in u.cover.get(path, []))
    stretches = _stretches(rough, path, quiet)
    out = FileChange(info, stretches, quiet, unknown=unknown)

    gone = subtract(subtract(was, now), unknown)
    out.lifted = _at_least_a_frame(intersect(gone, subtract(side_now, side_was)), frame)
    out.removed = total(_at_least_a_frame(subtract(gone, out.lifted), frame))
    back = _at_least_a_frame(subtract(subtract(now, was), unknown), frame)
    out.restored = total(back)
    side_unknown = merge(unknown + out.lifted + back)
    out.connected_removed = total(_at_least_a_frame(subtract(subtract(side_was, side_now), side_unknown), frame))
    out.connected_added = total(_at_least_a_frame(subtract(subtract(side_now, side_was), side_unknown), frame))

    # Judged over the rejoined talk, so a sentence is one stretch whether or
    # not the rough cut had already taken the pauses out of it.
    missing = subtract(subtract(stretches, now), merge(unknown + out.lifted))
    for r in _at_least_a_frame(missing, frame):
        this_edit = within(was, r)
        if quiet is None or not is_pause(r, quiet):
            if total(this_edit) >= frame:
                out.taken_out.append(r)
            continue
        # A pause the rough cut had already taken out must not hide speech
        # this edit removed beside it: each new piece has to be quiet itself,
        # but for less than a word.
        said = [p for p in this_edit if not is_pause(p, quiet) and p[1] - p[0] - total(within(quiet, p)) >= MIN_PAUSE]
        out.taken_out += said
        out.trims += _at_least_a_frame(subtract([r], said), frame)
    out.brought_in = [r for r in back if quiet is None or not is_pause(r, quiet)]
    if quiet is None:
        return out

    aside = merge(unknown + out.taken_out + out.lifted)
    ends = {t for s in stretches for t in s}
    for run in intersect(quiet, stretches):
        if run[1] - run[0] < MIN_PAUSE or within(aside, run):
            continue
        before, after = within(was, run), within(now, run)
        kept_was, kept_now = total(before), total(after)
        change = ""
        if kept_was - kept_now >= frame:
            change = "cut"
        elif kept_now - kept_was >= frame:
            change = "put back"
        elif total(_at_least_a_frame(subtract(before, after), frame)):
            change = "moved cut"
        lead = tail = None
        near = out.trims[max(0, bisect_left(out.trims, run) - 1):bisect_left(out.trims, (run[1], run[1]))]
        cuts_here = [t for t in near if t[1] > run[0]]
        if cuts_here:
            # The whole trims, which may run past the pause into the speech.
            # With more than one, the air by the speech is outside the first and the last.
            lead = None if run[0] in ends else cuts_here[0][0] - run[0]
            tail = None if run[1] in ends else run[1] - cuts_here[-1][1]
        out.pauses.append(Pause(*run, kept_was, kept_now, change, lead, tail))
    return out


def find_moves(rough: Cut, finished: Cut) -> list[Move]:
    """Source that plays in a different order. The least source that has to
    move to explain the new order is what is named. Source an unread clip may
    play is left out, as it is everywhere else."""
    atoms = []
    unknown: dict[str, list[Range]] = {}
    for u in rough.unread + finished.unread:
        for path, ranges in u.cover.items():
            unknown[path] = merge(unknown.get(path, []) + ranges)
    index: dict[str, list[Piece]] = {}
    for p in sorted(rough.main, key=lambda p: (p.start, p.at)):
        index.setdefault(p.file, []).append(p)
    starts = {path: [p.start for p in ps] for path, ps in index.items()}
    # The furthest end among a file's clips up to each one: where to stop looking back.
    reach = {path: list(accumulate((p.end for p in ps), max)) for path, ps in index.items()}
    for f in finished.main:
        hits = []
        i = bisect_left(starts.get(f.file, []), f.end) - 1
        while i >= 0 and reach[f.file][i] > f.start:
            hits.append(index[f.file][i])
            i -= 1
        # Split wherever a rough clip starts or stops, so each part has whole places in it.
        marks = sorted({max(f.start, r.start) for r in hits} | {min(f.end, r.end) for r in hits})
        for part in zip(marks, marks[1:]):
            for a, b in subtract([part], unknown.get(f.file, [])):
                places = sorted(r.at + a - r.start for r in hits if r.start <= a and b <= r.end)
                if places and b - a >= finished.frame:
                    atoms.append((places, Piece(f.file, a, b, f.name)))
    chain = _longest_in_order(atoms)
    used = merge((at, at + p.end - p.start) for i, at in chain.items() for p in (atoms[i][1],))
    placed: list[tuple[Fraction, Piece, bool]] = []       # in finished order: (rough place, source, stays)
    for i, (places, piece) in enumerate(atoms):
        length = piece.end - piece.start
        # Source the rough cut played as often as it is used already has no
        # place left there: it was repeated, not moved.
        at = chain.get(i, next((t for t in places if total(within(used, (t, t + length))) < finished.frame), None))
        if at is None:
            continue
        if i not in chain:
            used = merge(used + [(at, at + length)])
        placed.append((at, piece, i in chain))
    rank = {at: i for i, at in enumerate(sorted(at for at, _, _ in placed))}
    # The rough place of the next source that stayed, for each one.
    ahead: list[Optional[Fraction]] = [None] * len(placed)
    following = None
    for i in range(len(placed) - 1, -1, -1):
        ahead[i] = following
        if placed[i][2]:
            following = placed[i][0]
    moves: list[Move] = []
    last = None        # rank of the source just before, when it moved too
    for (at, piece, stays), after in zip(placed, ahead):
        if stays:
            last = None
            continue
        part = (piece.file, piece.start, piece.end)
        if last is None or rank[at] != last + 1:
            moves.append(Move(piece.name, (part,), after is not None and after < at))
        else:
            parts = moves[-1].parts
            touching = parts[-1][0] == part[0] and parts[-1][2] == part[1]
            joined = parts[:-1] + ((part[0], parts[-1][1], part[2]),) if touching else parts + (part,)
            moves[-1] = Move(moves[-1].name, joined, moves[-1].earlier)
        last = rank[at]
    return moves


def _longest_in_order(atoms: list[tuple[list[Fraction], Piece]]) -> dict[int, Fraction]:
    """The most source that plays in the rough cut's order: atom -> its place
    in the rough cut. Source used more than once there may take any of its
    places, each only once, so a cut compared with itself is all in order."""
    ends: list[Fraction] = []          # where a chain ends in the rough cut, and
    best: list[tuple] = []             # its (weight, atom, place, chain before), both rising
    for i, (places, piece) in enumerate(atoms):
        length = piece.end - piece.start
        found = []
        for at in places:
            j = bisect_right(ends, at) - 1
            before = best[j] if j >= 0 else None
            found.append((at + length, ((before[0] if before else ZERO) + length, i, at, before)))
        for end, node in found:
            j = bisect_left(ends, end)
            if (j and best[j - 1][0] >= node[0]) or (j < len(ends) and ends[j] == end and best[j][0] >= node[0]):
                continue
            k = j
            while k < len(ends) and best[k][0] <= node[0]:
                k += 1
            ends[j:k], best[j:k] = [end], [node]
    chain, node = {}, best[-1] if best else None
    while node:
        chain[node[1]] = node[2]
        node = node[3]
    return chain
