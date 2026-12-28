"""The preview tool group — the loop's eyes.

Six actions, one job: let the operator (and the model, which takes no video)
evaluate an edit without opening Final Cut Pro. Since 0.32 every picture
carries the edit's names, timecodes and cuts, drawn by the server
(fcpxml/proofs.py), and comes back as an MCP image block as well as a path.
preview_check is the important one — it reads the SOURCE MEDIA, so a fix is
confirmed from an image rather than from re-parsing our own output.

look (0.40) is the agent checking its own cuts before it says done: one
filmstrip per cut, the clip that ends there and the clip that starts there,
read from the source media like preview_check, for every cut, the ones
named, or the ones whose join changed against ``before`` (an earlier file of
the timeline). A frame of a retimed, compound, multicam or synced clip is
not exact and is marked so in red, never labelled with a source time. It
looks once; repairing and looking again (three passes at most) is the
caller's loop, not the tool's.
"""

import base64
import json
import re
import subprocess
from contextlib import nullcontext
from fractions import Fraction
from pathlib import Path
from typing import BinaryIO

import tools
from fcpxml import filtergraph, journal, media_input, proofs, render
from fcpxml import raster as rs
from fcpxml.words import plural
from tools._common import parse_project, text_result

CMUX_PREVIEW = Path.home() / ".claude" / "hooks" / "cmux-image-preview.mjs"

TIMELINE_WIDTH = 64          # characters of the text timeline's track area
IMAGE_BLOCKS_MAX = 4         # sheet pages returned inline; the rest by path
# One image block's bytes at most. The vision docs (platform.claude.com/docs/
# en/build-with-claude/vision, "Request limits", read 2026-11-13) allow 10 MB
# base64 per image on the Claude API and 5 MB on Bedrock; tool results travel
# through hosts with their own budgets, so a block stays far under both. A
# PNG over this goes inline as a light JPEG (the PNG stays at its path).
IMAGE_BLOCK_MAX_BYTES = 1_500_000


def _open_beside_terminal(paths: list) -> None:
    """Paint artifacts into a pane next to the terminal.

    A path printed in chat is not showing the operator the thing. Failure here
    is cosmetic — the file is written either way — so it must never fail the
    tool call.
    """
    if not paths or not CMUX_PREVIEW.is_file():
        return
    try:
        subprocess.run(
            ["node", str(CMUX_PREVIEW), *[str(p) for p in paths]],
            capture_output=True, timeout=30,
        )
    except (OSError, subprocess.TimeoutExpired):
        pass


def image_block(picture):
    """An MCP image block for a Raster, under IMAGE_BLOCK_MAX_BYTES: the PNG
    when it fits, else a light JPEG (no chroma subsampling), else None."""
    from mcp.types import ImageContent

    if picture is None:
        return None
    for fmt, mime, quality in (("png", "image/png", 0), ("jpg", "image/jpeg", 2), ("jpg", "image/jpeg", 4)):
        data = picture.encode(fmt) if fmt == "png" else picture.encode(fmt, quality)
        if data and len(data) <= IMAGE_BLOCK_MAX_BYTES:
            return ImageContent(type="image", data=base64.b64encode(data).decode("ascii"), mimeType=mime)
    return None


def resource_link(path: str, mime: str, name: str):
    from mcp.types import ResourceLink

    return ResourceLink(type="resource_link", name=name, uri=Path(path).resolve().as_uri(), mimeType=mime)


def _with_images(text: str, pictures: list) -> list:
    blocks = [b for b in (image_block(p) for p in pictures) if b is not None]
    if len(blocks) < len([p for p in pictures if p is not None]):
        text += "\n(An image was over the inline size cap and is returned by path only.)"
    return text_result(text) + blocks


def _seconds(value, field: str) -> Fraction:
    try:
        return Fraction(str(value)).limit_denominator(100000)
    except (ValueError, TypeError, ZeroDivisionError):
        raise ValueError(f"{field} must be a number of seconds, got {value!r}") from None


def _timeline_or_message(filepath: str):
    """Return (timeline, None) or (None, error text)."""
    if not filepath:
        return None, "This action requires 'filepath'."
    try:
        _project, timeline = parse_project(filepath)
    except (ValueError, OSError) as exc:
        return None, f"Could not read {filepath}: {exc}"
    if timeline is None:
        return None, "No timelines found"
    return timeline, None


# An output path that names a protocol ("http://...", "file:...", "pipe:1")
# would reach ffmpeg as a URL, not a file. Absolute paths start with "/", so
# they never match. GHSA-wcpc-pq5j-rgff.
_PROTOCOL_LIKE = re.compile(r"^[A-Za-z][A-Za-z0-9+.\-]*:")


def _checked_output_path(args: dict):
    """Return (validated output path or None, refusal text or None).

    No output_path keeps the private cache default. A supplied one goes
    through the same sandbox as every other write: it must be a local file
    under the timeline's own folder, and it reaches ffmpeg resolved and
    absolute, never as the raw string the caller sent.
    """
    raw = args.get("output_path")
    if raw is None or raw == "":
        return None, None
    raw = str(raw)
    if _PROTOCOL_LIKE.match(raw):
        return None, (
            f"output_path must be a local file path, not a URL or protocol: {raw!r}"
        )
    srv = tools.server_module()
    try:
        source = srv._validate_filepath(args.get("filepath"), (".fcpxml", ".fcpxmld"))
        anchor = Path(source).resolve().parent
        candidate = Path(raw).expanduser()
        if not candidate.is_absolute():
            candidate = anchor / candidate
        checked = srv._validate_output_path(
            str(candidate), anchor_dir=str(anchor), note_output=False,
        )
    except ValueError as exc:
        return None, f"Refused output_path: {exc}"
    return checked, None


def _crossfade_line(transitions) -> list[str]:
    """One line naming the transitions that actually made it into the render.

    Reporting only the substitutions would leave a compiled dissolve looking
    identical to one that was silently dropped.
    """
    if not transitions:
        return []
    kinds = ", ".join(sorted({t.kind for t in transitions}))
    return [f"Crossfades compiled: {len(transitions)} ({kinds})"]


def _describe(result: dict) -> str:
    lines = []
    if result.get("error"):
        lines.append(f"Preview not rendered: {result['error']}")
    else:
        lines.append(f"Rendered: {result['path']} ({result.get('size', '')})".replace(" ()", ""))
        expected, duration = result.get("expected"), result.get("duration")
        if duration is not None and expected is not None:
            lines.append(
                f"Duration {float(duration):.3f}s against an expected "
                f"{float(expected):.3f}s (drift {float(result['drift']):+.3f}s)"
            )
        else:
            # Saying nothing here would let an unverified render read exactly
            # like a verified one.
            lines.append(
                "Duration could NOT be read back — treat this render as UNVERIFIED."
            )
        if result.get("verified") is False and duration is not None:
            lines.append(
                "UNVERIFIED: the render does not match the timeline "
                "(see the drift above and the lane checks below)."
            )
    lines += _crossfade_line(result.get("transitions") or ())
    for label, verdict, detail in result.get("lanes") or ():
        if verdict is True:
            lines.append(f"Seen in the render: {label} ({detail})")
        elif verdict is False:
            lines.append(f"NOT drawn: {label} is not in the render ({detail})")
        else:
            lines.append(f"Not checked: {label} ({detail})")
    for note in result.get("substitutions") or ():
        lines.append(f"Substituted: {note}")
    if result.get("skipped"):
        lines.append("Skipped (media missing): " + ", ".join(result["skipped"]))
    if result.get("burned"):
        lines.append(f"Burned-in copy (timecode, clip names, lane badges; after the lane check): {result['burned']}")
    elif result.get("burn_error"):
        lines.append(f"No burned-in copy: {result['burn_error']}")
    if result.get("poster"):
        lines.append(f"Poster frame: {result['poster']}")
    return "\n".join(lines)


async def handle_preview_render(args: dict):
    timeline, message = _timeline_or_message(args.get("filepath"))
    if timeline is None:
        return text_result(message)
    try:
        height = int(args.get("height", render.DEFAULT_HEIGHT))
    except (TypeError, ValueError):
        return text_result(f"height must be an integer, got {args.get('height')!r}")

    out_path, refusal = _checked_output_path(args)
    if refusal:
        return text_result(refusal)

    result = render.render_proxy(
        timeline, out_path=out_path, height=height,
        burn_in=bool(args.get("burn_in", False)),
    )
    if not result.get("path"):
        return text_result(_describe(result))
    # The proxy lands in the private cache, never under the project's
    # anchor, so it never passes _validate_output_path. This note is the
    # only way the render reaches the ledger — and the review gate.
    journal.note_output(result["path"])
    shown = result.get("burned") or result["path"]
    _open_beside_terminal([shown])
    reply = text_result(_describe(result))
    poster = rs.load(result["poster"]) if result.get("poster") else None
    block = image_block(poster)
    if block is not None:
        reply.append(block)
    reply.append(resource_link(shown, "video/mp4", Path(shown).name))
    return reply


async def handle_preview_sheet(args: dict):
    timeline, message = _timeline_or_message(args.get("filepath"))
    if timeline is None:
        return text_result(message)
    layout = args.get("layout", "desktop")
    if layout not in proofs.LAYOUTS:
        return text_result(f"layout must be one of {', '.join(proofs.LAYOUTS)}, got {layout!r}")

    graph = filtergraph.compile_timeline(timeline)
    sheet = proofs.contact_sheet(timeline, graph, render.cache_dir(), layout=layout,
                                 filepath=str(args.get("filepath")))
    if not sheet["pages"]:
        return text_result("No contact sheet: ffmpeg is not on PATH, or the timeline has no clips.")
    _open_beside_terminal(sheet["pages"])
    cells = sheet["cells"]
    fps = getattr(timeline, "frame_rate", 24) or 24
    lines = [f"Contact sheet ({layout}): {proofs.counts_label(timeline)} on {plural(len(sheet['pages']), 'page')}, "
             f"{plural(sheet['per_page'], 'cell')} a page.",
             f"Duration: {proofs.timecode(graph.total, fps)} · "
             f"{proofs.length_label(proofs.frame_number(graph.total, fps))}"]
    lines += [f"Page {i + 1}: {p}" for i, p in enumerate(sheet["pages"])]
    nominal = proofs.nominal_fps(fps)
    lines.append("Clips: " + "; ".join(
        f"#{c.index}{f' L{c.lane}' if c.lane else ''} {c.name} rec {proofs.frames_timecode(c.start, nominal)} "
        f"{proofs.length_label(c.frames)}" + (" (media missing)" if c.missing else "") for c in cells))
    lines += _crossfade_line(graph.transitions)
    for note in graph.substitutions:
        lines.append(f"Substituted: {note}")
    if sheet["problems"]:
        lines.append("Legibility: " + "; ".join(sheet["problems"]))
    return _with_images("\n".join(lines), sheet["rasters"][:IMAGE_BLOCKS_MAX])


def _source_fps(source: str, media_file: BinaryIO | None) -> Fraction:
    info = render.probe_source(source, media_file=media_file)
    if media_file is not None and info is None:
        raise ValueError(
            f"Cannot preview {source} with FCP_PROJECTS_DIRS set. "
            "Use a self-contained media file and FFmpeg 6.1 or newer with fd protocol support."
        )
    return info.fps if info and info.fps else Fraction(24)


def _open_preview_input(source: str, confined: bool):
    if not confined:
        return nullcontext()
    return media_input.open_input(source, tools.server_module().READ_ROOTS)


async def handle_preview_frame(args: dict):
    source, at = args.get("source"), args.get("at")
    if not source or at is None:
        return text_result("preview_frame requires 'source' and 'at' (seconds).")
    srv = tools.server_module()
    confined = bool(srv.READ_ROOTS)
    if confined:
        source = srv._validate_media_src(source)
    try:
        position = _seconds(at, "at")
        target = str(render.cache_dir() / "frame.png")
        with _open_preview_input(source, confined) as media_file:
            fps = _source_fps(source, media_file)
            written = render.render_frame(source, proofs.frame_seek(position, fps), target, media_file=media_file)
    except (ValueError, OSError, media_input.MediaToolError) as exc:
        return text_result(str(exc))

    if not written:
        return text_result(
            f"No frame extracted from {source}. Check the file exists and that "
            "ffmpeg is on PATH."
        )
    picture = rs.load(written)
    text = f"Frame at {at}s: {written}"
    if args.get("burn") and picture is not None:
        lines = proofs.frame_lines(source, position, fps)
        proofs.burn_chip(picture, lines)
        picture.save(written)
        text += f" (burned in: {''.join(t for t, _ in lines[0])})"
    _open_beside_terminal([written])
    return _with_images(text, [proofs.fit_for_model(picture)])


async def handle_preview_check(args: dict):
    source = args.get("source")
    start, end = args.get("start"), args.get("end")
    if not source or start is None or end is None:
        return text_result(
            "preview_check requires 'source', 'start' and 'end' (seconds)."
        )
    srv = tools.server_module()
    confined = bool(srv.READ_ROOTS)
    if confined:
        source = srv._validate_media_src(source)
    target = str(render.cache_dir() / "check.png")
    kept = None
    record_fps = None
    if args.get("filepath"):
        timeline, message = _timeline_or_message(args.get("filepath"))
        if timeline is None:
            return text_result(message)
        kept = proofs.kept_ranges(filtergraph.compile_timeline(timeline), source) or None
        record_fps = timeline.frame_rate
    try:
        start, end = _seconds(start, "start"), _seconds(end, "end")
        cut = _seconds(args["cut"], "cut") if args.get("cut") is not None else None
        with _open_preview_input(source, confined) as media_file:
            fps = _source_fps(source, media_file)
            result = proofs.visual_check(
                source, start, end, target, cut=cut, frames=int(args.get("frames", proofs.CHECK_FRAMES)),
                fps=fps, kept=kept, record_fps=record_fps, media_file=media_file,
            )
    except (ValueError, TypeError, OSError, media_input.MediaToolError) as exc:
        return text_result(str(exc))
    if not result.get("path"):
        return text_result(
            f"No visual check produced for {source}. Check the file exists and "
            "that ffmpeg is on PATH."
        )
    _open_beside_terminal([result["path"]])

    def span(a, b) -> str:
        """One range convention everywhere: in–out, the out-point exclusive, with its length."""
        length = proofs.span_frames(a, b, fps)
        return f"{proofs.timecode(a, fps)}–{proofs.timecode(b, fps)} · {proofs.length_label(length)}"

    lines = [f"Filmstrip + waveform for {source}, src {span(start, end)} "
             f"(out-points exclusive): {result['path']}",
             "Read from the media, not from the XML."]
    if not result["audio"]:
        lines.append("No audio in this source: no waveform.")
    elif result["spans"]:
        lines.append("Silence (at or under " f"{result['threshold_db']:g} dBFS, {float(proofs.SILENCE_MIN):.1f}s or longer): "
                     + ", ".join(span(a, b) for a, b in result["spans"]))
    if result.get("removed"):
        lines.append("Removed by the edit: " + ", ".join(span(a, b) for a, b in result["removed"]))
    if result.get("pair"):
        # the picture's font has no en dash; the text says its ranges one way
        lines += [re.sub(r"(\d\d:\d\d:\d\d:\d\d)-(?=\d\d:)", "\\1–", t) for t in result["pair"]["lines"]]
    if result["problems"]:
        lines.append("Legibility: " + "; ".join(result["problems"]))
    return _with_images("\n".join(lines), [result["raster"]])


async def handle_preview_timeline(args: dict):
    timeline, message = _timeline_or_message(args.get("filepath"))
    if timeline is None:
        return text_result(message)
    graph = filtergraph.compile_timeline(timeline)
    return text_result(proofs.text_timeline(timeline, graph, TIMELINE_WIDTH, filepath=args.get("filepath") or ""))


# Cuts looked at in one call: each comes back as one inline picture, so the
# cap is the inline cap. The rest are named for the next call, never dropped.
LOOK_MAX = IMAGE_BLOCKS_MAX


def _cut_numbers(named, count: int):
    """The cut numbers a caller named, or None when they are not 1..count."""
    if not isinstance(named, list) or not named:
        return None
    if not all(isinstance(n, int) and not isinstance(n, bool) and 1 <= n <= count for n in named):
        return None
    return named


async def handle_look(args: dict):
    """One filmstrip per cut, read from the source media: every cut, the ones
    named in ``cuts``, or the ones whose join changed against ``before``."""
    filepath = args.get("filepath")
    timeline, message = _timeline_or_message(filepath)
    if timeline is None:
        return text_result(message)
    try:
        per_side = int(args.get("frames", proofs.LOOK_PER_SIDE))
        step = int(args.get("step", proofs.LOOK_STEP))
    except (TypeError, ValueError):
        return text_result("frames and step must be whole numbers.")
    graph = filtergraph.compile_timeline(timeline)
    cuts = proofs.cut_points(graph)
    name = Path(str(filepath)).name
    if not cuts:
        return text_result(f"No cuts in {name}: the picture never changes.")

    chosen, why = [], []
    named = args.get("cuts")
    if named is not None:
        numbers = _cut_numbers(named, len(cuts))
        if numbers is None:
            return text_result(f"cuts must be numbers from 1 to {len(cuts)} (as look lists them), got {named!r}.")
        chosen += [cuts[n - 1] for n in numbers]
        why.append("named")
    before = args.get("before")
    if before:
        earlier, message = _timeline_or_message(before)
        if earlier is None:
            return text_result(f"before: {message}")
        changed = proofs.changed_cuts(graph, filtergraph.compile_timeline(earlier))
        if not changed and not chosen:
            return text_result(f"No cut changed against {Path(str(before)).name}: nothing to look at "
                               f"({plural(len(cuts), 'cut')} in {name}).")
        chosen += changed
        why.append(f"changed against {Path(str(before)).name}")
    if named is None and not before:
        chosen, why = list(cuts), ["every cut"]
    chosen = sorted({c.number: c for c in chosen}.values(), key=lambda c: c.number)
    looked, rest = chosen[:LOOK_MAX], chosen[LOOK_MAX:]

    fps = getattr(timeline, "frame_rate", 24) or 24
    tag = proofs.short_hash(str(filepath))
    rates: dict = {}

    def rate_of(source: str):
        if source not in rates:
            facts = render.stream_facts(source) if source and Path(source).is_file() else None
            rates[source] = (facts or {}).get("fps") or 24
        return rates[source]

    lines, not_exact = [], []
    pictures, paths = [], []
    for cut in looked:
        target = str(render.cache_dir() / f"look_{tag}_{cut.number:02d}.png")
        try:
            out = proofs.cut_strip(graph, cut, target, fps=fps, total=len(cuts), project=str(timeline.name or name),
                                   sha=tag, per_side=per_side, step=step, source_fps=rate_of)
        except ValueError as exc:
            return text_result(str(exc))
        rec = proofs.timecode(proofs.cut_time(graph, cut), fps)
        # each side: the clip that ends or starts at the cut, and where in its
        # file the join is (the last frame it ends on, the first it starts on)
        frames = out.get("frames", [])
        ends = [f for f in frames if f["side"] == "before"][-1:]
        starts = [f for f in frames if f["side"] == "after"][:1]
        row = f"#{cut.number} rec {rec}"
        for label, layers, picked in (("ends", cut.before, ends), ("starts", cut.after, starts)):
            row += f"{' ·' if label == 'starts' else ''} {label}: {proofs.picture_name(layers)}"
            src = [t for t in (picked[0]["labels"] if picked else []) if t.startswith("src ")]
            if picked and picked[0].get("approximate"):
                row += f" ({picked[0]['approximate']})"
            elif src:
                row += f" ({src[0]})"
        not_exact += [n for n in out.get("approximate", []) if n not in not_exact]
        if not out.get("path"):
            lines.append(row + " · no picture: ffmpeg is not on PATH")
            continue
        if out["problems"]:
            row += " · legibility: " + "; ".join(out["problems"])
        lines.append(f"{row} · {out['path']}")
        pictures.append(proofs.fit_for_model(out["raster"]))
        paths.append(out["path"])
    read = (f"frames read from the source media, {per_side} a side, {proofs.length_label(step)} apart; "
            f"NOT EXACT, marked red: {'; '.join(not_exact)}." if not_exact else
            f"every frame read from the source media, {per_side} a side, {proofs.length_label(step)} apart.")
    lines.insert(0, f"look: {plural(len(looked), 'cut')} of {len(cuts)} in {name} ({' and '.join(why)}); {read}")
    if rest:
        lines.append(f"{plural(len(rest), 'more cut')} not looked at: next call cuts="
                     f"{json.dumps([c.number for c in rest])}")
    _open_beside_terminal(paths)
    return _with_images("\n".join(lines), pictures)


ACTIONS = {
    "preview_render": handle_preview_render,
    "preview_sheet": handle_preview_sheet,
    "preview_frame": handle_preview_frame,
    "preview_check": handle_preview_check,
    "preview_timeline": handle_preview_timeline,
    "look": handle_look,
}

DESCRIPTION = (
    "See the edit without Final Cut Pro, pictures inline: a 720p proxy "
    "(burn_in), a labelled sheet of every clip (layout: phone), a frame "
    "(burn), a filmstrip+waveform check of the SOURCE MEDIA (cut; filepath: "
    "what the edit removed), or look (cuts, before: an earlier file): each "
    "cut's source frames before you say done."
)
