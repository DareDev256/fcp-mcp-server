"""One readable page about one run, made from the operation journal.

``build`` gathers the facts, ``to_markdown`` and ``to_html`` word the same
facts twice. The page says only what the journal and the files on disk can
show: each output is hashed again when the page is made, so a file that is
missing, was saved over or was undone reads that way. The journal keeps no
record of the user's words, of calls that failed or were refused, or of calls
that wrote nothing, and the page says that too.

A run is a stretch of operations on one project, and the journal's project is
the folder. It ends where nothing was recorded for longer than a pause (30
minutes unless told otherwise), or starts at a time the caller names.
"""

from __future__ import annotations

import html
import json
import re
import time
from datetime import datetime
from pathlib import Path
from typing import Callable, Optional
from xml.etree.ElementTree import ParseError

from . import changes, journal, palette
from .changes import md_code, md_text
from .words import plural

DEFAULT_GAP_MINUTES = 30
MAX_CHANGES = 40  # sentences per comparison; the page names the rest by count
MAX_COMPARED = 5
_CUTS = (".fcpxml", ".fcpxmld")
_AGO = re.compile(r"([1-9]\d{0,5})([mhd])\Z")
_SECONDS = {"m": 60, "h": 3600, "d": 86400}

NOT_HERE = (
    "Failed and refused calls are not here: the journal records only operations that wrote a file, and approvals.",
    "Calls that only read or checked something and wrote nothing are not here for the same reason.",
    "Edits made in Final Cut Pro itself are not here, and a media file that changed on disk is not noticed.",
)


def parse_since(value, now: float) -> float:
    """"90m", "2h", "1d" back from now, or a date and time (local unless it
    names an offset), as a timestamp."""
    text = str(value).strip()
    ago = _AGO.fullmatch(text)
    if ago:
        return now - int(ago.group(1)) * _SECONDS[ago.group(2)]
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp()
    except (ValueError, OverflowError, OSError):
        raise ValueError(
            f"since must be a stretch back from now such as 90m, 2h or 1d, or a time such as "
            f"2026-01-31T14:00, got {text!r}") from None


def _when(ts: float) -> str:
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(ts))


def pick_run(rows: list[dict], gap_minutes: float, since: Optional[float]) -> int:
    """The index of the run's first row; ``len(rows)`` when none qualifies."""
    if since is not None:
        return next((i for i, r in enumerate(rows) if r.get("ts", 0) >= since), len(rows))
    first = len(rows) - 1
    while first > 0 and rows[first].get("ts", 0) - rows[first - 1].get("ts", 0) <= gap_minutes * 60:
        first -= 1
    return max(first, 0)


def _end(row: dict, side: str) -> tuple[Optional[str], Optional[str]]:
    part = row.get(side) or {}
    return part.get("path"), part.get("sha256")


def _is_cut(row: dict) -> bool:
    """A row that wrote a version of the cut, not an export of it."""
    path, _ = _end(row, "output")
    return bool(path) and path.endswith(_CUTS) and not _is_side(row)


def _is_side(row: dict) -> bool:
    action = str(row.get("action", ""))
    return action in ("undo", "approve") or action.startswith("export_") or row.get("tool") == "preview"


def _settings(row: dict) -> str:
    args = row.get("args")
    if not isinstance(args, dict):
        return ""
    kept = {k: v for k, v in args.items() if k not in ("filepath", "output_path", "expected_sha256")}

    def shown(v) -> str:
        if isinstance(v, list) and all(isinstance(x, str) for x in v):
            return " + ".join(v)
        return v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)
    said = ", ".join(f"{k}: {shown(v)}" for k, v in kept.items())
    return said if len(said) <= 200 else said[:199] + "…"


def _state(rows: list[dict], at: int, first: int) -> tuple[str, str]:
    """(code, words) for what row *at* left behind, as the disk is now."""
    row = rows[at]
    if row.get("action") == "undo":
        return "note", f"moved to {row.get('moved_to')}"
    approval = row.get("action") == "approve"
    path, sha = _end(row, "input" if approval else "output")
    now = journal.file_hash(path)
    if approval and now is not None and now == sha:
        return "ok", "still as approved"
    # The first thing that happened to the file afterwards is what became of
    # it. The same bytes written again are still another step's file.
    for n, later in enumerate(rows[at + 1:], at + 1):
        if later.get("action") == "approve" or _end(later, "output")[0] != path:
            continue
        if later.get("action") != "undo":
            return "over", f"written over by step {n - first + 1}"
        if not approval and _end(later, "output")[1] == sha:
            gone = "" if journal.file_hash(later.get("moved_to")) == sha else ", and the copy it set aside is gone"
            return "undone", f"undone by step {n - first + 1}{gone}"
    if now is not None and now == sha:
        return "ok", "as written"
    if now is None:
        return "missing", "missing"
    return "changed", "changed since it was approved" if approval else "changed after this step, outside the journal"


def _dry_undo(rows: list[dict], order: list[int], n: int) -> tuple[list[int], Optional[int]]:
    """(the rows whose files ``undo`` with *n* would move, the row it would
    refuse at): ``journal.undo`` on the disk as it is now, moving nothing."""
    moved: list[int] = []
    gone: set = set()
    for i in order[:n]:
        path, sha = _end(rows[i], "output")
        now = None if path in gone else journal.file_hash(path)
        if now is None:
            continue
        if now != sha:
            return moved, i
        moved.append(i)
        gone.add(path)
    return moved, None


def _anchor(filepath: str, rows: list[dict], order: list[int], moved: list[int]) -> str:
    """The file an undo call names. Any file of the folder finds the ledger,
    but one that is gone is refused; so one that no undo moves, or at least
    not this one, or else one that is there when the call is made."""
    folder = journal.project_key(filepath)
    ends = [filepath] + [_end(r, side)[0] for r in rows for side in ("input", "output")]
    here = [p for p in dict.fromkeys(ends) if p and p.endswith(_CUTS) and Path(p).exists()
            and journal.project_key(p) == folder]
    for taken in (order, moved, ()):
        paths = {_end(rows[i], "output")[0] for i in taken}
        if found := next((p for p in here if p not in paths), None):
            return found
    return filepath


def _undo_help(rows: list[dict], at: int, first: int, state: str, filepath: str, order: list[int]) -> tuple[str, str]:
    """(words, call): how to take step *at* back with ``organize undo``."""
    row = rows[at]
    if row.get("action") == "undo":
        return "This step was itself an undo. To reverse it, move the file back by hand.", ""
    if row.get("action") == "approve":
        return "An approval changes no file. There is nothing to undo.", ""
    if row.get("action") == "preview_render":
        return "A rendered preview is not an edit. Undo leaves it alone.", ""
    if state == "undone":
        return "Already undone.", ""
    if state == "missing":
        return "The file is missing, so there is nothing to move.", ""
    if state == "over":
        return "A later step wrote over its file, so there is nothing left of this step to move.", ""
    if state == "changed":
        return "Its file is not the one this step wrote, so undo will refuse to move it.", ""
    if at not in order:
        return "Undo does not reach it, because a file with this name was undone before. Move it by hand.", ""
    n = order.index(at) + 1
    if n > journal.MAX_UNDO:
        return f"More than {plural(journal.MAX_UNDO, 'operation')} back, which is as far as one undo goes.", ""
    moved, blocking = _dry_undo(rows, order, n)
    if blocking is not None:
        name = Path(_end(rows[blocking], "output")[0]).name
        return f"Undo works backwards and will refuse at {name}, a later file that is no longer as it was written.", ""
    also = [str(i - first + 1) for i in reversed(moved) if i != at]
    if also:
        listed = " and ".join(filter(None, (", ".join(also[:-1]), also[-1])))
        words = f"Also takes back {'step' if len(also) == 1 else 'steps'} {listed}."
    else:
        words = "Takes back this step alone."
    args = {"filepath": _anchor(filepath, rows, order, moved), "n": n}
    return words, "organize " + json.dumps({"action": "undo", "args": args}, ensure_ascii=False)


def _comparisons(rows: list[dict], first: int, states: dict[int, str]) -> list[dict]:
    """The run's finished versions, newest first, each with where its line of
    work began in this run."""
    cuts = [i for i in range(first, len(rows)) if _is_cut(rows[i])]
    live = [i for i in cuts if states[i] not in ("undone", "over")]
    out = []
    for i in reversed(live):
        if any(_end(rows[j], "input") == _end(rows[i], "output") for j in live if j > i):
            continue  # a later step went on from it
        root = i
        while True:
            earlier = next((j for j in reversed(cuts) if j < root
                            and _end(rows[j], "output") == _end(rows[root], "input")), None)
            if earlier is None:
                break
            root = earlier
        (a, sha_a), (b, _) = _end(rows[root], "input"), _end(rows[i], "output")
        out.append({"from": a, "from_sha": sha_a, "to": b, "row": i, "result": None, "why": ""})
    for n, c in enumerate(out):
        name = Path(c["to"]).name
        if states[c["row"]] == "missing":
            c["why"] = (name, "is missing, so it cannot be compared.")
        elif states[c["row"]] == "changed":
            c["why"] = (name, "changed after this run wrote it. A comparison would show edits this run did not make.")
        elif not c["from"] or not c["from"].endswith(_CUTS):
            c["why"] = (name, "was built new in this run, so there is no earlier cut to compare it with.")
        elif journal.file_hash(c["from"]) != c["from_sha"]:
            c["why"] = (Path(c["from"]).name, "is not as it was when the run began, so there is nothing to compare with.")
        elif n >= MAX_COMPARED:
            c["why"] = (name, "is one version more than this page compares. Use diagnose changes_since.")
        else:
            try:
                c["result"] = changes.compare(c["from"], c["to"])
            except (ValueError, ParseError, OSError) as exc:
                c["why"] = (name, f"could not be compared: {exc}")
    return out


def build(
    filepath: str,
    *,
    request: str = "",
    gap_minutes: float = DEFAULT_GAP_MINUTES,
    since: Optional[float] = None,
    check: Callable[[str], dict],
    now: Optional[float] = None,
) -> Optional[dict]:
    """The facts of the last run in *filepath*'s folder, or ``None`` when the
    journal holds nothing for it. ``check`` runs the timeline checks on one
    file and answers ``{"verdict", "issues": [(verdict, where, what)]}``."""
    rows = journal.records(filepath)
    first = pick_run(rows, gap_minutes, since)
    if first >= len(rows):
        return None
    place = {id(r): i for i, r in enumerate(rows)}
    order = [place[id(r)] for r in journal.undoable(rows)]
    steps, states = [], {}
    for i in range(first, len(rows)):
        row = rows[i]
        states[i], words = _state(rows, i, first)
        help_words, call = _undo_help(rows, i, first, states[i], filepath, order)
        said = f"{row.get('tool', '')} {row.get('action', '')}".strip()
        steps.append({
            "n": i - first + 1, "when": _when(row.get("ts", 0)), "what": said,
            "input": _end(row, "output" if row.get("action") == "undo" else "input")[0] or "",
            "output": "" if row.get("action") == "undo" else _end(row, "output")[0] or "",
            "settings": _settings(row), "state": states[i], "now": words, "undo": help_words, "undo_call": call,
        })
    compared = _comparisons(rows, first, states)
    wrote = [i for i in range(first, len(rows)) if _is_cut(rows[i])]

    checks = {"now": None, "recorded": [], "reviewed": None, "approved": None, "final": ""}
    standing = [c for c in compared if states[c["row"]] == "ok"]
    final = standing[0]["to"] if standing else ""
    final_sha = journal.file_hash(final) if final else None
    if final:
        checks["final"] = final
        checks["now"] = check(final)
        checks["reviewed"] = journal.reviewed(final) is not None
        checks["approved"] = any(r.get("action") == "approve" and _end(r, "input")[1] == final_sha for r in rows)
    for step, row in zip(steps, rows[first:]):
        if row.get("tool") == "preview" or row.get("action") == "preview_render":
            checks["recorded"].append({
                "step": step["n"], "what": step["what"], "of": step["input"],
                "final": bool(final_sha) and _end(row, "input")[1] == final_sha})

    if since is not None:
        rule = f"A run here is every operation recorded for this folder since {_when(since)}, the time asked for."
    else:
        rule = (f"A run is a stretch of operations recorded for this folder. It ends where more than "
                f"{plural(int(gap_minutes), 'minute')} pass with nothing recorded.")
    if first:
        rule += f" {plural(first, 'earlier operation')} left out; organize history lists them."
    return {
        "folder": str(Path(filepath).parent), "request": str(request or ""), "rule": rule,
        "made": _when(time.time() if now is None else now), "steps": steps, "compared": compared,
        "wrote_cuts": bool(wrote), "all_undone": bool(wrote) and all(states[i] == "undone" for i in wrote),
        "checks": checks,
    }


# -- wording shared by both forms ----------------------------------------------

def _span(facts: dict) -> str:
    a, b = facts["steps"][0]["when"], facts["steps"][-1]["when"]
    return f"{plural(len(facts['steps']), 'operation')}, {a}" + (f" to {b}" if a != b else "")


def _nothing_compared(facts: dict) -> str:
    if facts["all_undone"]:
        return "Every version this run wrote was undone, so the cut is as it was before the run."
    if facts["wrote_cuts"]:
        return "No version this run wrote is still standing, so there is nothing to compare."
    return "This run wrote no new version of the cut."


def _check_parts(facts: dict) -> list[list]:
    """Each line as pieces: a plain string, or ("path", name)."""
    c, lines = facts["checks"], []
    if c["now"] is None:
        lines.append(["No final version is standing, so nothing was checked for this page."])
    else:
        name = ("path", Path(c["final"]).name)
        lines.append(["Run just now, for this page, on ", name, f". {c['now']['verdict']}"])
        lines += [["", f"{v} at {where or 'the timeline'}: {what}"] for v, where, what in c["now"]["issues"][:10]]
        if len(c["now"]["issues"]) > 10:
            lines.append([f"and {plural(len(c['now']['issues']) - 10, 'more finding')}: run diagnose validate_timeline."])
        lines.append(["A rendered preview of ", name, " as it is now is on record."] if c["reviewed"]
                     else ["No rendered preview of ", name, " as it is now is on record."])
        lines.append(["Approved: ", name, " as it is now."] if c["approved"] else ["Not approved: ", name, "."])
    for r in c["recorded"]:
        which = "the final version" if r["final"] else "not the final version"
        lines.append([f"Step {r['step']}, {r['what']}, was made from ", ("path", Path(r["of"]).name),
                      f", {which}. The journal records that it was made, not what it showed."])
    return lines


# -- Markdown ------------------------------------------------------------------

def _name(path: str, cell: bool = False) -> str:
    return md_code(Path(path).name, cell) if path else ""


def _md_line(pieces: list) -> str:
    return "".join(md_code(p[1]) if isinstance(p, tuple) else md_text_keep(p) for p in pieces)


def md_text_keep(text: str) -> str:
    """``md_text`` that keeps a leading or trailing space between pieces."""
    lead, tail = text[:len(text) - len(text.lstrip())], text[len(text.rstrip()):]
    return lead + md_text(text) + (tail if text.strip() else "")


def to_markdown(facts: dict) -> str:
    steps = facts["steps"]
    out = ["# Receipt", "", f"{md_code(facts['folder'])}, {_span(facts)}.", "", facts["rule"], "", "## Asked", ""]
    if facts["request"].strip():
        out += [f"> {md_text(line)}".rstrip() + "  " for line in facts["request"].splitlines()]
    else:
        out += ["Request not recorded. The operations were:", ""]
        out += [f"- {md_text(s['what'])}" for s in steps]
    out += ["", "## Done", "", "| Step | When | Operation | From | To | Now |", "|---|---|---|---|---|---|"]
    for s in steps:
        what = md_text(s["what"]) + (f" ({md_text(s['settings'])})" if s["settings"] else "")
        out.append(f"| {s['n']} | {s['when']} | {what} | {_name(s['input'], True)} | {_name(s['output'], True)} | {md_text(s['now'])} |")
    out += ["", "## Changed", ""]
    if not facts["compared"]:
        out.append(_nothing_compared(facts))
    for c in facts["compared"]:
        if c["result"] is None:
            out += [f"{md_code(c['why'][0])} {md_text(c['why'][1])}", ""]
            continue
        found = c["result"]["changes"]
        out += [f"{_name(c['from'])} to {_name(c['to'])}. {md_text(c['result']['summary'])}", ""]
        out += [f"- {md_text(x['text'])}" for x in found[:MAX_CHANGES]]
        if len(found) > MAX_CHANGES:
            out.append(f"- and {plural(len(found) - MAX_CHANGES, 'more change')}: run diagnose changes_since.")
        out.append("")
    out += ["", "## Checks", ""]
    out += [f"- {_md_line(p)}" if p[0] else f"  - {_md_line(p[1:])}" for p in _check_parts(facts)]
    out += ["", "## Undo", "",
            f"Undo moves a file aside and deletes nothing. The numbers were counted on {facts['made']}; "
            "after any new operation, make a new receipt.", ""]
    for s in steps:
        call = f" {md_code(s['undo_call'])}" if s["undo_call"] else ""
        out.append(f"- Step {s['n']}, {md_text(s['what'])}. {md_text(s['undo'])}{call}")
    out += ["", "## Not on this page", ""] + [f"- {line}" for line in NOT_HERE]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(out)).rstrip() + "\n"


# -- HTML ----------------------------------------------------------------------

STYLE = f"""  {palette.css_root()}
  * {{ box-sizing: border-box; }}
  body {{ margin: 0; background: var(--ground); color: var(--ink); overflow-wrap: anywhere;
    font: 16px/1.5 -apple-system, BlinkMacSystemFont, "Helvetica Neue", Helvetica, Arial, sans-serif; }}
  main {{ max-width: 760px; margin: 0 auto; padding: 32px 20px 64px; }}
  h1 {{ font-size: 32px; line-height: 1.15; margin: 0 0 12px; }}
  h2 {{ font-size: 20px; line-height: 1.25; margin: 40px 0 12px; padding-top: 12px; border-top: 2px solid var(--accent); }}
  p {{ margin: 0 0 12px; }}
  .quiet {{ color: var(--mute); }}
  .asked {{ font-size: 20px; line-height: 1.4; white-space: pre-wrap; margin: 0; }}
  ol, ul {{ margin: 0 0 12px; padding: 0; list-style: none; }}
  li {{ padding: 10px 0; border-bottom: 1px solid var(--line); }}
  li ul {{ margin: 4px 0 0; }}
  .plain li {{ padding: 6px 0; }}
  .step {{ display: grid; grid-template-columns: 32px 1fr; }}
  .step .n {{ font-weight: 600; color: var(--accent); }}
  .step p {{ margin: 0; }}
  .bad {{ color: var(--danger); font-weight: 600; }}
  .strong {{ font-weight: 600; }}
  code {{ font: 14px/1.5 ui-monospace, Menlo, Consolas, monospace; }}
  code.call {{ display: block; margin-top: 4px; padding: 8px 10px; background: var(--panel); border: 1px solid var(--line); }}
  @media (min-width: 700px) {{ main {{ padding-top: 56px; }} h1 {{ font-size: 44px; }} }}
"""

_STATE_CLASS = {"missing": "bad", "changed": "strong", "undone": "strong", "over": "strong"}


def _h(value) -> str:
    return html.escape(str(value), quote=True)


def _code(path: str) -> str:
    return f"<code>{_h(Path(path).name)}</code>" if path else ""


def _html_line(pieces: list) -> str:
    return "".join(f"<code>{_h(p[1])}</code>" if isinstance(p, tuple) else _h(p) for p in pieces)


def to_html(facts: dict) -> str:
    steps = facts["steps"]
    b = ["<h1>Receipt</h1>", f"<p><code>{_h(facts['folder'])}</code><br>{_h(_span(facts))}</p>",
         f'<p class="quiet">{_h(facts["rule"])}</p>', "<h2>Asked</h2>"]
    if facts["request"].strip():
        b.append(f'<p class="asked">{_h(facts["request"])}</p>')
    else:
        b.append("<p>Request not recorded. The operations were:</p><ul class=\"plain\">")
        b += [f"<li>{_h(s['what'])}</li>" for s in steps]
        b.append("</ul>")
    b.append("<h2>Done</h2><ol>")
    for s in steps:
        way = " to ".join(filter(None, (_code(s["input"]), _code(s["output"]))))
        css = _STATE_CLASS.get(s["state"], "quiet")
        b.append(f'<li class="step"><span class="n">{s["n"]}</span><div><p class="strong">{_h(s["what"])}</p><p>{way}</p>'
                 + (f'<p class="quiet">{_h(s["settings"])}</p>' if s["settings"] else "")
                 + f'<p><span class="quiet">{_h(s["when"])}, now </span><span class="{css}">{_h(s["now"])}</span></p></div></li>')
    b.append("</ol><h2>Changed</h2>")
    if not facts["compared"]:
        b.append(f"<p>{_h(_nothing_compared(facts))}</p>")
    for c in facts["compared"]:
        if c["result"] is None:
            b.append(f"<p><code>{_h(c['why'][0])}</code> {_h(c['why'][1])}</p>")
            continue
        found = c["result"]["changes"]
        b.append(f"<p>{_code(c['from'])} to {_code(c['to'])}<br><span class=\"strong\">{_h(c['result']['summary'])}</span></p>")
        rows = [_h(x["text"]) for x in found[:MAX_CHANGES]]
        if len(found) > MAX_CHANGES:
            rows.append(f"and {plural(len(found) - MAX_CHANGES, 'more change')}: run diagnose changes_since.")
        if rows:
            b.append('<ul class="plain">' + "".join(f"<li>{r}</li>" for r in rows) + "</ul>")
    b.append('<h2>Checks</h2><ul class="plain">')
    for pieces in _check_parts(facts):
        bad = ' class="bad"' if not pieces[0] and pieces[1].startswith("FAIL") else ""
        b.append(f"<li{bad}>{_html_line(pieces)}</li>")
    b.append("</ul><h2>Undo</h2>")
    b.append(f"<p>Undo moves a file aside and deletes nothing. The numbers were counted on {_h(facts['made'])}; "
             "after any new operation, make a new receipt.</p><ol>")
    for s in steps:
        call = f'<code class="call">{_h(s["undo_call"])}</code>' if s["undo_call"] else ""
        b.append(f'<li class="step"><span class="n">{s["n"]}</span><div><p>{_h(s["what"])}. {_h(s["undo"])}</p>{call}</div></li>')
    b.append('</ol><h2>Not on this page</h2><ul class="plain quiet">')
    b += [f"<li>{_h(line)}</li>" for line in NOT_HERE]
    b.append("</ul>")
    return (
        '<!DOCTYPE html>\n<html lang="en">\n<head>\n<meta charset="utf-8">\n'
        "<meta http-equiv=\"Content-Security-Policy\" content=\"default-src 'none'; style-src 'unsafe-inline'\">\n"
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f"<title>Receipt: {_h(Path(facts['folder']).name)}</title>\n<style>\n{STYLE}</style>\n</head>\n<body>\n<main>\n"
        + "\n".join(b) + "\n</main>\n</body>\n</html>\n"
    )


def free_path(filepath: str) -> str:
    """``<cut>_receipt.html`` beside the cut, numbered past any that exist."""
    cut = Path(filepath)
    for n in range(1, 1000):
        path = cut.with_name(f"{cut.stem}_receipt{'' if n == 1 else f'_{n}'}.html")
        if not path.exists():
            return str(path)
    raise ValueError(f"too many receipts beside {cut.name}; give output_path")
