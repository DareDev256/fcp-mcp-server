"""``changes_since`` (diagnose group): what changed since you approved a cut.

The comparison is ``fcpxml.changes``. This module finds the baseline: the one
given, or the approved version in the journal (``organize`` ``approve``). An
approval is a path and a hash, so an approved file that was saved over or
moved is refused by name: comparing with whatever is there now would answer a
different question.
"""

import json
import time
from pathlib import Path

import tools
from fcpxml import changes, journal
from fcpxml.mcp_compat import ToolReply
from tools._common import text_result

_GIVE_ONE = 'or pass baseline, the path of the FCPXML to compare with.'


def _call(filepath: str) -> str:
    return "organize " + json.dumps({"action": "approve", "args": {"filepath": filepath}}, ensure_ascii=False)


def _approved_baseline(filepath: str) -> tuple[str, str]:
    """(path, a line saying which approval) or ValueError in plain words."""
    if not journal.enabled():
        raise ValueError("the journal is off (FCP_MCP_JOURNAL), so no approval is on record. Turn it on, " + _GIVE_ONE)
    row = journal.last_approval(filepath)
    if row is None:
        raise ValueError(f"no approved version is on record for the folder of {Path(filepath).name}. "
                         f"When the user approves a cut, record it with {_call(filepath)}, {_GIVE_ONE}")
    path, sha = row["input"]["path"], row["input"]["sha256"]
    now = journal.file_hash(path)
    when = time.strftime("%Y-%m-%d %H:%M", time.localtime(row["ts"]))
    if now is None:
        raise ValueError(f"the version you approved on {when}, {path}, is no longer there. Put it back, {_GIVE_ONE}")
    if now != sha:
        raise ValueError(f"{path} is not the version you approved on {when} any more.\n"
                         f"approved sha256: {sha}\ncurrent sha256:  {now}\n"
                         f"The journal keeps the hash, not a copy. If you have that version elsewhere, "
                         f"pass it as baseline; or approve a cut again.")
    return path, f"Compared with the version you approved on {when}."


async def handle_changes_since(args: dict) -> list:
    srv = tools.server_module()
    kinds = (".fcpxml", ".fcpxmld")
    filepath = srv._validate_filepath(args["filepath"], kinds)
    form = args.get("format", "text")
    if form not in ("text", "json"):
        raise ValueError(f"format must be text or json, got {form!r}")
    if args.get("baseline"):
        baseline, lead = srv._validate_filepath(args["baseline"], kinds), ""
    else:
        try:
            baseline, lead = _approved_baseline(filepath)
            baseline = srv._validate_filepath(baseline, kinds)
        except ValueError as exc:
            return text_result(f"Refused: {exc}")
    result = changes.compare(baseline, filepath)
    if form == "json":
        body = json.dumps(result, ensure_ascii=False, indent=2)
    else:
        body = changes.render(result) + (f"\n{lead}\n" if lead else "")
    return ToolReply(text_result(body), result)
