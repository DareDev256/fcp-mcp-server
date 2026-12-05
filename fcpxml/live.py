"""Live mode v1 — officially-supported control of a running Final Cut Pro.

This module is the first piece of the dual-mode (XML + Live) architecture
(see docs/CAPABILITY-AUDIT-2026-06.md).  Everything here rides Apple's
sanctioned surfaces only — no injection, no private APIs, no accessibility
scripting:

- **push_to_fcp** — programmatic FCPXML *import* via the Open Document
  Apple event, Apple's documented zero-click ingestion path.  Behavior is
  steered by an ``<import-options>`` element injected into the document
  (library location, suppress warnings, copy assets).

Live-verified findings that shape the contract:

1. **An import with no library location does nothing, silently.**
   *Re-verified FCP 12.3, 2026-09-05; this replaces the 12.2 finding, which
   said a missing location raises a modal "Open Library" picker that blocks
   the Apple event.* On 12.3 there is no picker and no block: osascript
   returns 0, FCP stays exactly as it was, and nothing is imported. The
   12.2 behaviour cannot be relied on, so the contract no longer assumes a
   human will be asked. ``push_to_fcp`` resolves a real target up front via
   ``resolve_library_target`` and refuses when it cannot, rather than
   sending a document with nowhere to land.

   Given a ``.fcpbundle`` path that does not exist, FCP still silently
   creates the library plus a dated event and imports (12.3, confirmed) —
   which is why library creation stays an explicit argument and is never a
   default. ``inject_import_options`` normalises the location to
   ``.fcpbundle``; a bare path or ``.fcplibrary`` does not auto-create.
   *FCP 12.4, 2026-11-16:* the picker is back for a document with no
   location (``open -a`` on a bare FCPXML shows "Which library do you want
   to import ... into?"), and a document whose ``<import-options>`` carries
   the location imports with no picker. That holds for Launch Services'
   ``open`` too, which needs no Automation grant: when Apple Events are
   blocked (a pending "wants access to control Final Cut Pro" prompt held
   every event for the full timeout), ``push_to_fcp`` sends the copy with
   ``open`` and proves the import from the library bundle on disk
   (``<event>/<project>/CurrentVersion.fcpevent``).
2. **Media-identity collisions** — importing a project whose media already
   exists in the target library fails with "the media already exists with a
   unique identifier".  Push into a fresh library, or reuse the exact asset
   IDs FCP already holds.
- **list_fcp_libraries** — FCP 12's AppleScript dictionary is read-only
  library inspection (suite ``com.apple.FinalCut.library.inspection``);
  we use it to enumerate open libraries → events → projects.

The asymmetry is structural: import is scriptable, but Apple offers NO
programmatic export — reading back the user's current timeline still
requires a manual File > Export XML.  Live mode therefore *pushes*;
round-trips come back through the XML tools.

macOS notes: ``osascript`` targeting Final Cut Pro requires the host
process to hold an Apple Events automation grant (System Settings →
Privacy & Security → Automation) — the first call triggers the consent
prompt.  ``tell application "Final Cut Pro"`` launches FCP if it is not
already running; ``list_fcp_libraries`` checks first and declines to
launch, while ``push_to_fcp`` launching FCP is the point.
"""

import subprocess
import tempfile
import time
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from fcpxml.words import noun

from .words import plural
from .writer import FCPXMLModifier

_OSASCRIPT_TIMEOUT_SECONDS = 120  # FCP cold-launch + import can be slow
_FCP_BUNDLE_ID = "com.apple.FinalCut"

# The free trial is its own app, with its own name and bundle id
# (com.apple.FinalCutTrial) and the same scripting dictionary.
_FCP_APP_NAMES = ("Final Cut Pro", "Final Cut Pro Trial")
_APPLICATIONS = Path("/Applications")


def fcp_app_name() -> str:
    """The name of the Final Cut Pro to drive.

    AppleScript, pgrep and open all address an app by its name, and with only
    the trial installed nothing answers to "Final Cut Pro" (osascript: -1728).
    The full app wins when both are installed; when neither is found in
    /Applications the usual name is kept and the commands behave as before.
    """
    for name in _FCP_APP_NAMES:
        if (_APPLICATIONS / f"{name}.app").is_dir():
            return name
    return _FCP_APP_NAMES[0]

# Field separators for AppleScript list output — ASCII unit/record
# separators cannot appear in user-facing library/project names.
_FIELD_SEP = "\x1f"
_RECORD_SEP = "\x1e"


def _applescript_quote(value: str) -> str:
    """Escape a string for embedding in a double-quoted AppleScript literal."""
    return value.replace("\\", "\\\\").replace('"', '\\"')


_PROBE_TIMEOUT_SECONDS = 10
_BLOCK_MEMORY_SECONDS = 60
_fcp_answered = False
_blocked_until = 0.0


class FCPAutomationBlockedError(RuntimeError):
    """Final Cut Pro is not answering Apple Events; the message says why."""


def pending_consent_prompt(app: str = "Final Cut Pro") -> Optional[str]:
    """The text of a macOS "wants access to control <app>" prompt that is
    waiting for a click, in whatever language macOS is set to, or None.

    Found 2026-11-16 on FCP 12.4: every Apple Event to Final Cut sat
    unanswered for the full 120 s timeout because macOS was holding an
    Automation consent prompt ("tmux wants access to control Final Cut
    Pro") off to the side of the screen. Nothing said so.
    """
    script = (
        'tell application "System Events"\n'
        '  if not (exists process "UserNotificationCenter") then return ""\n'
        '  set out to ""\n'
        '  repeat with w in windows of process "UserNotificationCenter"\n'
        '    repeat with t in static texts of w\n'
        '      try\n'
        '        set out to out & (value of t as text) & linefeed\n'
        '      end try\n'
        '    end repeat\n'
        '  end repeat\n'
        '  return out\n'
        'end tell'
    )
    try:
        proc = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=8)
    except (OSError, subprocess.TimeoutExpired):
        return None
    # The sentence is macOS's and follows the system language ("wants access
    # to control" is only its English form), while the app's name is the same
    # in every language. UserNotificationCenter shows nothing but system
    # alerts, so a line there naming the app is the prompt, whatever it is
    # written in; the first such line is its headline.
    for line in (proc.stdout or "").splitlines():
        if app in line:
            return line.strip()
    return None


def _blocked_message(prompt: Optional[str]) -> str:
    if prompt:
        return (f"Final Cut Pro is not answering because macOS is waiting for a permission click: "
                f"\"{prompt}\" Click Allow (the confirming button, named in your system language) "
                f"in that dialog (it can sit behind other windows), "
                f"or grant it later in System Settings > Privacy & Security > Automation, then try again.")
    return (f"Final Cut Pro did not answer an Apple Event within {_PROBE_TIMEOUT_SECONDS}s. "
            "Check for a permission dialog, a modal sheet in Final Cut, or a library still opening.")


def _probe_fcp() -> None:
    """A cheap Apple Event first, so a blocked Final Cut fails in seconds with
    the reason, not after the 120 s import timeout."""
    global _fcp_answered, _blocked_until
    if _fcp_answered:
        return
    if time.monotonic() < _blocked_until:
        # Blocked a moment ago: say so now rather than wait out another probe.
        raise FCPAutomationBlockedError(_blocked_message(pending_consent_prompt()))
    try:
        proc = subprocess.run(["osascript", "-e", f'tell application "{fcp_app_name()}" to count libraries'],
                              capture_output=True, text=True, timeout=_PROBE_TIMEOUT_SECONDS)
    except subprocess.TimeoutExpired:
        _blocked_until = time.monotonic() + _BLOCK_MEMORY_SECONDS
        raise FCPAutomationBlockedError(_blocked_message(pending_consent_prompt())) from None
    if proc.returncode == 0:
        _fcp_answered = True


def _run_osascript(script: str) -> subprocess.CompletedProcess:
    if f'tell application "{fcp_app_name()}"' in script:
        _probe_fcp()
    try:
        return subprocess.run(
            ["osascript", "-e", script],
            capture_output=True,
            text=True,
            timeout=_OSASCRIPT_TIMEOUT_SECONDS,
        )
    except subprocess.TimeoutExpired:
        raise FCPAutomationBlockedError(_blocked_message(pending_consent_prompt())) from None


def fcp_is_running() -> bool:
    """True when a Final Cut Pro process is active (no launch side-effect)."""
    proc = subprocess.run(
        ["pgrep", "-x", fcp_app_name()], capture_output=True, text=True
    )
    return proc.returncode == 0


def inject_import_options(
    fcpxml_path: str,
    output_path: str,
    library_location: Optional[str] = None,
    suppress_warnings: bool = True,
    copy_assets: Optional[bool] = None,
) -> str:
    """Write a copy of *fcpxml_path* with an ``<import-options>`` element.

    The DTD requires ``import-options`` as the FIRST child of ``<fcpxml>``
    (``<!ELEMENT fcpxml (import-options?, resources?, ...)>``).  Any
    existing import-options element is replaced.

    Args:
        fcpxml_path: Source ``.fcpxml`` document.
        output_path: Where to write the import-ready copy.
        library_location: Path or ``file://`` URL of the target library
            (FCP creates the library if none exists there).
        suppress_warnings: Suppress non-fatal import warning dialogs.
        copy_assets: True = copy media into the library, False = link
            in place, None = let FCP use its default.

    Returns:
        *output_path*.
    """
    from .safe_xml import safe_parse
    from .writer import write_fcpxml

    tree = safe_parse(fcpxml_path)
    root = tree.getroot()

    for stale in root.findall('import-options'):
        root.remove(stale)

    options = ET.Element('import-options')
    if library_location:
        loc = library_location
        if not loc.startswith('file://'):
            from urllib.parse import quote
            resolved = Path(loc).expanduser()
            # FCP auto-creates a library ONLY when the location carries the
            # .fcpbundle extension (12.2, still true on 12.3). A bare
            # directory or a .fcplibrary path does not auto-create; on 12.3
            # that is a silent no-op rather than the modal picker 12.2
            # raised. Normalise to .fcpbundle.
            if resolved.suffix.lower() != '.fcpbundle':
                resolved = resolved.with_suffix('.fcpbundle')
            loc = 'file://' + quote(str(resolved.resolve()))
        ET.SubElement(options, 'option', key='library location', value=loc)
    ET.SubElement(
        options, 'option',
        key='suppress warnings', value='1' if suppress_warnings else '0',
    )
    if copy_assets is not None:
        ET.SubElement(
            options, 'option',
            key='copy assets', value='1' if copy_assets else '0',
        )
    root.insert(0, options)

    write_fcpxml(root, output_path)
    return output_path



class ImportNotObservedError(RuntimeError):
    """The Apple event was delivered but the import was never seen to land.

    Distinct from a delivery failure: osascript returned 0, FCP accepted the
    Open Document event, and the projects still did not appear in the target
    library. This is the failure that used to be reported as success.
    """


def _document_of(path: Path) -> Path:
    """The XML file behind *path*: a bundle's ``Info.fcpxml``, else *path*."""
    return path / "Info.fcpxml" if path.suffix.lower() == ".fcpxmld" else path


def _projects_in(fcpxml_path: str) -> List[str]:
    """Every ``<project name=...>`` in a document or bundle, in order."""
    from .safe_xml import safe_parse

    root = safe_parse(str(_document_of(Path(fcpxml_path)))).getroot()
    return [p.get("name", "") for p in root.iter("project") if p.get("name")]


def _sent_library_location(send_path: Path) -> Optional[str]:
    """The ``library location`` option the document about to be sent carries."""
    from .safe_xml import safe_parse

    root = safe_parse(str(_document_of(send_path))).getroot()
    for option in root.findall("import-options/option"):
        if option.get("key") == "library location" and option.get("value"):
            return option.get("value")
    return None


def _import_ready_copy(
    path: Path,
    import_copy_path: Optional[str],
    library_location: str,
    suppress_warnings: bool,
    copy_assets: Optional[bool],
) -> Path:
    """Write the copy Final Cut is sent, with ``<import-options>``; return it.

    The original is never touched. A bundle is copied whole, because its
    sidecars are part of the edit, and the options go into the copy's
    ``Info.fcpxml``. With no *import_copy_path* the copy goes to a fresh
    temporary directory.
    """
    is_bundle = path.suffix.lower() == ".fcpxmld"
    if import_copy_path:
        dest = Path(import_copy_path)
    else:
        dest = Path(tempfile.mkdtemp(prefix="fcp-mcp-import-")) / path.name
    if is_bundle:
        if dest.suffix.lower() != ".fcpxmld":
            raise ValueError(
                f"import_copy_path for a bundle must end in .fcpxmld: {dest}"
            )
        if not (path / "Info.fcpxml").resolve().is_relative_to(path.resolve()):
            raise ValueError("Info.fcpxml resolves outside the source bundle")
        FCPXMLModifier._check_bundle_sidecars(path)
        # A copy made here never holds a link, so one in the way was planted
        # and writing through it would change a file somewhere else.
        if dest.is_symlink() or any(p.is_symlink() for p in dest.rglob("*")):
            raise ValueError(f"The existing import copy contains a symlink; remove it first: {dest}")
        # A re-push refreshes the earlier copy in place. A sidecar left over
        # from it is inert, since Final Cut only reads the data files the new
        # Info.fcpxml points at.
        dest.mkdir(parents=True, exist_ok=True)
        FCPXMLModifier._copy_bundle_sidecars(path, dest)
    inject_import_options(
        str(_document_of(path)),
        str(_document_of(dest)),
        library_location=library_location,
        suppress_warnings=suppress_warnings,
        copy_assets=copy_assets,
    )
    return dest


def _same_bundle(a: str, b: str) -> bool:
    """Compare two library paths ignoring trailing slash and case."""
    if not a or not b:
        return False
    return str(Path(a)).rstrip("/").lower() == str(Path(b)).rstrip("/").lower()


def resolve_library_target(library_location: Optional[str] = None) -> str:
    """Decide which library an import should land in.

    Order:
      1. An explicit *library_location* — always wins, and is the ONLY way to
         have FCP create a library that does not exist yet.
      2. Exactly one open library in a running FCP — use its own path.
      3. Refuse, naming the open libraries and the argument to pass.

    Never launches FCP, and never invents a ``~/Movies/<name>.fcpbundle``
    convenience default: creating a library in someone's Movies folder is a
    side effect they did not ask for, and doing it on every push would leave
    an editor with a folder full of libraries they never opened.

    Raises:
        RuntimeError: when no target can be resolved. The message carries the
            open libraries and the exact argument that would disambiguate.
    """
    if library_location:
        return library_location

    if not fcp_is_running():
        raise RuntimeError(
            "No library_location given and Final Cut Pro is not running, so "
            "there is no open library to infer one from. Pass "
            "library_location=/path/to/Your.fcpbundle (a path that does not "
            "exist yet will be created by FCP)."
        )

    libs = [lib for lib in list_fcp_libraries() if lib.get("file")]
    if len(libs) == 1:
        return libs[0]["file"]

    if not libs:
        raise RuntimeError(
            "Final Cut Pro is running but reports no open library with a "
            "resolvable path. Pass library_location=/path/to/Your.fcpbundle."
        )

    names = "\n".join(f"  - {lib['name']}  →  {lib['file']}" for lib in libs)
    raise RuntimeError(
        f"{plural(len(libs), 'library', 'libraries')} are open and none was named, so the import "
        f"target is ambiguous. AppleScript orders `libraries` by internal "
        f"application order, not by which one is frontmost, so guessing here "
        f"would pick the wrong library some of the time. Pass one of:\n"
        f"{names}\n"
        f"as library_location."
    )


def _library_contains(libraries: List[Dict[str, Any]], target: str,
                      projects: Sequence[str]) -> bool:
    """True when *target* holds every one of *projects*."""
    for lib in libraries:
        if not _same_bundle(lib.get("file", ""), target):
            continue
        present = {
            name
            for event in lib.get("events", [])
            for name in event.get("projects", [])
        }
        return all(p in present for p in projects)
    return False


def _denied(stderr: str) -> bool:
    """osascript's refusal when Automation was denied (errAEEventNotPermitted)."""
    return "-1743" in (stderr or "") or "not allowed" in (stderr or "").lower()


def _bundle_path(target: str) -> Optional[Path]:
    """The library's ``.fcpbundle`` folder from a path or file URL, or None."""
    from urllib.parse import unquote, urlparse
    raw = unquote(urlparse(target).path) if target.startswith("file://") else target
    path = Path(raw).expanduser()
    return path if path.suffix == ".fcpbundle" else None


def _projects_on_disk(bundle: Optional[Path]) -> set:
    """Project names inside a library bundle: Final Cut writes each project
    as ``<event>/<project>/CurrentVersion.fcpevent`` (12.4, 2026-11-16)."""
    if bundle is None or not bundle.is_dir():
        return set()
    return {p.parent.name for p in bundle.glob("*/*/CurrentVersion.fcpevent")}


def push_to_fcp(
    fcpxml_path: str,
    library_location: Optional[str] = None,
    suppress_warnings: bool = True,
    copy_assets: Optional[bool] = None,
    import_copy_path: Optional[str] = None,
    verify: bool = True,
    verify_timeout: float = 60.0,
) -> Dict[str, Any]:
    """Send an FCPXML document to Final Cut Pro via the Open Document event.

    This is Apple's documented programmatic-import path: FCP ingests the
    document without any clicks, creating libraries/events as directed by
    ``<import-options>``.  Launches FCP when it isn't running.

    Args:
        fcpxml_path: ``.fcpxml`` file or ``.fcpxmld`` bundle to import.
        library_location: Target library path/URL (created if absent).
        suppress_warnings: Suppress non-fatal import warning dialogs.
        copy_assets: Copy media into the library vs. link in place.
        import_copy_path: Where to write the options-injected copy (a
            ``.fcpxmld`` path for a bundle). Without one the copy goes to a
            fresh temporary directory; a copy is always sent.

    Returns:
        Dict with ``sent`` (path actually opened), ``launched_fcp``
        (whether FCP was started by this call), and ``stdout``.

    Raises:
        RuntimeError: When osascript fails (most commonly a missing
            Automation permission grant for the host process).
    """
    path = Path(fcpxml_path)

    # Resolve the target BEFORE anything is sent. Until v0.25.0 an absent
    # library_location meant no `library location` option was written at all,
    # so FCP received a document with no import target, did nothing, and this
    # function still returned success.
    target = resolve_library_target(library_location)

    # Every document sent carries its target. Until 0.27.1 a .fcpxmld bundle,
    # and any push without an import_copy_path (autopush), was sent with no
    # <import-options>: Final Cut 12.3 raised its "Which library?" picker for
    # a bundle and the Apple event blocked until the osascript timeout
    # (reported by John Palchak), and a flat file silently imported nothing.
    send_path = _import_ready_copy(
        path, import_copy_path, target, suppress_warnings, copy_assets
    )
    if not _sent_library_location(send_path):
        raise RuntimeError(
            f"Refusing to send {send_path}: it carries no library location, "
            f"so Final Cut would ask which library to use or import nothing."
        )

    # What must show up in the target for this to have worked.
    try:
        expected_projects = _projects_in(str(send_path))
    except Exception:
        expected_projects = []

    before = []
    preexisting = []
    if verify and fcp_is_running():
        try:
            before = list_fcp_libraries()
        except RuntimeError:
            before = []
        preexisting = [
            name for name in expected_projects
            if _library_contains(before, target, [name])
        ]

    was_running = fcp_is_running()
    script = (
        f'tell application "{fcp_app_name()}"\n'
        'activate\n'
        f'open POSIX file "{_applescript_quote(str(send_path.resolve()))}"\n'
        'end tell'
    )
    delivered_via, blocked_reason = "apple_event", None
    on_disk_before = set()
    try:
        proc = _run_osascript(script)
    except FCPAutomationBlockedError as blocked:
        # Apple Events are blocked (a pending or refused Automation grant).
        # Launch Services' open needs no grant, and with the library location
        # inside the document Final Cut 12.4 imports with no picker (verified
        # 2026-11-16). Proof then comes from the library bundle on disk.
        bundle = _bundle_path(target)
        if bundle is None:
            raise
        on_disk_before = _projects_on_disk(bundle)
        opened = subprocess.run(["open", "-a", fcp_app_name(), str(send_path.resolve())],
                                capture_output=True, text=True, timeout=30)
        if opened.returncode != 0:
            raise RuntimeError(f"{blocked} Opening the document directly also failed: "
                               f"{opened.stderr.strip()}") from None
        delivered_via, blocked_reason = "open", str(blocked)
        proc = subprocess.CompletedProcess(opened.args, 0, "", "")
    if proc.returncode != 0 and delivered_via == "apple_event" and _denied(proc.stderr):
        # Automation refused outright (-1743, "Don't Allow"): the same
        # Launch Services path as a pending prompt.
        bundle = _bundle_path(target)
        if bundle is not None:
            on_disk_before = _projects_on_disk(bundle)
            opened = subprocess.run(["open", "-a", fcp_app_name(), str(send_path.resolve())],
                                    capture_output=True, text=True, timeout=30)
            if opened.returncode == 0:
                delivered_via = "open"
                blocked_reason = ("Apple Events to Final Cut Pro are not allowed for this process "
                                  "(System Settings > Privacy & Security > Automation); sent with open instead.")
                proc = subprocess.CompletedProcess(opened.args, 0, "", "")
    if proc.returncode != 0:
        stderr = proc.stderr.strip()
        hint = ""
        if "-1743" in stderr or "not allowed" in stderr.lower():
            hint = (
                " — grant Automation permission: System Settings → "
                "Privacy & Security → Automation → allow your terminal/MCP "
                "host to control Final Cut Pro, then retry"
            )
        raise RuntimeError(f"osascript failed: {stderr}{hint}")

    result: Dict[str, Any] = {
        "sent": str(send_path),
        "library_location": target,
        "launched_fcp": not was_running,
        "stdout": proc.stdout.strip(),
        "expected_projects": expected_projects,
        "delivered_via": delivered_via,
    }
    if blocked_reason:
        result["apple_events_blocked"] = blocked_reason

    if delivered_via == "open":
        if not verify or not expected_projects:
            result["verified"] = None
            return result
        if set(expected_projects) & on_disk_before:
            result["verified"] = None
            result["verification_note"] = (
                "a project with that name already existed in the library before this push, "
                "so its presence afterwards proves nothing; import was not verified")
            return result
        bundle = _bundle_path(target)
        deadline = time.monotonic() + verify_timeout
        while True:
            if set(expected_projects) <= _projects_on_disk(bundle):
                result["verified"] = True
                result["verified_by"] = "library bundle on disk"
                return result
            if time.monotonic() >= deadline:
                raise ImportNotObservedError(
                    f"Final Cut Pro was handed the document (Apple Events blocked, sent with open) but "
                    f"{', '.join(repr(n) for n in expected_projects)} never appeared in {bundle} "
                    f"within {verify_timeout:.0f}s.")
            time.sleep(1.0)

    # osascript returning 0 means the Apple event was DELIVERED. It says
    # nothing about whether FCP imported anything. The only reading that
    # separates "imported" from "silently did nothing" is whether the
    # project names now appear in the target library.
    if not verify:
        result["verified"] = None
        return result

    if not expected_projects:
        result["verified"] = None
        result["verification_note"] = (
            "no <project> elements in the document, so there is no name to "
            "watch for; import was not verified"
        )
        return result

    if preexisting:
        result["verified"] = None
        result["verification_note"] = (
            f"project {noun(len(preexisting), 'name')} "
            + ", ".join(repr(n) for n in preexisting)
            + f" already existed in {target} before this push, so their "
            "presence afterwards proves nothing; import was not verified"
        )
        return result

    deadline = time.monotonic() + verify_timeout
    while True:
        try:
            after = list_fcp_libraries()
        except RuntimeError:
            after = []
        if _library_contains(after, target, expected_projects):
            result["verified"] = True
            return result
        if time.monotonic() >= deadline:
            raise ImportNotObservedError(
                f"Final Cut Pro accepted the document but "
                f"{', '.join(repr(n) for n in expected_projects)} was never "
                f"observed in {target} within {verify_timeout:.0f}s. The "
                f"Apple event was delivered; the import was not seen to land. "
                f"Common causes: a media-identity collision (the same media "
                f"already exists in that library under a different id), or a "
                f"modal dialog waiting in FCP.\n"
                f"Sent: {send_path}\n"
                f"Libraries before: {[lib.get('name') for lib in before]}\n"
                f"Libraries now:    {[lib.get('name') for lib in after]}"
            )
        time.sleep(2.0)


def list_fcp_libraries(allow_launch: bool = False) -> List[Dict[str, Any]]:
    """Enumerate open libraries → events → projects via AppleScript.

    Uses FCP 12's read-only scripting dictionary.  By default this
    refuses to launch FCP (``tell application`` would start it);
    pass ``allow_launch=True`` to override.

    Returns:
        List of ``{name, file, events: [{name, projects: [str, ...]}, ...]}``.
        ``file`` is the library bundle's POSIX path, or "" when FCP
        declines to answer for that library.

    Raises:
        RuntimeError: FCP not running (and *allow_launch* False), or
            osascript failure.
    """
    if not allow_launch and not fcp_is_running():
        raise RuntimeError(
            "Final Cut Pro is not running (pass allow_launch=true to start it)"
        )

    # `POSIX path of (file of lib)` raises -1700 on FCP 12.3: `file of lib`
    # answers an HFS alias, not something POSIX path accepts directly. Coerce
    # `as text` first. `out` is also declared OUTSIDE the tell block — inside
    # it, FCP resolves `out` against its own scripting terms and the repeat
    # silently yields nothing.
    script = (
        'set fieldSep to (ASCII character 31)\n'
        'set recSep to (ASCII character 30)\n'
        'set out to ""\n'
        f'tell application "{fcp_app_name()}"\n'
        '  repeat with lib in libraries\n'
        '    set libName to name of lib\n'
        '    set libPath to ""\n'
        '    try\n'
        '      set libPath to POSIX path of ((file of lib) as text)\n'
        '    end try\n'
        '    repeat with evt in (events of lib)\n'
        '      set evtName to name of evt\n'
        '      set projNames to ""\n'
        '      repeat with proj in (projects of evt)\n'
        '        set projNames to projNames & (name of proj) & fieldSep\n'
        '      end repeat\n'
        '      set out to out & libName & fieldSep & libPath & fieldSep '
        '& evtName & fieldSep & projNames & recSep\n'
        '    end repeat\n'
        '    if (count of events of lib) is 0 then\n'
        '      set out to out & libName & fieldSep & libPath & fieldSep & recSep\n'
        '    end if\n'
        '  end repeat\n'
        'end tell\n'
        'return out'
    )
    proc = _run_osascript(script)
    if proc.returncode != 0:
        raise RuntimeError(f"osascript failed: {proc.stderr.strip()}")

    libraries: Dict[str, Dict[str, Any]] = {}
    for record in proc.stdout.strip().split(_RECORD_SEP):
        record = record.strip('\n')
        if not record:
            continue
        fields = record.split(_FIELD_SEP)
        lib_name = fields[0]
        lib_path = fields[1] if len(fields) > 1 else ""
        lib = libraries.setdefault(
            lib_name, {"name": lib_name, "file": lib_path, "events": []}
        )
        if not lib.get("file") and lib_path:
            lib["file"] = lib_path
        if len(fields) >= 3 and fields[2]:
            projects = [p for p in fields[3:] if p]
            lib["events"].append({"name": fields[2], "projects": projects})
    return list(libraries.values())
