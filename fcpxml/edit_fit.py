"""Find the silence settings that would have made an editor's own pause cuts.

The idea of searching the silence settings against a hand cut comes from
edit-twin-mcp by alyssasworld (MIT, ``src/edit_twin_mcp/learn.py``). No code
is taken from it. Two things differ on purpose: each setting is scored as
``remove_media_silence`` would really cut (same detector, same padding, same
frame rounding), and the score reported for a proposal comes from pauses that
were NOT used to choose it.

PURE: the silences measured at each level are passed in. All times are exact;
inside the search they are whole ticks of a common denominator.
"""

from __future__ import annotations

from bisect import bisect_right
from dataclasses import dataclass, field
from fractions import Fraction
from math import lcm
from typing import Optional

from .edit_compare import MIN_PAUSE, FileChange, Range, intersect, merge, subtract, total

LEVELS = tuple(range(-60, -19, 5))                       # noise_db
LENGTHS = tuple(Fraction(n, 20) for n in (3, 4, 5, 6, 7, 8, 10, 12, 14, 16, 20, 25, 30, 40))  # min_silence
PADDINGS = tuple(Fraction(n, 100) for n in (0, 2, 5, 8, 10, 12, 15, 18, 20, 25, 30, 35, 40, 50))
# Quiet runs are measured from this length up, or from the current setting
# when that is shorter; a longer minimum is a filter on the same runs, which is
# what ffmpeg's own does.
SHORTEST = Fraction(1, 10)

MIN_EDITS = 10                 # pause edits a proposal has to rest on
MIN_GAIN = Fraction(2, 100)    # less overlap gained than this is not worth a change
MIN_OVERLAP = Fraction(2, 5)   # below this the settings do not describe the editor
GOOD_OVERLAP = Fraction(3, 4)  # from here today's settings can be called a match
MIN_CUTS_APART = 3             # with fewer cuts, leaving a whole one out leaves too little to choose from
TIE = Fraction(1, 200)         # settings this close are equal: the nearest to today's wins
FOLDS = 5

KEYS = ("noise_db", "min_silence", "padding")


@dataclass(frozen=True)
class Settings:
    noise_db: Fraction
    min_silence: Fraction
    padding: Fraction

    def distance(self, other: "Settings") -> Fraction:
        return (abs(self.noise_db - other.noise_db) / 5
                + abs(self.min_silence - other.min_silence) * 10
                + abs(self.padding - other.padding) * 20)

    def with_(self, **changed) -> "Settings":
        return Settings(**{**{k: getattr(self, k) for k in KEYS}, **changed})


@dataclass(frozen=True)
class Score:
    """Seconds cut by a setting, by the editor, and by both."""
    predicted: Fraction
    real: Fraction
    both: Fraction

    @property
    def overlap(self) -> Fraction:
        union = self.predicted + self.real - self.both
        return self.both / union if union else Fraction(1)

    @property
    def precision(self) -> Fraction:
        return self.both / self.predicted if self.predicted else Fraction(0)

    @property
    def recall(self) -> Fraction:
        return self.both / self.real if self.real else Fraction(0)


def score_ranges(predicted: list[Range], real: list[Range]) -> Score:
    predicted, real = merge(predicted), merge(real)
    return Score(total(predicted), total(real), total(intersect(predicted, real)))


def speech_level(silences: dict[Fraction, list[Range]], duration: Fraction) -> Optional[Fraction]:
    """The measured level that best separates a file's quiet from its speech.

    How much of the file is quiet at each level is a histogram of its
    loudness; this is the split with the most distance between the two sides
    (Otsu's method), the middle one when several split it equally. None when
    there are not two sides: nothing quiet, or nothing but."""
    levels = sorted(silences)
    if not levels or duration <= 0:
        return None
    share = [min(Fraction(1), total(silences[level]) / duration) for level in levels]
    mass = [share[0]] + [max(Fraction(0), b - a) for a, b in zip(share, share[1:])] + [1 - share[-1]]
    centre = [levels[0]] + [(a + b) / Fraction(2) for a, b in zip(levels, levels[1:])] + [levels[-1]]
    best, ties = Fraction(0), []
    for i, level in enumerate(levels):
        low, high = sum(mass[:i + 1]), sum(mass[i + 1:])
        if low < Fraction(1, 100) or high < Fraction(1, 100):
            continue
        a = sum(m * c for m, c in zip(mass[:i + 1], centre)) / low
        b = sum(m * c for m, c in zip(mass[i + 1:], centre[i + 1:])) / high
        between = low * high * (a - b) ** 2
        if between > best:
            best, ties = between, [level]
        elif between == best and ties:
            ties.append(level)
    return Fraction(ties[(len(ties) - 1) // 2]) if ties else None


def predict(stretches: list[Range], silences: list[Range], settings: Settings, frame: Fraction) -> list[Range]:
    """The source ``remove_media_silence`` would cut from clips playing
    ``stretches``: silences long enough, held to the clip, padded on both
    sides, each edge on the frame grid counted from the clip's head."""
    out = []
    for head, tail in stretches:
        for a, b in silences:
            if b - a < settings.min_silence or b <= head or a >= tail:
                continue
            start = max(a, head) - head + settings.padding
            end = min(b, tail) - head - settings.padding
            if end > start:
                out.append((head + round(start / frame) * frame, head + round(end / frame) * frame))
    return merge(out)


@dataclass
class Sample:
    """What one file in one cut says about the editor's pauses."""
    cut: int
    change: FileChange
    silences: dict[Fraction, list[Range]]   # level -> quiet runs of SHORTEST or longer
    frame: Fraction


def _nearest(n: int, step: int) -> int:
    """``n / step`` to the nearest whole, a half to the even one: what
    ``round()`` does in remove_media_silence, which this has to match."""
    whole, rest = divmod(n, step)
    return whole + (2 * rest > step or (2 * rest == step and whole % 2))


def _borders(s: Sample, levels) -> list[Fraction]:
    """Where a file can be split so that no pause is on both sides: inside
    speech that none of ``levels`` hears as quiet and the editor did not cut,
    once between each two pauses, wider than a frame because cuts round."""
    busy = merge([r for level in levels for r in s.silences.get(level, [])] + s.change.trims)
    out: list[Fraction] = []
    last = None        # the end of the latest quiet run, once a pause has been met
    best = None        # the widest speech since that pause
    for a, b in busy:
        if last is not None and a - last > s.frame and (best is None or a - last > best[1] - best[0]):
            best = (last, a)
        if b - a >= MIN_PAUSE:
            if best is not None:
                out.append((best[0] + best[1]) / 2)
            best, last = None, b
        elif last is not None:
            last = b
    return out


def _split(samples: list[Sample], levels: list) -> tuple[list, list[list[Fraction]]]:
    """The levels to choose from and each file's borders between folds.

    A level loud enough to hear speech as quiet leaves nowhere to split, and
    one of its silences could be chosen on one side and scored on the other.
    So the loudest levels are left out of the choice until enough separate
    pauses remain. No levels when that never happens."""
    for n in range(len(levels), 0, -1):
        borders = [_borders(s, levels[:n]) for s in samples]
        if sum(len(b) + 1 for b in borders) >= MIN_EDITS:
            return levels[:n], borders
    return [], [[] for _ in samples]


class _Table:
    """Every setting's cut against the editor's, added up per fold."""

    def __init__(self, samples: list[Sample], levels, lengths, paddings, folds_by_cut: bool):
        cuts = sorted({s.cut for s in samples})
        self.folds = len(cuts) if folds_by_cut else FOLDS
        self.lengths = sorted(lengths)
        # The levels a choice may be made from, and where each file is split.
        self.levels, borders = ((list(levels), [[] for _ in samples]) if folds_by_cut
                                else _split(samples, sorted(levels)))
        self.sums: dict[tuple, list] = {}
        # One tick for every sample, or their sums could not be added.
        denominators = {p.denominator for p in paddings} | {
            t.denominator for s in samples
            for r in (s.change.stretches + s.change.trims + s.change.taken_out + s.change.unknown + s.change.lifted
                      + (s.change.quiet or []) + [q for level in levels for q in s.silences.get(level, [])])
            for t in r} | {t.denominator for b in borders for t in b} | {s.frame.denominator for s in samples} | {length.denominator for length in lengths}
        self.tick = 2 * lcm(*denominators)
        self.real = [0] * self.folds
        self.base = {(lv, p): [[0, 0] for _ in range(self.folds * (len(self.lengths) + 1))]
                     for lv in levels for p in paddings}
        block = 0
        for s, split in zip(samples, borders):
            block = self._add(s, levels, paddings, cuts.index(s.cut) if folds_by_cut else None, block, split)
        for key, cells in self.base.items():
            # cells[length bucket][fold]: a run counts for every minimum up to its length.
            width = self.folds
            running = [[0, 0] for _ in range(width)]
            for i in range(len(self.lengths), 0, -1):
                for f in range(width):
                    running[f][0] += cells[i * width + f][0]
                    running[f][1] += cells[i * width + f][1]
                self.sums[(key[0], self.lengths[i - 1], key[1])] = [tuple(c) for c in running]

    def _add(self, s: Sample, levels, paddings, cut_fold, block, split) -> int:
        tick = self.tick

        def ticks(ranges):
            return [(int(a * tick), int(b * tick)) for a, b in ranges]

        c = s.change
        aside = merge(c.taken_out + c.unknown + c.lifted)
        real = ticks(subtract(c.trims, aside))
        stretches, skip = ticks(c.stretches), ticks(aside)
        borders = [int(t * tick) for t in split]

        def fold(t):
            return cut_fold if cut_fold is not None else (block + bisect_right(borders, t)) % self.folds

        def by_fold(ranges):
            for a, b in ranges:
                while a < b:
                    i = bisect_right(borders, a)
                    stop = min(b, borders[i]) if i < len(borders) else b
                    yield fold(a), a, stop
                    a = stop

        for f, a, b in by_fold(real):
            self.real[f] += b - a
        frame = int(s.frame * tick)
        minimums = [int(length * tick) for length in self.lengths]
        for level in levels:
            quiet = ticks(s.silences.get(level, []))
            for head, tail in stretches:
                for a, b in quiet:
                    if b <= head or a >= tail:
                        continue
                    bucket = bisect_right(minimums, b - a)
                    if not bucket:
                        continue
                    for padding in paddings:
                        pad = int(padding * tick)
                        start, end = max(a, head) - head + pad, min(b, tail) - head - pad
                        if end <= start:
                            break  # paddings go up: a wider one leaves nothing either
                        cut = [(head + _nearest(start, frame) * frame, head + _nearest(end, frame) * frame)]
                        if cut[0][1] <= cut[0][0]:
                            continue
                        cells = self.base[(level, padding)]
                        for f, x, y in by_fold(subtract(cut, skip) if skip else cut):
                            cell = cells[bucket * self.folds + f]
                            cell[0] += y - x
                            cell[1] += _shared(x, y, real)
        return block + len(borders) + 1

    def score(self, key: tuple, folds) -> Score:
        predicted = sum(self.sums[key][f][0] for f in folds)
        both = sum(self.sums[key][f][1] for f in folds)
        return Score(Fraction(predicted, self.tick), Fraction(sum(self.real[f] for f in folds), self.tick),
                     Fraction(both, self.tick))

    def best(self, current: Settings, folds) -> Settings:
        scored = [(self.score(key, folds).overlap, Settings(*key)) for key in self.sums if key[0] in self.levels]
        top = max(o for o, _ in scored)
        return min((s for o, s in scored if o >= top - TIE),
                   key=lambda s: (s.distance(current), s.noise_db, s.min_silence, s.padding))


def _shared(x: int, y: int, real: list[tuple[int, int]]) -> int:
    i = bisect_right(real, (x, x))
    i = max(0, i - 1)
    n = 0
    while i < len(real) and real[i][0] < y:
        n += max(0, min(y, real[i][1]) - max(x, real[i][0]))
        i += 1
    return n


@dataclass
class Proposal:
    """``settings`` is None when nothing is proposed; ``why`` then says so.
    ``now`` and ``then`` score the current and the proposed settings on
    pauses held out of the choice; ``left_alone`` is the overlap with one
    proposed setting put back to its current value, held out the same way.
    ``fitted`` alone is scored on the pauses it was chosen from."""
    edits: int
    cuts: int
    current: Settings
    settings: Optional[Settings] = None
    why: str = ""
    more_needed: int = 0
    checked_on: str = ""
    now: Optional[Score] = None
    then: Optional[Score] = None
    fitted: Optional[Fraction] = None
    left_alone: dict[str, Fraction] = field(default_factory=dict)
    not_searched: tuple = ()       # noise levels left out so that the test is fair


def propose(samples: list[Sample], current: Settings) -> Proposal:
    """Settings for next time, or the reason there are none."""
    # An edit counts as evidence only where the audio can be cut again to test it.
    used = [s for s in samples if s.change.edits and s.silences]
    edits = sum(s.change.edits for s in used)
    if not edits and any(s.change.edits for s in samples):
        return Proposal(0, 0, current, more_needed=MIN_EDITS, why=(
            "The audio of the files you edited could not be measured here, so no setting can be tested on it."))
    cuts = len({s.cut for s in used})
    out = Proposal(edits, cuts, current)
    if not edits:
        out.why = "You changed no pauses, so there is nothing to learn about them."
        out.more_needed = MIN_EDITS
        return out
    if edits < MIN_EDITS:
        out.more_needed = MIN_EDITS - edits
        out.why = f"Too few pause edits to go on: {edits} of the {MIN_EDITS} needed, so {out.more_needed} more."
        return out
    if not any(s.change.trims for s in used):
        out.why = "You put every pause back. No setting does that: leave silence removal off for this kind of edit."
        return out
    by_cut = cuts >= MIN_CUTS_APART
    searched = sorted({*map(Fraction, LEVELS), current.noise_db})
    table = _Table(
        used, searched, {*LENGTHS, current.min_silence},
        sorted({*PADDINGS, current.padding}), by_cut)
    every = range(table.folds)
    out.not_searched = tuple(level for level in searched if level not in table.levels)
    if not table.levels:
        out.why = ("These pauses cannot be split into some to choose from and some to test on, so no score would "
                   f"be fair. Finished cuts needed: {MIN_CUTS_APART} or more.")
        return out
    chosen = table.best(current, every)
    key = (current.noise_db, current.min_silence, current.padding)
    out.now = table.score(key, every)
    choices = [table.best(current, [f for f in every if f != held]) for held in every]

    def held_out(settings: list[Settings]) -> Score:
        parts = [table.score(tuple(getattr(s, k) for k in KEYS), [held]) for held, s in enumerate(settings)]
        return Score(sum(p.predicted for p in parts), sum(p.real for p in parts), sum(p.both for p in parts))

    out.then = held_out(choices)
    out.checked_on = ("each cut in turn, with settings chosen from the others" if by_cut else
                      "each fifth of the pauses in turn, with settings chosen from the rest")
    out.fitted = table.score(tuple(getattr(chosen, k) for k in KEYS), every).overlap
    if out.then.overlap - out.now.overlap < MIN_GAIN:
        out.why = ("The settings you have already cut pauses about as you do. Nothing better was found."
                   if out.now.overlap >= GOOD_OVERLAP else
                   "The settings you have do not match your pause cuts well, but no others did better on pauses "
                   "they were not chosen from. More finished cuts may show a pattern.")
        return out
    if out.then.overlap < MIN_OVERLAP:
        out.why = ("No silence setting describes these pause cuts well: the best one matches "
                   f"{float(out.then.overlap):.0%} of them. Loudness and length are not what you cut by here.")
        return out
    out.settings = chosen
    for k in KEYS:
        if getattr(chosen, k) != getattr(current, k):
            out.left_alone[k] = held_out([c.with_(**{k: getattr(current, k)}) for c in choices]).overlap
    return out
