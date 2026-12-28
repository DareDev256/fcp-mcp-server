"""
FCPXML Writer — Generate and modify Final Cut Pro XML files.

This module provides two complementary workflows for working with FCPXML:

**Generation** (``FCPXMLWriter``):
    Build a new FCPXML document from Python dataclass objects (``Project``,
    ``Timeline``, ``Clip``, ``Marker``).  Useful for creating rough cuts,
    montage exports, and template-based projects.

**Modification** (``FCPXMLModifier``):
    Load an existing FCPXML file, apply surgical edits (markers, trims,
    reorders, transitions, speed changes, silence removal, etc.), and save.
    This is the primary API used by the MCP server's 53 tool handlers.

Architecture notes
------------------
- All time arithmetic uses ``TimeValue`` (rational fractions) — never floats —
  to match FCPXML's native ``"600/2400s"`` format and avoid rounding drift.
- The ``FCPXMLModifier`` builds three in-memory indices at init
  (``clips``, ``resources``, ``formats``) so lookups are O(1) by ID/name.
- Spine-based editing: clips live inside a ``<spine>`` element (the primary
  storyline).  Connected clips attach via ``lane`` attributes on spine clips.
  Most editing methods find the target clip in the spine, mutate it, then
  ripple offsets on subsequent siblings.
- ``write_fcpxml()`` handles DTD-compliant serialisation and optional
  timebase enforcement for all output paths.
"""

import copy
import logging
import re
import subprocess
import uuid
import xml.etree.ElementTree as ET
from datetime import datetime
from fractions import Fraction
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from fcpxml import media_input

from . import disconnected
from .models import (
    MARKER_XML_TAGS,
    Marker,
    MarkerColor,
    MarkerType,
    Project,
    Timecode,
    TimeValue,
    ValidationIssue,
    ValidationIssueType,
)
from .parser import original_media_rep
from .rational import (
    fcp_frame_rate_name,
    format_exact_seconds,
    format_seconds,
    frame_duration_attr,
    frame_duration_from_attr,
    nominal_fps,
    parse_seconds,
    rational_fps,
    tick_timebase,
    to_frames,
)

# Maximum lengths for XML attribute values to prevent memory abuse
_MAX_MARKER_NAME_LENGTH = 1024
_MAX_NOTE_LENGTH = 4096

# ============================================================================
# EFFECT RESOURCE REGISTRY (v0.6.0)
# ============================================================================

# Final Cut's built-in transitions, keyed by slug → (display_name, uid).
#
# Every uid is copied from Final Cut Pro 12.4's own plugin list
# (Contents/PlugIns/InternalFiltersXPC.pluginkit/Contents/PlugIns/
# Filters.bundle/Contents/Info.plist, the entries whose protocolNames include
# FxTransition), and every name is that entry's English display name.
# Final Cut writes an FxPlug effect as "FxPlug:<UUID>" and refused a file
# carrying the bare UUID (#30). Before 0.27.0 this table held bare UUIDs,
# seven of which matched no plugin at all, and it mapped "fade" onto Fade,
# a colour LOOK (an FxFilter, not a transition). tests/test_effect_registry.py
# checks the table against the installed app whenever Final Cut is present.
FXPLUG_PREFIX = 'FxPlug:'

_CROSS_DISSOLVE = ('Cross Dissolve', 'FxPlug:4731E73A-8DAC-4113-9A30-AE85B1761265')
_FADE_TO_COLOR = ('Fade To Color', 'FxPlug:F779C565-486D-4633-8035-0374B4DB8F5C')
_WIPE = ('Wipe', 'FxPlug:857E2FBA-98DB-411B-A88C-CE6ABC1F65D8')

FCP_EFFECTS: Dict[str, tuple] = {
    # Dissolves
    'cross-dissolve': _CROSS_DISSOLVE,
    'dip-to-color': _FADE_TO_COLOR,
    # Wipes and movements
    'edge-wipe': _WIPE,
    'slide': ('Slide', 'FxPlug:6AAB0D54-FCD8-4EBD-A62D-D352A5ED1648'),
    'band-wipe': ('Band', 'FxPlug:8AD995CC-8DD6-4652-A3D2-B1468DCC6203'),
    'center-wipe': ('Center', 'FxPlug:539C8A29-BBED-4670-B774-338109A7DB68'),
    'checker-wipe': ('Checker', 'FxPlug:BD9D0933-6EB1-4E58-A8E7-3B49B552ED0C'),
    'clock-wipe': ('Clock', 'FxPlug:B2C3F87B-2A21-4E13-8173-46ED4FEBC57A'),
    'gradient-wipe': ('Gradient Image', 'FxPlug:62199A78-FDBF-4E9B-BB25-9A1D62FD2D48'),
    'inset-wipe': ('Inset Wipe', 'FxPlug:5F0E1FA2-C172-4AFF-88CB-64B0F08195E4'),
    'star-wipe': ('Star', 'FxPlug:F92E8AA4-FEB7-4746-B049-287D956E1716'),
    # Aliases. Fade To Color defaults to black, so it is the fade to and
    # from black Final Cut itself offers.
    'dissolve': _CROSS_DISSOLVE,
    'fade': _FADE_TO_COLOR,
    'fade-to-black': _FADE_TO_COLOR,
    'fade-from-black': _FADE_TO_COLOR,
    'wipe': _WIPE,
}


def resolve_transition(transition_type: str) -> tuple:
    """``(display_name, uid)`` for a transition slug.

    Raises instead of substituting a cross dissolve: a wipe silently written
    as a dissolve is an edit the caller did not ask for.
    """
    try:
        return FCP_EFFECTS[transition_type]
    except KeyError:
        known = ', '.join(sorted(FCP_EFFECTS))
        raise ValueError(
            f"Unknown transition_type '{transition_type}'. Known: {known}"
        ) from None


def list_effects() -> List[Dict[str, str]]:
    """Return a list of all available FCP transition effects.

    Each entry contains slug, name, and uuid (the uid exactly as Final Cut
    writes it, ``FxPlug:`` prefix included). Aliases are excluded to avoid
    duplicates.
    """
    seen_uuids: set = set()
    effects = []
    for slug, (name, uid) in FCP_EFFECTS.items():
        if uid in seen_uuids:
            continue
        seen_uuids.add(uid)
        effects.append({'slug': slug, 'name': name, 'uuid': uid})
    return effects

# Named constants for clip-tag sets used across operations.
# Using named tuples prevents inconsistent ad-hoc tag lists and ensures
# new clip types only need adding in one place.
CLIP_TAGS = ('clip', 'asset-clip', 'video', 'ref-clip')
# What a <ref-clip> that plays its whole compound, unchanged, may carry.
_PLAIN_REF_CLIP_ATTRS = {'id', 'name', 'ref', 'offset', 'start', 'duration',
                         'useAudioSubroles', 'modDate'}
_REF_CLIP_DEFAULTS = {'enabled': '1', 'srcEnable': 'all'}  # the DTD's own defaults
CLIP_AND_AUDIO_TAGS = ('clip', 'asset-clip', 'video', 'audio', 'ref-clip')
# Everything Apple's DTD allows on a storyline. Until 0.51 the second row was missing, and the ripple left those behind.
SPINE_ELEMENT_TAGS = ('clip', 'asset-clip', 'video', 'audio', 'gap', 'transition', 'ref-clip',
                      'title', 'mc-clip', 'sync-clip', 'audition', 'live-drawing')
# FCPXML 1.14 spine items that can directly host an anchored asset-clip.
_AUDIO_ANCHOR_HOST_TAGS = ('audio', 'video', 'clip', 'title', 'mc-clip', 'ref-clip',
                           'sync-clip', 'asset-clip', 'gap', 'live-drawing')
# Tags that can hang off a spine element as a connected clip. Wider than
# CLIP_TAGS because titles and connected audio are lane-bearing too, and
# matches ``parser._CONNECTED_CLIP_TAGS``.
CONNECTED_CLIP_TAGS = ('asset-clip', 'clip', 'video', 'audio', 'title', 'ref-clip')
# A connected storyline: <spine lane="N" offset="..."> in Apple's DTD, plus the
# invented <storyline> that 0.32 and earlier read (``parser._CONNECTED_STORYLINE_TAGS``).
CONNECTED_STORYLINE_TAGS = ('spine', 'storyline')


# Children placed on their host's own clock by ``start``; an anchored item is
# placed there by its ``offset``.
_MARKER_ITEM_TAGS = MARKER_XML_TAGS + ('rating', 'keyword', 'analysis-marker', 'hidden-clip-marker')


def _exact_time_attr(value: Fraction, frame: Fraction) -> str:
    """*value* on the sequence's timebase when it is whole frames of it, else
    exact: a source time may be on the media's own frame grid."""
    on_grid = (value / frame).denominator == 1
    return format_seconds(value, frame) if on_grid else format_exact_seconds(value)


def _sound_overhang(item: ET.Element) -> Tuple[Fraction, Fraction]:
    """How far a split edit's sound starts before its picture and runs past it."""
    start, length = parse_seconds(item.get('start')), parse_seconds(item.get('duration'))
    begins = parse_seconds(item.get('audioStart', item.get('start')))
    lasts = parse_seconds(item.get('audioDuration', item.get('duration')))
    return start - begins, begins + lasts - start - length


def _active_story_item(element: ET.Element) -> ET.Element:
    """An audition's first child is the active take, followed by alternatives."""
    return element[0] if element.tag == 'audition' and len(element) else element


def _exact(seconds: Fraction) -> TimeValue:
    """Wrap exact seconds in a TimeValue without quantising to a frame rate."""
    return TimeValue(seconds.numerator, seconds.denominator)


def _nearest_marker(
    markers: List[Fraction],
    cut: Fraction,
    tolerance: Fraction,
    prefer: str = "nearest",
) -> Optional[Fraction]:
    """The marker *cut* should snap to, or ``None`` if none is close enough.

    *tolerance* is the maximum distance in seconds.  ``prefer="earlier"``
    considers only markers at or before the cut (pull the cut back onto the
    beat that has already played), ``"later"`` only those at or after it.
    """
    best: Optional[Fraction] = None
    best_distance: Optional[Fraction] = None
    for marker in markers:
        if prefer == "earlier" and marker > cut:
            continue
        if prefer == "later" and marker < cut:
            continue
        distance = abs(marker - cut)
        if distance > tolerance:
            continue
        if best_distance is None or distance < best_distance:
            best_distance = distance
            best = marker
    return best


def _sanitize_xml_value(value: str, max_length: int = _MAX_MARKER_NAME_LENGTH) -> str:
    """Sanitize a string value before writing it into an XML attribute.

    Strips null bytes, control characters (except tab/newline/CR), and
    enforces a length limit to prevent memory abuse or malformed XML.
    """
    if not isinstance(value, str):
        return str(value)
    # Remove null bytes and non-printable control characters
    cleaned = ''.join(
        c for c in value
        if c in ('\t', '\n', '\r') or ord(c) >= 32
    )
    if len(cleaned) > max_length:
        cleaned = cleaned[:max_length]
    return cleaned


# FCPXML DTD child element ordering for asset-clip / clip elements.
# Elements MUST appear in this order for DTD validation.
# See: https://developer.apple.com/documentation/professional-video-applications/fcpxml-reference
#
# This must mirror the DTD's asset-clip content model exactly. A tag missing
# from this list falls back to "last priority" (len(_ASSET_CLIP_CHILD_ORDER)),
# which is worse than not being ranked at all: it makes the missing tag look
# like it belongs AFTER every ranked tag, including marker/keyword/etc. That
# silently reordered a correctly-placed <adjust-colorConform> to *after* a
# newly-inserted <marker>, producing a DTD validation failure on import into
# Final Cut Pro (FCP 12.3 / FCPXML 1.14) — see CHANGELOG / issue for the repro.
# _check_child_order() below reads this same table, so an incomplete list
# also blinds the validator to the exact bug it introduces.
#
# Verified against xmllint's own reported content model for asset-clip
# under Apple's FCPXMLv1_14.dtd:
#   (note?, (conform-rate?, timeMap?),
#    ((object-tracker?, adjust-crop?, adjust-corners?, adjust-conform?,
#      adjust-transform?, adjust-blend?, adjust-stabilization?,
#      adjust-rollingShutter?, adjust-360-transform?, adjust-reorient?,
#      adjust-orientation?, adjust-cinematic?, adjust-colorConform?,
#      adjust-stereo-3D?), adjust-volume?, adjust-panner?),
#    (audio|video|clip|title|caption|mc-clip|ref-clip|sync-clip|asset-clip|
#     audition|spine|live-drawing)*,
#    (marker|chapter-marker|rating|keyword|analysis-marker|hidden-clip-marker)*,
#    audio-channel-source*, (filter-video|filter-video-mask)*, filter-audio*,
#    metadata?)
_ASSET_CLIP_CHILD_ORDER = [
    # Title text and title/video/live-drawing parameters precede the note.
    'param', 'text', 'text-style-def',
    'note',
    'conform-rate', 'timeMap',
    'object-tracker',
    'adjust-crop', 'adjust-corners', 'adjust-conform', 'adjust-transform',
    'adjust-blend', 'adjust-stabilization', 'adjust-rollingShutter',
    'adjust-360-transform', 'adjust-reorient', 'adjust-orientation',
    'adjust-cinematic', 'adjust-colorConform', 'adjust-stereo-3D',
    'adjust-volume', 'adjust-panner',
    # FCPXML 1.15, <video> only: after every other video intrinsic. <video>
    # takes no volume or panner, so ranking it here is right for it.
    'adjust-natural-motion-blur',
    'mc-source',
    # anchor items (connected clips, titles, etc.)
    'audio', 'video', 'clip', 'title', 'caption',
    'mc-clip', 'ref-clip', 'sync-clip', 'asset-clip', 'audition', 'spine',
    'live-drawing',
    # marker items
    'marker', 'chapter-marker', 'rating', 'keyword', 'analysis-marker',
    'hidden-clip-marker',
    # trailing
    'audio-channel-source', 'audio-role-source', 'sync-source',
    'filter-video', 'filter-video-mask',
    'filter-audio',
    'metadata', 'reserved',
]

# Build a priority lookup: tag → index for fast comparison
_CHILD_ORDER_INDEX = {tag: i for i, tag in enumerate(_ASSET_CLIP_CHILD_ORDER)}


def _dtd_insert(parent: ET.Element, child: ET.Element) -> ET.Element:
    """Insert a child element into parent at the correct DTD-ordered position.

    Instead of blindly appending (which can violate DTD ordering),
    this finds the right insertion point based on the FCPXML DTD's
    required element sequence for asset-clip / clip elements.

    Unknown tags are appended at the end.
    """
    child_priority = _CHILD_ORDER_INDEX.get(child.tag, len(_ASSET_CLIP_CHILD_ORDER))

    # Find the first existing child whose priority is greater than ours
    insert_idx = len(parent)
    for i, existing in enumerate(parent):
        existing_priority = _CHILD_ORDER_INDEX.get(existing.tag, len(_ASSET_CLIP_CHILD_ORDER))
        if existing_priority > child_priority:
            insert_idx = i
            break

    parent.insert(insert_idx, child)
    return child


def build_marker_element(
    parent: ET.Element,
    marker_type: MarkerType,
    start: str,
    duration: str,
    name: str,
    note: Optional[str] = None,
) -> ET.Element:
    """Create a marker or chapter-marker XML element under *parent*.

    Single source of truth for marker element construction — used by both
    FCPXMLModifier (edit-existing workflow) and FCPXMLWriter (generate-new
    workflow).  Centralises tag selection, type-specific attributes, note
    guards, and input sanitization so changes only need to happen once.
    """
    elem = ET.Element(marker_type.xml_tag)
    elem.set('start', start)
    elem.set('duration', duration)
    elem.set('value', _sanitize_xml_value(name, _MAX_MARKER_NAME_LENGTH))
    for attr, val in marker_type.xml_attrs.items():
        elem.set(attr, val)
    if note and marker_type != MarkerType.CHAPTER:
        elem.set('note', _sanitize_xml_value(note, _MAX_NOTE_LENGTH))
    _dtd_insert(parent, elem)
    return elem


def stable_media_uid(src: str) -> str:
    """One uid per media file, the same on every write.

    Final Cut keys a library's media on the asset uid: a second import of the
    same file under a new uid is refused ("The media already exists in the
    library with a different unique identifier", 12.4, 2026-11-16). A random
    uid per write meant every revised cut pushed into the same library failed.
    The uid is derived from the file's real path, size and modification time,
    so it changes when the file does; a file that is not on this machine gets
    a fresh random uid, as before.
    """
    from urllib.parse import unquote, urlparse
    raw = unquote(urlparse(src).path) if src.startswith('file://') else src
    try:
        path = Path(raw).expanduser().resolve()
        st = path.stat()
    except (OSError, ValueError):
        return str(uuid.uuid4()).upper()
    if not path.is_file():
        return str(uuid.uuid4()).upper()
    key = f"fcp-mcp-server:{path}|{st.st_size}|{st.st_mtime_ns}"
    return str(uuid.uuid5(uuid.NAMESPACE_URL, key)).upper()


def _create_asset_element(
    resources: ET.Element,
    asset_id: str,
    name: str,
    src: str,
    duration: str = "0s",
    start: str = "0s",
    has_video: str = "1",
    has_audio: str = "1",
    uid: Optional[str] = None,
) -> ET.Element:
    """Create an <asset> element with <media-rep> child instead of src attribute.

    FCP's DTD prefers <media-rep kind="original-media" src="..."/> children
    over the src attribute on <asset>. This helper produces the preferred form.

    Args:
        resources: Parent <resources> element to append to.
        asset_id: Resource ID (e.g. "r3").
        name: Human-readable asset name.
        src: File path or URL for the media source.
        duration: Asset duration in FCPXML rational format.
        start: Asset start time.
        has_video: "1" if asset has video track.
        has_audio: "1" if asset has audio track.
        uid: Optional UUID; auto-generated if not provided.

    Returns:
        The created <asset> Element.
    """
    asset = ET.SubElement(resources, 'asset')
    asset.set('id', asset_id)
    asset.set('name', _sanitize_xml_value(name, 512))
    asset.set('uid', uid or stable_media_uid(src))
    asset.set('start', start)
    asset.set('duration', duration)
    asset.set('hasVideo', has_video)
    asset.set('hasAudio', has_audio)
    # Use media-rep child instead of src attribute
    media_rep = ET.SubElement(asset, 'media-rep')
    media_rep.set('kind', 'original-media')
    media_rep.set('src', src)
    return asset


def _copy_asset(asset: ET.Element) -> ET.Element:
    """A whole copy of a source ``<asset>`` for another document.

    Every attribute and child comes along (``format``, the audio layout, colour
    overrides, the media-rep's bookmark): rebuilding an asset field by field
    silently drops whatever the rebuild did not name, which is how generated
    rough cuts lost ``format`` (#33). An asset in the pre-1.9 form carries
    ``src`` itself; that moves onto a ``<media-rep>``, the only form FCPXML
    1.13 accepts.
    """
    copied = copy.deepcopy(asset)
    copied.tail = None
    src = copied.attrib.pop('src', None)
    if src is not None and copied.find('media-rep') is None:
        copied.insert(0, ET.Element('media-rep', kind='original-media', src=src))
    if not copied.get('uid'):
        copied.set('uid', str(uuid.uuid4()).upper())
    return copied


def _probe_audio_info(src: str) -> Optional[Dict[str, Any]]:
    """Probe an audio file for its real duration, sample rate, and channels.

    Tries ffprobe first, then falls back to the stdlib ``wave`` module for
    .wav files. Returns ``None`` when the file can't be probed, so callers
    can fall back to caller-supplied durations.

    Returns:
        ``{'duration': float, 'sample_rate': int, 'channels': int}`` or None.
    """
    path = Path(src)
    if not path.is_file():
        return None
    try:
        result = media_input.run(
            ['ffprobe', '-v', 'error', '-select_streams', 'a:0',
             '-show_entries', 'stream=sample_rate,channels,duration',
             '-show_entries', 'format=duration',
             '-of', 'json', str(path)],
            capture_output=True, text=True, timeout=15,
        )
        if result.returncode == 0:
            import json
            data = json.loads(result.stdout)
            streams = data.get('streams') or [{}]
            stream = streams[0]
            duration = stream.get('duration') or data.get('format', {}).get('duration')
            if duration:
                return {
                    'duration': float(duration),
                    'sample_rate': int(stream.get('sample_rate') or 48000),
                    'channels': int(stream.get('channels') or 2),
                }
    except (OSError, subprocess.TimeoutExpired, ValueError):
        pass
    if path.suffix.lower() == '.wav' and not media_input.read_roots():
        try:
            import wave
            with wave.open(str(path), 'rb') as wf:
                rate = wf.getframerate()
                if rate > 0:
                    return {
                        'duration': wf.getnframes() / rate,
                        'sample_rate': rate,
                        'channels': wf.getnchannels(),
                    }
        except (OSError, wave.Error, EOFError):
            pass
    return None


# ============================================================================
# STILL IMAGE AUTO-CONVERSION (v0.6.0)
# ============================================================================

_STILL_IMAGE_EXTENSIONS = {'.png', '.jpg', '.jpeg', '.tiff', '.tif', '.bmp'}


def _ensure_video_asset(
    src_path: str,
    duration: float = 10.0,
    fps: int = 24,
    width: int = 1920,
    height: int = 1080,
) -> str:
    """Convert a still image to a video file if needed.

    Detects still images by extension and converts them to MOV using ffmpeg.
    Video files are returned as-is.

    Args:
        src_path: Path to the source media file.
        duration: Duration in seconds for the still-to-video conversion.
        fps: Frame rate for the output video.
        width: Output width (even number).
        height: Output height (even number).

    Returns:
        Path to the video file (original path if already video, new .mov path
        if converted from still).

    Raises:
        FileNotFoundError: If ffmpeg is not installed.
    """
    # Validate numeric parameters to prevent ffmpeg abuse / resource exhaustion.
    if not isinstance(duration, (int, float)) or duration <= 0 or duration > 3600:
        raise ValueError(f"duration must be 0 < d <= 3600, got {duration!r}")
    if not isinstance(fps, int) or fps < 1 or fps > 240:
        raise ValueError(f"fps must be 1–240, got {fps!r}")
    if not isinstance(width, int) or width < 2 or width > 7680 or width % 2:
        raise ValueError(f"width must be even, 2–7680, got {width!r}")
    if not isinstance(height, int) or height < 2 or height > 4320 or height % 2:
        raise ValueError(f"height must be even, 2–4320, got {height!r}")

    path = Path(src_path)
    if path.suffix.lower() not in _STILL_IMAGE_EXTENSIONS:
        return src_path

    output_path = path.with_suffix('.mov')
    if output_path.exists():
        return str(output_path)

    # Build ffmpeg command: still image → video with specified duration
    cmd = [
        'ffmpeg', '-y',
        *media_input.still_loop_args(),
        '-i', str(path),
        '-c:v', 'prores_ks',
        '-profile:v', '0',
        '-t', str(duration),
        '-r', str(fps),
        '-vf', f'scale={width}:{height}:force_original_aspect_ratio=decrease,'
               f'pad={width}:{height}:(ow-iw)/2:(oh-ih)/2',
        '-pix_fmt', 'yuva444p10le',
        str(output_path),
    ]
    try:
        media_input.run(cmd, check=True, capture_output=True, timeout=120)
    except FileNotFoundError:
        raise FileNotFoundError(
            "ffmpeg not found. Install ffmpeg to use still image auto-conversion: "
            "brew install ffmpeg"
        )
    except subprocess.TimeoutExpired:
        raise RuntimeError(
            f"Image conversion timed out after 120s: {path}"
        )
    except subprocess.CalledProcessError as e:
        stderr_msg = e.stderr.decode(errors='replace') if e.stderr else str(e)
        raise RuntimeError(f"ffmpeg conversion failed: {stderr_msg}")
    return str(output_path)


def _enforce_standard_timebases(root: ET.Element) -> None:
    """Walk all elements and snap time attributes to standard FCPXML timebases.

    Targets offset, start, duration, and tcStart attributes. Values that
    already use a standard denominator are left untouched.
    """
    time_attrs = ('offset', 'start', 'duration', 'tcStart')
    for elem in root.iter():
        for attr in time_attrs:
            val = elem.get(attr)
            if val and val.endswith('s') and '/' in val:
                try:
                    tv = TimeValue.from_timecode(val)
                    if not tv.is_standard_timebase():
                        # Snap to nearest frame at 2400 ticks/sec
                        snapped = tv.snap_to_frame(24)
                        elem.set(attr, snapped.to_fcpxml())
                except (ValueError, ZeroDivisionError):
                    pass  # Skip unparseable values


def _for_version(root: ET.Element) -> ET.Element:
    """*root* as its declared version spells assets.

    ``<media-rep>`` arrived in FCPXML 1.9; earlier DTDs require ``asset@src``.
    New assets are built with ``<media-rep>``, so an older document gets them
    rewritten in a copy, leaving the tree being edited as it is.
    """
    version = re.fullmatch(r"1\.(\d+)", root.get("version") or "")
    if not version or int(version.group(1)) >= 9 or root.find(".//asset/media-rep") is None:
        return root
    root = copy.deepcopy(root)
    for asset in root.iter("asset"):
        reps = asset.findall("media-rep")
        if not reps:
            continue
        original = next((r for r in reps if r.get("kind", "original-media") == "original-media"), reps[0])
        if not asset.get("src"):
            asset.set("src", original.get("src", ""))
        bookmark = original.find("bookmark")
        for rep in reps:
            asset.remove(rep)
        if bookmark is not None and asset.find("bookmark") is None:
            asset.insert(0, bookmark)
    return root


def write_fcpxml(
    root: ET.Element,
    filepath: str,
    enforce_timebases: bool = False,
    strict: bool = False,
) -> str:
    """Format an ElementTree root as pretty-printed FCPXML and write to disk.

    Handles XML declaration, DOCTYPE insertion, and blank-line cleanup
    consistently across all FCPXML output paths (modifier, writer, rough cut).

    Args:
        root: The <fcpxml> root Element to serialize.
        filepath: Destination file path.
        enforce_timebases: If True, snap all time values to standard FCPXML
            timebases before writing. Default False for backward compat.
        strict: If True, raise ValueError on validation errors.
            If False (default), log warnings.

    Returns:
        The filepath written to.
    """
    if enforce_timebases:
        _enforce_standard_timebases(root)

    # Auto-validate before writing
    issues = validate_fcpxml(root)
    if issues:
        errors = [i for i in issues if i.severity == "error"]
        warnings = [i for i in issues if i.severity == "warning"]
        for w in warnings:
            _log.warning("FCPXML validation: %s", w.message)
        if errors and strict:
            msg = "; ".join(e.message for e in errors)
            raise ValueError(f"FCPXML validation failed: {msg}")
        for e in errors:
            _log.error("FCPXML validation: %s", e.message)

    from .safe_xml import serialize_xml

    return serialize_xml(_for_version(root), filepath, doctype='<!DOCTYPE fcpxml>')


# ============================================================================
# TRANSITION MEDIA (v0.27.0)
# ============================================================================
#
# A transition overlaps the end of the item before it and the start of the
# item after it (FCPXML 1.13 DTD, the comment on <transition>). Neither item's
# offset or duration moves: the overlap is drawn from media OUTSIDE their used
# ranges. For a transition spanning [cut - before, cut + after], the incoming
# clip shows `before` of media ahead of its in-point and the outgoing clip
# shows `after` of media past its out-point. Final Cut refuses an import whose
# transition reaches past either end of the media ("Encountered an unexpected
# value", #31), and nothing in the DTD can see it.


def _ensure_effect_resource(resources: ET.Element, name: str, uid: str) -> str:
    """Return the id of the ``<effect>`` for *uid*, adding it if missing.

    An ``<effect>`` written before 0.27.0 carries the bare UUID of the same
    plugin; it is upgraded in place rather than duplicated beside the fixed one.
    """
    bare = uid[len(FXPLUG_PREFIX):] if uid.startswith(FXPLUG_PREFIX) else uid
    for eff in resources.findall('effect'):
        if eff.get('uid') in (uid, bare):
            eff.set('uid', uid)
            return eff.get('id')
    ref_id = FCPXMLModifier._unique_resource_id(resources, 'r_dissolve')
    eff_el = ET.SubElement(resources, 'effect')
    eff_el.set('id', ref_id)
    eff_el.set('name', name)
    eff_el.set('uid', uid)
    return ref_id


def _transition_element(
    name: str, offset: str, duration: str, effect_ref_id: Optional[str]
) -> ET.Element:
    """A ``<transition>``, with its ``<filter-video>`` when there is an effect.

    ``<filter-video ref>`` is #REQUIRED in the DTD (#32), so the child is only
    written with a ref to point at.
    """
    transition = ET.Element('transition')
    transition.set('name', name)
    transition.set('offset', offset)
    transition.set('duration', duration)
    if effect_ref_id:
        fv = ET.SubElement(transition, 'filter-video')
        fv.set('ref', effect_ref_id)
        fv.set('name', name)
    return transition


def _media_bounds(
    elem: ET.Element, resources: Dict[str, ET.Element]
) -> Optional[Tuple[Fraction, Fraction]]:
    """The source range *elem* can draw on, or None when no limit is known.

    Gaps, titles and generators synthesise their frames and a still (an asset
    with no duration) holds forever, so any overlap fits them. A clip that
    wraps its media (``clip``, ``ref-clip``, ``mc-clip``, ``sync-clip``) or is
    retimed reads it through a mapping this does not resolve, so it is treated
    as unknown and never reported short.
    """
    if elem.tag not in ('asset-clip', 'video', 'audio'):
        return None
    if elem.find('timeMap') is not None:
        return None
    asset = resources.get(elem.get('ref', ''))
    if asset is None or asset.tag != 'asset':
        return None
    duration = parse_seconds(asset.get('duration'))
    if duration <= 0:
        return None
    first = parse_seconds(asset.get('start'))
    return first, first + duration


def _transition_shortfalls(
    outgoing: Optional[ET.Element],
    incoming: Optional[ET.Element],
    before: Fraction,
    after: Fraction,
    resources: Dict[str, ET.Element],
) -> List[Tuple[ET.Element, str, Fraction, Fraction]]:
    """Each neighbour that cannot cover a transition, as ``(elem, side, has, needs)``.

    *before* is how far the transition starts ahead of the cut, *after* how
    far it runs past it. *side* is ``"head"`` (media before the in-point) or
    ``"tail"`` (media after the out-point). Empty when the transition fits.
    """
    short = []
    for elem, side, needs in ((incoming, 'head', before), (outgoing, 'tail', after)):
        if elem is None or needs <= 0:
            continue
        bounds = _media_bounds(elem, resources)
        if bounds is None:
            continue
        first, last = bounds
        in_point = parse_seconds(elem.get('start')) if elem.get('start') else first
        out_point = in_point + parse_seconds(elem.get('duration'))
        has = in_point - first if side == 'head' else last - out_point
        if has < needs:
            short.append((elem, side, max(has, Fraction(0)), needs))
    return short


def _describe_span(seconds: Fraction, frame: Optional[Fraction]) -> str:
    """``"6 frames"`` when *seconds* is whole frames of *frame*, else seconds."""
    if frame:
        frames = seconds / frame
        if frames.denominator == 1:
            return f"{frames.numerator} frame{'' if frames.numerator == 1 else 's'}"
    return f"{float(seconds):.3f}s"


def _describe_shortfall(
    elem: ET.Element, side: str, has: Fraction, needs: Fraction,
    frame: Optional[Fraction],
) -> str:
    where = 'before its in-point' if side == 'head' else 'after its out-point'
    return (
        f"'{elem.get('name', elem.get('ref', elem.tag))}' has "
        f"{_describe_span(has, frame)} of media {where} and needs "
        f"{_describe_span(needs, frame)}"
    )


def _spine_neighbour(
    children: List[ET.Element], index: int, step: int
) -> Optional[ET.Element]:
    """The nearest non-transition sibling of ``children[index]`` in direction *step*."""
    i = index + step
    while 0 <= i < len(children):
        if children[i].tag != 'transition':
            return children[i]
        i += step
    return None


def _resource_index(root: ET.Element) -> Dict[str, ET.Element]:
    """Every resource element in *root* (asset, effect, media) by id."""
    return {
        el.get('id'): el for el in root.iter()
        if el.tag in ('asset', 'effect', 'media') and el.get('id')
    }


def _sequence_frame(root: ET.Element) -> Optional[Fraction]:
    """Seconds per frame of the first sequence's format, if it resolves."""
    sequence = root.find('.//sequence')
    if sequence is None:
        return None
    for fmt in root.iter('format'):
        if fmt.get('id') == sequence.get('format') and fmt.get('frameDuration'):
            return frame_duration_from_attr(fmt.get('frameDuration'))
    return None


# ============================================================================
# PRE-EXPORT DTD VALIDATOR (v0.6.0)
# ============================================================================

_log = logging.getLogger(__name__)


def _check_child_order(root: ET.Element) -> List[ValidationIssue]:
    """Check that child elements follow DTD-mandated ordering."""
    issues = []
    for parent in root.iter():
        if parent.tag not in ('clip', 'asset-clip', 'video', 'audio', 'ref-clip'):
            continue
        children = list(parent)
        if len(children) < 2:
            continue
        prev_priority = -1
        for child in children:
            priority = _CHILD_ORDER_INDEX.get(child.tag, len(_ASSET_CLIP_CHILD_ORDER))
            if priority < prev_priority:
                issues.append(ValidationIssue(
                    issue_type=ValidationIssueType.ELEMENT_ORDER,
                    severity="warning",
                    message=(
                        f"<{child.tag}> appears after a higher-priority sibling "
                        f"in <{parent.tag}> '{parent.get('name', '')}'."
                    ),
                    clip_name=parent.get('name'),
                ))
                break  # One issue per parent is enough
            prev_priority = priority
    return issues


def _check_required_attributes(root: ET.Element) -> List[ValidationIssue]:
    """Check that key elements have their required attributes."""
    issues = []
    required_map = {
        'filter-video': ['ref'],
        'transition': ['name', 'offset', 'duration'],
        'asset-clip': ['ref', 'duration'],
        'format': ['id'],
    }
    for elem in root.iter():
        attrs = required_map.get(elem.tag)
        if not attrs:
            continue
        for attr in attrs:
            if not elem.get(attr):
                issues.append(ValidationIssue(
                    issue_type=ValidationIssueType.MISSING_ATTRIBUTE,
                    severity="error",
                    message=f"<{elem.tag}> missing required attribute '{attr}'.",
                    clip_name=elem.get('name'),
                ))
    return issues


def _check_timebases(root: ET.Element) -> List[ValidationIssue]:
    """Flag time values with non-standard denominators."""
    issues = []
    time_attrs = ('offset', 'start', 'duration')
    seen: set = set()
    for elem in root.iter():
        for attr in time_attrs:
            val = elem.get(attr)
            if val and val.endswith('s') and '/' in val:
                try:
                    tv = TimeValue.from_timecode(val)
                    # Ask the model, do not re-derive. This check used to
                    # inline `tv.simplify().denominator not in
                    # _FCPXML_STANDARD_TIMEBASES`, which is a second copy of a
                    # rule that already lives on TimeValue — and the copy was
                    # the one that drifted. It warned on "36/24s", the
                    # canonical form Final Cut Pro itself writes, because 36/24
                    # reduces to 3/2. Every generated timeline logged a warning
                    # for every clip that was not a whole number of seconds.
                    denom = tv.simplify().denominator
                    if not tv.is_standard_timebase():
                        key = (elem.tag, attr, val)
                        if key not in seen:
                            seen.add(key)
                            issues.append(ValidationIssue(
                                issue_type=ValidationIssueType.INVALID_TIMEBASE,
                                severity="warning",
                                message=(
                                    f"Non-standard timebase denominator {denom} "
                                    f"in <{elem.tag}> {attr}=\"{val}\"."
                                ),
                                clip_name=elem.get('name'),
                            ))
                except (ValueError, ZeroDivisionError):
                    pass
    return issues


def _check_frame_alignment(root: ET.Element, fps: float = 24.0) -> List[ValidationIssue]:
    """Check that durations are integer multiples of frame duration."""
    issues = []
    # Exact, not int(fps): at 23.976 every duration on the real frame grid
    # was reported misaligned against a 23fps grid that does not exist.
    rate = rational_fps(fps)
    rate_label = fcp_frame_rate_name(rate)
    for elem in root.iter():
        dur_str = elem.get('duration')
        if not dur_str or not dur_str.endswith('s'):
            continue
        if elem.tag not in ('clip', 'asset-clip', 'video', 'audio', 'ref-clip', 'gap'):
            continue
        try:
            frames = parse_seconds(dur_str) * rate
            if frames.denominator != 1:
                issues.append(ValidationIssue(
                    issue_type=ValidationIssueType.FRAME_MISALIGNMENT,
                    severity="warning",
                    message=(
                        f"Duration {dur_str} in <{elem.tag}> "
                        f"'{elem.get('name', '')}' is not frame-aligned at {rate_label}fps."
                    ),
                    clip_name=elem.get('name'),
                ))
        except (ValueError, ZeroDivisionError):
            pass
    return issues


def _check_effect_refs(root: ET.Element) -> List[ValidationIssue]:
    """Verify filter-video refs point to existing effect resources."""
    issues = []
    resource_ids = set()
    for res in root.iter():
        rid = res.get('id')
        if rid and res.tag in ('effect', 'format', 'asset', 'media'):
            resource_ids.add(rid)

    for fv in root.iter('filter-video'):
        ref = fv.get('ref')
        if ref and ref not in resource_ids:
            issues.append(ValidationIssue(
                issue_type=ValidationIssueType.MISSING_EFFECT_REF,
                severity="error",
                message=f"<filter-video> ref=\"{ref}\" has no matching resource.",
            ))
    return issues


def _check_asset_sources(root: ET.Element) -> List[ValidationIssue]:
    """Verify assets have either src attribute or media-rep child."""
    issues = []
    for asset in root.iter('asset'):
        src = asset.get('src', '')
        media_rep = asset.find('media-rep')
        if not src and media_rep is None:
            issues.append(ValidationIssue(
                issue_type=ValidationIssueType.MISSING_MEDIA_REP,
                severity="warning",
                message=(
                    f"<asset id=\"{asset.get('id', '?')}\" "
                    f"name=\"{asset.get('name', '')}\"> "
                    f"has no src attribute and no <media-rep> child."
                ),
                clip_name=asset.get('name'),
            ))
    return issues


def _check_transition_handles(root: ET.Element) -> List[ValidationIssue]:
    """Flag transitions that reach past the media of the clips beside them.

    The requirement is measured from where the transition actually sits
    relative to the cut, not assumed centred, so an off-centre transition
    in a Final Cut export is held to what it really overlaps.
    """
    issues = []
    resources = _resource_index(root)
    frame = _sequence_frame(root)
    for spine in root.iter('spine'):
        children = list(spine)
        for i, transition in enumerate(children):
            if transition.tag != 'transition':
                continue
            outgoing = _spine_neighbour(children, i, -1)
            incoming = _spine_neighbour(children, i, +1)
            try:
                start = parse_seconds(transition.get('offset'))
                end = start + parse_seconds(transition.get('duration'))
                if incoming is not None:
                    cut = parse_seconds(incoming.get('offset'))
                elif outgoing is not None:
                    cut = (parse_seconds(outgoing.get('offset'))
                           + parse_seconds(outgoing.get('duration')))
                else:
                    continue
                short = _transition_shortfalls(
                    outgoing, incoming,
                    max(cut - start, Fraction(0)), max(end - cut, Fraction(0)),
                    resources,
                )
            except (ValueError, ZeroDivisionError):
                continue
            for elem, side, has, needs in short:
                issues.append(ValidationIssue(
                    issue_type=ValidationIssueType.TRANSITION_HANDLES,
                    severity="error",
                    message=(
                        f"<transition name=\"{transition.get('name', '')}\" "
                        f"offset=\"{transition.get('offset', '')}\">: "
                        f"{_describe_shortfall(elem, side, has, needs, frame)}. "
                        f"Final Cut refuses the import."
                    ),
                    timecode=transition.get('offset'),
                    clip_name=elem.get('name'),
                ))
    return issues


_BARE_UUID = re.compile(
    r'^[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12}$'
)


def _check_effect_uids(root: ET.Element) -> List[ValidationIssue]:
    """Flag ``<effect>`` uids written as a bare UUID.

    Final Cut writes an FxPlug effect as ``FxPlug:<UUID>`` and refused a file
    carrying the bare form (#30). A warning, not an error: only Cross Dissolve
    has been seen refused, and the DTD accepts any CDATA here.
    """
    issues = []
    for eff in root.iter('effect'):
        uid = eff.get('uid', '')
        if _BARE_UUID.match(uid):
            issues.append(ValidationIssue(
                issue_type=ValidationIssueType.EFFECT_UID,
                severity="warning",
                message=(
                    f"<effect id=\"{eff.get('id', '?')}\" "
                    f"name=\"{eff.get('name', '')}\"> uid is a bare UUID; "
                    f"Final Cut writes FxPlug effects as \"{FXPLUG_PREFIX}{uid}\"."
                ),
            ))
    return issues


def _document_fps(root: ET.Element) -> Optional[Fraction]:
    """The frame rate of the document's first sequence, from its format's
    frameDuration (``1001/30000s`` -> 30000/1001). None when there is none."""
    formats = {f.get('id'): f for f in root.iter('format')}
    for seq in root.iter('sequence'):
        fmt = formats.get(seq.get('format'))
        dur = fmt.get('frameDuration') if fmt is not None else None
        if dur:
            try:
                frame = parse_seconds(dur)
                return 1 / frame if frame > 0 else None
            except (ValueError, ZeroDivisionError):
                return None
    return None


def validate_fcpxml(root: ET.Element, fps: Optional[float] = None) -> List[ValidationIssue]:
    """Run all DTD validation checks on an FCPXML element tree.

    Args:
        root: The <fcpxml> root Element to validate.
        fps: Frame rate for alignment checks. None (the default) reads it from
            the document's sequence; a 29.97 timeline was checked against 24
            fps and every clip warned "not frame-aligned at 24fps" (2026-11-16).

    Returns:
        List of ValidationIssue objects. Empty list = clean.
    """
    issues: List[ValidationIssue] = []
    issues.extend(_check_child_order(root))
    issues.extend(_check_required_attributes(root))
    issues.extend(_check_timebases(root))
    if fps is None:
        fps = _document_fps(root) or 24.0
    issues.extend(_check_frame_alignment(root, fps))
    issues.extend(_check_effect_refs(root))
    issues.extend(_check_asset_sources(root))
    issues.extend(_check_transition_handles(root))
    issues.extend(_check_effect_uids(root))
    return issues


# ============================================================================
# FCPXML MODIFIER - Load, Edit, Save Workflow
# ============================================================================

class FCPXMLModifier:
    """Load an existing FCPXML file, apply edits, and save.

    This is the primary editing interface used by every MCP server write-tool
    handler.  It wraps an ElementTree parsed from disk and maintains three
    in-memory indices so that clip/asset lookups are fast.

    Index design
    ------------
    ``clips``  : ``Dict[str, ET.Element]``
        Every ``<clip>``, ``<asset-clip>``, and ``<video>`` element keyed by
        its ``id`` attribute, falling back to ``name``, then a generated key.
        **Gotcha**: duplicate clip names (e.g. multiple "Interview_A") mean
        only the *last* element indexed under that name is accessible.  Use
        unique ``id`` attributes when possible.

    ``resources``  : ``Dict[str, Dict[str, Any]]``
        Every ``<asset>`` element keyed by ``id``, with pre-extracted ``name``,
        ``src``, ``start``, ``duration``, and a reference to the raw element.

    ``formats``  : ``Dict[str, Dict[str, Any]]``
        Every ``<format>`` element keyed by ``id``.

    Editing model
    -------------
    1. Look up the target clip via ``_require_clip`` / ``_require_spine_clip``.
    2. Mutate the clip's XML attributes (``start``, ``duration``, ``offset``).
    3. If the edit changes duration, ripple subsequent spine siblings via
       ``_ripple_from_index`` so downstream offsets stay contiguous.
    4. Call ``save()`` to serialise the modified tree back to disk.

    Example::

        modifier = FCPXMLModifier("project.fcpxml")
        modifier.add_marker("clip_0", "00:00:10:00", "Review", MarkerType.INCOMPLETE)
        modifier.trim_clip("clip_1", trim_end="-2s")
        modifier.save("project_modified.fcpxml")

    Attributes:
        path (Path): Filesystem path to the source FCPXML file.
        tree (ET.ElementTree): Parsed XML tree (mutated in-place by edits).
        root (ET.Element): Root ``<fcpxml>`` element.
        fps (float): Detected frame rate from the first ``<format>`` resource.
        clips (Dict[str, ET.Element]): Clip index — see *Index design* above.
        resources (Dict[str, Dict]): Asset index.
        formats (Dict[str, Dict]): Format index.
    """

    def __init__(self, fcpxml_path: str):
        """Load *fcpxml_path*, parse its XML, and build lookup indices.

        The constructor eagerly builds all three indices (clips, resources,
        formats) and detects the project frame rate.  After construction the
        modifier is ready for any editing operation.

        Args:
            fcpxml_path: Absolute or relative path to an ``.fcpxml`` file or
                an ``.fcpxmld`` bundle (a directory wrapping ``Info.fcpxml``
                plus sidecar data files for object tracking / Cinematic mode).

        Raises:
            FileNotFoundError: If *fcpxml_path* does not exist.
            ET.ParseError: If the file is not valid XML.
            ValueError: If no ``<spine>`` is found (checked lazily on first edit).
        """
        path = Path(fcpxml_path)
        self.bundle_dir: Optional[Path] = None
        if path.suffix.lower() == '.fcpxmld':
            self.bundle_dir = path
            inner = path / 'Info.fcpxml'
            if not inner.exists():
                raise FileNotFoundError(
                    f"Info.fcpxml not found in bundle: {fcpxml_path}"
                )
            fcpxml_path = str(inner)
        self.path = Path(fcpxml_path)
        from .safe_xml import safe_parse
        self.tree = safe_parse(fcpxml_path)
        self.root = self.tree.getroot()
        self.fps = self._detect_fps()
        # Every asset this modifier authored from a media path, with the clock
        # it was written on ({"source", "clock"}): handlers report them (#45).
        self.media_clocks: list = []
        # Clips Final Cut 13 holds in place in time: save() puts back any an edit moved.
        self.held = disconnected.Held(self.root, _dtd_insert)
        self._opening = self._spine_opening()
        self._leads = self._transition_leads()
        self._build_resource_index()
        self._build_clip_index()

    def _spine_opening(self) -> TimeValue:
        """Where the storyline starts: 0s, or 3600s in a project that starts at 01:00:00:00."""
        try:
            spine = self._get_spine()
        except ValueError:
            return TimeValue.zero()
        first = next((item for item in spine if item.tag != 'transition'), None)
        sequence = self._sequence_of(spine)
        opening = first.get('offset') if first is not None else None
        if opening is None and sequence is not None:
            opening = sequence.get('tcStart')
        return self._parse_time(opening or '0s')

    def _transition_leads(self) -> Dict[ET.Element, TimeValue]:
        """How far ahead of its cut each transition starts, read before any edit moves its neighbours."""
        leads = {}
        for spine in self.root.iter('spine'):
            for item, cut, _, _ in self._transition_cuts(spine):
                if item.get('offset'):
                    lead = cut - self._parse_time(item.get('offset'))
                    if TimeValue.zero() <= lead <= self._parse_time(item.get('duration', '0s')):
                        leads[item] = lead
        return leads

    def _transition_cuts(self, spine: ET.Element) -> list:
        """[(transition, its cut, the clip before it or None, the clip after it or None)], in order."""
        found, before, waiting = [], None, []
        for item in [*spine, None]:
            if item is not None and item.tag == 'transition':
                waiting.append(item)
                continue
            if item is not None and item.get('offset'):
                cut = self._parse_time(item.get('offset'))
            elif before is not None and before.get('offset'):
                cut = self._parse_time(before.get('offset')) + self._story_length(before)
            else:
                cut = None
            if cut is not None:
                found.extend((transition, cut, before, item) for transition in waiting)
            before, waiting = item, []
        return found

    def _story_length(self, item: ET.Element) -> TimeValue:
        """The storyline time *item* takes; an audition's is its pick's."""
        return self._parse_time(_active_story_item(item).get('duration', '0s'))

    def _detect_fps(self) -> float:
        """Extract frame rate from format resource."""
        for fmt in self.root.findall('.//format'):
            frame_dur = fmt.get('frameDuration', '1/30s')
            if '/' in frame_dur:
                parts = frame_dur.replace('s', '').split('/', 1)
                num, denom = int(parts[0]), int(parts[1])
                if num <= 0:
                    return 30.0
                return denom / num
        return 30.0

    def _build_resource_index(self) -> None:
        """Build ``self.resources`` and ``self.formats`` from ``<asset>``/``<format>`` elements.

        Called once during ``__init__``.  Each asset entry stores the raw
        element plus pre-extracted metadata so callers don't need to
        re-parse attributes on every access.
        """
        self.resources: Dict[str, Dict[str, Any]] = {}
        self.formats: Dict[str, Dict[str, Any]] = {}

        for asset in self.root.findall('.//asset'):
            asset_id = asset.get('id', '')
            rep = original_media_rep(asset)
            self.resources[asset_id] = {
                'id': asset_id,
                'name': asset.get('name', ''),
                'src': asset.get('src', '') or (rep.get('src', '') if rep is not None else ''),
                'start': asset.get('start', '0s'),
                'duration': asset.get('duration', '0s'),
                'element': asset
            }

        for fmt in self.root.findall('.//format'):
            fmt_id = fmt.get('id', '')
            self.formats[fmt_id] = {
                'id': fmt_id,
                'name': fmt.get('name', ''),
                'element': fmt
            }

    def _index_elements(self, tag: str, fallback_prefix: str) -> None:
        """Index XML elements of *tag* into ``self.clips`` by id/name.

        Each element is keyed by its ``id`` attribute, falling back to
        ``name``, then a generated ``{fallback_prefix}_{i}`` key.  This
        replaces three near-identical loops that only differed in the tag
        name and fallback prefix.
        """
        for i, elem in enumerate(self.root.findall(f'.//{tag}')):
            key = elem.get('id') or elem.get('name') or f"{fallback_prefix}_{i}"
            self.clips[key] = elem

    def _build_clip_index(self) -> None:
        """Build ``self.clips`` index from all clip-type elements.

        Indexes ``<clip>``, ``<asset-clip>``, and ``<video>`` tags.  Keys are
        resolved by ``_index_elements`` (``id`` → ``name`` → generated).

        .. warning::
            Duplicate names cause last-one-wins overwrites.  If your project
            has multiple clips named "Interview_A", only the last one parsed
            will be reachable by name.  Prefer unique ``id`` attributes.
        """
        self.clips: Dict[str, ET.Element] = {}
        for tag, prefix in (('clip', 'clip'), ('asset-clip', 'asset_clip'), ('video', 'video')):
            self._index_elements(tag, prefix)

    def _get_spine(self) -> ET.Element:
        """Get the primary storyline spine.

        Finds the spine inside the project/sequence hierarchy, NOT inside
        compound clip media resources.
        """
        # Prefer the main timeline spine (under project/sequence)
        spine = self.root.find('.//project/sequence/spine')
        if spine is None:
            # Fall back to any spine (for simple FCPXML without project wrapper)
            spine = self.root.find('.//spine')
        if spine is None:
            raise ValueError("No spine found in FCPXML")
        return spine

    def _iter_spine_clips(self) -> list[tuple[int, ET.Element]]:
        """Return an indexed list of clip-type elements in the primary spine.

        Filters out gaps, transitions, and other non-clip elements, returning
        only ``(index_in_spine, element)`` pairs where the tag is in
        ``CLIP_TAGS``.  The index is the element's position among *all* spine
        children (not just clips), so it stays valid for insertion/removal.
        """
        spine = self._get_spine()
        return [
            (i, child)
            for i, child in enumerate(spine.findall('*'))
            if child.tag in CLIP_TAGS
        ]

    def _find_spine_clip_at_seconds(self, target_seconds: float) -> tuple[ET.Element, float]:
        """Find the spine clip containing *target_seconds* and return it with the local time.

        Returns:
            ``(clip_element, local_seconds)`` — the clip and *target_seconds*
            expressed in that clip's LOCAL time frame, which is what a child
            marker's ``start`` must hold. Local time begins at the clip's
            ``start`` attribute (its source in-point), so this is
            ``start + (target - offset)``, not ``target - offset``. Until
            0.19.3 the ``start`` term was dropped, and a marker placed "at
            12s" on a clip trimmed 2s into its source landed at 10s in Final
            Cut Pro. ``auto_at_cuts`` had always used ``start`` directly and
            was right; this path now agrees with it and with
            ``timeline_marker_seconds``.

        Raises:
            ValueError: If no clip spans the requested position.
        """
        spine = self._get_spine()
        for child in spine.findall('*'):
            if child.tag not in SPINE_ELEMENT_TAGS or child.tag in ('gap', 'transition'):
                continue
            offset = self._parse_time(child.get('offset', '0s')).to_seconds()
            child = _active_story_item(child)  # an audition itself holds no markers
            dur = self._parse_time(child.get('duration', '0s')).to_seconds()
            if offset <= target_seconds < offset + dur:
                start = self._parse_time(child.get('start', '0s')).to_seconds()
                return child, start + (target_seconds - offset)
        raise ValueError(f"No spine clip at position {target_seconds:.3f}s")

    # ------------------------------------------------------------------
    # Connected-clip geometry
    #
    # A music video cut in Final Cut has nothing on the spine: one <gap>
    # holds the whole timeline and every visual hangs off it as a connected
    # clip on a lane.  Everything above this point walks spine children and
    # therefore sees an empty edit on that shape (issue #16).  The helpers
    # below work in exact Fractions on the raw attributes — see
    # ``fcpxml/rational.py`` for why ``_parse_time`` cannot be used here.
    # ------------------------------------------------------------------

    def _sequence_frame_duration(self) -> Fraction:
        """Exact seconds-per-frame, taken from the format the sequence names.

        Not from ``self.fps``, which is a float derived from whichever
        ``<format>`` appears first in resources.  A 23.98 sequence in a
        project holding one 50p drone plate is the shape that made
        last-format-wins pick the wrong rate in the parser (v0.14.3); the
        same footgun exists here, and a float rate cannot represent
        1001/24000 exactly in the first place.
        """
        sequence = self.root.find('.//sequence')
        fmt_id = sequence.get('format', '') if sequence is not None else ''
        fmt = self.formats.get(fmt_id)
        if fmt is None:
            first = self.root.find('.//format')
            if first is None:
                return Fraction(1, 30)
            return frame_duration_from_attr(first.get('frameDuration'))
        return frame_duration_from_attr(fmt['element'].get('frameDuration'))

    def iter_connected_clips(self) -> list[tuple[int, ET.Element, ET.Element]]:
        """Every lane-bearing clip under the spine as ``(lane, element, host)``.

        Covers both attachment forms: a ``lane`` attribute on a direct child
        of a spine element (including a ``<gap>``), and a connected storyline
        (``<spine lane="n" offset="...">``, or the legacy ``<storyline>``)
        holding several clips.  Mirrors
        ``FCPXMLParser._iter_connected_elements`` so read and write agree on
        what counts as connected.

        *host* is the element whose clock the clip's ``offset`` is written
        on, and it is not optional bookkeeping: the host is required to
        place the clip on the timeline at all.  For a direct connected clip
        it is the spine element it hangs off; for a clip in a connected
        storyline it is the storyline, whose clock starts at 0.  See
        :meth:`connected_timeline_offset`.
        """
        found: list[tuple[int, ET.Element, ET.Element]] = []
        for parent in self._get_spine().findall('*'):
            if parent.tag not in SPINE_ELEMENT_TAGS:
                continue
            for child in parent:
                lane_attr = child.get('lane')
                if parent.tag == 'sync-clip' and not disconnected.is_connected(child, parent):
                    continue  # its own synced sound and picture
                if lane_attr is not None and child.tag in CONNECTED_CLIP_TAGS:
                    found.append((int(lane_attr), child, parent))
                elif child.tag in CONNECTED_STORYLINE_TAGS:
                    lane = int(child.get('lane', '1'))
                    for sub in child:
                        if sub.tag in CONNECTED_CLIP_TAGS:
                            found.append((lane, sub, child))
        return found

    def iter_connected_storylines(self) -> list[tuple[int, ET.Element, ET.Element]]:
        """Every connected storyline as ``(lane, storyline, host)``; *host* is
        the spine element it hangs off, on whose clock its ``offset`` is."""
        found: list[tuple[int, ET.Element, ET.Element]] = []
        for parent in self._get_spine().findall('*'):
            if parent.tag not in SPINE_ELEMENT_TAGS:
                continue
            for child in parent:
                if parent.tag == 'sync-clip' and not disconnected.is_connected(child, parent):
                    continue
                if child.tag in CONNECTED_STORYLINE_TAGS:
                    found.append((int(child.get('lane', '1')), child, parent))
        return found

    def _storyline_host(self, storyline: ET.Element) -> ET.Element:
        for parent in self._get_spine().findall('*'):
            for child in parent:
                if child is storyline:
                    return parent
        raise ValueError("connected storyline is not attached to the primary storyline")

    def connected_timeline_offset(self, element: ET.Element, host: ET.Element) -> Fraction:
        """Where a connected clip actually sits on the timeline, in seconds.

        A connected clip's ``offset`` is measured in its host element's
        *source* time frame, not the timeline's, so the position is
        ``host.offset + (element.offset - host.start)``.  Reading the
        attribute directly is right only when the host's ``offset`` and
        ``start`` happen to be equal.

        Both shapes occur in the wild and they disagree by an hour:

        * ``examples/music-video.fcpxml`` — ``<gap offset="3600s"
          start="3600s">``, so a clip at ``offset="3604s"`` is at 4s.
        * A real Final Cut export — ``<gap offset="0s"
          start="86400314/24000s">``, so a clip at ``offset="86400314/24000s"``
          is at 0s, not at 3600s.

        Taking the raw attribute would have put every clip in the second
        project one hour past the end of its own timeline.

        When *host* is a connected storyline, the clip's ``offset`` is on the
        storyline's own clock, which starts at 0 where the storyline starts:
        ``host position + (storyline.offset - host.start) + element.offset``.
        """
        if host.tag in CONNECTED_STORYLINE_TAGS:
            return (self.connected_timeline_offset(host, self._storyline_host(host))
                    + parse_seconds(element.get('offset', '0s')))
        return (
            parse_seconds(host.get('offset', '0s'))
            + parse_seconds(element.get('offset', '0s'))
            - parse_seconds(host.get('start', '0s'))
        )

    def connected_offset_attribute(self, timeline_seconds: Fraction, host: ET.Element) -> Fraction:
        """Inverse of :meth:`connected_timeline_offset` — what to write back."""
        if host.tag in CONNECTED_STORYLINE_TAGS:
            return timeline_seconds - self.connected_timeline_offset(host, self._storyline_host(host))
        return (
            parse_seconds(host.get('start', '0s'))
            + timeline_seconds
            - parse_seconds(host.get('offset', '0s'))
        )

    def _storyline_extent(self, storyline: ET.Element) -> tuple[Fraction, Fraction]:
        """(timeline start of its first item, its length) for a connected storyline."""
        spans = []
        running = Fraction(0)
        for item in storyline:
            if item.tag == 'transition':
                continue
            local = (parse_seconds(item.get('offset')) if item.get('offset') is not None else running)
            running = local + parse_seconds(item.get('duration', '0s'))
            spans.append((local, running))
        zero = self.connected_timeline_offset(storyline, self._storyline_host(storyline))
        if not spans:
            return zero, Fraction(0)
        first = min(a for a, _ in spans)
        return zero + first, max(b for _, b in spans) - first

    def timeline_origin(self) -> Fraction:
        """The timeline's zero point in absolute seconds.

        Final Cut starts sequences at 01:00:00:00 by broadcast convention, so
        real exports put the first element at 3600s while ``tcStart`` still
        reads ``0s``.  Derived from the earliest element rather than read off
        ``tcStart`` for exactly that reason — the same call
        ``preview._timeline_origin`` makes.
        """
        starts: list[Fraction] = []
        for child in self._get_spine().findall('*'):
            if child.tag in SPINE_ELEMENT_TAGS:
                starts.append(parse_seconds(child.get('offset', '0s')))
        starts.extend(
            self.connected_timeline_offset(element, host)
            for _, element, host in self.iter_connected_clips()
        )
        return min(starts) if starts else Fraction(0)

    def timeline_marker_seconds(self) -> list[Fraction]:
        """Every marker position in timeline-relative seconds, sorted.

        A marker's ``start`` is in its host element's source-time frame, so
        its timeline position is ``host.offset + (marker.start - host.start)``,
        minus the timeline origin.  Markers written directly on the
        ``<sequence>`` (which ``examples/sample.fcpxml`` does, and Apple's DTD
        does not actually allow) are already timeline-absolute and only need
        the origin removed.
        """
        origin = self.timeline_origin()
        positions: list[Fraction] = []

        def collect(host: ET.Element, host_offset: Fraction, host_start: Fraction) -> None:
            for child in host:
                if child.tag in MARKER_XML_TAGS:
                    at = parse_seconds(child.get('start', '0s'))
                    positions.append(host_offset + (at - host_start) - origin)

        sequence = self.root.find('.//sequence')
        if sequence is not None:
            for child in sequence:
                if child.tag in MARKER_XML_TAGS:
                    positions.append(parse_seconds(child.get('start', '0s')) - origin)

        for element in self._get_spine().findall('*'):
            shown = _active_story_item(element)
            collect(
                shown,
                parse_seconds(element.get('offset', '0s')),
                parse_seconds(shown.get('start', '0s')),
            )
        for _, element, host in self.iter_connected_clips():
            collect(
                element,
                self.connected_timeline_offset(element, host),
                parse_seconds(element.get('start', '0s')),
            )

        return sorted(set(positions))

    def snap_connected_clips(
        self,
        marker_seconds: list,
        max_shift_frames: int = 6,
        prefer: str = "nearest",
        include_audio_lanes: bool = False,
    ) -> Dict[str, Any]:
        """Slide connected clips onto the nearest marker, lane by lane.

        Each connected clip's ``offset`` is a cut point — the frame its lane
        changes.  Snapping moves that offset and nothing else, so the clip
        keeps its length and its source in-point and simply lands on the
        beat.

        Three rules, decided rather than assumed:

        **Non-rippling.** Moving one clip never shifts the clips after it in
        its lane.  Connected clips are not magnetic to each other, and
        rippling would rearrange an edit the user already made.

        **Lanes are independent.** Lane 2 snapping while lane 1 does not is
        correct; they are separate visual layers.

        **Overlap is skipped, never forced.** A move that would push a clip
        into its neighbour in the same lane is reported as skipped and the
        clip is left where it is.  The neighbour on the left is compared at
        its post-move position (it was processed first), the one on the
        right at its original position, since it will not move on this clip's
        account.

        Negative lanes hold connected audio.  On a music video that is the
        track the beat grid was derived FROM, and sliding it would desync the
        entire edit against the thing it is being synced to, so they are left
        alone unless *include_audio_lanes* is set.

        Args:
            marker_seconds: Marker positions in timeline-relative seconds.
            max_shift_frames: A cut further than this from every marker is
                left alone.
            prefer: ``nearest``, ``earlier`` (only markers at or before the
                cut), or ``later``.
            include_audio_lanes: Also snap clips on negative lanes.

        Returns:
            A report dict with ``considered``, ``moved``, ``already_aligned``,
            ``out_of_range``, ``skipped``, ``audio_lane_clips`` and ``lanes``.
            Every clip in ``considered`` appears in exactly one bucket.
        """
        frame_duration = self._sequence_frame_duration()
        origin = self.timeline_origin()
        markers = sorted(Fraction(str(m)) if not isinstance(m, Fraction) else m
                         for m in marker_seconds)
        tolerance = max_shift_frames * frame_duration

        report: Dict[str, Any] = {
            'considered': 0,
            'moved': [],
            'already_aligned': [],
            'out_of_range': [],
            'skipped': [],
            'audio_lane_clips': 0,
            'lanes': [],
        }
        if not markers:
            return report

        # A clip in a connected storyline is magnetic to its neighbours, as
        # on the primary storyline: moving one alone would overlap the next
        # or open a hole Final Cut never wrote. The storyline moves as one,
        # by its own offset, and keeps every cut inside it.
        lanes: Dict[int, list] = {}
        for lane, element, host in self.iter_connected_clips():
            if host.tag not in CONNECTED_STORYLINE_TAGS:
                lanes.setdefault(lane, []).append((element, host))
        for lane, storyline, host in self.iter_connected_storylines():
            lanes.setdefault(lane, []).append((storyline, host))

        for lane in sorted(lanes):
            if lane < 0 and not include_audio_lanes:
                report['audio_lane_clips'] += len(lanes[lane])
                continue
            report['lanes'].append(lane)

            # 'offset' here is the clip's TIMELINE position, not its raw
            # attribute — the two differ by the host's start on a real
            # export. Everything below reasons in timeline seconds and
            # converts back only at the moment of writing.
            def entry(element: ET.Element, host: ET.Element) -> Dict[str, Any]:
                if element.tag in CONNECTED_STORYLINE_TAGS:
                    begins, length = self._storyline_extent(element)
                    return {'element': element, 'host': host, 'offset': begins, 'duration': length,
                            'storyline': begins - self.connected_timeline_offset(element, host)}
                return {
                    'element': element,
                    'host': host,
                    'offset': self.connected_timeline_offset(element, host),
                    'duration': parse_seconds(element.get('duration', '0s')),
                }

            entries = sorted(
                (entry(element, host) for element, host in lanes[lane]),
                key=lambda e: e['offset'],
            )

            for index, entry in enumerate(entries):
                report['considered'] += 1
                element = entry['element']
                name = element.get('name', element.tag)
                if 'storyline' in entry:
                    first = next((c for c in element if c.tag != 'transition'), None)
                    name = f"storyline from {first.get('name', first.tag) if first is not None else 'nothing'}"
                cut = entry['offset'] - origin
                where = {'name': name, 'lane': lane, 'at_seconds': float(entry['offset'] - origin)}

                best = _nearest_marker(markers, cut, tolerance, prefer)
                if best is None:
                    nearest = min((abs(m - cut) for m in markers), default=None)
                    report['out_of_range'].append({
                        **where,
                        'nearest_marker_frames': (
                            None if nearest is None
                            else float(nearest / frame_duration)
                        ),
                    })
                    continue

                new_offset = origin + best
                shift_frames = to_frames(new_offset - entry['offset'], frame_duration)
                if shift_frames == 0:
                    report['already_aligned'].append(where)
                    continue

                # Re-derive from the frame count so the written offset and the
                # reported shift cannot disagree.
                new_offset = entry['offset'] + shift_frames * frame_duration
                new_end = new_offset + entry['duration']

                if new_offset < 0:
                    report['skipped'].append({
                        **where, 'reason': 'would start before the timeline',
                    })
                    continue
                if index > 0:
                    previous = entries[index - 1]
                    if new_offset < previous['offset'] + previous['duration']:
                        report['skipped'].append({
                            **where,
                            'reason': (
                                f"would overlap {previous['element'].get('name', 'the previous clip')}"
                            ),
                        })
                        continue
                if index + 1 < len(entries):
                    following = entries[index + 1]
                    if new_end > following['offset']:
                        report['skipped'].append({
                            **where,
                            'reason': (
                                f"would overlap {following['element'].get('name', 'the next clip')}"
                            ),
                        })
                        continue

                # a storyline's offset is where its clock's 0 falls, which
                # its first item may follow; that distance moves with it
                written = new_offset - entry.get('storyline', Fraction(0))
                element.set('offset', format_seconds(
                    self.connected_offset_attribute(written, entry['host']),
                    frame_duration,
                ))
                entry['offset'] = new_offset
                report['moved'].append({
                    **where,
                    'to_seconds': float(new_offset - origin),
                    'shift_frames': shift_frames,
                })

        return report

    def snap_spine_cuts(
        self,
        marker_seconds: list,
        max_shift_frames: int = 6,
        prefer: str = "nearest",
    ) -> Dict[str, Any]:
        """Roll each primary-storyline cut onto the nearest marker.

        A roll edit gives one side of the cut exactly the frames it takes
        from the other. The timeline keeps its length, nothing after the cut
        moves, and the incoming clip's ``start`` moves with its ``offset``,
        so every frame still on screen is the one that was there before.
        Sound rolls with the picture: a split edit keeps the overlap it had.

        A roll that needs media the clip does not have, or whose media range
        this cannot read, is skipped and reported, never forced. Markers and
        connected items the cut passes over are handed to the clip that now
        plays at that moment, at the same timeline position.

        Returns ``considered``, ``moved``, ``already_aligned``,
        ``out_of_range`` and ``skipped``, shaped as in
        :meth:`snap_connected_clips`; every considered cut is in one bucket
        and ``lane`` is 0.
        """
        frame = self._sequence_frame_duration()
        origin = self.timeline_origin()
        markers = sorted(m if isinstance(m, Fraction) else Fraction(str(m))
                         for m in marker_seconds)
        report: Dict[str, Any] = {
            'considered': 0, 'moved': [], 'already_aligned': [],
            'out_of_range': [], 'skipped': [],
        }
        # Every item, not only SPINE_ELEMENT_TAGS: leaving out an mc-clip
        # would make the clips on either side of it look adjacent.
        items = self._get_spine().findall('*')
        for index in range(1, len(items)):
            outgoing, incoming = items[index - 1], items[index]
            if incoming.tag == 'transition' or (index == 1 and outgoing.tag == 'transition'):
                continue  # counted once, from the transition's far side
            report['considered'] += 1
            cut = parse_seconds(incoming.get('offset', '0s')) - origin
            where = {'name': incoming.get('name', incoming.tag), 'lane': 0,
                     'at_seconds': float(cut)}

            best = _nearest_marker(markers, cut, max_shift_frames * frame, prefer)
            if best is None:
                nearest = min((abs(m - cut) for m in markers), default=None)
                report['out_of_range'].append({
                    **where,
                    'nearest_marker_frames': None if nearest is None else float(nearest / frame),
                })
                continue
            shift_frames = to_frames(best - cut, frame)
            if shift_frames == 0:
                report['already_aligned'].append(where)
                continue

            shift = shift_frames * frame
            around = items[max(0, index - 2):index + 2]
            if any(item.tag == 'transition' for item in around):
                reason = 'next to a transition'
            else:
                reason = self._roll_obstacle(items, index, shift, frame)
            if reason:
                report['skipped'].append({**where, 'reason': reason})
                continue
            self._roll_cut(outgoing, incoming, shift, frame)
            report['moved'].append({
                **where, 'to_seconds': float(cut + shift), 'shift_frames': shift_frames,
            })
        return report

    def _roll_obstacle(
        self, items: List[ET.Element], index: int, shift: Fraction, frame: Fraction,
    ) -> Optional[str]:
        """Why the cut before spine item *index* cannot roll by *shift*, or None."""
        outgoing, incoming = items[index - 1], items[index]
        resources = _resource_index(self.root)
        for item in (outgoing, incoming):
            name = item.get('name', item.tag)
            if item.get('offset') is None or item.get('duration') is None:
                return f"{name} has no offset or duration of its own"
            if item.find('timeMap') is not None:
                return f"{name} is retimed"
            if (item.get('audioStart') is None) != (item.get('audioDuration') is None):
                return f"{name} has a partly written split edit"
            asset = resources.get(item.get('ref', ''))
            if item.get('start') is None and asset is not None and parse_seconds(asset.get('start')):
                return f"{name} does not say where in its media it starts"

        out_end = parse_seconds(outgoing.get('offset')) + parse_seconds(outgoing.get('duration'))
        if out_end != parse_seconds(incoming.get('offset')):
            return f"does not meet the end of {outgoing.get('name', outgoing.tag)}"

        def conformed(item: ET.Element) -> bool:
            return any(c.get('scaleEnabled', '1') != '0' for c in item.findall('conform-rate'))

        if conformed(incoming):
            # its in point would move, and that is not written in sequence time
            return f"{incoming.get('name', incoming.tag)} is rate-conformed"

        shrinking, growing = (incoming, outgoing) if shift > 0 else (outgoing, incoming)
        short, left = shrinking.get('name', shrinking.tag), parse_seconds(shrinking.get('duration')) - abs(shift)
        if left < frame:
            return f"would leave {short} under one frame"
        if parse_seconds(shrinking.get('audioDuration', shrinking.get('duration'))) - abs(shift) < frame:
            return f"would leave the sound of {short} under one frame"
        at = items.index(shrinking)
        for neighbour, side in ((at - 1, 1), (at + 1, 0)):
            if 0 <= neighbour < len(items) and _sound_overhang(items[neighbour])[side] >= max(left, frame):
                other = items[neighbour]
                return f"the sound of {other.get('name', other.tag)} would run past {short}"

        name = growing.get('name', growing.tag)
        start = parse_seconds(growing.get('start'))
        synthesised = growing.tag in ('gap', 'title') or (
            growing.tag == 'video' and _media_bounds(growing, resources) is None)
        if synthesised and start + shift < 0 and any(
                child.find('.//keyframe') is not None for child in growing if child.get('lane') is None):
            return f"{name} is animated and has no time before its in point"
        if growing.tag in ('gap', 'title'):
            return None  # synthesised, so there is always more of it
        resource = resources.get(growing.get('ref', ''))
        if growing.tag not in ('asset-clip', 'video', 'audio') or resource is None or conformed(growing):
            return f"cannot tell how much media {name} has to spare"
        bounds = _media_bounds(growing, resources)
        if bounds is None:
            return None  # a still or a generator
        end = start + parse_seconds(growing.get('duration'))
        lead, lag = _sound_overhang(growing)
        if shift > 0 and end + shift > bounds[1]:
            return f"{name} has no media past its out point"
        if shift < 0 and start + shift < bounds[0]:
            return f"{name} has no media before its in point"
        if shift > 0 and end + lag + shift > bounds[1]:
            return f"{name} has no sound past its out point"
        if shift < 0 and start - lead + shift < bounds[0]:
            return f"{name} has no sound before its in point"
        return None

    @staticmethod
    def _add_head_room(item: ET.Element, frame: Fraction) -> None:
        """Start *item*'s own clock an hour later, as Final Cut writes a gap or
        a title. Everything on that clock moves with it, so nothing changes."""
        hour = to_frames(Fraction(3600), frame) * frame
        item.set('start', _exact_time_attr(parse_seconds(item.get('start')) + hour, frame))
        for child in item:
            if child.tag in _MARKER_ITEM_TAGS:
                if child.get('start') is not None:
                    child.set('start', _exact_time_attr(parse_seconds(child.get('start')) + hour, frame))
            elif child.get('lane') is not None or child.get('offset') is not None:
                child.set('offset', _exact_time_attr(parse_seconds(child.get('offset')) + hour, frame))

    @staticmethod
    def _roll_cut(
        outgoing: ET.Element, incoming: ET.Element, shift: Fraction, frame: Fraction,
    ) -> None:
        """Move the cut between two adjacent spine items by *shift* seconds."""
        def write(value: Fraction) -> str:
            return _exact_time_attr(value, frame)

        def clock(item: ET.Element) -> Fraction:
            """What to add to a time on *item*'s local clock to get timeline time."""
            return parse_seconds(item.get('offset')) - parse_seconds(item.get('start', '0s'))

        if incoming.tag in ('gap', 'title', 'video') and parse_seconds(incoming.get('start')) + shift < 0:
            FCPXMLModifier._add_head_room(incoming, frame)

        # A roll changes neither clock, so these hold before and after it.
        out_clock, in_clock = clock(outgoing), clock(incoming)
        cut = parse_seconds(incoming.get('offset')) + shift
        outgoing.set('duration', write(parse_seconds(outgoing.get('duration')) + shift))
        incoming.set('duration', write(parse_seconds(incoming.get('duration')) - shift))
        incoming.set('offset', write(cut))
        incoming.set('start', write(cut - in_clock))
        # A split edit writes its sound out; roll that edge by the same frames.
        if outgoing.get('audioDuration') is not None:
            outgoing.set('audioDuration', write(parse_seconds(outgoing.get('audioDuration')) + shift))
        if incoming.get('audioDuration') is not None:
            incoming.set('audioStart', write(parse_seconds(incoming.get('audioStart')) + shift))
            incoming.set('audioDuration', write(parse_seconds(incoming.get('audioDuration')) - shift))

        source, target = (incoming, outgoing) if shift > 0 else (outgoing, incoming)
        source_clock, target_clock = (
            (in_clock, out_clock) if shift > 0 else (out_clock, in_clock))
        for child in list(source):
            if child.tag in MARKER_XML_TAGS:
                attr = 'start'
            elif disconnected.is_connected(child, source):
                attr = 'offset'
            else:
                continue  # what the clip itself plays, synced sound included, stays in it
            at = parse_seconds(child.get(attr, '0s')) + source_clock
            # Only what the cut passed over: an item already anchored
            # outside its clip is not this edit's to move.
            if min(cut, cut - shift) <= at < max(cut, cut - shift):
                source.remove(child)
                child.set(attr, write(at - target_clock))
                _dtd_insert(target, child)

    def _parse_time(self, tc: str) -> TimeValue:
        """Parse a timecode string to TimeValue."""
        return TimeValue.from_timecode(tc, self.fps)

    def _get_clip_times(
        self, clip: ET.Element
    ) -> tuple:
        """Return (start, duration, offset) TimeValues for a clip element."""
        asset = self.resources.get(clip.get('ref'), {})
        return (
            self._parse_time(clip.get('start', asset.get('start', '0s'))),
            self._parse_time(clip.get('duration', '0s')),
            self._parse_time(clip.get('offset', '0s')),
        )

    def _resolve_clip_duration(
        self,
        asset: dict,
        duration: Optional[str] = None,
        in_point: Optional[str] = None,
        out_point: Optional[str] = None,
    ) -> tuple['TimeValue', 'TimeValue']:
        """Compute clip duration and source start from optional overrides.

        Centralises the three-way fallback logic shared by insert_clip,
        add_connected_clip, and add_audio_clip:

        1. If *in_point* and *out_point* are given → subclip range.
        2. Else if *duration* is given → explicit duration from the asset's start.
        3. Else → full asset duration from the asset's start.

        A clip's ``start`` is on its ASSET's clock, which begins at
        ``<asset start>``: a camera clip with 01:00:00:00 timecode begins at
        3600s, and a clip written at 0s asks for an hour of media before the
        file starts. Final Cut shows it empty (the write-side twin of #45),
        so a clip with no in-point starts where its asset does, and an
        in-point before that is refused rather than guessed at.

        Returns:
            ``(clip_duration, source_start)`` TimeValue pair.
        """
        origin = self._parse_time(asset.get('start') or '0s')
        if in_point and out_point:
            in_time = self._parse_time(in_point)
            out_time = self._parse_time(out_point)
            if in_time < origin:
                raise ValueError(
                    f"in_point {in_point} is before asset '{asset.get('name', '')}' begins: "
                    f"its clock starts at {asset.get('start')} (the file's timecode). "
                    f"In- and out-points are on the asset's clock, as Final Cut writes a "
                    f"clip's start; {in_point} into the file is {(origin + in_time).to_fcpxml()}."
                )
            return out_time - in_time, in_time
        if duration:
            return self._parse_time(duration), origin
        return self._parse_time(asset.get('duration', '0s')), origin

    def _make_asset_clip(
        self,
        asset_id: str,
        name: str,
        offset: 'TimeValue',
        start: 'TimeValue',
        duration: 'TimeValue',
        *,
        parent: Optional[ET.Element] = None,
        **extra_attrs: str,
    ) -> ET.Element:
        """Build an ``<asset-clip>`` element with standard attributes.

        Centralises the repeated element creation shared by insert_clip,
        add_connected_clip, and add_audio_clip.  Each caller can pass
        additional attributes (``lane``, ``audioRole``, ``format``) via
        *extra_attrs*.

        Args:
            asset_id: Resource reference (e.g. ``'r3'``).
            name: Human-readable clip name.
            offset: Timeline offset (or offset within parent for connected clips).
            start: Source media start point.
            duration: Clip duration.
            parent: If given, create the element as a SubElement of *parent*;
                otherwise create a detached Element.
            **extra_attrs: Additional XML attributes (``lane``, ``audioRole``).

        Returns:
            The new ``<asset-clip>`` Element.
        """
        if parent is not None:
            elem = ET.SubElement(parent, 'asset-clip')
        else:
            elem = ET.Element('asset-clip')
        elem.set('ref', asset_id)
        elem.set('offset', offset.to_fcpxml())
        elem.set('name', name)
        elem.set('start', start.to_fcpxml())
        elem.set('duration', duration.to_fcpxml())
        for attr, val in extra_attrs.items():
            elem.set(attr, val)
        return elem

    def _require_clip(self, clip_id: str) -> ET.Element:
        """Look up a clip by ID/name, raising if not found.

        Centralises the get-or-raise pattern used by every clip-mutating
        method so the error message stays consistent and future
        enhancements (fuzzy matching, suggestions) only need one site.
        """
        if isinstance(clip_id, str) and clip_id.startswith('/fcpxml['):
            # An exact clip_path (inspect.list_keyframes) picks ONE clip even
            # when Final Cut gave every bladed piece the same name.
            from .clip_edits import paths
            clip = paths(self.root)[0].get(clip_id)
            if clip is None:
                raise ValueError(f"No clip at clip_path {clip_id}")
            return clip
        clip = self.clips.get(clip_id)
        if clip is None:
            raise ValueError(f"Clip not found: {clip_id}")
        return clip

    def _require_spine_clip(self, clip_id: str) -> tuple[ET.Element, ET.Element, int]:
        """Look up a clip and verify it lives in the primary spine.

        Returns:
            ``(spine, clip, index_in_spine)`` tuple.

        Raises:
            ValueError: If the clip doesn't exist or isn't in the spine.
        """
        clip = self._require_clip(clip_id)
        spine = self._get_spine()
        clip_index = self._find_clip_index(spine, clip)
        if clip_index is None:
            raise ValueError(f"Clip not in spine: {clip_id}")
        return spine, clip, clip_index

    def _find_clip_index(self, spine: ET.Element, clip: ET.Element) -> int | None:
        """Find the index of a clip in the spine. Returns None if not found."""
        for i, child in enumerate(spine):
            if child == clip:
                return i
        return None

    @staticmethod
    def _find_neighbor_clip(
        spine_list: list, index: int, direction: str
    ) -> Optional[ET.Element]:
        """Find the nearest non-gap clip before or after *index* in *spine_list*.

        Args:
            spine_list: Materialised list of spine children.
            index: Position to search from (exclusive).
            direction: ``'prev'`` to search backward, ``'next'`` to search forward.

        Returns:
            The first clip-type element found, or ``None``. A title, multicam or synchronized clip in between
            ends the search: a clip beyond it does not touch this place.
        """
        beside = reversed(spine_list[:index]) if direction == 'prev' else spine_list[index + 1:]
        found = next((item for item in beside if item.tag not in ('gap', 'transition')), None)
        return found if found is not None and found.tag in CLIP_TAGS else None

    def _resolve_asset(
        self, asset_id: Optional[str], asset_name: Optional[str]
    ) -> tuple:
        """Look up an asset by ID or name from ``self.resources``.

        Returns:
            ``(asset_dict, resolved_asset_id)`` tuple.

        Raises:
            ValueError: If neither ID nor name matches a known asset.
        """
        if asset_id and asset_id in self.resources:
            return self.resources[asset_id], asset_id
        if asset_name:
            for res_id, res_data in self.resources.items():
                if res_data.get('name') == asset_name:
                    return res_data, res_id
        raise ValueError(f"Asset not found: {asset_id or asset_name}")

    def _asset_from_src(self, src: str) -> tuple:
        """A new ``<asset>`` for the media file at *src*, on its own clock.

        For footage made anywhere (a camera, a generator, a download): its
        length, rate and size are probed (the format is reused when one
        matches), its ``<asset start>`` is its timecode track's
        (``media_clock``), and its URL is the form Final Cut writes. Refuses
        a file that is missing or has no picture ffprobe can read: an asset
        whose length or rate was guessed is a clip Final Cut conforms wrong.

        Returns:
            ``(asset_dict, asset_id)``, like :meth:`_resolve_asset`.
        """
        from .gen import _ensure_format
        from .media_clock import media_url, read_clock
        from .media_intel import media_src_to_path
        from .rational import format_seconds

        path = media_src_to_path(src)
        for asset_id, asset in self.resources.items():
            # The same file again is the same asset: one <asset> per file.
            if asset.get('src') and media_src_to_path(asset['src']) == path:
                return asset, asset_id
        if not Path(path).is_file():
            raise ValueError(f"src not found: {path}")
        probe = media_input.probe_video(path)
        if probe is None:
            raise ValueError(
                f"{Path(path).name}: no picture ffprobe could read (is ffprobe installed?). "
                "For a sound file, use add_audio with src."
            )
        resources = self.root.find('.//resources')
        if resources is None:
            raise ValueError("No <resources> element found in FCPXML")
        fmt_id = _ensure_format(resources, probe)
        asset_id = self._unique_resource_id(resources, 'r_src1')
        clock = read_clock(path)
        self.media_clocks.append({"source": path, "clock": clock})
        duration = format_seconds(probe["duration"], 1 / probe["fps"])
        element = _create_asset_element(
            resources, asset_id, Path(path).stem, media_url(path),
            duration=duration, start=clock.start_attr,
            has_video="1", has_audio="1" if probe["has_audio"] else "0",
        )
        element.set('format', fmt_id)
        asset = {'id': asset_id, 'name': Path(path).stem, 'src': media_url(path),
                 'start': clock.start_attr, 'duration': duration, 'element': element}
        self.resources[asset_id] = asset
        return asset, asset_id

    def _asset_for(self, asset_id, asset_name, src) -> tuple:
        """The asset a new clip plays: an existing one by id or name, or a new
        one from *src*. Both at once is refused rather than one silently
        dropped. Returns ``(asset, asset_id, from_src)``."""
        if src and (asset_id or asset_name):
            raise ValueError("Give src or asset_id/asset_name, not both: src brings in a new file, "
                             "asset_id and asset_name pick one already in the project.")
        if src:
            asset, asset_id = self._asset_from_src(src)
            return asset, asset_id, True
        asset, asset_id = self._resolve_asset(asset_id, asset_name)
        return asset, asset_id, False

    def _whole_frames(self, duration: 'TimeValue') -> 'TimeValue':
        """*duration* floored to whole frames of the sequence. A clip that runs
        a file's own length (29.97 media in a 23.976 cut) ends between frames
        and pushes every later spine item off the grid, as gen's insert
        already avoids."""
        frame = self._sequence_frame_duration()
        frames = Fraction(duration.numerator, duration.denominator) // frame
        if frames < 1:
            raise ValueError(f"The file is shorter than one frame of the sequence ({frame}s).")
        whole = frames * frame
        return TimeValue(frames * frame.numerator, frame.denominator) if whole.denominator != 1 \
            else TimeValue(whole.numerator, 1)

    @staticmethod
    def _unique_resource_id(resources: ET.Element, prefix: str) -> str:
        """Generate a unique resource ID with the given *prefix*.

        Starts with ``prefix`` (e.g. ``'r_audio1'``), appending an
        incrementing counter until no collision exists in *resources*.
        """
        existing_ids = {el.get('id', '') for el in resources}
        candidate = prefix
        counter = 2
        while candidate in existing_ids:
            # Strip trailing digits from prefix for the counter suffix
            base = prefix.rstrip('0123456789')
            candidate = f'{base}{counter}'
            counter += 1
        return candidate

    def _find_spine_element_at_timecode(
        self, spine: ET.Element, target_tc: str, *, require_clip: bool = False
    ) -> Optional[ET.Element]:
        """Find the first spine child whose offset matches *target_tc*.

        Normalises both sides through ``TimeValue`` round-trip so format
        differences (e.g. ``"3600/2400s"`` vs ``"1800/1200s"``) don't
        cause false negatives.

        Args:
            spine: The ``<spine>`` element to search.
            target_tc: Timecode string to match against each child's offset.
            require_clip: If True, skip non-clip elements (gaps, etc.).
        """
        for child in spine:
            offset_str = child.get('offset', '0s')
            tc = TimeValue.from_timecode(offset_str, self.fps).to_timecode(self.fps)
            if tc == target_tc:
                if require_clip and child.tag not in CLIP_TAGS:
                    continue
                return child
        return None

    def _absorb_into_neighbor(
        self,
        spine: ET.Element,
        element: ET.Element,
        direction: str,
    ) -> Optional[ET.Element]:
        """Extend a neighbor clip to absorb *element*'s duration, then remove *element*.

        Shared by ``fix_flash_frames`` (absorbing flash-frame clips) and
        ``fill_gaps`` (absorbing gap elements).  Both operations find the
        nearest clip in *direction*, grow it by the absorbed element's
        duration, and remove the absorbed element from the spine.

        When extending backward (``direction='next'``), the neighbor's
        source in-point is also pulled earlier so the extra frames come
        from before the original cut, not after.

        Does **not** call ``_recalculate_offsets`` — callers decide when to
        recalculate (per-iteration vs. once at the end).

        Args:
            spine: The primary storyline ``<spine>`` element.
            element: The clip or gap to absorb (will be removed).
            direction: ``'prev'`` to extend the previous clip forward,
                ``'next'`` to extend the next clip backward.

        Returns:
            The neighbor clip that absorbed the duration, or ``None`` if
            no suitable neighbor exists.
        """
        spine_list = list(spine)
        element_index = spine_list.index(element)
        neighbor = self._find_neighbor_clip(spine_list, element_index, direction)
        if neighbor is None:
            return None

        absorbed_dur = self._parse_time(element.get('duration', '0s'))
        neighbor_dur = self._parse_time(neighbor.get('duration', '0s'))

        if direction == 'next':
            neighbor_start = self._parse_time(neighbor.get('start', '0s'))
            new_start = neighbor_start - absorbed_dur
            if new_start >= TimeValue.zero():
                neighbor.set('start', new_start.to_fcpxml())
                neighbor.set('duration', (neighbor_dur + absorbed_dur).to_fcpxml())
            else:
                # Can't shift start negative — only extend by what's available
                available = neighbor_start
                neighbor.set('start', TimeValue(0, 1).to_fcpxml())
                neighbor.set('duration', (neighbor_dur + available).to_fcpxml())
        else:
            neighbor.set('duration', (neighbor_dur + absorbed_dur).to_fcpxml())
        spine.remove(element)
        return neighbor

    def _resolve_insert_position(
        self, position: str, spine_children: list
    ) -> tuple:
        """Translate a human-friendly position spec into (target_offset, insert_index).

        Supported formats:
            ``'start'``         — beginning of spine
            ``'end'``           — after last element
            ``'after:clip_id'`` — after the named clip
            ``'before:clip_id'``— before the named clip
            *timecode*          — absolute timeline position

        Returns:
            ``(TimeValue, int)`` — the offset and child-index for spine insertion.
        """
        if position == 'start':
            return self._opening, 0

        if position == 'end':
            last = next((item for item in reversed(spine_children) if item.tag != 'transition'), None)
            if last is not None:
                last_offset = self._parse_time(last.get('offset', '0s'))
                last_dur = self._parse_time(_active_story_item(last).get('duration', '0s'))
                return last_offset + last_dur, len(spine_children)
            return self._opening, len(spine_children)

        if position.startswith('after:') or position.startswith('before:'):
            is_after = position.startswith('after:')
            ref_id = position.split(':', 1)[1]
            ref_clip = self.clips.get(ref_id)
            if ref_clip is None or ref_clip not in spine_children:
                raise ValueError(f"Reference clip not found: {ref_id}")
            idx = spine_children.index(ref_clip)
            ref_offset = self._parse_time(ref_clip.get('offset', '0s'))
            if is_after:
                ref_dur = self._parse_time(ref_clip.get('duration', '0s'))
                return ref_offset + ref_dur, idx + 1
            return ref_offset, idx

        # Assume timecode
        target_offset = self._parse_time(position)
        insert_index = 0
        for i, child in enumerate(spine_children):
            child_offset = self._parse_time(child.get('offset', '0s'))
            if child_offset >= target_offset:
                insert_index = i
                break
            insert_index = i + 1
        return target_offset, insert_index

    def _make_transition_element(
        self,
        effect_name: str,
        trans_offset: 'TimeValue',
        trans_duration: 'TimeValue',
        effect_ref_id: str | None,
    ) -> ET.Element:
        """Build a <transition> element with optional filter-video child."""
        return _transition_element(
            effect_name, trans_offset.to_fcpxml(), trans_duration.to_fcpxml(),
            effect_ref_id,
        )

    def save(self, output_path: Optional[str] = None) -> str:
        """Serialise the modified XML tree to disk.

        When the destination ends in ``.fcpxmld`` a bundle directory is
        created and the XML lands in ``Info.fcpxml`` inside it.  If the
        source was also a bundle, every sidecar file (object-tracking /
        Cinematic-mode ``dataLocator`` payloads — anything that isn't
        ``Info.fcpxml``) is copied across so the round-trip is lossless.
        Writing a bundle source to a flat ``.fcpxml`` destination drops
        those sidecars by definition.

        Args:
            output_path: Destination ``.fcpxml`` file or ``.fcpxmld``
                bundle path.  Defaults to overwriting the original
                file/bundle loaded in ``__init__``.

        Returns:
            The absolute path written to (the bundle path when writing
            a bundle, not the inner ``Info.fcpxml``).
        """
        kept = self.held.put_back()
        told = disconnected.KEPT.get()
        if told is not None:
            told.extend(kept)

        if output_path is None:
            out = self.bundle_dir if self.bundle_dir is not None else self.path
        else:
            out = Path(output_path)

        if out.suffix.lower() == '.fcpxmld':
            copies = (
                self.bundle_dir is not None
                and self.bundle_dir.resolve() != out.resolve()
            )
            if copies:
                # Refuse before anything exists at the output path.
                self._check_bundle_sidecars(self.bundle_dir)
            # A save in place writes only the document.
            self._check_bundle_destination(out, None if copies else out / 'Info.fcpxml')
            out.mkdir(exist_ok=True)
            if copies:
                self._copy_bundle_sidecars(self.bundle_dir, out)
            write_fcpxml(self.root, str(out / 'Info.fcpxml'))
            return str(out)

        return write_fcpxml(self.root, str(out))

    @staticmethod
    def _walk_bundle_sidecars(src_bundle: Path):
        """Yield ``(relative_path, resolved_source)`` for every sidecar, parents first.

        Sidecars are all bundle members except ``Info.fcpxml`` itself. Symlinks
        are followed only while they resolve inside the bundle: anything else
        would copy a file from outside the read sandbox into the output.
        """
        root = src_bundle.resolve()

        def walk(entry: Path, relative: Path, ancestors: frozenset):
            try:
                source = entry.resolve()
            except (OSError, RuntimeError) as exc:
                raise ValueError(f"Cannot resolve bundle sidecar: {relative}") from exc
            if not source.is_relative_to(root):
                raise ValueError(f"Bundle sidecar resolves outside the source bundle: {relative}")
            if source in ancestors:
                raise ValueError(f"Bundle sidecar makes a directory cycle: {relative}")
            yield relative, source
            if source.is_dir():
                for child in source.iterdir():
                    yield from walk(child, relative / child.name, ancestors | {source})

        for entry in root.iterdir():
            if entry.name != 'Info.fcpxml':
                yield from walk(entry, Path(entry.name), frozenset({root}))

    @classmethod
    def _check_bundle_sidecars(cls, src_bundle: Path) -> None:
        for _ in cls._walk_bundle_sidecars(src_bundle):
            pass

    @staticmethod
    def _check_bundle_destination(dst_bundle: Path, only: Optional[Path] = None) -> None:
        """Refuse to write into *dst_bundle* through a symlink.

        Writing through one changes a different file. With *only* (a save in
        place, which writes just the document) that one file may link within
        its bundle. Without it sidecars are about to be copied in: copies
        never hold links, so neither the destination nor any member may be one.
        """
        if only is not None:
            if only.is_symlink() and not only.resolve().is_relative_to(dst_bundle.resolve()):
                raise ValueError(f"The bundle's document is a symlink that leaves it: {only}")
            return
        if dst_bundle.is_symlink():
            raise ValueError(f"The destination bundle is a symlink: {dst_bundle}")
        if dst_bundle.is_dir():
            for entry in dst_bundle.rglob('*'):
                if entry.is_symlink():
                    raise ValueError(f"The destination bundle has a symlink; remove it first: {entry}")

    @classmethod
    def _copy_bundle_sidecars(cls, src_bundle: Path, dst_bundle: Path) -> None:
        """Copy every sidecar entry of *src_bundle* into *dst_bundle*.

        These are e.g. the external data files that ``locator``/``dataLocator``
        elements reference for object tracking and Cinematic mode.
        """
        import shutil

        for relative, source in cls._walk_bundle_sidecars(src_bundle):
            target = dst_bundle / relative
            if source.is_dir():
                target.mkdir(exist_ok=True)
            else:
                shutil.copy2(source, target)

    # ========================================================================
    # MEDIA RELINK
    # ========================================================================

    def relink_media(
        self,
        find: str,
        replace: str,
        dry_run: bool = False,
        *,
        check_target: Callable[[str], str] | None = None,
    ) -> Dict[str, Any]:
        """Bulk-rewrite media source paths (programmatic relink).

        Rewrites the ``src`` of every ``<asset>`` / ``<media-rep>`` whose
        path starts with *find*, substituting *replace* — the standard
        technique for relinking a moved or renamed media folder without
        opening Final Cut Pro.  FCP relinks via the ``media-rep`` file URL
        on import; the device-specific bookmark blob is left untouched
        (FCP regenerates it).

        *find* / *replace* accept plain paths (``/Volumes/OldDrive``) or
        ``file://`` URLs; percent-encoding in existing URLs is handled.
        Matching is prefix-based on whole path segments, so ``/Media/A``
        matches ``/Media/A/clip.mov`` but not ``/Media/AB/clip.mov``.

        Args:
            find: Old path prefix to match.
            replace: New path prefix to substitute.
            dry_run: When True, report what would change without
                mutating the tree.
            check_target: Optionally validate and resolve each path before
                checking if it exists.

        Returns:
            Summary dict: ``total_assets``, ``relinked`` (reference
            count), ``dry_run``, and ``changes`` — a list of
            ``{asset, old, new, target_exists}`` entries
            (``target_exists`` checks the new path on this machine).
        """
        from urllib.parse import quote, unquote, urlparse

        def _to_path(value: str) -> str:
            if value.startswith('file://'):
                return unquote(urlparse(value).path)
            return value

        find_path = _to_path(find).rstrip('/')
        replace_path = _to_path(replace).rstrip('/')
        if not find_path:
            raise ValueError("relink_media: 'find' must be a non-empty path prefix")

        changes = []
        for asset_id, info in self.resources.items():
            elem = info['element']
            # Every rep moves with the folder: a proxy listed before the
            # original used to be the only one relinked (#83).
            targets = [(elem, elem.get('src'))]
            targets += [(rep, rep.get('src')) for rep in elem.findall('media-rep')]

            for node, old_src in targets:
                if not old_src:
                    continue
                was_url = old_src.startswith('file://')
                old_path = _to_path(old_src)
                if old_path != find_path and not old_path.startswith(find_path + '/'):
                    continue
                new_path = replace_path + old_path[len(find_path):]
                target_path = check_target(new_path) if check_target else new_path
                new_src = 'file://' + quote(new_path) if was_url else new_path
                if not dry_run:
                    node.set('src', new_src)
                    # The same pick the index makes on load: asset@src, then the original rep.
                    rep = original_media_rep(elem)
                    info['src'] = elem.get('src', '') or (rep.get('src', '') if rep is not None else '')
                changes.append({
                    'asset': info.get('name') or asset_id,
                    'old': old_src,
                    'new': new_src,
                    'target_exists': Path(target_path).exists(),
                })

        return {
            'total_assets': len(self.resources),
            'relinked': len(changes),
            'dry_run': dry_run,
            'changes': changes,
        }

    # ========================================================================
    # MARKER OPERATIONS
    # ========================================================================

    def add_marker(
        self,
        clip_id: str,
        timecode: str,
        name: str,
        marker_type: "MarkerType | str" = MarkerType.STANDARD,
        color: Optional[MarkerColor] = None,
        note: Optional[str] = None
    ) -> ET.Element:
        """
        Add a marker to a clip.

        Args:
            clip_id: Target clip identifier (name or ID)
            timecode: Position within clip (relative to clip start)
            name: Marker label
            marker_type: STANDARD, TODO, COMPLETED, or CHAPTER (enum or string)
            color: Optional marker color
            note: Optional marker note

        Returns:
            The created marker element
        """
        clip = self._require_clip(clip_id)

        if isinstance(marker_type, str):
            marker_type = MarkerType.from_string(marker_type)

        time_value = self._parse_time(timecode)

        return build_marker_element(
            parent=clip,
            marker_type=marker_type,
            start=time_value.to_fcpxml(),
            duration=frame_duration_attr(self.fps),
            name=name,
            note=note,
        )

    def add_marker_at_timeline(
        self,
        timecode: str,
        name: str,
        marker_type: "MarkerType | str" = MarkerType.STANDARD,
        color: Optional[MarkerColor] = None,
        note: Optional[str] = None
    ) -> ET.Element:
        """Add a marker at a timeline position (finds the containing clip).

        Uses ``_find_spine_clip_at_seconds`` to walk the spine directly,
        avoiding the name-indexed ``self.clips`` dict which silently drops
        duplicate-named clips.
        """
        if isinstance(marker_type, str):
            marker_type = MarkerType.from_string(marker_type)
        time_value = self._parse_time(timecode)
        target_seconds = time_value.to_seconds()

        try:
            clip, relative_seconds = self._find_spine_clip_at_seconds(target_seconds)
        except ValueError:
            return self._add_marker_on_spine_element(
                timecode, name, marker_type, note,
            )
        relative_tc = TimeValue.from_seconds(relative_seconds, self.fps)

        return build_marker_element(
            parent=clip,
            marker_type=marker_type,
            start=relative_tc.to_fcpxml(),
            duration=frame_duration_attr(self.fps),
            name=name,
            note=note,
        )

    def _add_marker_on_spine_element(
        self,
        timecode: str,
        name: str,
        marker_type: MarkerType,
        note: Optional[str] = None,
    ) -> ET.Element:
        """Place a marker when no spine *clip* spans the requested position.

        Two real shapes land here, and on both the spine-clip lookup above
        raises rather than returning something wrong:

        * A music video, where the spine holds one ``<gap>`` and every visual
          is a connected clip.  There is no spine clip to host the marker, but
          the gap spans the whole timeline and legally carries markers.
        * Any sequence starting at 01:00:00:00 — element offsets begin at
          3600s while the caller passes a timeline-relative time, so nothing
          appears to span second 0.

        Both are handled by resolving the request against the timeline origin
        and hosting the marker on whichever spine element covers it.  This
        path only runs where the previous code raised, so no working project
        changes behaviour.
        """
        frame_duration = self._sequence_frame_duration()
        origin = self.timeline_origin()
        requested = parse_seconds(timecode) if str(timecode).rstrip().endswith('s') \
            else Fraction(str(self._parse_time(timecode).to_seconds()))
        absolute = origin + requested

        for element in self._get_spine().findall('*'):
            if element.tag not in SPINE_ELEMENT_TAGS or element.tag == 'transition':
                continue
            offset = parse_seconds(element.get('offset', '0s'))
            element = _active_story_item(element)  # an audition itself holds no markers
            duration = parse_seconds(element.get('duration', '0s'))
            if not (offset <= absolute < offset + duration):
                continue
            host_start = parse_seconds(element.get('start', '0s'))
            marker_start = host_start + (absolute - offset)
            return build_marker_element(
                parent=element,
                marker_type=marker_type,
                start=format_seconds(marker_start, frame_duration),
                duration=format_seconds(frame_duration, frame_duration),
                name=name,
                note=note,
            )

        raise ValueError(
            f"No spine element at position {float(requested):.3f}s "
            f"(timeline origin {float(origin):.3f}s)"
        )

    def batch_add_markers(
        self,
        markers: List[Dict[str, Any]],
        auto_at_cuts: bool = False,
        auto_at_intervals: Optional[str] = None
    ) -> List[ET.Element]:
        """
        Add multiple markers at once.

        Args:
            markers: List of marker specs [{timecode, name, marker_type, color}]
            auto_at_cuts: Add marker at every cut point
            auto_at_intervals: Add markers at regular intervals (e.g., "00:00:30:00")

        Returns:
            List of created marker elements
        """
        created = []

        # Handle explicit markers
        for m in markers:
            marker = self.add_marker_at_timeline(
                timecode=m['timecode'],
                name=m['name'],
                marker_type=MarkerType.from_string(m.get('marker_type', 'standard')),
                color=MarkerColor[m['color'].upper()] if m.get('color') else None,
                note=m.get('note')
            )
            created.append(marker)

        # Auto-detect at cuts — add a marker at the start of every spine clip.
        if auto_at_cuts:
            for i, item in enumerate(self._get_spine()):
                if item.tag not in SPINE_ELEMENT_TAGS or item.tag in ('gap', 'transition'):
                    continue
                clip = _active_story_item(item)
                clip_start = clip.get('start', '0s')
                marker = build_marker_element(
                    parent=clip,
                    marker_type=MarkerType.STANDARD,
                    start=clip_start,
                    duration=frame_duration_attr(self.fps),
                    name=f"Cut {i+1}",
                )
                created.append(marker)

        # Auto-detect at intervals — place markers at regular time steps.
        if auto_at_intervals:
            interval = self._parse_time(auto_at_intervals).to_seconds()
            total_duration = self._timeline_duration().to_seconds()
            if total_duration > 0:

                current = interval
                count = 1
                while current < total_duration:
                    try:
                        clip, relative = self._find_spine_clip_at_seconds(current)
                    except ValueError:
                        current += interval
                        count += 1
                        continue
                    rel_tv = TimeValue.from_seconds(relative, self.fps)
                    marker = build_marker_element(
                        parent=clip,
                        marker_type=MarkerType.STANDARD,
                        start=rel_tv.to_fcpxml(),
                        duration=frame_duration_attr(self.fps),
                        name=f"Marker {count}",
                    )
                    created.append(marker)
                    current += interval
                    count += 1

        return created

    # ========================================================================
    # TRIM OPERATIONS
    # ========================================================================

    def trim_clip(
        self,
        clip_id: str,
        trim_start: Optional[str] = None,
        trim_end: Optional[str] = None,
        ripple: bool = True
    ) -> ET.Element:
        """
        Trim a clip's in-point and/or out-point.

        Args:
            clip_id: Target clip
            trim_start: New in-point or delta ('+1s', '-10f')
            trim_end: New out-point or delta
            ripple: Whether to shift subsequent clips

        Returns:
            Modified clip element
        """
        clip = self._require_clip(clip_id)

        current_start, current_duration, _ = self._get_clip_times(clip)

        original_duration = current_duration

        # Handle trim_start
        if trim_start:
            if trim_start.startswith('+') or trim_start.startswith('-'):
                delta = self._parse_time(trim_start[1:])
                if trim_start.startswith('-'):
                    # Extend earlier
                    new_start = current_start - delta
                    new_duration = current_duration + delta
                else:
                    # Trim later
                    new_start = current_start + delta
                    new_duration = current_duration - delta
            else:
                new_start = self._parse_time(trim_start)
                diff = new_start - current_start
                new_duration = current_duration - diff

            clip.set('start', new_start.to_fcpxml())
            current_start = new_start
            current_duration = new_duration

        # Handle trim_end
        if trim_end:
            if trim_end.startswith('+') or trim_end.startswith('-'):
                delta = self._parse_time(trim_end[1:])
                if trim_end.startswith('-'):
                    new_duration = current_duration - delta
                else:
                    new_duration = current_duration + delta
            else:
                end_point = self._parse_time(trim_end)
                new_duration = end_point - current_start

            current_duration = new_duration

        if current_duration <= TimeValue.zero():
            raise ValueError(
                f"Trim would produce non-positive duration "
                f"({current_duration.to_seconds():.3f}s) for clip '{clip_id}'"
            )

        # Whether the sequence ends where its spine ends has to be read before
        # the clip changes: trimming the last clip changes the spine's end, so
        # checking afterwards (as the ripple does) never found it tight and the
        # sequence kept its old length.
        try:
            spine = self._get_spine()
        except ValueError:
            spine = None  # library clips only: nothing to ripple, no sequence to keep in step
        sequence = self._sequence_of(spine) if spine is not None else None
        in_spine = spine is not None and any(child is clip for child in spine)
        old_span = self._spine_span(spine) if in_spine else None
        old_seq = self._parse_time(sequence.get('duration', '0s')) if sequence is not None else None
        tight = sequence is not None and in_spine and old_span == old_seq

        clip.set('duration', current_duration.to_fcpxml())

        # Ripple subsequent clips if needed
        if ripple:
            duration_change = current_duration - original_duration
            if duration_change != TimeValue.zero():
                self._ripple_after_clip(clip, duration_change)
                new_span = self._spine_span(spine) if in_spine else None
                if tight:
                    sequence.set('duration', new_span.to_fcpxml())
                elif in_spine and sequence is not None and new_span > old_seq:
                    # The clips now run past a sequence that had a run-out (Final
                    # Cut's own exports often declare a frame or two more than
                    # the spine): grow it and keep the run-out, rather than cut
                    # the new end off.
                    runout = old_seq - old_span if old_seq > old_span else TimeValue.zero()
                    sequence.set('duration', (new_span + runout).to_fcpxml())

        return clip

    def _ripple_from_index(
        self, spine: ET.Element, start_index: int, delta: 'TimeValue', *, span_before: Optional['TimeValue'] = None,
    ) -> None:
        """Shift the offset of every spine element from *start_index* onward by *delta*.

        Consolidates the ripple loops previously duplicated across
        ``_ripple_after_clip``, ``delete_clip``, and ``insert_clip``.

        Args:
            spine: The primary storyline ``<spine>`` element.
            start_index: First child index to adjust (inclusive).
            delta: Signed time shift (positive = later, negative = earlier).
            span_before: Original spine span when the caller has already replaced a clip.
        """
        sequence = self._sequence_of(spine)
        # A sequence that ended where its spine ended still does after the
        # ripple. Until 0.31 a ripple moved the clips and left the declared
        # duration alone, so remove_media_silence on a 35 s cut reported
        # "6.33s removed" and wrote a sequence that still said 35 s: the
        # removed time came back as an empty tail. A sequence that declared
        # MORE than its spine (deliberate run-out) is left as it was.
        original_span = self._spine_span(spine) if span_before is None else span_before
        tight = sequence is not None and original_span == self._parse_time(
            sequence.get('duration', '0s'))
        children = list(spine)
        for child in children[start_index:]:
            if child.tag in SPINE_ELEMENT_TAGS:
                current_offset = self._parse_time(child.get('offset', '0s'))
                new_offset = current_offset + delta
                child.set('offset', new_offset.to_fcpxml())
        self._place_transitions(spine)
        if tight:
            sequence.set('duration', self._spine_span(spine).to_fcpxml())

    def _sequence_of(self, spine: ET.Element) -> Optional[ET.Element]:
        """The ``<sequence>`` whose primary storyline is *spine*, or None."""
        for seq in self.root.iter('sequence'):
            if any(child is spine for child in seq):
                return seq
        return None

    def _spine_span(self, spine: ET.Element) -> 'TimeValue':
        """First start to last end of the spine's own elements (titles and
        gaps included: they take storyline time). A transition takes none: it
        overlaps the clips either side, and one written with no offset would
        otherwise count from 0s and stretch a timecoded spine by an hour."""
        starts, ends = [], []
        for child in spine:
            duration = _active_story_item(child).get('duration')
            if duration is None or child.tag == 'transition':
                continue
            start = self._parse_time(child.get('offset', '0s'))
            starts.append(start)
            ends.append(start + self._parse_time(duration))
        if not starts:
            return TimeValue.zero()
        return max(ends) - min(starts)

    def _ripple_after_clip(self, target_clip: ET.Element, delta: TimeValue) -> None:
        """Shift all clips after the given clip by delta."""
        spine = self._get_spine()
        clip_index = self._find_clip_index(spine, target_clip)
        if clip_index is not None:
            self._ripple_from_index(spine, clip_index + 1, delta)

    # ========================================================================
    # REORDER OPERATIONS
    # ========================================================================

    def reorder_clips(
        self,
        clip_ids: List[str],
        target_position: str,
        ripple: bool = True
    ) -> None:
        """
        Move clips to a new position in the timeline.

        Args:
            clip_ids: Clips to move (maintains relative order)
            target_position: 'start', 'end', timecode, or 'after:clip_id'/'before:clip_id'
            ripple: Whether to shift other clips
        """
        spine = self._get_spine()

        # Collect clips to move
        clips_to_move = []
        for clip_id in clip_ids:
            clip = self.clips.get(clip_id)
            if clip is not None and clip in list(spine):
                clips_to_move.append(clip)

        if not clips_to_move:
            raise ValueError(f"No clips found matching: {clip_ids}")

        # Calculate total duration of moving clips
        total_duration = TimeValue.zero()
        for clip in clips_to_move:
            dur = self._parse_time(clip.get('duration', '0s'))
            total_duration = total_duration + dur

        # Remove clips from current positions
        for clip in clips_to_move:
            spine.remove(clip)

        # Determine target offset and insert index
        spine_children = list(spine)
        target_offset, insert_index = self._resolve_insert_position(
            target_position, spine_children
        )

        # Insert clips at new position
        current_offset = target_offset
        for clip in clips_to_move:
            clip.set('offset', current_offset.to_fcpxml())
            spine.insert(insert_index, clip)
            insert_index += 1
            dur = self._parse_time(clip.get('duration', '0s'))
            current_offset = current_offset + dur

        # Recalculate all offsets if ripple
        if ripple:
            self._recalculate_offsets(spine)

    def _recalculate_offsets(self, spine: ET.Element) -> None:
        """Set every offset so each item starts where the one before it ends.

        The storyline keeps the start it was loaded with. A transition takes no time of its own.
        """
        current_offset = self._opening if spine is self._get_spine() else TimeValue.zero()
        for child in spine:
            if child.tag in SPINE_ELEMENT_TAGS and child.tag != 'transition':
                child.set('offset', current_offset.to_fcpxml())
                current_offset = current_offset + self._story_length(child)
        self._place_transitions(spine)

    def _place_transitions(self, spine: ET.Element) -> None:
        """Put every transition back on its cut: as far ahead of it as the file had it, else centred.

        One left first or last on the storyline is a fade in or a fade out, which sits wholly inside its clip.
        Two left side by side, because the clip between them went, share one cut: the first stays. Final Cut
        plays both in turn otherwise, and every later clip slips by the second one's length.
        """
        children = list(spine)
        for before, item in zip(children, children[1:]):
            if before.tag == item.tag == 'transition':
                spine.remove(item)
        for item, cut, before, after in self._transition_cuts(spine):
            duration = self._parse_time(item.get('duration', '0s'))
            beside = [self._story_length(clip) for clip in (before, after) if clip is not None]
            if len(beside) == 1 and duration > beside[0]:  # a fade no longer than its clip
                duration = beside[0]
                item.set('duration', duration.to_fcpxml())
            if before is None:
                lead = TimeValue.zero()
            elif after is None:
                lead = duration
            elif item in self._leads:
                lead = self._leads[item]
            else:
                frame = self._sequence_frame_duration()
                lead = _exact(Fraction(duration.numerator, duration.denominator) / 2 // frame * frame)
            if before is not None:  # never ahead of the clip it leaves
                lead = min(lead, self._story_length(before))
            item.set('offset', (cut - lead).to_fcpxml())

    def _timeline_duration(self, count_implicit: bool = False) -> 'TimeValue':
        """Return the total timeline duration as a TimeValue.

        With *count_implicit*, an ``<asset-clip>`` that states no duration
        counts the media left after its in-point, and one whose length cannot
        be known is refused. Without it such a clip counts as nothing.

        Reads from the ``<sequence>`` element when available, falling back
        to summing all spine element durations.  Extracted from
        ``add_music_bed`` and ``batch_add_markers`` which both computed
        this independently.

        Parsed exactly rather than through ``_parse_time``, which quantises
        through ``int(fps)``.  A real 23.98 project carrying
        ``<sequence duration="164s">`` came back as 170.96s — 7 seconds of
        timeline that does not exist — so ``import_beat_markers`` let beats
        past the end through and then failed to place them.
        """
        # The project's own sequence: a compound clip's <media><sequence> comes
        # first in <resources>, and its length is not the timeline's.
        sequence = self.root.find('.//project/sequence')
        if sequence is None:
            sequence = self.root.find('.//sequence')
        if sequence is not None:
            dur_str = sequence.get('duration')
            if dur_str:
                return _exact(parse_seconds(dur_str))
        spine = self._get_spine()
        total = Fraction(0)
        for child in spine:
            item = _active_story_item(child)
            if count_implicit and item.tag == 'asset-clip' and not item.get('duration'):
                total += self._implicit_duration(item)
            elif item.tag in _AUDIO_ANCHOR_HOST_TAGS or item.tag == 'transition':
                total += parse_seconds(item.get('duration'))
        return _exact(total)

    def _implicit_duration(self, clip: ET.Element) -> Fraction:
        """The length of an ``<asset-clip>`` that states none: its media from
        the clip's in-point on. Refused when the asset states no length either,
        because counting it as nothing shortens the timeline silently."""
        asset = self.resources.get(clip.get('ref', ''), {}).get('element')
        if asset is None or not asset.get('duration'):
            raise ValueError(
                f"Cannot measure the timeline: clip '{clip.get('name', '')}' and its asset state no duration. "
                "Pass duration."
            )
        origin = parse_seconds(asset.get('start') or '0s')
        used = parse_seconds(clip.get('start')) - origin if clip.get('start') else Fraction(0)
        return parse_seconds(asset.get('duration')) - used

    # ========================================================================
    # TRANSITION OPERATIONS
    # ========================================================================

    def add_transition(
        self,
        clip_id: str,
        position: str = 'end',
        transition_type: str = 'cross-dissolve',
        duration: str = '00:00:00:15'
    ) -> ET.Element:
        """
        Add a transition to a clip.

        The transition is centred on the cut, so each clip beside it must have
        half its duration of media beyond the range it uses. When either does
        not, this raises, naming the clip and the longest transition that fits,
        instead of writing a file Final Cut refuses (#31). Nothing is written
        to the tree before every requested cut has been checked.

        Args:
            clip_id: Target clip
            position: 'start', 'end', or 'both'
            transition_type: A slug from ``FCP_EFFECTS``; anything else raises
            duration: Transition duration

        Returns:
            Created transition element(s)
        """
        spine, clip, clip_index = self._require_spine_clip(clip_id)
        effect_name, effect_uid = resolve_transition(transition_type)

        trans_duration = self._parse_time(duration)
        _, clip_dur, clip_offset = self._get_clip_times(clip)
        half_dur = trans_duration * 0.5

        children = list(spine)
        cuts = []  # (offset, insert index, outgoing, incoming)
        if position in ('end', 'both'):
            cuts.append((clip_offset + clip_dur - half_dur, clip_index + 1,
                         clip, _spine_neighbour(children, clip_index, +1)))
        if position in ('start', 'both'):
            start_offset = clip_offset - half_dur
            if start_offset < TimeValue.zero():
                raise ValueError(
                    f"Transition at start would produce negative offset "
                    f"({start_offset.to_seconds():.3f}s) for clip '{clip_id}'"
                )
            cuts.append((start_offset, clip_index,
                         _spine_neighbour(children, clip_index, -1), clip))

        half = Fraction(half_dur.numerator, half_dur.denominator)
        frame = 1 / rational_fps(self.fps or 24)
        root = self.tree.getroot()
        resources = _resource_index(root)
        for _, _, outgoing, incoming in cuts:
            short = _transition_shortfalls(outgoing, incoming, half, half, resources)
            if short:
                fits = min(has for _, _, has, _ in short)
                longest = 2 * (fits // frame)
                hint = (
                    f"The longest {effect_name} that fits is "
                    f"{_describe_span(longest * frame, frame)}"
                    if longest else "No transition fits until the clips are trimmed"
                )
                reasons = '; '.join(
                    _describe_shortfall(e, side, has, needs, frame)
                    for e, side, has, needs in short
                )
                raise ValueError(
                    f"Final Cut cannot build a {_describe_span(2 * half, frame)} "
                    f"{effect_name} at the {'end' if outgoing is clip else 'start'} "
                    f"of '{clip_id}': {reasons}. {hint}. Trim the clips to leave "
                    f"handles, or ask for a shorter duration."
                )

        effect_ref_id = None
        resources_el = root.find('.//resources')
        if resources_el is not None:
            effect_ref_id = _ensure_effect_resource(resources_el, effect_name, effect_uid)

        transitions_added = []
        # The end cut's index is the higher one, so it goes in first and the
        # start cut's index stays valid.
        for offset, index, _, _ in cuts:
            transition = self._make_transition_element(
                effect_name, offset, trans_duration, effect_ref_id
            )
            spine.insert(index, transition)
            transitions_added.append(transition)

        return transitions_added[0] if len(transitions_added) == 1 else transitions_added

    # ========================================================================
    # SPEED OPERATIONS
    # ========================================================================

    def change_speed(
        self,
        clip_id: str,
        speed: float,
        preserve_pitch: bool = True
    ) -> ET.Element:
        """
        Change clip playback speed.

        Args:
            clip_id: Target clip
            speed: Speed multiplier (0.5 = half speed, 2.0 = double)
            preserve_pitch: Maintain audio pitch

        Returns:
            Modified clip element
        """
        if speed <= 0:
            raise ValueError(f"Speed must be positive, got {speed}")

        clip = self._require_clip(clip_id)

        current_duration = self._parse_time(clip.get('duration', '0s'))

        # Use rational arithmetic to avoid floating-point time values.
        # FCPXML requires rational fractions with a consistent timebase,
        # not decimal floats like "2.6666666666666665s".
        from fractions import Fraction
        rate = rational_fps(self.fps or 24)
        denom = (
            current_duration.denominator
            if current_duration.denominator > 0
            else (1 / rate).denominator
        )
        source_num = current_duration.numerator
        speed_frac = Fraction(speed).limit_denominator(1000)
        raw_num = source_num * speed_frac.denominator
        raw_denom = denom * speed_frac.numerator

        # Snap to a frame boundary in a timebase where a frame is a whole
        # number of ticks. Integer rates keep 2400 ticks/sec (24fps → 100
        # ticks/frame); 23.98 cannot use it — a frame there is 100.1 ticks,
        # and the old `2400 // int(23.976)` gave 104, which is not a frame of
        # any rate. Those snap in the format's own timebase instead.
        ticks_per_second, ticks_per_frame = tick_timebase(rate)
        dur_ticks = round(Fraction(raw_num, raw_denom) * ticks_per_second)
        dur_ticks = round(dur_ticks / ticks_per_frame) * ticks_per_frame
        new_num = dur_ticks
        new_denom = ticks_per_second

        # Remove any existing timeMap/conform-rate from a prior speed change
        # to prevent duplicate children that produce invalid FCPXML.
        for stale_tag in ('timeMap', 'conform-rate'):
            for stale in clip.findall(stale_tag):
                clip.remove(stale)

        # Create timeMap for speed change (DTD-ordered insertion)
        timemap = ET.Element('timeMap')
        _dtd_insert(clip, timemap)

        # Start keyframe
        tp1 = ET.SubElement(timemap, 'timept')
        tp1.set('time', '0s')
        tp1.set('value', '0s')
        tp1.set('interp', 'linear')

        # End keyframe — use rational time, not floats
        tp2 = ET.SubElement(timemap, 'timept')
        tp2.set('time', f"{new_num}/{new_denom}s")
        tp2.set('value', f"{source_num}/{denom}s")
        tp2.set('interp', 'linear')

        # Update clip duration (rational, not simplified to arbitrary denominator)
        clip.set('duration', f"{new_num}/{new_denom}s")

        # Add conform-rate (DTD-ordered insertion)
        conform = ET.Element('conform-rate')
        conform.set('scaleEnabled', '1')
        conform.set('srcFrameRate', fcp_frame_rate_name(self.fps))
        _dtd_insert(clip, conform)

        return clip

    # ========================================================================
    # SPLIT & DELETE OPERATIONS
    # ========================================================================

    @staticmethod
    def _filter_children_for_segment(
        clip: ET.Element,
        seg_start: 'TimeValue',
        seg_duration: 'TimeValue',
    ) -> None:
        """Remove markers/keywords from *clip* that fall outside the segment range.

        After ``split_clip`` deepcopy's the original clip into each segment, every
        segment inherits all child elements.  Markers whose ``start`` falls outside
        ``[seg_start, seg_start + seg_duration)`` are phantom duplicates and must be
        removed.  Keywords that partially overlap get their ``start``/``duration``
        clamped to the segment boundaries.
        """
        seg_end = seg_start + seg_duration
        to_remove = []
        for child in clip:
            tag = child.tag
            if tag in ('marker', 'chapter-marker'):
                child_start = TimeValue.from_timecode(child.get('start', '0s'))
                if child_start < seg_start or child_start >= seg_end:
                    to_remove.append(child)
            elif tag == 'keyword':
                kw_start = TimeValue.from_timecode(child.get('start', '0s'))
                kw_dur = TimeValue.from_timecode(child.get('duration', '0s'))
                kw_end = kw_start + kw_dur
                # Completely outside segment → remove
                if kw_end <= seg_start or kw_start >= seg_end:
                    to_remove.append(child)
                else:
                    # Clamp keyword range to segment boundaries
                    clamped_start = max(kw_start, seg_start)
                    clamped_end = min(kw_end, seg_end)
                    child.set('start', clamped_start.to_fcpxml())
                    child.set('duration', (clamped_end - clamped_start).to_fcpxml())
        for child in to_remove:
            clip.remove(child)

    def _share_connected(self, clip: ET.Element, pieces: List[ET.Element]) -> None:
        """Leave each item connected to *clip* on one of the *pieces* cut from it.

        Every piece starts as a full copy of the clip. Until 0.50 each one kept every connected clip, so a
        split or a silence cut under B-roll played the B-roll once per piece. An item goes with the frame it
        hangs from; when that frame was cut out, it goes to the join.
        """
        head = self._parse_time(clip.get('start', '0s'))
        in_point, length, _ = self._get_clip_times(clip)
        spans = [self._get_clip_times(piece)[:2] for piece in pieces]
        twins = [[c for c in piece if disconnected.is_connected(c, piece)] for piece in pieces]
        for i, child in enumerate([c for c in clip if disconnected.is_connected(c, clip)]):
            # On the pieces' clock: they write a start the clip may have left out.
            at = self._parse_time(child.get('offset', '0s')) - head + in_point
            home = next((n for n, (start, span) in enumerate(spans) if at < start + span), len(pieces) - 1)
            if at < in_point:
                at = at - in_point + spans[0][0]
            elif at < spans[home][0]:
                at = spans[home][0]
            for n, piece in enumerate(pieces):
                if n == home:
                    twins[n][i].set('offset', at.to_fcpxml())
                else:
                    piece.remove(twins[n][i])

    def split_clip(
        self,
        clip_id: str,
        split_points: List[str]
    ) -> List[ET.Element]:
        """
        Split a clip at specified timecodes.

        Args:
            clip_id: Clip to split
            split_points: Timecodes within the clip to split at

        Returns:
            List of resulting clip elements
        """
        spine, clip, clip_index = self._require_spine_clip(clip_id)

        # Get clip properties
        clip_start, clip_duration, clip_offset = self._get_clip_times(clip)
        clip_name = clip.get('name', 'Clip')

        # Sort split points
        split_times = sorted([self._parse_time(sp) for sp in split_points])

        # Remove original clip
        spine.remove(clip)

        # Create new clips
        new_clips = []
        current_offset = clip_offset
        current_start = clip_start

        all_points = split_times + [clip_duration]

        for i, split_time in enumerate(all_points):
            if i == 0:
                segment_duration = split_time
            else:
                segment_duration = split_time - split_times[i - 1]

            if segment_duration <= TimeValue.zero():
                continue

            # Create new clip
            new_clip = copy.deepcopy(clip)
            new_clip.set('name', clip_name)
            new_clip.set('offset', current_offset.to_fcpxml())
            new_clip.set('start', current_start.to_fcpxml())
            new_clip.set('duration', segment_duration.to_fcpxml())

            # Remove markers/keywords that belong to other segments
            self._filter_children_for_segment(
                new_clip, current_start, segment_duration
            )

            spine.insert(clip_index + len(new_clips), new_clip)
            new_clips.append(new_clip)

            # Update for next iteration
            current_offset = current_offset + segment_duration
            current_start = current_start + segment_duration
        if new_clips:
            self._share_connected(clip, new_clips)

        # Update clip index: remove stale original entry, add split entries
        self.clips.pop(clip_id, None)
        for i, new_clip in enumerate(new_clips):
            new_id = f"{clip_id}_split_{i}"
            self.clips[new_id] = new_clip

        return new_clips

    def cut_clip_ranges(
        self,
        clip: ET.Element,
        cut_ranges: List[Tuple['TimeValue', 'TimeValue']],
    ) -> 'TimeValue':
        """Remove clip-relative time ranges from a spine clip, rippling after.

        Element-based on purpose: callers that walk the spine (e.g. media
        silence removal) pass the exact element, so duplicate-named clips are
        never ambiguous the way name-keyed operations are.

        Args:
            clip: The spine clip element to cut (must be a direct spine child).
            cut_ranges: (start, end) TimeValue pairs measured from the clip's
                own head. Overlapping/unsorted ranges are merged; portions
                outside [0, clip duration] are clamped. A cut covering the
                whole clip removes it entirely.

        Returns:
            Total removed duration (zero if no effective ranges).
        """
        spine = self._get_spine()
        clip_start, clip_duration, clip_offset = self._get_clip_times(clip)
        clip_index = list(spine).index(clip)
        zero = TimeValue.zero()

        # Clamp, sort, merge.
        clamped = []
        for start, end in cut_ranges:
            start = start if start > zero else zero
            end = end if end < clip_duration else clip_duration
            if end > start:
                clamped.append((start, end))
        clamped.sort(key=lambda r: r[0])
        merged: List[Tuple[TimeValue, TimeValue]] = []
        for start, end in clamped:
            if merged and start <= merged[-1][1]:
                if end > merged[-1][1]:
                    merged[-1] = (merged[-1][0], end)
            else:
                merged.append((start, end))
        if not merged:
            return zero

        span_before = self._spine_span(spine)
        # Keep ranges = complement of the merged cuts.
        keeps: List[Tuple[TimeValue, TimeValue]] = []
        cursor = zero
        for start, end in merged:
            if start > cursor:
                keeps.append((cursor, start))
            cursor = end
        if cursor < clip_duration:
            keeps.append((cursor, clip_duration))

        spine.remove(clip)
        new_clips: List[ET.Element] = []
        current_offset = clip_offset
        kept_total = zero
        for keep_start, keep_end in keeps:
            seg_duration = keep_end - keep_start
            seg_start = clip_start + keep_start
            new_clip = copy.deepcopy(clip)
            new_clip.set('offset', current_offset.to_fcpxml())
            new_clip.set('start', seg_start.to_fcpxml())
            new_clip.set('duration', seg_duration.to_fcpxml())
            self._filter_children_for_segment(new_clip, seg_start, seg_duration)
            spine.insert(clip_index + len(new_clips), new_clip)
            new_clips.append(new_clip)
            current_offset = current_offset + seg_duration
            kept_total = kept_total + seg_duration
        if new_clips:
            self._share_connected(clip, new_clips)

        removed = clip_duration - kept_total
        self._ripple_from_index(spine, clip_index + len(new_clips), zero - removed, span_before=span_before)

        # Keep the name index coherent, mirroring delete_clip/split_clip.
        name = clip.get('id') or clip.get('name') or ''
        if name and self.clips.get(name) is clip:
            if new_clips:
                self.clips[name] = new_clips[0]
            else:
                remaining = [
                    sc for _, sc in self._iter_spine_clips()
                    if (sc.get('id') or sc.get('name') or '') == name
                ]
                if remaining:
                    self.clips[name] = remaining[0]
                else:
                    self.clips.pop(name, None)
        return removed

    def delete_clip(
        self,
        clip_ids: List[str],
        ripple: bool = True
    ) -> List[str]:
        """
        Delete clips from timeline.

        Uses spine iteration instead of the name-indexed dict so that
        duplicate-named clips (e.g. four ``Interview_A``) are resolved
        correctly — always targeting the *first* spine match rather than
        the last-indexed entry.

        Args:
            clip_ids: Clips to delete
            ripple: If True, shift subsequent clips. If False, leave gaps.

        Returns:
            The ids that actually matched a clip and were deleted. An id that
            matched nothing is skipped, and callers have to be able to tell
            the difference: reporting the length of the REQUEST instead made
            the most destructive tool on the surface answer "Deleted 2
            clip(s)" to a request that deleted none.
        """
        spine = self._get_spine()
        deleted: List[str] = []
        # clip_paths are resolved before anything moves: deleting one shifts
        # the [n] index of every later sibling.
        by_path = {cid: self._require_clip(cid) for cid in clip_ids
                   if isinstance(cid, str) and cid.startswith('/fcpxml[')}

        for clip_id in clip_ids:
            # Walk spine directly to find the first clip matching this name,
            # avoiding the last-one-wins problem in self.clips.
            target = by_path.get(clip_id)
            if target is not None and target not in list(spine):
                raise ValueError(f"{clip_id} is not on the primary storyline")
            for _spine_idx, spine_clip in (() if target is not None else self._iter_spine_clips()):
                name = spine_clip.get('id') or spine_clip.get('name') or ''
                if name == clip_id:
                    target = spine_clip
                    break

            if target is None:
                continue

            deleted.append(clip_id)
            _, clip_duration, clip_offset = self._get_clip_times(target)
            clip_index = list(spine).index(target)

            if ripple:
                span_before = self._spine_span(spine)
                spine.remove(target)
                self._ripple_from_index(
                    spine, clip_index, TimeValue.zero() - clip_duration, span_before=span_before
                )
            else:
                # Replace with gap
                gap = ET.Element('gap')
                gap.set('name', 'Gap')
                gap.set('offset', clip_offset.to_fcpxml())
                gap.set('duration', clip_duration.to_fcpxml())

                spine.remove(target)
                spine.insert(clip_index, gap)

            # Re-index: if other spine clips share this name, point the
            # dict entry at the next one; otherwise remove entirely.
            remaining = [
                sc for _, sc in self._iter_spine_clips()
                if (sc.get('id') or sc.get('name') or '') == clip_id
            ]
            if remaining:
                self.clips[clip_id] = remaining[0]
            else:
                self.clips.pop(clip_id, None)

        return deleted

    # ========================================================================
    # SPEED CUTTING OPERATIONS (v0.3.0)
    # ========================================================================

    def fix_flash_frames(
        self,
        mode: str = 'auto',
        threshold_frames: int = 6,
        critical_threshold_frames: int = 2
    ) -> List[Dict[str, Any]]:
        """
        Automatically fix flash frames (ultra-short clips).

        Args:
            mode: How to fix flash frames:
                - 'extend_previous': Extend the previous clip to cover the flash frame
                - 'extend_next': Extend the next clip backward to cover the flash frame
                - 'delete': Remove the flash frame entirely (ripple)
                - 'auto': Use smart logic (extend prev for critical, delete for warning)
            threshold_frames: Frames below this are considered flash frames
            critical_threshold_frames: Frames below this are critical (default: 2)

        Returns:
            List of fixed flash frames with details
        """
        spine = self._get_spine()
        fixed = []

        # Collect flash frames first (can't modify while iterating)
        flash_frames = []
        for i, clip in self._iter_spine_clips():
            duration = self._parse_time(clip.get('duration', '0s'))
            duration_frames = duration.to_frames(self.fps)

            if duration_frames < threshold_frames:
                is_critical = duration_frames < critical_threshold_frames
                flash_frames.append({
                    'index': i,
                    'clip': clip,
                    'clip_id': clip.get('name') or clip.get('id') or f"clip_{i}",
                    'duration_frames': duration_frames,
                    'is_critical': is_critical
                })

        # Process in reverse order to maintain indices
        for ff in reversed(flash_frames):
            clip = ff['clip']
            _, _, clip_offset = self._get_clip_times(clip)

            # Determine actual mode
            actual_mode = mode
            if mode == 'auto':
                # Critical: try to extend previous, otherwise delete
                # Warning: delete
                actual_mode = 'extend_previous' if ff['is_critical'] else 'delete'

            result = {
                'clip_name': ff['clip_id'],
                'duration_frames': ff['duration_frames'],
                'was_critical': ff['is_critical'],
                'action': actual_mode,
                'timecode': clip_offset.to_timecode(self.fps)
            }

            direction = {'extend_previous': 'prev', 'extend_next': 'next'}.get(actual_mode)
            if direction:
                neighbor = self._absorb_into_neighbor(spine, clip, direction)
                if neighbor is not None:
                    self._recalculate_offsets(spine)
                    result['extended_clip'] = neighbor.get('name', direction.title())
                else:
                    spine.remove(clip)
                    self._recalculate_offsets(spine)
            else:  # delete
                spine.remove(clip)
                self._recalculate_offsets(spine)

            fixed.append(result)

        # Rebuild clip index
        self._build_clip_index()

        return fixed

    def rapid_trim(
        self,
        max_duration: Optional[str] = None,
        min_duration: Optional[str] = None,
        keywords: Optional[List[str]] = None,
        trim_from: str = 'end'
    ) -> List[Dict[str, Any]]:
        """
        Batch trim clips to enforce duration limits.

        Args:
            max_duration: Maximum clip duration (e.g., '2s', '00:00:02:00')
            min_duration: Minimum clip duration (clips shorter are extended/left alone)
            keywords: Only trim clips with these keywords (None = all clips)
            trim_from: Where to trim - 'start', 'end', or 'center'

        Returns:
            List of trimmed clips with before/after durations
        """
        trimmed = []

        max_dur = self._parse_time(max_duration) if max_duration else None
        min_dur = self._parse_time(min_duration) if min_duration else None

        for _i, clip in self._iter_spine_clips():

            clip_name = clip.get('name') or clip.get('id') or 'Unknown'

            # Check keyword filter
            if keywords:
                clip_keywords = set()
                for kw_elem in clip.findall('keyword'):
                    clip_keywords.add(kw_elem.get('value', ''))
                if not clip_keywords.intersection(set(keywords)):
                    continue

            current_start, current_duration, _ = self._get_clip_times(clip)
            original_duration = current_duration.to_seconds()

            # Skip clips shorter than min_duration (leave them alone)
            if min_dur and current_duration < min_dur:
                continue

            # Check max duration
            if max_dur and current_duration > max_dur:
                excess = current_duration - max_dur

                if trim_from == 'end':
                    # Keep start, reduce duration
                    clip.set('duration', max_dur.to_fcpxml())

                elif trim_from == 'start':
                    # Increase start, reduce duration
                    new_start = current_start + excess
                    clip.set('start', new_start.to_fcpxml())
                    clip.set('duration', max_dur.to_fcpxml())

                elif trim_from == 'center':
                    # Trim equal amounts from both ends
                    half_excess = excess * 0.5
                    new_start = current_start + half_excess
                    clip.set('start', new_start.to_fcpxml())
                    clip.set('duration', max_dur.to_fcpxml())

                trimmed.append({
                    'clip_name': clip_name,
                    'original_duration': original_duration,
                    'new_duration': max_dur.to_seconds(),
                    'trim_from': trim_from,
                    'action': 'trimmed'
                })

        # Recalculate offsets
        self._recalculate_offsets(self._get_spine())

        return trimmed

    def fill_gaps(
        self,
        mode: str = 'extend_previous',
        max_gap: Optional[str] = None
    ) -> List[Dict[str, Any]]:
        """
        Fill gaps in the timeline.

        Args:
            mode: How to fill gaps:
                - 'extend_previous': Extend previous clip to fill gap
                - 'extend_next': Extend next clip backward to fill gap
                - 'delete': Remove gap elements and ripple
            max_gap: Only fill gaps smaller than this (None = all gaps)

        Returns:
            List of filled gaps with details
        """
        spine = self._get_spine()
        filled = []
        max_gap_time = self._parse_time(max_gap) if max_gap else None

        # Find all gaps
        gaps_to_process = []
        for i, child in enumerate(list(spine)):
            if child.tag == 'gap':
                gap_duration = self._parse_time(child.get('duration', '0s'))
                gap_offset = self._parse_time(child.get('offset', '0s'))

                # Check max_gap filter
                if max_gap_time and gap_duration > max_gap_time:
                    continue

                gaps_to_process.append({
                    'element': child,
                    'index': i,
                    'duration': gap_duration,
                    'offset': gap_offset
                })

        # Process in reverse to maintain indices
        for gap_info in reversed(gaps_to_process):
            gap = gap_info['element']
            gap_duration = gap_info['duration']
            gap_offset = gap_info['offset']

            result = {
                'timecode': gap_offset.to_timecode(self.fps),
                'duration_frames': gap_duration.to_frames(self.fps),
                'duration_seconds': gap_duration.to_seconds(),
                'action': mode
            }

            direction = {'extend_previous': 'prev', 'extend_next': 'next'}.get(mode)
            if direction:
                neighbor = self._absorb_into_neighbor(spine, gap, direction)
                if neighbor is not None:
                    result['extended_clip'] = neighbor.get('name', direction.title())
                    filled.append(result)
            else:  # delete
                spine.remove(gap)
                filled.append(result)

        # Recalculate offsets
        self._recalculate_offsets(spine)

        return filled

    # ========================================================================
    # SELECTION OPERATIONS
    # ========================================================================

    def select_by_keyword(
        self,
        keywords: List[str],
        match_mode: str = 'any',
        favorites_only: bool = False,
        exclude_rejected: bool = True
    ) -> List[str]:
        """
        Find clips matching keywords.

        Args:
            keywords: Keywords to match
            match_mode: 'any' (OR), 'all' (AND), 'none' (exclude)
            favorites_only: Only return favorited clips
            exclude_rejected: Exclude rejected clips

        Returns:
            List of matching clip IDs
        """
        matches = []

        for clip_id, clip in self.clips.items():
            clip_keywords = set()
            for kw_elem in clip.findall('keyword'):
                clip_keywords.add(kw_elem.get('value', ''))

            # Check keyword match
            keyword_set = set(keywords)
            if match_mode == 'any':
                match = bool(clip_keywords & keyword_set)
            elif match_mode == 'all':
                match = keyword_set <= clip_keywords
            elif match_mode == 'none':
                match = not bool(clip_keywords & keyword_set)
            else:
                match = True

            if match:
                matches.append(clip_id)

        return matches

    # ========================================================================
    # INSERT CLIP OPERATIONS
    # ========================================================================

    def insert_clip(
        self,
        position: str,
        asset_id: Optional[str] = None,
        asset_name: Optional[str] = None,
        duration: Optional[str] = None,
        in_point: Optional[str] = None,
        out_point: Optional[str] = None,
        ripple: bool = True,
        src: Optional[str] = None,
    ) -> ET.Element:
        """
        Insert a library clip onto the timeline.

        Args:
            position: Where to insert - 'start', 'end', timecode, or 'after:clip_id'
            asset_id: Asset reference ID (e.g., 'r3')
            asset_name: Asset name (alternative to asset_id)
            duration: Duration of clip (if not using in/out points)
            in_point: Source in-point for subclip
            out_point: Source out-point for subclip
            ripple: Whether to shift subsequent clips
            src: A media file to bring in as a new asset (on its own clock)
                when neither asset_id nor asset_name is given

        Returns:
            The created clip element
        """
        asset, asset_id, from_src = self._asset_for(asset_id, asset_name, src)
        clip_duration, source_start = self._resolve_clip_duration(
            asset, duration, in_point, out_point
        )
        if from_src and not duration and not (in_point and out_point):
            clip_duration = self._whole_frames(clip_duration)

        # Get spine and calculate insert position
        spine = self._get_spine()
        sequence = self._sequence_of(spine)
        spine_children = list(spine)
        # The spine's origin, not 0s: a timecoded spine starts at its first
        # item (01:00:00:00 for most cameras), an empty one at the sequence's
        # tcStart. 'end' of an empty spine is the same point.
        if position == 'start' or (position == 'end' and not spine_children):
            first = next((child for child in spine_children if child.tag != 'transition'), None)
            start = sequence.get('tcStart', '0s') if sequence is not None else '0s'
            if first is not None:
                start = first.get('offset', '0s')
            target_offset, insert_index = self._parse_time(start), 0
        else:
            target_offset, insert_index = self._resolve_insert_position(position, spine_children)

        # Build extra attrs — include format from first available format,
        # or the file's own when it came in by src (as gen's insert does)
        extra: dict[str, str] = {}
        for fmt_id in self.formats:
            extra['format'] = fmt_id
            break
        if from_src and asset['element'].get('format'):
            extra['format'] = asset['element'].get('format')

        new_clip = self._make_asset_clip(
            asset_id, asset.get('name', 'Untitled'),
            target_offset, source_start, clip_duration,
            **extra,
        )

        # The sequence grows with the spine and keeps whatever it declared past
        # the spine's end: a tight sequence stays tight, and one with a run-out
        # (Final Cut's own exports often declare a frame or two more) keeps it.
        # Read before the insert: _ripple_from_index alone can't tell, because by
        # then the new clip already overlaps the next one.
        old_span = self._spine_span(spine)
        old_seq = self._parse_time(sequence.get('duration', '0s')) if sequence is not None else None

        # Insert into spine
        spine.insert(insert_index, new_clip)

        # Ripple subsequent clips if needed
        if ripple and insert_index < len(spine_children):
            self._ripple_from_index(spine, insert_index + 1, clip_duration)
        if sequence is not None:
            new_span = self._spine_span(spine)
            runout = old_seq - old_span if old_seq > old_span else TimeValue.zero()
            if new_span + runout > old_seq:
                sequence.set('duration', (new_span + runout).to_fcpxml())

        # Add to clip index
        clip_id = f"inserted_{len(self.clips)}"
        self.clips[clip_id] = new_clip

        return new_clip

    # ========================================================================
    # CONNECTED CLIP OPERATIONS (v0.5.0)
    # ========================================================================

    def add_connected_clip(
        self,
        parent_clip_id: str,
        asset_id: Optional[str] = None,
        asset_name: Optional[str] = None,
        offset: str = "0s",
        duration: Optional[str] = None,
        lane: int = 1,
        src: Optional[str] = None,
    ) -> ET.Element:
        """Add a connected clip (B-roll, title, audio) to an existing timeline clip.

        Args:
            parent_clip_id: Name/ID of the clip to attach to
            asset_id: Asset reference ID
            asset_name: Asset name (alternative to asset_id)
            offset: Position relative to parent clip start
            duration: Duration of connected clip (default: full asset)
            lane: Lane number (positive=above, negative=below)
            src: A media file to bring in as a new asset (on its own clock)
                when neither asset_id nor asset_name is given: B-roll made
                anywhere, a generator's output included

        Returns:
            The created connected clip element
        """
        parent = self._require_clip(parent_clip_id)
        asset, asset_id, from_src = self._asset_for(asset_id, asset_name, src)
        clip_duration, source_start = self._resolve_clip_duration(asset, duration)
        if from_src and not duration:
            clip_duration = self._whole_frames(clip_duration)

        new_clip = self._make_asset_clip(
            asset_id, asset.get('name', 'Untitled'),
            self._anchored_offset(parent, offset), source_start, clip_duration,
            lane=str(lane),
        )
        # Anchored items precede the parent's markers and keywords in the
        # DTD; appending put the clip after them on any marked parent.
        _dtd_insert(parent, new_clip)
        return new_clip

    def _anchored_offset(self, parent: ET.Element, offset: str) -> 'TimeValue':
        """An anchored item's ``offset`` for a position relative to *parent*'s start.

        An anchored item's offset is in its parent's local timeline, whose
        origin is the parent's ``start`` (FCPXML 1.13 DTD, the comments on
        ``start``), not 0. Until 0.27.0 the relative offset was written as is,
        so on any trimmed parent the clip landed before the parent's in-point
        (#34), the same error markers had until 0.19.3.
        """
        return self._parse_time(parent.get('start', '0s')) + self._parse_time(offset)

    # ========================================================================
    # AUDIO CLIP OPERATIONS (v0.6.0)
    # ========================================================================

    def add_audio_clip(
        self,
        parent_clip_id: str,
        asset_id: Optional[str] = None,
        offset: str = "0s",
        duration: Optional[str] = None,
        role: str = "dialogue",
        lane: int = -1,
        src: Optional[str] = None,
    ) -> ET.Element:
        """Add an audio clip connected to an existing timeline clip.

        Creates an <asset-clip> at a negative lane with audioRole attribute.
        Supports hierarchical roles like "dialogue.boom", "music.score",
        "effects.foley".

        Args:
            parent_clip_id: Name/ID of the clip to attach audio to.
            asset_id: Existing asset reference ID. If None and src provided,
                creates a new asset.
            offset: Position relative to parent clip start.
            duration: Duration of audio clip.
            role: Audio role (e.g. "dialogue", "music.score", "effects.foley").
            lane: Lane number (negative = below primary, default -1).
            src: Path to audio file. Used to create a new asset if asset_id
                is not provided.

        Returns:
            The created audio clip element.
        """
        if isinstance(lane, bool) or not isinstance(lane, int) or lane == 0:
            raise ValueError("lane must be a nonzero integer for anchored audio")
        parent = self._require_clip(parent_clip_id)

        # Resolve or create asset
        if asset_id and asset_id in self.resources:
            asset = self.resources[asset_id]
        elif src:
            # Create new asset in resources
            resources = self.root.find('.//resources')
            if resources is None:
                raise ValueError("No <resources> element found in FCPXML")
            asset_id = self._unique_resource_id(resources, 'r_audio1')
            # The asset duration must reflect the real media length, not the
            # requested clip duration — FCP flags assets that claim more
            # media than the file contains.
            probed = _probe_audio_info(src)
            if probed:
                rate = probed['sample_rate']
                asset_duration = f"{round(probed['duration'] * rate)}/{rate}s"
            else:
                asset_duration = duration or "0s"
            # The file's own clock (#45): a timecode track moves the asset.
            from .media_clock import media_url, read_clock
            from .media_intel import media_src_to_path
            clock = read_clock(media_src_to_path(src))
            self.media_clocks.append({"source": media_src_to_path(src), "clock": clock})
            asset_elem = _create_asset_element(
                resources, asset_id, Path(src).stem, media_url(src),
                duration=asset_duration,
                start=clock.start_attr,
                has_video="0", has_audio="1",
            )
            if probed:
                asset_elem.set('audioSources', '1')
                asset_elem.set('audioChannels', str(probed['channels']))
                asset_elem.set('audioRate', str(probed['sample_rate']))
            asset = {
                'id': asset_id,
                'name': Path(src).stem,
                'start': clock.start_attr,
                'duration': asset_duration,
                'element': asset_elem,
            }
            self.resources[asset_id] = asset
        else:
            raise ValueError("Must provide either asset_id or src for audio clip")

        clip_duration, source_start = self._resolve_clip_duration(asset, duration)

        # Clamp so the clip never claims more media than the asset contains.
        # The asset ends at its start plus its duration, on its own clock.
        asset_duration_tv = self._parse_time(asset.get('duration', '0s'))
        if asset_duration_tv > TimeValue.zero():
            asset_end = self._parse_time(asset.get('start') or '0s') + asset_duration_tv
            available = asset_end - source_start
            if available < TimeValue.zero():
                raise ValueError(
                    f"Source start {source_start.to_fcpxml()} is beyond the end "
                    f"of audio asset '{asset.get('name')}' "
                    f"({asset_duration_tv.to_fcpxml()})"
                )
            if clip_duration > available:
                clip_duration = available

        new_clip = self._make_asset_clip(
            asset_id, asset.get('name', 'Audio'),
            self._anchored_offset(parent, offset), source_start, clip_duration,
            lane=str(lane),
            audioRole=_sanitize_xml_value(role, 256),
        )
        _dtd_insert(parent, new_clip)
        return new_clip

    def add_music_bed(
        self,
        asset_id: Optional[str] = None,
        duration: Optional[str] = None,
        role: str = "music",
        src: Optional[str] = None,
        lane: int = -1,
    ) -> ET.Element:
        """Add a music bed spanning the full timeline (lane -1 unless *lane* says otherwise).

        Convenience method: attaches to the first spine clip and spans
        the full timeline duration.

        Args:
            asset_id: Existing asset reference ID.
            duration: Override duration (default: full timeline).
            role: Audio role (default "music").
            src: Path to audio file (creates asset if asset_id not given).

        Returns:
            The created music bed clip element.
        """
        # The FIRST clip of the storyline by position. Looking it up through the
        # name index picked the last clip of a repeated name (a bed attached
        # 14 minutes in) because the index keeps the last element per name.
        from .clip_edits import paths as _paths
        spine = self._get_spine()
        for opener in spine:
            first_clip = _active_story_item(opener)
            if first_clip.tag in _AUDIO_ANCHOR_HOST_TAGS:
                break
        else:
            raise ValueError("No clips in spine to attach music bed to")
        first_clip_id = next(p for p, e in _paths(self.root)[0].items() if e is first_clip)

        # A leading transition can start before the first clip, but cannot
        # host the bed. Measure back from the clip to cover the transition.
        host_offset = parse_seconds(opener.get('offset') or spine[0].get('offset'))
        opening_offset = parse_seconds(spine[0].get('offset') or opener.get('offset'))
        offset = _exact(min(Fraction(0), opening_offset - host_offset)).to_fcpxml()

        # Calculate full timeline duration if not specified
        if not duration:
            duration = self._timeline_duration(count_implicit=True).to_fcpxml()

        return self.add_audio_clip(
            parent_clip_id=first_clip_id,
            asset_id=asset_id,
            offset=offset,
            duration=duration,
            role=role,
            lane=lane,
            src=src,
        )

    # ========================================================================
    # COMPOUND CLIP OPERATIONS (v0.6.0)
    # ========================================================================

    def create_compound_clip(
        self,
        clip_ids: List[str],
        name: str = "Compound Clip",
    ) -> ET.Element:
        """Group spine clips into a compound clip.

        Creates a <media> resource with a nested <sequence><spine> containing
        the specified clips, then replaces the originals in the main spine
        with a single <ref-clip>.

        Args:
            clip_ids: IDs of clips in the spine to group.
            name: Name for the compound clip.

        Returns:
            The created <ref-clip> element.
        """
        spine = self._get_spine()
        resources = self.root.find('.//resources')
        if resources is None:
            raise ValueError("No <resources> element found in FCPXML")

        # Collect clips and validate they're in spine
        spine_children = list(spine)
        clips_to_group = []
        for cid in clip_ids:
            clip = self._require_clip(cid)
            if clip not in spine_children:
                raise ValueError(f"Clip not in spine: {cid}")
            clips_to_group.append((cid, clip))

        if not clips_to_group:
            raise ValueError("No valid clips to group")

        # Sort by offset so the compound maintains order
        clips_to_group.sort(
            key=lambda c: self._parse_time(c[1].get('offset', '0s'))
        )

        # Calculate compound duration and starting offset
        first_offset = self._parse_time(clips_to_group[0][1].get('offset', '0s'))
        total_duration = TimeValue.zero()
        for _, clip in clips_to_group:
            total_duration = total_duration + self._parse_time(clip.get('duration', '0s'))

        # The compound plays inside the project, so it takes the project's format.
        project_sequence = self.root.find('.//project/sequence')
        format_id = project_sequence.get('format') if project_sequence is not None else None
        format_id = format_id or next(iter(self.formats), None)

        # Create media resource with nested sequence
        media_id = self._unique_resource_id(resources, 'r_compound1')

        media = ET.SubElement(resources, 'media')
        media.set('id', media_id)
        media.set('name', _sanitize_xml_value(name, 512))
        media.set('uid', str(uuid.uuid4()).upper())

        seq = ET.SubElement(media, 'sequence')
        seq.set('format', format_id or 'r1')
        seq.set('duration', total_duration.to_fcpxml())
        seq.set('tcStart', '0s')
        seq.set('tcFormat', 'NDF')

        inner_spine = ET.SubElement(seq, 'spine')

        # Move clips into the compound's inner spine
        inner_offset = TimeValue.zero()
        for _, clip in clips_to_group:
            new_clip = copy.deepcopy(clip)
            new_clip.set('offset', inner_offset.to_fcpxml())
            inner_spine.append(new_clip)
            inner_offset = inner_offset + self._parse_time(clip.get('duration', '0s'))

        # Get the insert position (where first clip was)
        spine_children = list(spine)
        insert_idx = spine_children.index(clips_to_group[0][1])

        # Remove originals from spine
        for cid, clip in clips_to_group:
            spine.remove(clip)
            if cid in self.clips:
                del self.clips[cid]

        # Create ref-clip in main spine
        ref_clip = ET.Element('ref-clip')
        ref_clip.set('ref', media_id)
        ref_clip.set('offset', first_offset.to_fcpxml())
        ref_clip.set('name', _sanitize_xml_value(name, 512))
        ref_clip.set('duration', total_duration.to_fcpxml())
        spine.insert(insert_idx, ref_clip)

        # Index the new ref-clip
        compound_id = f"compound_{name}"
        self.clips[compound_id] = ref_clip

        return ref_clip

    def _storyline_places(
        self, spine: ET.Element, start: TimeValue,
    ) -> Tuple[List[Tuple[ET.Element, Optional[TimeValue]]], TimeValue]:
        """Each storyline item with its position, and where the storyline ends.

        ``offset`` is optional in the DTD: an item without one follows the item
        before it. A transition takes no room of its own, and one without an
        offset gets None, because only its neighbours say where it sits.
        """
        placed: List[Tuple[ET.Element, Optional[TimeValue]]] = []
        end = start
        for item in spine:
            offset = item.get('offset')
            at = end if offset is None else self._parse_time(offset)
            if item.tag == 'transition':
                placed.append((item, None if offset is None else at))
                continue
            placed.append((item, at))
            end = at + self._parse_time(item.get('duration', '0s'))
        return placed, end

    def _same_format(self, one: Optional[str], other: Optional[str]) -> bool:
        """Whether two format ids mean the same frame rate and picture size."""
        if one == other:
            return True
        a, b = (self.formats.get(i or '', {}).get('element') for i in (one, other))
        if a is None or b is None:
            return False
        return all(a.get(k) == b.get(k) for k in ('width', 'height')) and (
            frame_duration_from_attr(a.get('frameDuration'))
            == frame_duration_from_attr(b.get('frameDuration'))
        )

    def flatten_compound_clip(
        self,
        ref_clip_id: str,
    ) -> List[ET.Element]:
        """Flatten a compound clip back into individual spine clips.

        Extracts clips from the compound's inner sequence and places them
        back in the main spine at the ref-clip's position.

        Args:
            ref_clip_id: ID, name or clip_path of the ref-clip to flatten.

        Returns:
            List of extracted clip elements now in the main spine.
        """
        spine = self._get_spine()
        # The clip index holds no ref-clips, so look them up on the spine.
        named = [
            e for e in spine.findall('ref-clip')
            if ref_clip_id in (e.get('id'), e.get('name'))
        ]
        if len(named) > 1:
            raise ValueError(
                f"More than one compound clip is called {ref_clip_id}; pass a clip_path"
            )
        elsewhere = [] if named else [
            e for e in self.root.iterfind('.//project//ref-clip')
            if ref_clip_id in (e.get('id'), e.get('name'))
        ]
        ref_clip = (named or elsewhere or [None])[0]
        if ref_clip is None:
            ref_clip = self._require_clip(ref_clip_id)
        if ref_clip.tag != 'ref-clip':
            raise ValueError(f"Element is not a ref-clip: {ref_clip_id}")
        if ref_clip not in list(spine):
            raise ValueError(
                f"{ref_clip_id} is not on the main storyline (it is connected, or inside "
                "another clip); only a compound clip there can be flattened. Nothing was written."
            )

        media_ref = ref_clip.get('ref', '')
        outer = self.root.find('.//project/sequence')
        outer_start = self._parse_time((outer.get('tcStart') if outer is not None else None) or '0s')
        ref_offset = next(
            at for item, at in self._storyline_places(spine, outer_start)[0] if item is ref_clip)

        # Find the media resource
        resources = self.root.find('.//resources')
        media_elem = None
        if resources is not None:
            for m in resources.findall('media'):
                if m.get('id') == media_ref:
                    media_elem = m
                    break

        if media_elem is None:
            raise ValueError(f"Media resource not found for ref: {media_ref}")

        inner_spine = media_elem.find('.//spine')
        if inner_spine is None:
            raise ValueError("No spine found in compound clip media")

        sequence = media_elem.find('sequence')
        inner_start = self._parse_time(sequence.get('tcStart', '0s'))
        placed, inner_end = self._storyline_places(inner_spine, inner_start)

        # Only a whole, undecorated use can be swapped for its clips. Final Cut
        # writes useAudioSubroles="1" (play the inner clips' own roles, which is
        # what flattening leaves) and modDate on plain uses; neither is a setting
        # that flattening loses.
        settings = {
            key for key, value in ref_clip.items()
            if key not in _PLAIN_REF_CLIP_ATTRS and _REF_CLIP_DEFAULTS.get(key) != value
        }
        length = sequence.get('duration')
        if (
            len(ref_clip)
            or settings
            or self._parse_time(ref_clip.get('start', '0s')) != inner_start
            or self._parse_time(ref_clip.get('duration', '0s'))
            != (inner_end - inner_start if length is None else self._parse_time(length))
        ):
            raise ValueError(
                "This compound clip is trimmed, or has its own settings, markers or "
                "connected clips, which flattening would lose. Nothing was written."
            )

        if outer is not None and not self._same_format(outer.get('format'), sequence.get('format')):
            raise ValueError(
                "This compound clip has a different frame rate or size from the project; its "
                "clips would not land on the project's frames. Nothing was written."
            )

        # A compound can be used more than once; its media stays for the others.
        shared = any(
            e is not ref_clip and e.get('ref') == media_ref for e in self.root.iter()
        )
        # Only these two carry an ID of their own inside a storyline (Apple's DTD).
        for tag, what in (('text-style-def', 'titles; flattening would repeat their text style IDs'),
                          ('tracking-shape', 'object tracking; flattening would repeat its IDs')):
            if shared and inner_spine.find(f'.//{tag}') is not None:
                raise ValueError(
                    f"This compound clip is used more than once and has {what}. Nothing was written."
                )

        # Get insert position
        spine_children = list(spine)
        insert_idx = spine_children.index(ref_clip)

        # Remove ref-clip from spine
        spine.remove(ref_clip)
        if ref_clip_id in self.clips:
            del self.clips[ref_clip_id]

        # Extract clips from inner spine into main spine
        extracted = []
        for child, at in placed:
            new_clip = copy.deepcopy(child)
            if at is not None:
                new_clip.set('offset', (ref_offset + at - inner_start).to_fcpxml())
            spine.insert(insert_idx, new_clip)
            insert_idx += 1
            extracted.append(new_clip)

            # Index the extracted clip
            clip_name = new_clip.get('name') or new_clip.get('id') or f"flat_{len(self.clips)}"
            self.clips[clip_name] = new_clip

        # Clean up media resource
        if resources is not None and not shared:
            resources.remove(media_elem)

        return extracted

    # ========================================================================
    # ROLE OPERATIONS (v0.5.0)
    # ========================================================================

    def assign_role(
        self,
        clip_id: str,
        audio_role: Optional[str] = None,
        video_role: Optional[str] = None,
    ) -> ET.Element:
        """Set the audio/video role on a clip.

        Args:
            clip_id: Name/ID of the clip
            audio_role: Audio role (e.g., "dialogue", "music", "effects")
            video_role: Video role (e.g., "video", "titles")

        Returns:
            The modified clip element
        """
        clip = self._require_clip(clip_id)

        if audio_role is not None:
            clip.set('audioRole', _sanitize_xml_value(audio_role, 256))
        if video_role is not None:
            clip.set('videoRole', _sanitize_xml_value(video_role, 256))

        return clip

    # ========================================================================
    # BULK LOGGING (v0.19.0) — keywords, ratings, roles across many clips
    # ========================================================================

    _CLIP_TAGS = ("asset-clip", "clip", "ref-clip", "sync-clip", "mc-clip")

    def select_clips(
        self,
        clip_name: Optional[str] = None,
        keyword: Optional[str] = None,
        role: Optional[str] = None,
    ) -> List[ET.Element]:
        """Every clip element matching ALL the given filters.

        ``clip_name`` is a glob, ``keyword`` matches any comma-separated
        value of any ``<keyword>``, ``role`` matches audioRole/videoRole
        case-insensitively. No filter selects every clip.
        """
        import fnmatch

        out = []
        for elem in self.root.iter():
            if elem.tag not in self._CLIP_TAGS:
                continue
            if clip_name and not fnmatch.fnmatchcase(elem.get("name", ""), clip_name):
                continue
            if keyword and keyword not in self._keyword_values(elem):
                continue
            if role and role.lower() not in {
                elem.get("audioRole", "").lower(), elem.get("videoRole", "").lower()
            }:
                continue
            out.append(elem)
        return out

    @staticmethod
    def _keyword_values(elem: ET.Element) -> set:
        return {
            v.strip()
            for k in elem.findall("keyword")
            for v in k.get("value", "").split(",")
            if v.strip()
        }

    def bulk_keywords(self, clips: List[ET.Element], keywords: List[str], mode: str) -> int:
        """add / remove / replace whole-clip keywords. Returns clips touched."""
        if mode not in ("add", "remove", "replace"):
            raise ValueError(f"mode must be add, remove or replace, got {mode!r}")
        wanted = [_sanitize_xml_value(k, 256).strip() for k in keywords if k and str(k).strip()]
        if not wanted:
            raise ValueError("keywords must contain at least one non-empty value")
        touched = 0
        for clip in clips:
            if mode == "remove":
                changed = False
                for k in clip.findall("keyword"):
                    present = [v.strip() for v in k.get("value", "").split(",") if v.strip()]
                    kept = [v for v in present if v not in wanted]
                    if len(kept) != len(present):
                        changed = True
                        if kept:
                            k.set("value", ", ".join(kept))
                        else:
                            clip.remove(k)
                touched += changed
                continue
            if mode == "replace":
                for k in clip.findall("keyword"):
                    clip.remove(k)
            new = [k for k in wanted if k not in self._keyword_values(clip)]
            if new:
                # A marker item: DTD order puts it after anchors, before filters.
                _dtd_insert(clip, ET.Element("keyword", value=", ".join(new)))
                touched += 1
            elif mode == "replace":
                touched += 1
        return touched

    def bulk_rating(self, clips: List[ET.Element], rating: str) -> int:
        """favorite / rejected set a whole-clip <rating>; clear removes it."""
        if rating not in ("favorite", "rejected", "clear"):
            raise ValueError(f"rating must be favorite, rejected or clear, got {rating!r}")
        for clip in clips:
            for r in clip.findall("rating"):
                clip.remove(r)
            if rating != "clear":
                _dtd_insert(clip, ET.Element("rating", name=rating.capitalize(), value=rating))
        return len(clips)

    def bulk_roles(
        self,
        clips: List[ET.Element],
        audio_role: Optional[str] = None,
        video_role: Optional[str] = None,
    ) -> int:
        for clip in clips:
            if audio_role is not None:
                clip.set("audioRole", _sanitize_xml_value(audio_role, 256))
            if video_role is not None:
                clip.set("videoRole", _sanitize_xml_value(video_role, 256))
        return len(clips)

    # ========================================================================
    # REFORMAT OPERATIONS (v0.5.0)
    # ========================================================================

    SOCIAL_FORMATS = {
        "9:16": (1080, 1920),
        "1:1": (1080, 1080),
        "4:5": (1080, 1350),
        "16:9": (1920, 1080),
        "4:3": (1440, 1080),
    }

    def reformat_resolution(self, width: int, height: int) -> None:
        """Change each project timeline format to a new resolution.

        Updates the format resource dimensions. FCP handles spatial
        conforming (letterbox/pillarbox) on import.

        Args:
            width: Target width in pixels
            height: Target height in pixels
        """
        sequences = self.root.findall('.//project/sequence')
        if not sequences:
            fallback = self.root.find('.//sequence')
            if fallback is not None:
                sequences.append(fallback)
        targets = {format_id for sequence in sequences if (format_id := sequence.get('format'))}
        for fmt in self.root.findall('.//format'):
            if targets and fmt.get('id') not in targets:
                continue
            fmt.set('width', str(width))
            fmt.set('height', str(height))
            name = self._video_format_name(width, height, fmt.get('frameDuration'))
            if name:
                fmt.set('name', name)
            elif 'name' in fmt.attrib:
                del fmt.attrib['name']  # a custom size: Final Cut writes no name for one

    # Final Cut's names for the standard sizes, as its exports write them ("FFVideoFormat1080p2997",
    # "FFVideoFormat3840x2160p2997"); a size without one gets no name, as Final Cut writes a custom size.
    # A made-up name ("FFVideoFormat3840x2160") imports with "Encountered an unexpected value (format=...)".
    _FORMAT_SIZES = {(1280, 720): "720p", (1920, 1080): "1080p",
                     (3840, 2160): "3840x2160p", (4096, 2160): "4096x2160p"}
    # By value: Final Cut writes 30 fps as 100/3000s as often as 1/30s.
    _FORMAT_RATES = {Fraction(1001, 24000): "2398", Fraction(1, 24): "24", Fraction(1, 25): "25",
                     Fraction(1001, 30000): "2997", Fraction(1, 30): "30", Fraction(1, 50): "50",
                     Fraction(1001, 60000): "5994", Fraction(1, 60): "60"}

    @classmethod
    def _video_format_name(cls, width: int, height: int, frame_duration: Optional[str]) -> Optional[str]:
        size = cls._FORMAT_SIZES.get((int(width), int(height)))
        try:
            rate = cls._FORMAT_RATES.get(Fraction((frame_duration or "").rstrip("s")))
        except (ValueError, ZeroDivisionError):
            rate = None
        return f"FFVideoFormat{size}{rate}" if size and rate else None

    # ========================================================================
    # SILENCE DETECTION OPERATIONS (v0.5.0)
    # ========================================================================

    def detect_silence_candidates(
        self,
        min_gap_seconds: float = 0.5,
        patterns: Optional[List[str]] = None,
    ) -> List[Dict[str, Any]]:
        """Detect potential silence regions using timeline heuristics.

        Checks for:
        1. Gap elements in spine (high confidence)
        2. Ultra-short clips < 0.5s (medium confidence)
        3. Clips matching name patterns like "silence", "room tone" (high)
        4. Duration anomalies > 2 std dev from mean (low-medium)

        Args:
            min_gap_seconds: Minimum gap duration to flag
            patterns: Name patterns to match (default: gap, silence, room tone)

        Returns:
            List of silence candidate dicts
        """
        if patterns is None:
            patterns = ['gap', 'silence', 'room tone', 'dead air', 'blank']

        spine = self._get_spine()
        candidates = []
        durations = []
        clip_index = 0

        # First pass: collect durations for anomaly detection
        for child in spine:
            if child.tag in CLIP_TAGS:
                dur = self._parse_time(child.get('duration', '0s'))
                durations.append(dur.to_seconds())

        # Calculate stats for anomaly detection
        mean_dur = sum(durations) / len(durations) if durations else 0
        variance = (sum((d - mean_dur) ** 2 for d in durations) / len(durations)
                     if len(durations) > 1 else 0)
        std_dev = variance ** 0.5

        # Second pass: detect candidates
        for child in spine:
            tag = child.tag
            offset = child.get('offset', '0s')
            dur = self._parse_time(child.get('duration', '0s'))
            dur_secs = dur.to_seconds()
            tc = TimeValue.from_timecode(offset, self.fps).to_timecode(self.fps)

            if tag == 'gap' and dur_secs >= min_gap_seconds:
                candidates.append({
                    'start_timecode': tc,
                    'duration_seconds': dur_secs,
                    'reason': 'gap',
                    'confidence': 0.9,
                    'clip_name': None,
                    'clip_index': None,
                })
            elif tag in CLIP_TAGS:
                name = child.get('name', '').lower()

                # Name pattern match
                for pat in patterns:
                    if pat.lower() in name:
                        candidates.append({
                            'start_timecode': tc,
                            'duration_seconds': dur_secs,
                            'reason': 'name_match',
                            'confidence': 0.85,
                            'clip_name': child.get('name', ''),
                            'clip_index': clip_index,
                        })
                        break

                # Ultra-short clip
                if dur_secs < 0.5:
                    candidates.append({
                        'start_timecode': tc,
                        'duration_seconds': dur_secs,
                        'reason': 'ultra_short',
                        'confidence': 0.6,
                        'clip_name': child.get('name', ''),
                        'clip_index': clip_index,
                    })

                # Duration anomaly (> 2 std dev longer than mean)
                if std_dev > 0 and dur_secs > mean_dur + 2 * std_dev:
                    candidates.append({
                        'start_timecode': tc,
                        'duration_seconds': dur_secs,
                        'reason': 'duration_anomaly',
                        'confidence': 0.4,
                        'clip_name': child.get('name', ''),
                        'clip_index': clip_index,
                    })

                clip_index += 1

        return candidates

    def remove_silence_candidates(
        self,
        mode: str = "mark",
        min_gap_seconds: float = 0.5,
        min_confidence: float = 0.7,
        patterns: Optional[List[str]] = None,
    ) -> List[Dict[str, Any]]:
        """Remove or mark detected silence candidates.

        Args:
            mode: "delete" removes clips/gaps, "mark" adds red markers,
                  "shorten" trims to minimum
            min_gap_seconds: Minimum gap to consider
            min_confidence: Only act on candidates above this threshold
            patterns: Name patterns to match

        Returns:
            List of actions taken
        """
        candidates = self.detect_silence_candidates(min_gap_seconds, patterns)
        candidates = [c for c in candidates if c['confidence'] >= min_confidence]

        spine = self._get_spine()
        actions = []

        if mode == "mark":
            for c in candidates:
                child = self._find_spine_element_at_timecode(
                    spine, c['start_timecode'], require_clip=True
                )
                if child is not None:
                    build_marker_element(
                        parent=child,
                        marker_type=MarkerType.STANDARD,
                        start=child.get('start', '0s'),
                        duration=frame_duration_attr(self.fps),
                        name=f"SILENCE: {c['reason']}",
                    )
                    actions.append({
                        'action': 'marked',
                        'clip_name': c.get('clip_name', 'gap'),
                        'reason': c['reason'],
                    })

        elif mode == "delete":
            elements_to_remove = []
            for c in candidates:
                child = self._find_spine_element_at_timecode(
                    spine, c['start_timecode']
                )
                if child is not None:
                    elements_to_remove.append(child)
                    actions.append({
                        'action': 'deleted',
                        'clip_name': c.get('clip_name', 'gap'),
                        'reason': c['reason'],
                    })

            for elem in elements_to_remove:
                spine.remove(elem)

            if elements_to_remove:
                self._recalculate_offsets(spine)

        return actions


# ============================================================================
# FCPXML GENERATOR - Create from Python objects
# ============================================================================

class FCPXMLWriter:
    """Generate a new FCPXML document from Python dataclass objects.

    Converts a ``Project`` (containing ``Timeline`` → ``Clip`` → ``Marker``
    hierarchies) into a spec-compliant FCPXML v1.11 element tree and writes
    it to disk.  Used by ``RoughCutGenerator`` and the ``generate_*`` MCP
    tools to create fresh timelines from scratch.

    Unlike ``FCPXMLModifier`` (which mutates existing XML), this class
    *creates* XML from structured Python objects.

    Example::

        from fcpxml.models import Project, Timeline, Clip, Timecode
        project = Project(name="My Edit", timelines=[...])
        writer = FCPXMLWriter()
        writer.write_project(project, "output.fcpxml")
    """

    def __init__(self, version: str = "1.13"):
        """Initialize writer targeting the given FCPXML version."""
        self.version = version
        self.resource_counter = 1

    def _next_resource_id(self) -> str:
        """Return an auto-incrementing resource ID (r1, r2, ...)."""
        rid = f"r{self.resource_counter}"
        self.resource_counter += 1
        return rid

    def _generate_uid(self) -> str:
        """Generate a unique identifier for FCPXML elements."""
        return str(uuid.uuid4()).upper()

    def _tc_to_rational(self, tc: Timecode) -> str:
        """Convert a Timecode to FCPXML rational time string (e.g. '48/24s')."""
        return tc.to_rational()

    def write_project(self, project: Project, filepath: str):
        """Write a project to an FCPXML file."""
        root = self._build_fcpxml(project)
        write_fcpxml(root, filepath)

    def _build_fcpxml(self, project: Project) -> ET.Element:
        """Build the full FCPXML element tree: fcpxml > resources + library > event > project."""
        root = ET.Element('fcpxml', version=self.version)
        resources = ET.SubElement(root, 'resources')
        resource_map = {}

        if project.timelines:
            timeline = project.timelines[0]
            format_id = self._next_resource_id()
            ET.SubElement(resources, 'format',
                id=format_id,
                name=f"FFVideoFormat{timeline.height}p{nominal_fps(timeline.frame_rate)}",
                frameDuration=frame_duration_attr(timeline.frame_rate),
                width=str(timeline.width), height=str(timeline.height))
            resource_map['_format'] = format_id

        # No `location` — see the note in fcpxml/edl.py.
        library = ET.SubElement(root, 'library')
        event = ET.SubElement(library, 'event', name=project.name, uid=self._generate_uid())

        for timeline in project.timelines:
            self._add_timeline(event, timeline, resources, resource_map)
        return root

    def _add_timeline(self, event, timeline, resources, resource_map):
        """Add a timeline as a project > sequence > spine structure under the event."""
        project_elem = ET.SubElement(event, 'project',
            name=timeline.name, uid=self._generate_uid(),
            modDate=datetime.now().strftime("%Y-%m-%d %H:%M:%S -0500"))

        format_id = resource_map.get('_format', 'r1')
        sequence = ET.SubElement(project_elem, 'sequence',
            format=format_id, duration=self._tc_to_rational(timeline.duration),
            tcStart="0s", tcFormat="NDF", audioLayout="stereo", audioRate="48k")

        spine = ET.SubElement(sequence, 'spine')
        for clip in timeline.clips:
            self._add_clip(spine, clip, resources, resource_map)
        for marker in timeline.markers:
            self._add_marker(sequence, marker)

    def _add_clip(self, spine, clip, resources, resource_map):
        """Add a clip as an asset-clip element, creating its asset resource if needed."""
        # The asset's clock: the parsed asset's own start when the model came
        # from a document (a round trip keeps it), else the file's (#45).
        from .media_clock import standard_attr
        media = getattr(clip, 'media', None)
        if media is not None:
            origin_attr = standard_attr(media.origin)
        elif clip.media_path:
            from .media_clock import read_clock
            from .media_intel import media_src_to_path
            origin_attr = read_clock(media_src_to_path(clip.media_path)).start_attr
        else:
            origin_attr = "0s"
        if clip.media_path and clip.media_path not in resource_map:
            from .media_clock import media_url
            asset_id = self._next_resource_id()
            ET.SubElement(resources, 'asset', id=asset_id, name=clip.name,
                uid=self._generate_uid(), src=media_url(clip.media_path), start=origin_attr,
                duration=self._tc_to_rational(clip.duration), hasVideo="1", hasAudio="1")
            resource_map[clip.media_path] = asset_id

        asset_id = resource_map.get(clip.media_path, 'r1')
        format_id = resource_map.get('_format', 'r1')
        clip_elem = ET.SubElement(spine, 'asset-clip',
            ref=asset_id, offset=self._tc_to_rational(clip.start), name=clip.name,
            start=(standard_attr(clip.source_start.exact)
                   if clip.source_start and clip.source_start.exact is not None
                   else self._tc_to_rational(clip.source_start) if clip.source_start else origin_attr),
            duration=self._tc_to_rational(clip.duration), format=format_id, tcFormat="NDF")

        for marker in clip.markers:
            self._add_marker(clip_elem, marker)
        for keyword in clip.keywords:
            self._add_keyword(clip_elem, keyword)

    def _add_marker(self, parent: ET.Element, marker: Marker):
        """Add a marker or chapter-marker element to a parent clip or sequence."""
        build_marker_element(
            parent=parent,
            marker_type=marker.marker_type,
            start=self._tc_to_rational(marker.start),
            duration=self._tc_to_rational(marker.duration) if marker.duration else "1/24s",
            name=marker.name,
            note=marker.note or None,
        )

    def _add_keyword(self, parent, keyword):
        """Add a keyword element with optional start/duration range to a parent clip."""
        attrs = {'value': keyword.value}
        if keyword.start:
            attrs['start'] = self._tc_to_rational(keyword.start)
        if keyword.duration:
            attrs['duration'] = self._tc_to_rational(keyword.duration)
        _dtd_insert(parent, ET.Element('keyword', **attrs))


# ============================================================================
# CONVENIENCE FUNCTIONS
# ============================================================================

def modify_fcpxml(filepath: str) -> FCPXMLModifier:
    """
    Open an FCPXML file for modification.

    Usage:
        modifier = modify_fcpxml("project.fcpxml")
        modifier.add_marker(...)
        modifier.save("output.fcpxml")
    """
    return FCPXMLModifier(filepath)


def add_marker_to_file(
    filepath: str,
    timecode: str,
    name: str,
    marker_type: str = "standard",
    output_path: Optional[str] = None
) -> str:
    """Convenience function to add a marker to an FCPXML file."""
    modifier = FCPXMLModifier(filepath)
    modifier.add_marker_at_timeline(
        timecode, name,
        MarkerType.from_string(marker_type)
    )
    return modifier.save(output_path)


def trim_clip_in_file(
    filepath: str,
    clip_id: str,
    trim_start: Optional[str] = None,
    trim_end: Optional[str] = None,
    output_path: Optional[str] = None
) -> str:
    """Convenience function to trim a clip in an FCPXML file."""
    modifier = FCPXMLModifier(filepath)
    modifier.trim_clip(clip_id, trim_start, trim_end)
    return modifier.save(output_path)
