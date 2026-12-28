"""Line recordings of one event up by their sound.

Two cameras and two clip-on mics in one room hear the same words at the same
instant, so the offset between two files is the shift at which their sound
matches. Plain Python and ffmpeg: a core install has no numpy, and an hour of
sound against another hour takes seconds.

Two passes. The loudness curves (50 a second) are compared at every possible
shift and give a few candidates; then short stretches of the sound itself,
spread over the whole take, are matched to a quarter of a millisecond at each
candidate. The stretches VOTE. A candidate wins only when most of them name
the same offset, so a file from another day has no offset here instead of a
best guess. Their spread over the take is also the drift between the two
recorders' clocks, which is reported and never corrected.

An offset is always "seconds into A at which B starts"; negative when B was
rolling first.
"""

from __future__ import annotations

import cmath
import math
import shutil
import subprocess
import sys
from array import array
from dataclasses import dataclass
from operator import mul
from statistics import median
from typing import Optional

from fcpxml import media_input

from .words import plural

RATE = 4000                 # samples a second: speech is recognisable, an hour is 29 MB
HOP = 80                    # samples per loudness value: 50 a second
WINDOW = 16384              # samples per stretch matched: about 4 s
SEARCH = 1000               # samples either side of a candidate: 250 ms, room for an hour's drift
LONG_DRIFT = 100e-6         # and room for clocks this far apart on a longer take
SECTIONS = 7                # stretches spread over the overlap
MIN_VOTES = 3
AGREE = 0.010               # seconds: two stretches name the same offset
MIN_PEAK = 5.0              # a match stands this far over the rest of its search range
MAX_DRIFT = 300e-6          # recorder clocks differ by parts per million, not more
CANDIDATES = 6
DECODE_TIMEOUT_SECONDS = 900


class SyncError(ValueError):
    """A file whose place in the take could not be measured."""


@dataclass(frozen=True)
class Sound:
    """One file's sound: samples at RATE from the file's own zero, and loudness."""
    samples: array
    levels: list            # mean square per HOP

    @property
    def seconds(self) -> float:
        return len(self.samples) / RATE


@dataclass(frozen=True)
class Match:
    """Where B starts in A, measured in the middle of what both recorded."""
    offset: float           # seconds
    drift: float            # seconds B gains on A per second
    votes: int
    stretches: int
    overlap: float          # seconds both were recording

    @property
    def drifted(self) -> float:
        """Seconds the two clocks move apart over the whole overlap."""
        return abs(self.drift) * self.overlap


def decode(path: str, channel: Optional[int] = None) -> Sound:
    """The file's first sound track as mono, from the file's time zero.

    ``first_pts=0`` pads a track that starts after the picture, and ``async``
    fills holes, so sample n is always n / RATE seconds into the FILE.
    ``channel`` (from 1) takes one channel of a recorder with a mic on each.
    """
    if shutil.which("ffmpeg") is None:
        raise SyncError("ffmpeg is not installed, and lining recordings up reads their sound with it")
    chain = f"pan=mono|c0=c{channel - 1}," if channel else ""
    try:
        done = media_input.run(
            ["ffmpeg", "-hide_banner", "-nostdin", "-v", "error", "-i", str(path), "-map", "0:a:0",
             "-af", f"{chain}aresample={RATE}:async=1:first_pts=0,highpass=f=150",
             "-ac", "1", "-f", "s16le", "-"],
            capture_output=True, timeout=DECODE_TIMEOUT_SECONDS,
        )
    except media_input.OutsideReadRootsError as exc:
        raise SyncError(str(exc)) from exc
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise SyncError(f"its sound could not be read ({type(exc).__name__})") from exc
    if done.returncode != 0 or not done.stdout:
        lines = done.stderr.decode("utf-8", "replace").strip().splitlines()
        raise SyncError("it has no sound to line up by" if not lines or "matches no streams" in lines[0]
                        else f"its sound could not be read ({lines[-1][:160]})")
    samples = array("h")
    samples.frombytes(done.stdout[:len(done.stdout) // 2 * 2])
    if sys.byteorder == "big":
        samples.byteswap()
    return sound_of(samples)


def sound_of(samples: array) -> Sound:
    levels = []
    for at in range(0, len(samples) - HOP + 1, HOP):
        part = samples[at:at + HOP]
        levels.append(sum(map(mul, part, part)) / HOP)
    return Sound(samples, levels)


def decibels(level: float) -> float:
    return 10 * math.log10(level + 1)


def fft(x: list) -> list:
    """Radix-2 transform of a list whose length is a power of two."""
    n = len(x)
    half = n // 2
    twiddle = [cmath.exp(-2j * cmath.pi * k / n) for k in range(half)]
    span = 1
    while span < n:
        a, b = x[:half], x[half:]
        turned = twiddle if span == 1 else [t for t in twiddle[::span] for _ in range(span)]
        sums = [p + q for p, q in zip(a, b)]
        rest = [(p - q) * t for p, q, t in zip(a, b, turned)]
        x = []
        for at in range(0, half, span):
            x += sums[at:at + span]
            x += rest[at:at + span]
        span *= 2
    return x


def correlate(a: list, b: list, whiten: bool = False) -> list:
    """c[shift] = how well B, moved *shift* later, matches A. Negative shifts
    sit at the end of the list. ``whiten`` keeps the timing of every pitch and
    drops its loudness, so a room's hum cannot outvote the words."""
    n = 1
    while n < len(a) + len(b):
        n *= 2
    # Two real signals in one complex transform.
    both = fft([complex(p, q) for p, q in zip(a + [0.0] * (n - len(a)), b + [0.0] * (n - len(b)))])
    mirrored = [both[0].conjugate()] + [v.conjugate() for v in reversed(both[1:])]
    cross = [((z + m) * (z - m).conjugate()) * 0.25j for z, m in zip(both, mirrored)]
    if whiten:
        top = max(map(abs, cross)) or 1.0
        cross = [c / (abs(c) + top * 1e-9) for c in cross]
    return [v.real / n for v in fft([c.conjugate() for c in cross])]


def _curve(sound: Sound) -> list:
    """Loudness as its changes: the start of a word is sharp, a level is not."""
    db = [decibels(v) for v in sound.levels]
    if not db:
        return []
    floor = sorted(db)[len(db) // 5]
    db = [max(v, floor) for v in db]
    return [q - p for p, q in zip(db, db[1:])]


def _candidates(a: Sound, b: Sound) -> list:
    """The likeliest shifts, in loudness steps, best first."""
    one, two = _curve(a), _curve(b)
    if not one or not two:
        return []
    scores = correlate(one, two)
    n = len(scores)
    need = MIN_VOTES * WINDOW // HOP
    ranked = []
    for index, score in enumerate(scores):
        shift = index if index < len(one) else index - n
        if min(len(one), shift + len(two)) - max(0, shift) >= need:
            ranked.append((score, shift))
    ranked.sort(reverse=True)
    chosen: list = []
    for _, shift in ranked:
        if all(abs(shift - other) > 25 for other in chosen):
            chosen.append(shift)
            if len(chosen) == CANDIDATES:
                break
    return chosen


def _stretch(a: Sound, b: Sound, shift: int, low: int, high: int, search: int) -> Optional[tuple]:
    """(middle in A, offset) in samples, from the loudest stretch BOTH heard
    between *low* and *high* of A. None when nothing there stands out."""
    size = WINDOW // HOP
    starts = range(low // HOP, max(low // HOP + 1, (high - WINDOW) // HOP + 1), 25)

    def heard(at: int) -> float:
        first = sum(a.levels[at:at + size])
        second = sum(b.levels[at - shift // HOP:at - shift // HOP + size])
        return min(decibels(first / size), decibels(second / size))

    at = max(starts, key=heard) * HOP
    one, two = a.samples[at:at + WINDOW], b.samples[at - shift:at - shift + WINDOW]
    if len(one) < WINDOW or len(two) < WINDOW or not any(one) or not any(two):
        return None
    scores = correlate(list(map(float, one)), list(map(float, two)), whiten=True)
    near = scores[-search:] + scores[:search + 1]
    best = max(range(len(near)), key=near.__getitem__)
    spread = math.sqrt(sum(v * v for v in near) / len(near))
    if not spread or near[best] < MIN_PEAK * spread:
        return None
    return at + WINDOW // 2, shift + best - search


def _slope(points: list) -> float:
    slopes = [(q[1] - p[1]) / (q[0] - p[0]) for i, p in enumerate(points) for q in points[i + 1:] if q[0] != p[0]]
    slopes = [s for s in slopes if abs(s) <= MAX_DRIFT]
    return median(slopes) if slopes else 0.0


def _vote(points: list, overlap: tuple) -> Optional[tuple]:
    """The line most stretches lie on: (offset mid-overlap, drift, votes)."""
    middle = sum(overlap) / 2
    best = None
    for slope in {0.0, _slope(points)}:
        for anchor in points:
            line = [p for p in points
                    if abs(p[1] - anchor[1] - slope * (p[0] - anchor[0])) <= AGREE * RATE]
            # The drift again from those alone: a stray stretch bends the first.
            true = _slope(line)
            offset = median(p[1] + true * (middle - p[0]) for p in line)
            miss = sum(abs(p[1] - offset - true * (p[0] - middle)) for p in line)
            key = (len(line), -miss)
            if best is None or key > best[0]:
                best = (key, offset, true)
    return (best[1], best[2], best[0][0]) if best else None


def _needed(stretches: int) -> int:
    return max(MIN_VOTES, math.ceil(stretches / 2))


def match(a: Sound, b: Sound) -> Match:
    """Where B starts in A. Raises SyncError when the sound does not say."""
    shortest = MIN_VOTES * WINDOW / RATE
    if min(a.seconds, b.seconds) < shortest:
        raise SyncError(f"it needs at least {plural(math.ceil(shortest), 'second')} of shared sound to line up by")
    best = None
    for candidate in _candidates(a, b):
        shift = candidate * HOP
        low, high = max(0, shift), min(len(a.samples), shift + len(b.samples))
        count = min(SECTIONS, (high - low) // WINDOW)
        edges = [low + (high - low) * k // count for k in range(count + 1)]
        need = _needed(count)
        search = min(WINDOW // 2, max(SEARCH, round((high - low) * LONG_DRIFT / 2)))
        points: list = []
        for k in range(count):
            point = _stretch(a, b, shift, edges[k], edges[k + 1], search)
            if point:
                points.append(point)
            elif len(points) + count - k - 1 < need:
                break           # it can no longer win: a wrong file is refused in seconds
        found = _vote(points, (low, high)) if points else None
        if found and (best is None or found[2] > best.votes):
            best = Match(offset=found[0] / RATE, drift=found[1], votes=found[2], stretches=count,
                         overlap=(high - low) / RATE)
            if best.votes == count:
                break
    if best is None or best.votes < _needed(best.stretches):
        said = f"{best.votes} of {plural(best.stretches, 'stretch', 'stretches')} agreed" if best else "no stretch matched"
        raise SyncError(f"its sound does not match the other recordings ({said})")
    return best
