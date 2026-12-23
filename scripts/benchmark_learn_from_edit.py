#!/usr/bin/env python3
"""How close learned silence settings come on cuts they never saw.

The editors are SIMULATED (tests/edit_sim.py). No human's edits are in this.

For each editor: learn_from_edit reads the finished cuts of the fitting talks;
then remove_media_silence runs on each held-out talk twice, with the default
settings and with the learned ones, and what it really cut is compared with
the pauses the editor cut there. Everything goes through the server's own
tool calls. Prints Markdown.

    python scripts/benchmark_learn_from_edit.py [work folder]
"""

import asyncio
import os
import random
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import server  # noqa: E402
from fcpxml.edit_compare import merge, read_cut, subtract  # noqa: E402
from fcpxml.edit_fit import score_ranges  # noqa: E402
from fcpxml.safe_xml import safe_parse  # noqa: E402
from tests import edit_sim as sim  # noqa: E402

FIT = 6
TALKS = 14
EDITORS = {
    "A, tight: cuts pauses over 0.30s, keeps 0.08s and 0.12s":
        sim.Editor(after=.08, before=.12, shortest=.30, jitter=.025, miss=.08, drops=2, moves=1, blades=2),
    "B, airy: cuts pauses over 0.80s, keeps 0.25s and 0.25s":
        sim.Editor(after=.25, before=.25, shortest=.80, jitter=.03, miss=.08, drops=2, moves=1, blades=2),
    "C, uneven: cuts pauses over 0.45s, keeps 0.05s and 0.35s":
        sim.Editor(after=.05, before=.35, shortest=.45, jitter=.03, miss=.08, drops=2, moves=1, blades=2),
}


def call(group, action, **args):
    reply = asyncio.run(server.call_tool(group, {"action": action, "args": args}))
    return reply


def ranges_of(path):
    return merge((p.start, p.end) for p in read_cut(safe_parse(str(path)).getroot()).main)


def tool_cut(work, talk, tag, settings):
    """What remove_media_silence takes out of the whole talk."""
    source = work / f"{talk.path.stem}_whole.fcpxml"
    if not source.exists():
        sim.write_cut(source, talk, sim.whole(talk))
    out = work / f"{talk.path.stem}_{tag}.fcpxml"
    text = call("edit", "remove_media_silence", filepath=str(source), output_path=str(out), **settings)[0].text
    if "nothing saved" in text:
        return []
    return subtract(sim.whole(talk), ranges_of(out))


def rough_of(work, talk, i):
    """Every other rough cut is one this server already took silence out of."""
    whole = work / f"{talk.path.stem}_whole.fcpxml"
    if i % 2:
        tool_cut(work, talk, "default", {})
        cut = work / f"{talk.path.stem}_default.fcpxml"
        if cut.exists():
            return cut
    if not whole.exists():
        sim.write_cut(whole, talk, sim.whole(talk))
    return whole


def learn(work, talks, finished):
    reply = call("organize", "learn_from_edit",
                 rough=[str(rough_of(work, t, i)) for i, t in enumerate(talks)], finished=finished)
    return reply[0].text, reply.structured["proposal"]


def pct(x):
    return f"{float(x):.0%}"


def held_out(work, talks, number, name, editor, fit):
    """Learn from the first ``fit`` talks, score on the rest."""
    cuts = [sim.edit(t, editor, 1000 * number + i) for i, t in enumerate(talks)]
    finished = [sim.write_cut(work / f"{t.path.stem}_ed{number}.fcpxml", t, c[0]) for t, c in zip(talks, cuts)]
    _, proposal = learn(work, talks[:fit], finished[:fit])
    if proposal["proposed"] is None:
        print(f"### Editor {name}\n\nNo proposal: {proposal['why_not']}\n")
        return
    settings = {**proposal["current_settings"], **{p["setting"]: p["proposed"] for p in proposal["proposed"]}}
    said = proposal["with_learned_settings_held_out"]["overlap"]
    print(f"### Editor {name}\n\nLearned from {proposal['pause_edits']} pause edits: "
          + ", ".join(f"{k} {v:g}" for k, v in settings.items())
          + f". The reply itself promised {pct(said)} overlap.\n")
    print("| Held-out cut | Floor, speech (dB) | Default | Learned | Learned precision | Learned recall | "
          "Default, dropped sentences counted | Learned, dropped sentences counted |\n" + "|---" * 8 + "|")
    rows = []
    for t, (_, trims, dropped) in list(zip(talks, cuts))[fit:]:
        before, after = tool_cut(work, t, "default", {}), tool_cut(work, t, f"ed{number}_learned", settings)
        # A dropped sentence is not a pause: left out of the main score, counted in the last two columns.
        real = subtract(trims, dropped)
        a, b = (score_ranges(subtract(p, dropped), real) for p in (before, after))
        everything = merge(trims + dropped)
        row = [a.overlap, b.overlap, b.precision, b.recall,
               score_ranges(before, everything).overlap, score_ranges(after, everything).overlap]
        rows.append(row)
        print(f"| {t.path.stem} | {t.floor_db}, {t.speech_db} | " + " | ".join(map(pct, row)) + " |")
    print("| **Mean** | | " + " | ".join(f"**{pct(sum(c) / len(rows))}**" for c in zip(*rows)) + " |\n")


def main():
    work = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(tempfile.mkdtemp())
    work.mkdir(parents=True, exist_ok=True)
    os.environ.update(FCP_MCP_INDEX=str(work / "index.db"), FCP_MCP_JOURNAL="off", FCP_MCP_PROFILES=str(work / "p"))
    rng = random.Random(20)
    talks = []
    for i in range(TALKS):
        speech = rng.choice([-6, -10, -14, -20])
        # From a treated room to one louder than the default threshold, never closer than 18 dB to the speech.
        floor = rng.choice([f for f in (-70, -62, -55, -50, -46, -42, -38, -27) if speech - f >= 18])
        talks.append(sim.make_talk(work, f"talk{i + 1:02d}", 100 + i, sentences=rng.randint(16, 26), floor_db=floor,
                                   speech_db=speech, pauses=(rng.uniform(.15, .3), rng.uniform(1.2, 2.8)),
                                   origin=rng.choice([0, 3600])))
    print(f"{TALKS} talks, {sum(float(t.length) for t in talks) / 60:.1f} minutes. Fitted on {FIT}, "
          f"scored on the other {TALKS - FIT}. The editors are simulated.\n")
    for number, (name, editor) in enumerate(EDITORS.items()):
        held_out(work, talks, number, name, editor, FIT)
    loud = [sim.make_talk(work, f"loud{i + 1:02d}", 300 + i, sentences=20, floor_db=[-26, -24, -22][i % 3], speech_db=-6)
            for i in range(8)]
    print("The next one works in loud rooms, where the default threshold hears almost no quiet.\n")
    held_out(work, loud, len(EDITORS), "A2, the tight editor in loud rooms", next(iter(EDITORS.values())), 4)

    # An editor whose taste is the default: the tool's own cut, each edge up to a frame off.
    finished, jitter = [], random.Random(5)
    for t in talks:
        gone = [(a + jitter.choice([-1, 0, 1]) * sim.FRAME, b + jitter.choice([-1, 0, 1]) * sim.FRAME)
                for a, b in tool_cut(work, t, "default", {})]
        gone = [(max(0, a), min(t.length, b)) for a, b in gone if b - a > 0]
        finished.append(sim.write_cut(work / f"{t.path.stem}_same.fcpxml", t, subtract(sim.whole(t), merge(gone))))
    whole = [str(work / f"{t.path.stem}_whole.fcpxml") for t in talks]
    p = call("organize", "learn_from_edit", rough=whole[:FIT], finished=finished[:FIT]).structured["proposal"]
    print("### Editor D: the default is their taste\n")
    print(f"{p['pause_edits']} pause edits. Proposed: {p['proposed']}. {p['why_not']} Overlap with today's settings "
          f"{pct(p['with_current_settings']['overlap'])}, with the best found {pct(p['with_learned_settings_held_out']['overlap'])}"
          f" (gain {p['with_learned_settings_held_out']['overlap'] - p['with_current_settings']['overlap']:+.3f}).\n")

    # An editor who only moves things.
    finished = [sim.write_cut(work / f"{t.path.stem}_moved.fcpxml", t,
                              sim.arrange(t, [], sim.Editor(blades=6, moves=2), random.Random(i)))
                for i, t in enumerate(talks)]
    p = call("organize", "learn_from_edit", rough=whole, finished=finished).structured["proposal"]
    print("### Editor E: only moves clips\n")
    print(f"{p['pause_edits']} pause edits in {TALKS} cuts. Proposed: {p['proposed']}. {p['why_not']}")


if __name__ == "__main__":
    main()
