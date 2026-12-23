"""learn_from_edit, and the named silence settings it can lead to.

Learning reads and answers; it saves nothing and changes nothing. A profile
exists only after save_edit_profile, and is used only by a silence action
whose call names it.
"""

import json
from fractions import Fraction
from pathlib import Path
from statistics import median

import tools
from fcpxml import edit_compare as compare
from fcpxml import edit_fit as fit
from fcpxml import edit_profiles as profiles
from fcpxml import progress as _progress
from fcpxml.mcp_compat import ToolReply
from fcpxml.rational import format_exact_seconds
from fcpxml.safe_xml import safe_parse
from fcpxml.words import noun, plural
from tools import media as _media
from tools._common import text_result

MAX_CUTS = 20
MAX_FILES = 100
MAX_ROWS = 200      # of any one list in the structured reply; the count is always whole
SHOWN = 5           # of any one list in the text


def _paths(args: dict, key: str) -> list:
    value = args[key]
    value = value if isinstance(value, list) else [value]
    if not value or not all(isinstance(v, str) and v for v in value):
        raise ValueError(f"{key} must be a file path or a list of them")
    return value


def _read(srv, path: str) -> compare.Cut:
    real = Path(srv._validate_filepath(path, (".fcpxml", ".fcpxmld")))
    if real.is_dir():
        inside = (real / "Info.fcpxml").resolve()
        if not inside.is_relative_to(real):
            raise ValueError(f"{Path(path).name}: its Info.fcpxml points outside the bundle, so it was not read")
        real = Path(srv._validate_filepath(str(inside), (".fcpxml",)))
    try:
        return compare.read_cut(safe_parse(str(real)).getroot())
    except ValueError as exc:
        raise ValueError(f"{Path(path).name}: {exc}") from None


def _what_plays(cut: compare.Cut) -> tuple:
    """A cut by what it plays, not by where it is saved: a second export, a
    copy, a bundle and the file inside it are all the same cut."""
    def rows(pieces):
        out: list[tuple] = []
        for p in pieces:
            if out and out[-1][0] == p.file and out[-1][2] == p.start:
                out[-1] = (p.file, out[-1][1], p.end)      # only bladed there
            else:
                out.append((p.file, p.start, p.end))
        return tuple(out)
    unread = tuple((u.name, u.reason, tuple(sorted((p, tuple(r)) for p, r in u.cover.items()))) for u in cut.unread)
    return cut.length, rows(cut.main), rows(cut.connected), unread


def _words(srv, path: str) -> dict:
    data = _media._read_transcript_sidecar(Path(srv._validate_filepath(path, (".json",))))
    if data is None:
        raise ValueError(f"{path} is not a transcript written by transcribe_media")
    try:
        words = [(Fraction(str(w["start"])), Fraction(str(w["end"])), str(w.get("word", "")).strip())
                 for w in data["words"]]
    except (KeyError, TypeError, ValueError, AttributeError):
        raise ValueError(f"{path} has a word without a start and an end time") from None
    if not words:
        raise ValueError(f"{path} has no words in it, so it says nothing about where the speech is")
    return {"source": data.get("source"), "file": Path(path).name, "words": sorted(words)}


def _transcript_for(transcript: dict, files: list[compare.SourceFile]) -> str:
    """The file a transcript belongs to: by the name it holds, its own file
    name, or because there is only one and it names no other."""
    for test in (lambda f: f.name == transcript["source"],
                 lambda f: Path(f.name).stem + "_transcript.json" == transcript["file"]):
        hits = [f.path for f in files if test(f)]
        if len(hits) == 1:
            return hits[0]
    if len(files) == 1 and not transcript["source"]:
        return files[0].path
    raise ValueError(f"cannot tell which file this transcript is for: {transcript['file']}"
                     f"{' was made from ' + str(transcript['source']) if transcript['source'] else ''}. "
                     f"The cut uses {', '.join(sorted(f.name for f in files))}")


def _measure(paths: list[str], levels: list[float], shortest: float) -> dict:
    """Quiet runs per level from the first of ``paths`` that can be read."""
    for path in paths:
        if not Path(path).is_file():
            continue
        out = {}
        for level in levels:
            runs = _media._silence_cached(path, float(level), shortest)
            if runs is None:
                break
            out[Fraction(str(level))] = compare.merge((Fraction(str(a)), Fraction(str(b))) for a, b in runs)
        else:
            return out
    return {}


async def _compare_pair(srv, index: int, rough_path: str, finished_path: str, cuts: tuple, transcript, levels,
                        shortest: float, prog) -> dict:
    rough, finished = cuts
    # Where each file is in the finished cut, before it takes the rough cut's name for it.
    places = {p: {p} for p in [*rough.files, *finished.files]}
    before = list(finished.files.values())
    notes = compare.match_files(rough, finished)
    for info in before:
        for key, now in finished.files.items():
            if now is info:
                places.setdefault(key, set()).add(info.path)
    order = list(dict.fromkeys(p.file for cut in (rough, finished) for p in cut.main + cut.connected))
    spoken = {p.file for cut in (rough, finished) for p in cut.main}
    known = {**finished.files, **rough.files}
    said = {}
    if transcript:
        t = _words(srv, transcript)
        said[_transcript_for(t, [known[p] for p in order if p in spoken])] = t["words"]
    out = {"rough": rough, "finished": finished, "paths": (rough_path, finished_path), "files": [], "samples": [],
           "notes": [f"{Path(p).name}: {n}" for p, cut in ((rough_path, rough), (finished_path, finished))
                     for n in cut.notes] + notes,
           "moves": compare.find_moves(rough, finished), "words": said, "edges": {}, "unmeasured": []}
    for n, path in enumerate(order):
        info = known[path]
        await prog.step(f"compare: {info.name}")
        silences = {}
        if path in spoken and n < MAX_FILES:
            silences = _measure(sorted(places.get(path, {path}), key=lambda p: p != path), levels, shortest)
        level = fit.speech_level(silences, info.duration) if silences else None
        quiet = None
        if level is not None:
            quiet = silences[level]
            out["edges"][info.name] = f"audio, quiet below {float(level):g} dB"
        elif path in said:
            gaps = [(Fraction(0), info.duration)]
            quiet = compare.subtract(gaps, compare.merge((a, b) for a, b, _ in said[path]))
            out["edges"][info.name] = "transcript"
        elif path in spoken:
            why = ("no pauses quieter than its speech" if silences else
                   "not measured, over the limit of files in one call" if n >= MAX_FILES else
                   "media not found on this machine, or no sound ffmpeg can read")
            out["unmeasured"].append(f"{info.name}: {why}")
        change = compare.compare_file(rough, finished, path, quiet)
        out["files"].append(change)
        out["samples"].append(fit.Sample(index, change, silences if level is not None else {}, finished.frame))
    return out


# -- saying it ------------------------------------------------------------------

def _s(value) -> str:
    return f"{float(value):.2f}s"


def _pct(value) -> str:
    return f"{float(value):.0%}"


def _exact(value: Fraction) -> str:
    text = format_exact_seconds(abs(value))
    return f"-{text}" if value < 0 else text


def _span(change, r) -> str:
    return f"{change.file.name} {change.file.label(r[0])} to {change.file.label(r[1])} ({_s(r[1] - r[0])})"


def _speech_in(words, r) -> str:
    text = " ".join(w for a, b, w in words or [] if r[0] <= (a + b) / 2 < r[1])
    return text if len(text) <= 120 else text[:117] + "..."


def _some(rows: list[str]) -> str:
    more = len(rows) - SHOWN
    return "; ".join(rows[:SHOWN]) + (f"; and {more} more (see the structured reply)" if more > 0 else "")


def _pause_facts(pair: dict) -> dict:
    pauses = [p for c in pair["files"] for p in c.pauses]
    changed = [p for p in pauses if p.change]
    after = [p.after for p in changed if p.after is not None]
    before = [p.before for p in changed if p.before is not None]
    cut = [p.end - p.start for p in changed if p.change == "cut"]
    left = [p.end - p.start for p in pauses if p.finished == p.end - p.start]
    return {
        "cut_or_shortened": sum(p.change == "cut" for p in changed),
        "put_back": sum(p.change == "put back" for p in changed),
        "cut_moved": sum(p.change == "moved cut" for p in changed),
        "unchanged": len(pauses) - len(changed),
        "shortest_cut": min(cut, default=None), "longest_left_whole": max(left, default=None),
        "kept_after_speech": median(after) if after else None,
        "kept_before_speech": median(before) if before else None,
    }


def _pair_text(pair: dict, facts: dict) -> str:
    rough, finished, files = pair["rough"], pair["finished"], pair["files"]
    names = [Path(p).name for p in pair["paths"]]
    removed, restored = sum(c.removed for c in files), sum(c.restored for c in files)
    lines = [f"## {names[0]} to {names[1]}",
             f"- **Length**: {_s(rough.length)} to {_s(finished.length)}. "
             f"{_s(removed)} of source removed, {_s(restored)} brought back."]
    if pair["edges"]:
        lines.append(
            f"- **Pauses**: {facts['cut_or_shortened']} cut or shortened, {facts['put_back']} put back"
            + (f", {facts['cut_moved']} cut in a different place" if facts["cut_moved"] else "")
            + f", {facts['unchanged']} unchanged.")
        if facts["kept_after_speech"] is not None or facts["kept_before_speech"] is not None:
            kept = [f"{_s(facts[k])} {where}" for k, where in (
                ("kept_after_speech", "after speech stops"), ("kept_before_speech", "before it starts again"))
                if facts[k] is not None]
            lines.append(f"- **Kept around the pauses you changed** (middle value): {' and '.join(kept)}.")
        if facts["shortest_cut"] is not None:
            left = facts["longest_left_whole"]
            lines.append(f"- **Shortest pause you cut**: {_s(facts['shortest_cut'])}."
                         + (f" Longest left whole: {_s(left)}." if left is not None else ""))
        lines.append("- **Speech edges from**: " + _some([f"{k} ({v})" for k, v in pair["edges"].items()]) + ".")
    for title, attr in (("Taken out", "taken_out"), ("Restored", "brought_in"),
                        ("Moved off the main storyline", "lifted")):
        rows = []
        for c in files:
            for r in getattr(c, attr):
                speech = _speech_in(pair["words"].get(c.file.path), r)
                rows.append(_span(c, r) + (f' "{speech}"' if speech else ""))
        if rows:
            lines.append(f"- **{title}** ({len(rows)}): {_some(rows)}.")
    if pair["moves"]:
        by_path = {c.file.path: c for c in files}
        lines.append(f"- **Reordered** ({len(pair['moves'])}): " + _some([
            _span(by_path[m.parts[0][0]], m.parts[0][1:])
            + (f" and {plural(len(m.parts) - 1, 'more piece')} after it, {_s(m.length)} in all" if m.parts[1:] else "")
            + f", now {'earlier' if m.earlier else 'later'}" for m in pair["moves"]]) + ".")
    side = [f"{c.file.name} {_s(c.connected_removed)} removed, {_s(c.connected_added)} added"
            for c in files if c.connected_removed or c.connected_added]
    if side:
        lines.append(f"- **Connected clips**: {_some(side)}.")
    for cut, which in ((rough, "rough"), (finished, "finished")):
        if cut.unread:
            lines.append(f"- **Could not read in the {which} cut** ({len(cut.unread)}; the source they may play is "
                         "left out of everything above but the length): "
                         + _some([f"{u.name}: {u.reason}" + (f", so all of {' and '.join(whole)} is left out"
                                                             if (whole := cut.left_out(u)) else "")
                                  for u in cut.unread]) + ".")
        if cut.switched_off:
            lines.append(f"- **Switched off in the {which} cut, read as not in it**: {_some(cut.switched_off)}.")
        if cut.split_audio:
            lines.append(f"- **Split audio in the {which} cut**: {plural(cut.split_audio, 'clip')}, "
                         "compared by picture, not sound.")
    if pair["unmeasured"]:
        lines.append(f"- **Pauses not judged**: {_some(pair['unmeasured'])}.")
    if pair["notes"]:
        lines.append(f"- **Note**: {_some(pair['notes'])}.")
    return "\n".join(lines)


def _score_text(score) -> str:
    return (f"overlap {_pct(score.overlap)} ({_pct(score.precision)} of what it cuts you also cut, "
            f"{_pct(score.recall)} of what you cut it also cuts)")


def _value(key: str, value) -> str:
    return f"{float(value):g} dB" if key == "noise_db" else f"{float(value):g}s"


def _proposal_text(p, sides: tuple, unread: bool) -> str:
    out = "## Proposed silence settings\n"
    if p.not_searched:
        out += (f"Not searched: noise_db {', '.join(f'{float(level):g}' for level in p.not_searched)}. That loud, "
                "speech here reads as quiet and the pauses cannot be told apart for a fair test. "
                f"Every level is searched when there are enough finished cuts to compare (at least {fit.MIN_CUTS_APART}).\n\n")
    if p.settings is None:
        out += f"None. {p.why}" + (" Pauses inside clips that could not be read are not counted.\n" if unread else "\n")
        if p.now is not None:
            out += f"Your settings today: {_score_text(p.now)}. Best found, on pauses held out: {_score_text(p.then)}.\n"
        return out
    out += "| Setting | Now | Proposed | Overlap if only this one stays as it is (held out) |\n|---|---|---|---|\n"
    for key in fit.KEYS:
        now, then = getattr(p.current, key), getattr(p.settings, key)
        out += (f"| {key} | {_value(key, now)} | {_value(key, then) if now != then else 'no change'} | "
                f"{_pct(p.left_alone[key]) if key in p.left_alone else '-'} |\n")
    out += (f"\n- **Rests on**: {plural(p.edits, 'pause edit')} in {plural(p.cuts, 'finished cut')}.\n"
            f"- **Settings today**: {_score_text(p.now)}.\n"
            f"- **Settings learned this way**: {_score_text(p.then)}, checked on {p.checked_on}.\n"
            f"- **All of it, chosen and scored on the same pauses**: overlap {_pct(p.fitted)}. "
            "Trust the line above, not this one.\n")
    after, before = sides
    if after is not None and before is not None and abs(after - before) >= Fraction(1, 10):
        out += ("- **One padding covers both sides** of a cut here, and you keep different amounts: "
                f"{_s(after)} after speech, {_s(before)} before.\n")
    call = {"action": "save_edit_profile", "args": {
        "name": "my-pauses", **{k: float(getattr(p.settings, k)) for k in fit.KEYS}}}
    out += ("\nNothing was saved or changed. To keep these settings under a name: organize "
            f"{json.dumps(call)}, then pass \"profile\": \"my-pauses\" to detect_media_silence or remove_media_silence.\n")
    return out


# -- the structured reply ----------------------------------------------------------

def _rows(rows: list) -> dict:
    out = {"count": len(rows), "rows": rows[:MAX_ROWS]}
    if len(rows) > MAX_ROWS:
        out["not_shown"] = len(rows) - MAX_ROWS
    return out


def _pair_data(pair: dict, facts: dict) -> dict:
    def source(c, r, **more):
        return {"file": c.file.name, "source_in": _exact(c.file.clock(r[0])), "source_out": _exact(c.file.clock(r[1])),
                "timecode_in": c.file.label(r[0]), "timecode_out": c.file.label(r[1]), **more}

    def every(attr):
        rows = []
        for c in pair["files"]:
            for r in getattr(c, attr):
                speech = _speech_in(pair["words"].get(c.file.path), r)
                rows.append(source(c, r, **({"words": speech} if speech else {})))
        return _rows(rows)

    files = {c.file.path: c for c in pair["files"]}
    rough, finished = pair["rough"], pair["finished"]
    return {
        "rough": pair["paths"][0], "finished": pair["paths"][1],
        "length": {"rough": _exact(rough.length), "finished": _exact(finished.length)},
        "removed": _exact(sum((c.removed for c in pair["files"]), Fraction(0))),
        "restored": _exact(sum((c.restored for c in pair["files"]), Fraction(0))),
        "pauses": {**{k: _exact(v) if isinstance(v, Fraction) else v for k, v in facts.items()},
                   "changed": _rows([source(
                       c, (p.start, p.end), change=p.change, played_in_rough=_exact(p.rough),
                       plays_in_finished=_exact(p.finished),
                       kept_after_speech=None if p.after is None else _exact(p.after),
                       kept_before_speech=None if p.before is None else _exact(p.before))
                       for c in pair["files"] for p in c.pauses if p.change])},
        "speech_edges_from": pair["edges"],
        "taken_out": every("taken_out"), "brought_in": every("brought_in"), "now_connected": every("lifted"),
        "reordered": _rows([{"clip": m.name, "plays": "earlier" if m.earlier else "later", "length": _exact(m.length),
                             "source": _rows([source(files[path], (a, b)) for path, a, b in m.parts])}
                            for m in pair["moves"]]),
        "connected_clips": [{"file": c.file.name, "removed": _exact(c.connected_removed),
                             "added": _exact(c.connected_added)}
                            for c in pair["files"] if c.connected_removed or c.connected_added],
        "could_not_read": _rows([{"cut": which, "clip": u.name, "reason": u.reason,
                                  "files": sorted(Path(p).name for p in u.cover), "files_left_out_whole": cut.left_out(u)}
                                 for which, cut in (("rough", rough), ("finished", finished)) for u in cut.unread]),
        "switched_off": {"rough": rough.switched_off[:MAX_ROWS], "finished": finished.switched_off[:MAX_ROWS]},
        "split_audio_clips": {"rough": rough.split_audio, "finished": finished.split_audio},
        "clips_without_source": {"rough": rough.no_source, "finished": finished.no_source},
        "pauses_not_judged": pair["unmeasured"], "notes": pair["notes"],
    }


def _score_data(score) -> dict | None:
    return None if score is None else {
        "overlap": round(float(score.overlap), 4), "precision": round(float(score.precision), 4),
        "recall": round(float(score.recall), 4)}


def _proposal_data(p) -> dict:
    current = {k: float(getattr(p.current, k)) for k in fit.KEYS}
    return {
        "proposed": None if p.settings is None else [
            {"setting": k, "now": current[k], "proposed": float(getattr(p.settings, k)),
             "held_out_overlap_if_left_as_it_is": round(float(p.left_alone[k]), 4)} for k in fit.KEYS if k in p.left_alone],
        "why_not": p.why or None, "more_pause_edits_needed": p.more_needed,
        "current_settings": current, "pause_edits": p.edits, "finished_cuts": p.cuts,
        "with_current_settings": _score_data(p.now), "with_learned_settings_held_out": _score_data(p.then),
        "held_out": p.checked_on or None, "noise_levels_not_searched": [float(level) for level in p.not_searched],
        "saved": False,
    }


async def handle_learn_from_edit(args: dict) -> list:
    """What an editor changed between a rough cut and the finished one, and the
    silence settings that would come closer next time. Saves nothing."""
    srv = tools.server_module()
    rough, finished = _paths(args, "rough"), _paths(args, "finished")
    if len(rough) != len(finished):
        raise ValueError(f"give one finished cut for each rough cut: got {len(rough)} rough and {len(finished)} finished")
    if len(rough) > MAX_CUTS:
        raise ValueError(f"at most {plural(MAX_CUTS, 'cut')} in one call, got {len(rough)}")
    transcripts = args.get("transcript")
    transcripts = transcripts if isinstance(transcripts, list) else [transcripts]
    if transcripts == [None]:
        transcripts = [None] * len(rough)
    if len(transcripts) != len(rough) or not all(t is None or (isinstance(t, str) and t) for t in transcripts):
        raise ValueError("transcript must be one path per cut, in the same order (null for a cut without one)")
    values, profile_line = profiles.settings_for(args, fit.KEYS)
    current = fit.Settings(**{k: Fraction(str(v)) for k, v in values.items()})
    levels = sorted({*map(float, fit.LEVELS), values["noise_db"]})
    shortest = min(float(fit.SHORTEST), values["min_silence"])
    cuts = [(_read(srv, r), _read(srv, f)) for r, f in zip(rough, finished)]
    seen: dict[tuple, str] = {}
    for path, (_, cut) in zip(finished, cuts):
        plays = _what_plays(cut)
        if plays in seen:
            raise ValueError(f"the same finished cut is listed twice, as {seen[plays]} and {path}; "
                             "it would count its edits twice")
        seen[plays] = path

    prog = _progress.start(total=None)
    pairs = [await _compare_pair(srv, i, r, f, c, t, levels, shortest, prog)
             for i, (r, f, c, t) in enumerate(zip(rough, finished, cuts, transcripts))]
    proposal = fit.propose([s for pair in pairs for s in pair["samples"]], current)
    facts = [_pause_facts(pair) for pair in pairs]
    sides = tuple(median(v) if (v := [f[k] for f in facts if f[k] is not None]) else None
                  for k in ("kept_after_speech", "kept_before_speech"))
    text = "# What you changed\n\n" + "\n\n".join(_pair_text(p, f) for p, f in zip(pairs, facts)) + "\n\n"
    text += _proposal_text(proposal, sides, any(p[k].unread for p in pairs for k in ("rough", "finished")))
    if profile_line:
        text += "\n" + profile_line
    return ToolReply(text_result(text.rstrip()), {
        "cuts": [_pair_data(p, f) for p, f in zip(pairs, facts)], "proposal": _proposal_data(proposal)})


# -- profiles ------------------------------------------------------------------------

def _settings_text(settings: dict) -> str:
    return ", ".join(f"{k} {_value(k, settings[k])}" for k in fit.KEYS if k in settings)


async def handle_save_edit_profile(args: dict) -> list:
    """Save silence settings under a name, in a private file on this machine."""
    replace = args.get("replace", False)
    if not isinstance(replace, bool):
        raise ValueError("replace must be true or false")
    given = {k: args[k] for k in fit.KEYS if args.get(k) is not None}
    saved, moved = profiles.save(args["name"], given, args.get("note") or "", replace)
    text = f"Saved profile {saved['name']}: {_settings_text(saved['settings'])}.\nFile: {saved['path']}\n"
    if moved:
        text += f"The one it replaces was moved to {moved}\n"
    text += f"It is used only when a silence action is called with \"profile\": \"{saved['name']}\"."
    return ToolReply(text_result(text), {"saved": saved, "replaced_moved_to": str(moved) if moved else None})


async def handle_list_edit_profiles(args: dict) -> list:
    """Every saved profile and its values."""
    where = profiles.folder()
    if where is None:
        return text_result("Profiles are off (FCP_MCP_PROFILES).")
    good, bad = profiles.list_all()
    lines = [f"{plural(len(good), 'profile')} in {where}"]
    lines += [f"- {p['name']}: {_settings_text(p['settings'])}" + (f". {p['note']}" if p["note"] else "")
              + (f" (saved {p['saved']})" if p["saved"] else "") for p in good]
    if bad:
        lines.append(f"{len(bad)} {noun(len(bad), 'file')} could not be read:")
        lines += [f"- {b}" for b in bad]
    return ToolReply(text_result("\n".join(lines)), {"profiles": good, "unreadable": bad})


async def handle_delete_edit_profile(args: dict) -> list:
    """Take a profile out of use. Its file is moved aside, not erased."""
    moved = profiles.delete(args["name"])
    return text_result(f"Profile {args['name'].strip().lower()} is no longer in use. Its file was moved to {moved}")


ACTIONS = {
    "learn_from_edit": handle_learn_from_edit,
    "save_edit_profile": handle_save_edit_profile,
    "list_edit_profiles": handle_list_edit_profiles,
    "delete_edit_profile": handle_delete_edit_profile,
}

DESCRIPTION = (
    " learn_from_edit (rough, finished, transcript): what an editor changed, and silence settings to match; "
    "save_edit_profile (name + settings) keeps them for silence actions' profile."
)
