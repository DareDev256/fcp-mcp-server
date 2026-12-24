"""Export FCPXML to other NLE formats.

Supports:
- Simplified FCPXML v1.9 for DaVinci Resolve compatibility
- FCP7 XML (XMEML) for Premiere Pro / Resolve / Avid compatibility
"""

import copy
import xml.etree.ElementTree as ET
from fractions import Fraction
from pathlib import Path
from typing import Any, Dict, List, Optional

from .disconnected import lift_placeholders
from .media_clock import drop_per_minute, smpte_label
from .media_intel import file_in_point, media_src_to_path
from .models import MARKER_XML_TAGS, Timeline, timeline_position
from .parser import FCPXMLParser, played_by
from .rational import is_ntsc_rate, nominal_fps, rational_fps
from .safe_xml import safe_parse, serialize_xml
from .words import plural
from .writer import _dtd_insert, _sanitize_xml_value


def _to_frames(seconds: float, frame_rate: float) -> int:
    """Whole frames for *seconds* at the exact rate, rounded not truncated.

    ``int(2.0 * 23.976023976)`` is 47, not 48 — truncation silently lost a
    frame off the end of every clip exported at a broadcast rate.
    """
    exact = Fraction(seconds).limit_denominator(1000000) * rational_fps(frame_rate)
    return round(exact.numerator / exact.denominator)


def _seconds_at(item) -> float:
    """Where a connected clip plays, in seconds on the sequence clock."""
    at = timeline_position(item)
    return at.seconds if at is not None else 0


# Spine items the timeline model keeps only as time, so no export writes them.
# Titles and captions are reported on their own line.
_UNWRITTEN_SPINE_TAGS = ('audio', 'audition', 'live-drawing')


def _primary_sequence(root: ET.Element) -> Optional[ET.Element]:
    """The sequence of the project the parser reads as the primary timeline."""
    projects = root.findall('.//library/event/project') or root.findall('.//project')
    for project in projects:
        sequence = project.find('sequence')
        if sequence is not None:
            return sequence
    return None


# Audio tracks are written in key order: 0 is the storyline's own sound, n is
# lane -n, and sound connected ABOVE the storyline comes after all of those.
_SOUND_ABOVE = 1000


def _shown(item) -> bool:
    """False for a clip that plays only its sound (srcEnable="audio")."""
    return not (item.media and item.media.src_enable == 'audio')


def _heard(item) -> bool:
    """False for a still, and for a clip that plays only its picture (srcEnable="video")."""
    return not (item.media and (item.media.still or item.media.src_enable == 'video'))


def _file_is_silent(clip) -> bool:
    """A clip that would be heard, from a file that declares no sound (a screen recording)."""
    return _heard(clip) and bool(clip.media) and clip.media.silent_file


def _named(elements: list) -> str:
    """Up to five element names, for a line that says which clips to check."""
    return _first_names([e.get('name') or e.tag for e in elements])


def _first_names(names: list) -> str:
    names = [_sanitize_xml_value(name, 80) for name in names]
    more = f", and {len(names) - 5} more" if len(names) > 5 else ""
    return ", ".join(names[:5]) + more


def omitted_from(root: ET.Element, timeline: Timeline, target: str) -> List[str]:
    """What the FCPXML holds that a cuts-only export (``xmeml`` or ``edl``)
    does not carry, one line per kind. Empty when nothing is lost that this
    function knows of; it is not a proof of a lossless export."""
    sequence = _primary_sequence(root)
    if sequence is None:
        return []
    elements = list(sequence.iter())

    def tagged(*tags: str) -> list:
        return [e for e in elements if e.tag in tags]

    lines = []
    if found := tagged('transition'):
        lines.append(f"{plural(len(found), 'transition')}: written as straight cuts.")
    if found := tagged(*MARKER_XML_TAGS):
        lines.append(f"{plural(len(found), 'marker')} (chapter and to-do markers included).")
    if found := tagged('keyword'):
        lines.append(f"{plural(len(found), 'keyword range')}.")
    if found := [e for e in elements if e.find('timeMap') is not None]:
        lines.append(
            f"{plural(len(found), 'speed change')}: {_named(found)}. Written at 100% over the "
            f"same timeline length; source in/out are not mapped through the retime, so check "
            f"those frames."
        )
    if found := tagged('title', 'caption'):
        how = ("no title or caption text is written" if target == 'xmeml'
               else "no title or caption is written")
        lines.append(f"{plural(len(found), 'title or caption', 'titles or captions')}: {how}.")
    unwritten = [
        child for spine in tagged('spine') for child in spine
        if child.get('lane') is None and child.tag in _UNWRITTEN_SPINE_TAGS
    ]
    unwritten += [e for e in tagged('audition', 'live-drawing')
                  if e.get('lane') is not None]
    if unwritten:
        lines.append(f"{plural(len(unwritten), 'storyline item')} not written at all: {_named(unwritten)}.")
    # A <clip> read through to its own media is written like any other clip.
    files = {asset.get('id') for asset in root.iter('asset')}

    def read(e: ET.Element) -> bool:
        part, half = played_by(e)
        return half is not None and part.get('ref') in files

    if found := [e for e in tagged('ref-clip', 'mc-clip', 'sync-clip', 'clip') if not read(e)]:
        lines.append(
            f"{plural(len(found), 'compound, multicam or container clip')}: {_named(found)}. "
            f"Contents are not inlined; each is missing or stands as one clip on the first "
            f"file inside it, with unverified source in/out."
        )
    if found := [e for e in elements
                 if e.tag.startswith(('adjust-', 'filter-'))]:
        kinds = ", ".join(sorted({e.tag for e in found}))
        lines.append(f"{plural(len(found), 'effect or adjustment', 'effects or adjustments')}: {kinds}.")

    if target == 'edl':
        lines.append("Audio: every event is video only (V); no audio events or levels.")
        sound = [c for c in timeline.media_clips() if not _shown(c)]
        if sound:
            lines.append(f"{plural(len(sound), 'sound-only clip')}: {_first_names([c.name for c in sound])}.")
        if connected := [c for c in timeline.connected_clips if c.media_path and _shown(c)]:
            lines.append(
                f"{plural(len(connected), 'connected clip')}: lanes are flattened onto the one V "
                f"track, so record times overlap."
            )
        if off := [c for c in timeline.media_clips() if not c.enabled and _shown(c)]:
            lines.append(f"{plural(len(off), 'disabled clip')}: written as ordinary events.")
    else:
        if upper := [c for c in timeline.connected_clips
                     if c.lane > 0 and c.media_path and _shown(c) and (c.media is None or c.media.has_audio)]:
            lines.append(f"Audio of {plural(len(upper), 'connected clip')} on upper lanes.")
        if silent := [c for c in timeline.media_clips() if getattr(c, 'lane', 0) <= 0 and _file_is_silent(c)]:
            lines.append(f"Audio of {plural(len(silent), 'clip')} whose file declares no sound: "
                         f"{_first_names([c.name for c in silent])}.")
        if under := [c for c in timeline.connected_clips if c.lane < 0 and not _heard(c)]:
            lines.append(f"{plural(len(under), 'picture-only clip')} below the storyline: "
                         f"{_first_names([c.name for c in under])}.")
    return lines


def omission_section(lines: List[str]) -> str:
    """The reply block naming what an export left out, '' when nothing is."""
    if not lines:
        return ""
    return "\n\n**Not carried into this file**:\n" + "\n".join(f"- {line}" for line in lines)


def omitted_from_file(filepath: str, timeline: Timeline, target: str) -> List[str]:
    """:func:`omitted_from` for a ``.fcpxml`` file or ``.fcpxmld`` bundle."""
    path = Path(filepath)
    if path.suffix == '.fcpxmld':
        path = path / 'Info.fcpxml'
    return omitted_from(safe_parse(str(path)).getroot(), timeline, target)


def _add_xmeml_file(clipitem: ET.Element, clip_data: Dict[str, Any],
                    frame_rate: float, files: Dict[str, str]):
    """The clipitem's ``<file>``: described in full the first time a path is
    used, then referred to by id, which is how xmeml shares one file.

    A use with no MediaRef (inside a compound) knows only the path, so it
    shares an id with other such uses and never with a direct use: claimed
    first, it would leave the file's rate, length and clock unwritten for
    every later direct use, which only points at the id.
    """
    path = clip_data['media_path']
    media = clip_data.get('media')
    key = path if media is not None else f"{path}\0no-media"
    known = files.get(key)
    file_id = known or f"file-{len(files) + 1}"
    file_elem = ET.SubElement(clipitem, 'file')
    file_elem.set('id', file_id)
    if known:
        return
    files[key] = file_id

    rate_of_file = (media.rate if media is not None and media.rate else frame_rate)
    timebase = str(nominal_fps(rate_of_file))
    ntsc = 'TRUE' if is_ntsc_rate(rate_of_file) else 'FALSE'

    def add_rate(parent: ET.Element):
        rate = ET.SubElement(parent, 'rate')
        ET.SubElement(rate, 'timebase').text = timebase
        ET.SubElement(rate, 'ntsc').text = ntsc

    name = Path(media_src_to_path(path)).name or clip_data['name']
    ET.SubElement(file_elem, 'name').text = _sanitize_xml_value(name, 512)
    ET.SubElement(file_elem, 'pathurl').text = _sanitize_xml_value(path, 2048)
    add_rate(file_elem)
    # No MediaRef (a compound or multicam) means the file's length and clock
    # are unknown, and a still has neither: say nothing rather than guess.
    if media is None or media.still:
        return
    if media.duration:
        ET.SubElement(file_elem, 'duration').text = str(_to_frames(media.duration, rate_of_file))
    exact = rational_fps(rate_of_file)
    frames = round(Fraction(media.origin) * exact)
    drop = media.drop_frame and bool(drop_per_minute(exact))
    timecode = ET.SubElement(file_elem, 'timecode')
    add_rate(timecode)
    ET.SubElement(timecode, 'string').text = smpte_label(frames, exact, drop=drop)
    ET.SubElement(timecode, 'frame').text = str(frames)
    ET.SubElement(timecode, 'displayformat').text = 'DF' if drop else 'NDF'


class DaVinciExporter:
    """Export FCPXML in formats compatible with other NLEs."""

    def __init__(self, source_path: str):
        """Load the source FCPXML file.

        Args:
            source_path: Path to the source FCPXML file
        """
        self.source_path = source_path
        # What the last export left out, one line each, for the reply.
        self.omitted: List[str] = []
        self.tree = safe_parse(source_path)
        self.root = self.tree.getroot()
        lift_placeholders(self.root, _dtd_insert)
        self.parser = FCPXMLParser()
        self.project = self.parser.parse_file(source_path)

    def export_simplified_fcpxml(self, output_path: str,
                                  flatten_compounds: bool = True) -> str:
        """Generate simplified FCPXML v1.9 for DaVinci Resolve.

        Strips features that cause Resolve import issues:
        - Downgrades version to 1.9
        - Removes unsupported attributes

        Compound clips are kept as ``<ref-clip>``. Inlining their contents is
        not implemented; when flattening is asked for, ``self.omitted`` says so.

        Args:
            output_path: Destination file path
            flatten_compounds: Whether flattening was asked for

        Returns:
            Path to the generated file
        """
        root = copy.deepcopy(self.root)
        root.set('version', '1.9')

        # Strip attributes that cause Resolve issues
        unsupported_attrs = ['mcClipAngle', 'modDate', 'colorProcessing',
                             'flags']  # FCPXML 1.15: a disconnected clip
        for elem in root.iter():
            for attr in unsupported_attrs:
                if attr in elem.attrib:
                    del elem.attrib[attr]

        # Renaming a ref-clip to asset-clip, as this did until now, left it
        # pointing at a <media> resource: invalid, and the contents were lost.
        self.omitted = []
        if flatten_compounds and (compounds := root.findall('.//project//ref-clip')):
            self.omitted.append(
                f"{plural(len(compounds), 'compound clip')} not flattened: {_named(compounds)}. "
                f"Kept as compound clips; to flatten, use Break Apart Clip Items in Final Cut "
                f"before exporting."
            )

        return serialize_xml(root, output_path, '<!DOCTYPE fcpxml>')

    def export_xmeml(self, output_path: str) -> str:
        """Generate FCP7 XML (XMEML) for maximum NLE compatibility.

        Converts FCPXML's spine-based model to XMEML's track-based model:
        - Primary storyline -> Video Track 1
        - Connected clips lane +N -> Video Track N+1
        - Connected clips lane -N -> Audio Track N+1

        Args:
            output_path: Destination file path

        Returns:
            Path to the generated file
        """
        tl = self.project.primary_timeline
        if tl is None:
            raise ValueError("No timeline found in source FCPXML")

        # Build track model from spine
        self.omitted = omitted_from(self.root, tl, 'xmeml')
        video_tracks, audio_tracks = self._spine_to_tracks()
        files: Dict[str, str] = {}

        # Build XMEML document
        xmeml = ET.Element('xmeml')
        xmeml.set('version', '5')

        sequence = ET.SubElement(xmeml, 'sequence')
        ET.SubElement(sequence, 'name').text = _sanitize_xml_value(tl.name, 512)

        total_frames = _to_frames(tl.duration.seconds, tl.frame_rate)
        ET.SubElement(sequence, 'duration').text = str(total_frames)

        # XMEML expresses a broadcast rate as the nominal integer timebase
        # plus an <ntsc> flag — timebase 24 + ntsc TRUE *is* 23.98. Writing
        # int(23.976) = 23 with ntsc FALSE described a rate that does not
        # exist, and the exact-float membership test that set the flag never
        # matched the 23.976023976... a real file parses to.
        timebase = str(nominal_fps(tl.frame_rate))
        is_ntsc = is_ntsc_rate(tl.frame_rate)

        rate = ET.SubElement(sequence, 'rate')
        ET.SubElement(rate, 'timebase').text = timebase
        ET.SubElement(rate, 'ntsc').text = 'TRUE' if is_ntsc else 'FALSE'

        # Timecode
        tc = ET.SubElement(sequence, 'timecode')
        tc_rate = ET.SubElement(tc, 'rate')
        ET.SubElement(tc_rate, 'timebase').text = timebase
        ET.SubElement(tc_rate, 'ntsc').text = 'TRUE' if is_ntsc else 'FALSE'
        ET.SubElement(tc, 'string').text = '00:00:00:00'
        ET.SubElement(tc, 'frame').text = '0'

        media = ET.SubElement(sequence, 'media')

        # Video tracks
        video = ET.SubElement(media, 'video')
        format_elem = ET.SubElement(video, 'format')
        sample = ET.SubElement(format_elem, 'samplecharacteristics')
        ET.SubElement(sample, 'width').text = str(tl.width)
        ET.SubElement(sample, 'height').text = str(tl.height)

        for track_num in sorted(video_tracks.keys()):
            track = ET.SubElement(video, 'track')
            for clip_data in video_tracks[track_num]:
                self._add_xmeml_clipitem(track, clip_data, tl.frame_rate, files)

        # Audio tracks
        audio = ET.SubElement(media, 'audio')
        for track_num in sorted(audio_tracks.keys()):
            track = ET.SubElement(audio, 'track')
            for clip_data in audio_tracks[track_num]:
                self._add_xmeml_clipitem(track, clip_data, tl.frame_rate, files)

        return serialize_xml(xmeml, output_path, '<!DOCTYPE xmeml>')

    def _spine_to_tracks(self) -> tuple:
        """Convert spine + connected clips to track-based model.

        Returns:
            Tuple of (video_tracks, audio_tracks) where each is a
            dict mapping track number to list of clip data dicts.
        """
        tl = self.project.primary_timeline
        video_tracks: Dict[int, List[Dict[str, Any]]] = {0: []}
        audio_tracks: Dict[int, List[Dict[str, Any]]] = {}

        def place(tracks, number, item, start):
            tracks.setdefault(number, []).append({
                'name': item.name,
                'start_seconds': start,
                'duration_seconds': item.duration_seconds,
                'source_start_seconds': source_in,
                'media': item.media,
                'media_path': item.media_path,
                'enabled': item.enabled,
            })

        # Primary storyline -> track 0 of each
        for clip in tl.clips:
            source_in = self._file_in(clip, tl.frame_rate)
            if _shown(clip):
                place(video_tracks, 0, clip, clip.start.seconds)
            if _heard(clip) and not _file_is_silent(clip):
                place(audio_tracks, 0, clip, clip.start.seconds)

        # Connected clips -> higher tracks, each at the position it PLAYS:
        # parent position + (offset - parent start), plus a connected
        # storyline's own clock (the parser resolves it; timeline_position
        # reads it). Its raw ``offset`` is on the parent's clock, and was
        # used here until 0.33.
        for cc in tl.connected_clips:
            sounds = _heard(cc) and not _file_is_silent(cc)
            if not cc.lane or (not sounds and (cc.lane < 0 or not _shown(cc))):
                continue
            source_in = self._file_in(cc, tl.frame_rate)
            if cc.lane < 0:
                place(audio_tracks, -cc.lane, cc, _seconds_at(cc))
            elif _shown(cc):
                place(video_tracks, cc.lane, cc, _seconds_at(cc))
            else:
                place(audio_tracks, _SOUND_ABOVE + cc.lane, cc, _seconds_at(cc))

        return video_tracks, audio_tracks

    def _file_in(self, item, frame_rate: float) -> float:
        """A clip's in-point in seconds into its FILE, which is what xmeml
        ``<in>`` counts. FCPXML ``start`` is on the asset's clock (a camera
        file's timecode), so the asset's own start comes off."""
        point = file_in_point(item)
        if _to_frames(point, frame_rate) < 0:
            self.omitted.append(
                f"In point written as 0, because the clip begins before its file does: "
                f"{_sanitize_xml_value(item.name, 80)}."
            )
        return float(max(point, Fraction(0)))

    def _add_xmeml_clipitem(self, track: ET.Element,
                             clip_data: Dict[str, Any],
                             frame_rate: float,
                             files: Optional[Dict[str, str]] = None):
        """Add a clipitem element to an XMEML track. ``files`` maps each media
        path already described in this document to its ``<file>`` id."""
        clipitem = ET.SubElement(track, 'clipitem')
        ET.SubElement(clipitem, 'name').text = _sanitize_xml_value(
            clip_data['name'], 512
        )
        if clip_data.get('enabled', True) is False:
            # enabled="0" in Final Cut: in the cut, off in the picture and sound
            ET.SubElement(clipitem, 'enabled').text = 'FALSE'

        duration_frames = _to_frames(clip_data['duration_seconds'], frame_rate)
        ET.SubElement(clipitem, 'duration').text = str(duration_frames)

        rate = ET.SubElement(clipitem, 'rate')
        ET.SubElement(rate, 'timebase').text = str(nominal_fps(frame_rate))
        ET.SubElement(rate, 'ntsc').text = (
            'TRUE' if is_ntsc_rate(frame_rate) else 'FALSE'
        )

        start_frame = _to_frames(clip_data['start_seconds'], frame_rate)
        source_in = _to_frames(clip_data['source_start_seconds'], frame_rate)
        source_out = source_in + duration_frames

        ET.SubElement(clipitem, 'start').text = str(start_frame)
        ET.SubElement(clipitem, 'end').text = str(start_frame + duration_frames)
        ET.SubElement(clipitem, 'in').text = str(source_in)
        ET.SubElement(clipitem, 'out').text = str(source_out)

        if clip_data.get('media_path'):
            _add_xmeml_file(clipitem, clip_data, frame_rate, {} if files is None else files)
