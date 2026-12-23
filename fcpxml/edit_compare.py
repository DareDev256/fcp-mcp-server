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
from bisect import bisect_left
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
        for child in el:
            if own and el.tag != "sync-clip" and _on_lane(child):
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
        self._hanging(el)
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
            if not inner:
                self.cut.no_source += 1
                return
            source = next((c for c in inner if c.tag != "audio"), inner[0])
            sound = self._own_sound(el, source)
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
            self._hanging(source, sound, (first + info.origin, piece.end + info.origin))

    @staticmethod
    def _own_sound(el: ET.Element, source: ET.Element) -> list[ET.Element]:
        """The sound half of a wrapped clip: <audio> of the same media, beside
        its picture or inside it, on a lane or not. Not something connected."""
        return [a for node in (el, source) for a in node
                if a.tag == "audio" and a is not source and a.get("ref") == source.get("ref")]

    def _hanging(self, el: ET.Element, sound: Iterable[ET.Element] = (), window: Optional[Range] = None) -> None:
        """Clips connected to this one: each compared off the main storyline.
        ``window`` is the part of this element that shows, on its own clock."""
        if el.tag == "sync-clip":
            return  # its lanes are its own content, covered as unread
        if el.tag == "clip":
            content = next((c for t in (("video", "asset-clip"), ("audio",)) for c in el
                            if c.tag in t and not _on_lane(c)), None)
            sound = self._own_sound(el, content) if content is not None else ()
        for child in el:
            if not _on_lane(child) or child in sound:
                continue
            if window is not None and child.tag not in ("spine", "storyline"):
                at = parse_seconds(child.get("offset"))
                self.clip(child, None, (window[0] - at, window[1] - at))
                continue
            if child.tag in ("spine", "storyline"):
                for item in child:
                    self.clip(item, None)
            else:
                self.clip(child, None)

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
        if quiet is not None and is_pause(r, quiet):
            out.trims.append(r)
        elif total(within(was, r)) >= frame:
            out.taken_out.append(r)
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
        shared = max(within(out.trims, run), default=None, key=lambda t: t[1] - t[0])
        lead = tail = None
        if shared is not None:
            # The whole trim, which may run past the pause into the speech.
            cut_here = next(t for t in out.trims[max(0, bisect_left(out.trims, shared) - 1):]
                            if t[0] <= shared[0] and shared[1] <= t[1])
            lead = None if run[0] in ends else cut_here[0] - run[0]
            tail = None if run[1] in ends else run[1] - cut_here[1]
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
        for r in reversed(hits):
            both = (max(f.start, r.start), min(f.end, r.end))
            for a, b in subtract([both], unknown.get(f.file, [])):
                if b - a >= finished.frame:
                    atoms.append((r.at + a - r.start, Piece(f.file, a, b, f.name)))
    # Runs that already follow each other move as one.
    rank = {at: i for i, at in enumerate(sorted({at for at, _ in atoms}))}
    runs: list[list] = []
    last = None
    seen = set()
    for at, atom in atoms:
        if at in seen:
            continue  # the same source used twice has one place in the rough cut
        seen.add(at)
        if last is not None and rank[at] == last + 1:
            runs[-1][1].append(atom)
        else:
            runs.append([rank[at], [atom]])
        last = rank[at]
    weights = [sum((m.end - m.start for m in r[1]), ZERO) for r in runs]
    best: list[Fraction] = []
    link: list[Optional[int]] = []
    for i, (key, _) in enumerate(runs):
        j = max((j for j in range(i) if runs[j][0] < key), key=lambda j: best[j], default=None)
        best.append(weights[i] + (best[j] if j is not None else ZERO))
        link.append(j)
    stay = set()
    i = max(range(len(runs)), key=lambda i: best[i], default=None)
    while i is not None:
        stay.add(i)
        i = link[i]
    kept = sorted(stay)
    moves = []
    for i, (key, members) in enumerate(runs):
        if i in stay:
            continue
        follows = kept[bisect_left(kept, i):]
        earlier = bool(follows) and runs[follows[0]][0] < key
        parts: list[tuple[str, Fraction, Fraction]] = []
        for m in members:
            if parts and parts[-1][0] == m.file and parts[-1][2] == m.start:
                parts[-1] = (m.file, parts[-1][1], m.end)
            else:
                parts.append((m.file, m.start, m.end))
        moves.append(Move(members[0].name, tuple(parts), earlier))
    return moves
