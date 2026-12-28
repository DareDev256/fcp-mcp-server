"""The watch tool group — the loop's return path.

Every message that can end in a wait names the exact keystroke that ends it.
An operator staring at a stalled prompt with no instruction is the failure mode
this group exists to remove, not to reproduce.
"""

import asyncio
import os
from datetime import datetime
from pathlib import Path
from typing import Any, Dict

import tools
from fcpxml import bridges, fcp_fetch, fcp_library, interactive, live
from fcpxml.diff import compare_timelines, format_diff
from fcpxml.watchfolder import Watcher, default_watch_dir
from tools._common import text_result

# Module-level because a watcher must survive between tool calls. The MCP server
# is one long-lived process serving one operator; a per-call watcher would
# re-baseline every time and could never detect anything.
_STATE: Dict[str, Any] = {}
# The person said yes to Final Cut coming forward. Outlives watch_stop.
_SCREEN: Dict[str, bool] = {}


async def handle_watch_start(args: dict):
    directory = args.get("directory") or default_watch_dir()
    if not directory:
        return text_result(
            "watch_start needs a directory. Pass 'directory', or set "
            "FCP_WATCH_DIR to your Final Cut Pro export destination."
        )
    srv = tools.server_module()
    roots = srv.READ_ROOTS
    list_roots = roots or (srv.LIST_ROOTS if srv._SANDBOX_ENABLED else None)
    try:
        if list_roots:
            directory = srv._validate_directory(str(directory), allowed_roots=list_roots)
        watcher = Watcher(str(directory), allowed=(lambda path: srv._is_within_roots(path, roots)) if roots else None)
        watcher.baseline()
    except ValueError as exc:
        return text_result(f"Cannot watch: {exc}")

    _STATE["watcher"] = watcher
    _STATE["directory"] = str(directory)
    _STATE["last"] = None
    return text_result(
        f"Watching {directory} for .fcpxml and .fcpxmld exports.\n"
        f"{bridges.describe()}"
    )


async def handle_watch_status(args: dict):
    watcher = _STATE.get("watcher")
    if watcher is None:
        return text_result("Not watching. Run watch_start first.")
    lines = [f"Watching {_STATE['directory']}"]
    lines.append(
        f"Last export seen: {_STATE['last']}" if _STATE.get("last")
        else "No export seen yet."
    )
    lines.append(bridges.describe())
    return text_result("\n".join(lines))


async def handle_watch_stop(args: dict):
    if _STATE.get("watcher") is None:
        return text_result("Not watching.")
    directory = _STATE.get("directory")
    _STATE.clear()
    return text_result(f"Stopped watching {directory}.")


async def handle_watch_pull(args: dict):
    watcher = _STATE.get("watcher")
    if watcher is None:
        return text_result("Not watching. Run watch_start first.")

    try:
        timeout = float(args.get("timeout", 120.0))
    except (TypeError, ValueError):
        return text_result(f"timeout must be a number, got {args.get('timeout')!r}")

    try:
        found = watcher.pull(timeout=timeout)
    except ValueError as exc:
        return text_result(str(exc))
    if found is None:
        return text_result(
            f"No export in {timeout:.0f}s. In Final Cut Pro: File > Export XML "
            f"(Cmd-E) into {_STATE['directory']}, then run watch_pull again."
        )

    previous = _STATE.get("last")
    _STATE["last"] = found
    lines = [f"Export detected: {found}"]

    if (previous and previous != found and watcher.allows_export(Path(previous))
            and watcher.allows_export(Path(found)) and Path(previous).exists()):
        try:
            lines.append(format_diff(compare_timelines(previous, found)))
        except (ValueError, OSError) as exc:
            lines.append(f"Could not diff against {previous}: {exc}")
    else:
        lines.append(
            "No previous export to diff against — this one is the baseline. "
            "Export again after your next change and watch_pull will show the "
            "difference."
        )
    return text_result("\n".join(lines))


def _fetch_folder(args: dict) -> Path:
    """Where a fetched project goes: the folder asked for, else the watch
    folder, the projects folder, or ~/Movies/Fetched from Final Cut."""
    srv = tools.server_module()
    asked = args.get("directory") or default_watch_dir() or os.environ.get("FCP_PROJECTS_DIR")
    if asked is None and srv.LIST_ROOTS:
        asked = srv.LIST_ROOTS[0]
    if asked is None:
        # Created when there is something to put in it, not before.
        return Path.home() / "Movies" / "Fetched from Final Cut"
    return Path(srv._validate_directory(os.path.expanduser(asked), allowed_roots=srv.LIST_ROOTS or None))


async def _may_take_the_screen() -> bool:
    """Ask once per server that Final Cut may come forward, where a dialog can
    be shown. Where it cannot, the tool call itself is the person's yes."""
    if _SCREEN.get("ok") or not interactive.can_ask():
        return True
    answer = await interactive.ask(
        "screen",
        "To fetch the open project, Final Cut Pro comes to the front for a few seconds while File > Export XML is "
        "pressed for you. Nothing in your project changes. Go ahead?",
        interactive.choice_schema("screen", "Final Cut Pro", [
            ("yes", "Yes, now and for the rest of this session"), ("no", "No")]),
    )
    if answer.unavailable or answer.value("screen") == "yes":
        _SCREEN["ok"] = True
        return True
    return False


def _fetched_reply(project: str, when: datetime, path: str, detail: str) -> str:
    return (f"Project: {project}\nFetched: {when:%Y-%m-%d %H:%M:%S %Z}\nFile: {path}\n{detail}\n"
            "Edits are written to new files beside it; push_to_fcp sends one back.")


async def handle_fetch_open_project(args: dict):
    folder = _fetch_folder(args)
    if not await _may_take_the_screen():
        return text_result("Not fetched: you said no in the dialog. Nothing was opened.")
    try:
        got = await asyncio.to_thread(fcp_fetch.fetch, folder, args.get("project") or None)
    except fcp_fetch.FetchRefusedError as exc:
        return text_result(f"Not fetched: {exc}")
    tools.server_module()._validate_output_path(got.path, anchor_dir=str(folder))
    return text_result(_fetched_reply(got.project, got.exported_at, got.path,
                                      f"FCPXML {got.fcpxml_version}, exported by Final Cut Pro from its open timeline."))


async def handle_fetch_project(args: dict):
    folder = _fetch_folder(args)
    now = datetime.now().astimezone()
    try:
        library = args.get("library") or live.resolve_library_target(None)
    except RuntimeError:
        return text_result("Not fetched: pass library=/path/to/Your.fcpbundle (Final Cut Pro is closed, or has "
                           "more than one library open).")
    srv = tools.server_module()
    # A library open in Final Cut is the editor's own choice; one named in the call stays inside the allowed folders.
    roots = srv.READ_ROOTS or srv.LIST_ROOTS
    library = srv._validate_directory(os.path.expanduser(library), allowed_roots=roots if args.get("library") else None)
    try:
        got, target = await asyncio.to_thread(fcp_library.export_project, library, folder,
                                              args.get("project") or None, args.get("event") or None, now)
    except fcp_library.LibraryReadError as exc:
        return text_result(f"Not fetched: {exc}")
    tools.server_module()._validate_output_path(str(target), anchor_dir=str(folder))
    return text_result(_fetched_reply(
        got.name, now, str(target),
        f"From event {got.event} in {Path(library).name}, last changed {got.modified or 'unknown'}. "
        "This is what Final Cut has saved; an edit from the last moments may not be in it yet."))


ACTIONS = {
    "fetch_open_project": handle_fetch_open_project,
    "fetch_project": handle_fetch_project,
    "watch_start": handle_watch_start,
    "watch_status": handle_watch_status,
    "watch_stop": handle_watch_stop,
    "watch_pull": handle_watch_pull,
}

DESCRIPTION = (
    "Get projects from Final Cut. fetch_open_project(project?): the open "
    "timeline. fetch_project(library?, project?, event?): a saved one. "
    "watch_*: diff manual exports."
)
