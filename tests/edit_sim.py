"""Synthetic talks and a simulated editor, for learn_from_edit.

NOT a human. A talk is noise bursts gated into words over a noise floor, so
where speech truly starts and stops is known without asking any detector. The
editor works from those true edges with hidden preferences (how much air to
keep on each side, which pauses are worth cutting), plus jitter, pauses they
miss, sentences they drop and stretches they move.
"""

import math
import random
import subprocess
from array import array
from dataclasses import dataclass, field
from fractions import Fraction
from pathlib import Path

from fcpxml.edit_compare import merge, subtract

RATE = 8000
FRAME = Fraction(1, 30)


@dataclass
class Talk:
    path: Path
    length: Fraction
    speech: list            # true (start, end) of every sentence
    floor_db: int
    speech_db: int
    origin: int = 0

    @property
    def pauses(self):
        return subtract([(Fraction(0), self.length)], self.speech)


@dataclass
class Editor:
    after: float = 0.05         # seconds of air kept after speech stops
    before: float = 0.05        # and before it starts again
    shortest: float = 0.5       # pauses shorter than this are left alone
    jitter: float = 0.0         # standard deviation of every edge, seconds
    miss: float = 0.0           # share of pauses never noticed
    drops: int = 0              # sentences taken out
    moves: int = 0              # stretches moved elsewhere
    blades: int = 0             # cuts made that remove nothing
    trims: list = field(default_factory=list)


def _noise(seconds: float, seed: int, where: Path) -> array:
    raw = where / f"noise{seed}.raw"
    subprocess.run(
        ["ffmpeg", "-hide_banner", "-nostdin", "-loglevel", "error", "-y", "-f", "lavfi", "-i",
         f"anoisesrc=color=pink:seed={seed}:amplitude=1:sample_rate={RATE}:duration={seconds}",
         "-ac", "1", "-f", "s16le", str(raw)], check=True, timeout=120)
    out = array("h")
    out.frombytes(raw.read_bytes())
    raw.unlink()
    return out


def make_talk(where: Path, name: str, seed: int, sentences: int = 20, floor_db: int = -55,
              speech_db: int = -12, pauses=(0.2, 2.2), origin: int = 0) -> Talk:
    """A mono wav of ``sentences`` sentences. ``floor_db`` and ``speech_db``
    are peak levels; words vary by a few dB and fade out over 60 ms."""
    rng = random.Random(seed)
    low, high = map(math.log, pauses)
    t, words, speech = rng.uniform(0.3, 1.0), [], []
    for _ in range(sentences):
        first = t
        for _ in range(rng.randint(3, 9)):
            length = rng.uniform(0.15, 0.45)
            words.append((t, t + length, speech_db - rng.uniform(0, 7)))
            t += length + rng.uniform(0.02, 0.07)
        speech.append((Fraction(round(first * 1000), 1000), Fraction(round(words[-1][1] * 1000), 1000)))
        t = words[-1][1] + math.exp(rng.uniform(low, high))
    length = Fraction(math.ceil(t + 0.3))
    n = int(length * RATE)
    voice = _noise(float(length) + 1, seed, where)
    room = _noise(float(length) + 1, seed + 5000, where)
    peak_v, peak_r = (max(map(abs, a)) for a in (voice, room))
    gain = 32767 * 10 ** (floor_db / 20) / peak_r
    out = array("h", (int(s * gain) for s in room[:n]))
    for a, b, db in words:
        level = 32767 * 10 ** (db / 20) / peak_v * 2.2   # noise rarely reaches its own peak
        i, j = int(a * RATE), int(b * RATE)
        for k in range(i, min(j, n)):
            shape = min(1.0, (k - i) / 80, (j - k) / 480)
            out[k] = max(-32767, min(32767, int(out[k] + voice[k] * level * shape)))
    raw = where / f"{name}.raw"
    raw.write_bytes(out.tobytes())
    path = where / f"{name}.wav"
    subprocess.run(["ffmpeg", "-hide_banner", "-nostdin", "-loglevel", "error", "-y", "-f", "s16le", "-ar", str(RATE),
                    "-ac", "1", "-i", str(raw), str(path)], check=True, timeout=120)
    raw.unlink()
    return Talk(path, length, speech, floor_db, speech_db, origin)


def seconds(value: Fraction) -> str:
    value = Fraction(value)
    return f"{value.numerator}s" if value.denominator == 1 else f"{value.numerator}/{value.denominator}s"


def document(body: str, talks, name="P", frame=FRAME, extra="") -> str:
    """An FCPXML document: one asset per talk (a1, a2, ...) and this spine."""
    assets = "".join(
        f'<asset id="a{i}" name="{t.path.stem}" start="{t.origin}s" duration="{seconds(t.length)}" hasAudio="1" '
        f'format="r1" audioSources="1" audioChannels="1" audioRate="{RATE}">'
        f'<media-rep kind="original-media" src="{t.path.as_uri()}"/></asset>'
        for i, t in enumerate(talks, 1))
    return (f'<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE fcpxml>\n<fcpxml version="1.13"><resources>'
            f'<format id="r1" frameDuration="{seconds(frame)}" width="1920" height="1080"/>{assets}{extra}</resources>'
            f'<library><event name="E"><project name="{name}"><sequence format="r1" tcStart="0s"><spine>{body}'
            f'</spine></sequence></project></event></library></fcpxml>')


def clips(talk: Talk, ranges, asset="a1", at=Fraction(0)) -> str:
    """asset-clips playing ``ranges`` (file time) one after another."""
    out = []
    for a, b in ranges:
        out.append(f'<asset-clip ref="{asset}" name="{talk.path.stem}" offset="{seconds(at)}" '
                   f'start="{seconds(talk.origin + a)}" duration="{seconds(b - a)}"/>')
        at += b - a
    return "".join(out)


def write_cut(path: Path, talk: Talk, ranges) -> str:
    path.write_text(document(clips(talk, ranges), [talk], path.stem))
    return str(path)


def whole(talk: Talk):
    return [(Fraction(0), talk.length)]


def _grid(t) -> Fraction:
    return Fraction(round(Fraction(t) / FRAME)) * FRAME


def edit(talk: Talk, editor: Editor, seed: int):
    """The finished cut as (ranges in timeline order, pause trims, dropped)."""
    rng = random.Random(seed)
    trims = []
    for a, b in talk.pauses:
        if float(b - a) < editor.shortest or rng.random() < editor.miss:
            continue
        # Dead air at the head and the tail goes right to the end of the file.
        cut = (_grid(float(a) + editor.after + rng.gauss(0, editor.jitter)) if a else Fraction(0),
               _grid(float(b) - editor.before + rng.gauss(0, editor.jitter)) if b < talk.length else talk.length)
        if cut[1] - cut[0] >= FRAME:
            trims.append(cut)
    inner = range(1, len(talk.speech) - 1)
    dropped = [(_grid(talk.speech[i][0] - FRAME), _grid(talk.speech[i][1] + FRAME))
               for i in rng.sample(inner, editor.drops)]
    return arrange(talk, merge(trims + dropped), editor, rng), merge(trims), merge(dropped)


def arrange(talk: Talk, gone, editor: Editor, rng):
    kept = subtract(whole(talk), gone)
    for _ in range(editor.blades):
        i = max(range(len(kept)), key=lambda k: kept[k][1] - kept[k][0])
        a, b = kept[i]
        middle = _grid((a + b) / 2)
        kept[i:i + 1] = [(a, middle), (middle, b)]
    for _ in range(editor.moves):
        kept.insert(rng.randrange(len(kept) // 2), kept.pop(rng.randrange(len(kept) * 2 // 3, len(kept))))
    return kept
