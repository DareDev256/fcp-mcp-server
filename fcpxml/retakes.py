"""Find abandoned takes in the cached word timestamps for one clip."""

from dataclasses import dataclass
from difflib import SequenceMatcher
from fractions import Fraction

from .transcribe import normalize_word

MIN_WORDS = 4
MIN_SIMILARITY = 0.8
TAKE_PAUSE = Fraction(1, 2)


@dataclass(frozen=True)
class _Word:
    text: str
    token: str
    start: Fraction
    end: Fraction
    speaker: str | None


@dataclass(frozen=True)
class Retake:
    earlier: list[_Word]
    kept: list[_Word]
    similarity: float


def _sentence_end(word: _Word) -> bool:
    return word.text.rstrip("\"'”’)]}").endswith((".", "!", "?", "…"))


def _speaker_changed(a: str | None, b: str | None) -> bool:
    return a is not None and b is not None and a != b


def _similarity(earlier: list[_Word], later: list[_Word]) -> float:
    return SequenceMatcher(None, [w.token for w in earlier], [w.token for w in later], autojunk=False).ratio()


def _split_restarts(run: list[_Word], window: Fraction) -> list[list[_Word]]:
    """A repeated opening can mark a restart even when there's no pause."""
    takes = []
    head = 0
    for restart in range(MIN_WORDS, len(run) - MIN_WORDS + 1):
        count = restart - head
        if (count < MIN_WORDS or restart + count > len(run)
                or run[restart].token != run[head].token
                or run[restart].start - run[head].start > window
                or run[restart - 1].end > run[restart].start):
            continue
        if _similarity(run[head:restart], run[restart:restart + count]) == 1.0:
            takes.append(run[head:restart])
            head = restart
    takes.append(run[head:])
    return takes


def find_retakes(words: list[dict], clip_in: Fraction, clip_out: Fraction, window: Fraction) -> list[Retake]:
    """Compare utterances on file time, from last to first, keeping the last match."""
    clip_words = []
    for entry in words:
        text = entry["word"].strip()
        token = normalize_word(text)
        start, end = Fraction(str(entry["start"])), Fraction(str(entry["end"]))
        if not token or not clip_in <= start < end <= clip_out:
            continue
        clip_words.append(_Word(text, token, start, end, entry.get("speaker")))

    runs = []
    run: list[_Word] = []
    run_speaker = None
    for word in sorted(clip_words, key=lambda w: w.start):
        if run and (word.start - run[-1].end >= TAKE_PAUSE or _sentence_end(run[-1])
                    or _speaker_changed(run_speaker, word.speaker)):
            runs.extend(_split_restarts(run, window))
            run = []
            run_speaker = None
        run.append(word)
        if word.speaker is not None:
            run_speaker = word.speaker
    runs.extend(_split_restarts(run, window))

    takes = [(take, next((w.speaker for w in take if w.speaker is not None), None))
             for take in runs if len(take) >= MIN_WORDS]
    kept = []
    retakes = []
    for earlier, earlier_speaker in reversed(takes):
        match = None
        for later, later_speaker in reversed(kept):
            if later[0].start - earlier[0].start > window:
                break
            if earlier[-1].end > later[0].start or _speaker_changed(earlier_speaker, later_speaker):
                continue
            # A mid-sentence restart must repeat every word of the earlier take.
            complete = _sentence_end(earlier[-1])
            comparable = later if complete else later[:len(earlier)]
            score = _similarity(earlier, comparable)
            if score >= (MIN_SIMILARITY if complete else 1.0):
                match = Retake(earlier, later, score)
        if match is not None:
            retakes.append(match)
        else:
            kept.append((earlier, earlier_speaker))
    return list(reversed(retakes))
