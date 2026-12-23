"""Edits addressed by clip_path: audio enhancements and media replacement.

A clip_path is the exact element path that ``inspect.list_keyframes`` prints
(``/fcpxml[1]/library[1]/.../spine[1]/asset-clip[7]``). Unlike a clip name it is
unique, so Final Cut's habit of giving every bladed piece the same name cannot
send an edit to the wrong piece.

Audio enhancements follow the shape Final Cut 11/12 exports itself (FCPXML
1.10-1.14): they are not attributes of the clip but children of an
``<audio-channel-source>``, in the DTD's order::

    <audio-channel-source srcCh="1,2" outCh="L,R" role="dialogue.dialogue-1">
        <adjust-loudness amount="0.2" uniformity="0.3"/>
        <adjust-noiseReduction amount="0.5"/>
        <adjust-humReduction frequency="60"/>
        <adjust-EQ mode="voice_enhance"/>
        <adjust-voiceIsolation amount="0.35"/>
    </audio-channel-source>

Amounts are fractions (0.35 is the Inspector's 35%).
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from fractions import Fraction
from typing import Any, Dict, List, Optional

from .words import noun, plural

EQ_MODES = ("flat", "voice_enhance", "music_enhance", "loudness", "hum_reduction",
            "bass_boost", "bass_reduce", "treble_boost", "treble_reduce")
HUM_FREQUENCIES = (50, 60)
# <!ENTITY % adjust-audio-enhancements "(adjust-loudness?, adjust-noiseReduction?,
#   adjust-humReduction?, (adjust-EQ | adjust-matchEQ)?, adjust-voiceIsolation?)">
# followed by %intrinsic-params-audio; (adjust-volume?, adjust-panner?), filter-audio*, mute*
_SOURCE_ORDER = ("adjust-loudness", "adjust-noiseReduction", "adjust-humReduction",
                 "adjust-EQ", "adjust-matchEQ", "adjust-voiceIsolation",
                 "adjust-volume", "adjust-panner", "filter-audio", "mute")
# Clip children that must come AFTER audio-channel-source in asset-clip and clip.
_AFTER_SOURCES = ("filter-video", "filter-video-mask", "filter-audio", "metadata")
_CHANNEL_CLIPS = ("asset-clip", "clip")
_SPEC_KEYS = ("loudness", "noise_reduction", "hum_reduction", "eq", "voice_isolation")


def _t(value: Optional[str]) -> Fraction:
    text = (value or "0s").strip()
    if not text.endswith("s"):
        raise ValueError(f"not an FCPXML time: {value!r}")
    return Fraction(text[:-1])


def _fraction(name: str, value: Any) -> str:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a number between 0 and 1 (0.35 is 35%)")
    if not 0 <= value <= 1:
        raise ValueError(f"{name} must be between 0 and 1 (0.35 is 35%), got {value}")
    return f"{value:g}"


def paths(root: ET.Element) -> tuple[dict, dict]:
    """Every element by its exact path, and each element's parent."""
    found, parents = {}, {}

    def walk(element, path):
        found[path] = element
        counts: Dict[str, int] = {}
        for child in element:
            counts[child.tag] = counts.get(child.tag, 0) + 1
            parents[child] = element
            walk(child, f"{path}/{child.tag}[{counts[child.tag]}]")

    walk(root, f"/{root.tag}[1]")
    return found, parents


def resolve(root: ET.Element, clip_path: str, tags=_CHANNEL_CLIPS) -> ET.Element:
    found, _ = paths(root)
    clip = found.get(clip_path)
    if clip is None:
        raise ValueError(f"No element at clip_path {clip_path!r}; list paths with inspect.list_keyframes")
    if clip.tag not in tags:
        raise ValueError(f"{clip_path} is a <{clip.tag}>; this action edits {', '.join('<'+t+'>' for t in tags)}")
    return clip


def _assets(root: ET.Element) -> dict:
    return {a.get("id"): a for a in root.iter("asset")}


def _layout(clip: ET.Element, asset: Optional[ET.Element]) -> tuple[str, Optional[str]]:
    """srcCh/outCh for a new channel source, from the asset's audio layout."""
    channels = int((asset.get("audioChannels") if asset is not None else None) or 2)
    if channels <= 1:
        return "1", None
    if channels == 2:
        return "1,2", "L,R"
    return ",".join(str(i) for i in range(1, channels + 1)), None


def _role(clip: ET.Element) -> Optional[str]:
    """The output role in the form Final Cut writes (main role + first subrole)."""
    role = clip.get("audioRole")
    if not role:
        return None
    return role if "." in role else f"{role}.{role}-1"


def _insert_ordered(parent: ET.Element, child: ET.Element, order: tuple) -> None:
    rank = order.index(child.tag)
    for index, existing in enumerate(parent):
        if existing.tag in order and order.index(existing.tag) > rank:
            parent.insert(index, child)
            return
    parent.append(child)


def _set_enhancement(source: ET.Element, tag: str, attrs: Optional[dict]) -> None:
    for old in source.findall(tag):
        source.remove(old)
    if tag == "adjust-EQ" or tag == "adjust-matchEQ":  # the DTD allows one of the two
        for old in source.findall("adjust-matchEQ" if tag == "adjust-EQ" else "adjust-EQ"):
            if attrs is not None:
                source.remove(old)
    if attrs is not None:
        _insert_ordered(source, ET.Element(tag, attrs), _SOURCE_ORDER)


def set_audio_enhancements(root: ET.Element, clip_paths: List[str], spec: dict) -> List[dict]:
    """Set (or, with None, remove) Final Cut's audio enhancements on each clip.

    *spec* keys, each optional (absent = leave as is, None = remove):
    ``voice_isolation`` 0..1; ``loudness`` {amount, uniformity} 0..1;
    ``noise_reduction`` 0..1; ``hum_reduction`` 50 or 60; ``eq`` one of EQ_MODES.
    """
    unknown = set(spec) - set(_SPEC_KEYS)
    if unknown:
        raise ValueError(f"Unknown enhancement: {', '.join(sorted(unknown))}")
    if not spec:
        raise ValueError("Give at least one of: " + ", ".join(_SPEC_KEYS))
    changes: List[tuple] = []
    if "loudness" in spec:
        value = spec["loudness"]
        if value is None:
            changes.append(("adjust-loudness", None))
        else:
            if not isinstance(value, dict) or set(value) != {"amount", "uniformity"}:
                raise ValueError("loudness must be {\"amount\": 0..1, \"uniformity\": 0..1} or null")
            changes.append(("adjust-loudness", {"amount": _fraction("loudness.amount", value["amount"]),
                                                "uniformity": _fraction("loudness.uniformity", value["uniformity"])}))
    if "noise_reduction" in spec:
        value = spec["noise_reduction"]
        changes.append(("adjust-noiseReduction", None if value is None else {"amount": _fraction("noise_reduction", value)}))
    if "hum_reduction" in spec:
        value = spec["hum_reduction"]
        if value is not None and value not in HUM_FREQUENCIES:
            raise ValueError("hum_reduction must be 50, 60 or null")
        changes.append(("adjust-humReduction", None if value is None else {"frequency": str(value)}))
    if "eq" in spec:
        value = spec["eq"]
        if value is not None and value not in EQ_MODES:
            raise ValueError(f"eq must be one of {', '.join(EQ_MODES)} or null")
        changes.append(("adjust-EQ", None if value is None else {"mode": value}))
    if "voice_isolation" in spec:
        value = spec["voice_isolation"]
        changes.append(("adjust-voiceIsolation", None if value is None else {"amount": _fraction("voice_isolation", value)}))

    if len(set(clip_paths)) != len(clip_paths):
        raise ValueError("clip_paths lists the same clip twice")
    assets = _assets(root)
    clips = [resolve(root, p) for p in clip_paths]  # all resolved before any change
    for path, clip in zip(clip_paths, clips):
        asset = assets.get(clip.get("ref"))
        if clip.tag == "asset-clip" and (asset is None or asset.get("hasAudio") != "1"):
            raise ValueError(f"{path} ({clip.get('name')}) has no audio")
    report = []
    for path, clip in zip(clip_paths, clips):
        sources = clip.findall("audio-channel-source")
        created = False
        if not sources:
            src_ch, out_ch = _layout(clip, assets.get(clip.get("ref")))
            attrs = {"srcCh": src_ch}
            if out_ch:
                attrs["outCh"] = out_ch
            role = _role(clip)
            if role:
                attrs["role"] = role
            source = ET.Element("audio-channel-source", attrs)
            index = len(clip)
            for i, child in enumerate(clip):
                if child.tag in _AFTER_SOURCES:
                    index = i
                    break
            clip.insert(index, source)
            sources, created = [source], True
        for source in sources:
            for tag, attrs in changes:
                _set_enhancement(source, tag, attrs)
        for source in list(sources):  # an empty channel source we made says nothing: drop it
            if created and len(source) == 0:
                clip.remove(source)
        report.append({"clip_path": path, "name": clip.get("name"),
                       "enhancements": [{c.tag: dict(c.attrib)} for s in clip.findall("audio-channel-source")
                                        for c in s if c.tag.startswith("adjust-") and c.tag not in ("adjust-volume", "adjust-panner")]})
    return report


def _source_end(clip: ET.Element) -> Fraction:
    """The last source time the clip reads, in the asset's own clock."""
    start, duration = _t(clip.get("start")), _t(clip.get("duration"))
    time_map = clip.find("timeMap")
    if time_map is None:
        return start + duration
    points = [(_t(p.get("time")), _t(p.get("value"))) for p in time_map.findall("timept")]
    if len(points) < 2:
        return start + duration
    end = start + duration
    # piecewise-linear mapping from clip time to media time
    for (t0, v0), (t1, v1) in zip(points, points[1:]):
        if t0 <= end <= t1 and t1 != t0:
            return v0 + (end - t0) * (v1 - v0) / (t1 - t0)
    return max(v for _, v in points)


def replace_media(modifier, clip_path: str, src: str) -> dict:
    """Point one clip at a new media file, keeping everything else about it.

    The clip keeps its place, length, in-point, speed (timeMap), volume,
    fades, markers and connected clips. A new ``<asset>`` (with its own probed
    ``<format>``) is made for *src*, so a 4K render replacing a 1080p one is
    4K to Final Cut, which relinking a path cannot do: Final Cut matches the
    old asset by its uid and keeps the old file.
    """
    root = modifier.root
    clip = resolve(root, clip_path, tags=("asset-clip",))
    old_ref = clip.get("ref")
    asset, asset_id = modifier._asset_from_src(src)
    element = asset["element"]
    if asset_id == old_ref:
        raise ValueError("The clip already plays this file")
    media_start, media_duration = _t(element.get("start")), _t(element.get("duration"))
    need = _source_end(clip)
    old = _assets(root).get(old_ref)
    old_start = _t(old.get("start")) if old is not None else Fraction(0)
    # The clip's times are in the old asset's clock; keep them valid in the new one.
    if media_start != old_start:
        raise ValueError(f"The new file's clock starts at {element.get('start')}, the old one at "
                         f"{old.get('start') if old is not None else '0s'}; the clip's in-point would move")
    if need > media_start + media_duration + Fraction(1, 1000):
        raise ValueError(f"The clip reads media up to {float(need):.3f}s, but the new file ends at "
                         f"{float(media_start + media_duration):.3f}s")
    clip.set("ref", asset_id)
    if element.get("format"):
        if clip.get("format") or element.get("format") != _sequence_format(root):
            clip.set("format", element.get("format"))
    if element.get("hasAudio") != "1" and clip.find("audio-channel-source") is not None:
        for source in clip.findall("audio-channel-source"):
            clip.remove(source)
    still_used = any(e.get("ref") == old_ref for e in root.iter() if e is not clip)
    return {"clip_path": clip_path, "name": clip.get("name"), "old_asset": old_ref, "new_asset": asset_id,
            "new_format": element.get("format"), "old_asset_still_used": still_used,
            "media": {"start": element.get("start"), "duration": element.get("duration"),
                      "has_audio": element.get("hasAudio")}}


def _sequence_format(root: ET.Element) -> Optional[str]:
    sequence = root.find(".//project/sequence")
    return sequence.get("format") if sequence is not None else None


MARKER_TAGS = ("marker", "chapter-marker")


def edit_markers(root: ET.Element, edits: List[dict]) -> List[dict]:
    """Rename, re-note or delete markers chosen by their exact text.

    Each edit: ``match`` (the marker's current value, exact), optional
    ``clip_path`` to look only inside that clip, then ``value`` and/or
    ``note`` to change, or ``delete: true``. A match must find exactly one
    marker unless ``all: true``. Every edit is resolved before any is applied.
    """
    found, parents = paths(root)
    project = root.find(".//project")
    scope_all = list(project.iter()) if project is not None else list(root.iter())
    plan = []
    for n, edit in enumerate(edits, 1):
        if not isinstance(edit, dict) or not isinstance(edit.get("match"), str) or not edit["match"]:
            raise ValueError(f"edit {n}: match must be the marker's exact current text")
        unknown = set(edit) - {"match", "clip_path", "value", "note", "delete", "all"}
        if unknown:
            raise ValueError(f"edit {n}: unknown {noun(len(unknown), 'field')} {', '.join(sorted(unknown))}")
        if edit.get("delete") and ("value" in edit or "note" in edit):
            raise ValueError(f"edit {n}: delete cannot also change value or note")
        if not edit.get("delete") and "value" not in edit and "note" not in edit:
            raise ValueError(f"edit {n}: give value, note or delete")
        if "value" in edit and (not isinstance(edit["value"], str) or not edit["value"].strip()):
            raise ValueError(f"edit {n}: value must be nonempty text")
        scope = scope_all
        if edit.get("clip_path"):
            clip = found.get(edit["clip_path"])
            if clip is None:
                raise ValueError(f"edit {n}: no element at {edit['clip_path']}")
            scope = list(clip)
        hits = [m for m in scope if m.tag in MARKER_TAGS and m.get("value") == edit["match"]]
        if not hits:
            raise ValueError(f"edit {n}: no marker reads {edit['match']!r}")
        if len(hits) > 1 and not edit.get("all"):
            raise ValueError(f"edit {n}: {plural(len(hits), 'marker')} read {edit['match']!r}; pass all: true or a clip_path")
        plan.append((edit, hits))
    report = []
    for edit, hits in plan:
        for marker in hits:
            parent = parents[marker]
            if edit.get("delete"):
                parent.remove(marker)
            else:
                if "value" in edit:
                    marker.set("value", edit["value"])
                if "note" in edit:
                    if edit["note"]:
                        marker.set("note", edit["note"])
                    else:
                        marker.attrib.pop("note", None)
        report.append({"match": edit["match"], "markers": len(hits),
                        "action": "deleted" if edit.get("delete") else "changed"})
    return report


_VIDEO_FILTERS = ("filter-video", "filter-video-mask")
# Children allowed AFTER the video filters, per clip kind (Apple DTD 1.10-1.14).
_AFTER_VIDEO_FILTERS = ("filter-audio", "metadata")
_FILTER_CLIPS = ("asset-clip", "clip", "ref-clip", "sync-clip", "mc-clip", "video")


def copy_filters(root: ET.Element, from_clip_path: str, to_clip_paths: List[str],
                 names: Optional[List[str]] = None, replace: bool = True) -> List[dict]:
    """Copy video effects Final Cut wrote on one clip onto other clips.

    Effects such as Custom LUT keep their settings in opaque, Final Cut-encoded
    params (the chosen LUT file is a Motion-encoded reference): writing one by
    hand imports as "Missing Custom LUT". Copying the element Final Cut wrote is
    exact. *names* picks effects by their name attribute (default: every video
    effect on the source). With *replace*, a target's existing effect with the
    same effect ref is replaced instead of stacked.
    """
    found, _ = paths(root)
    source = found.get(from_clip_path)
    if source is None or source.tag not in _FILTER_CLIPS:
        raise ValueError(f"No clip at from_clip_path {from_clip_path}")
    filters = [f for f in source if f.tag in _VIDEO_FILTERS and (names is None or f.get("name") in names)]
    if not filters:
        raise ValueError(f"{from_clip_path} has no video effect" + (f" named {', '.join(names)}" if names else ""))
    if names:
        missing = set(names) - {f.get("name") for f in filters}
        if missing:
            raise ValueError(f"{from_clip_path} has no video effect named {', '.join(sorted(missing))}")
    if len(set(to_clip_paths)) != len(to_clip_paths):
        raise ValueError("to_clip_paths lists the same clip twice")
    targets = []
    for p in to_clip_paths:
        clip = found.get(p)
        if clip is None or clip.tag not in _FILTER_CLIPS:
            raise ValueError(f"No clip at {p}")
        if clip is source:
            raise ValueError(f"{p} is the source clip")
        targets.append((p, clip))
    import copy
    report = []
    for p, clip in targets:
        refs = {f.get("ref") for f in filters}
        if replace:
            for old in [c for c in clip if c.tag in _VIDEO_FILTERS and c.get("ref") in refs]:
                clip.remove(old)
        index = len(clip)
        for i, child in enumerate(clip):
            if child.tag in _AFTER_VIDEO_FILTERS:
                index = i
                break
        for f in filters:
            twin = copy.deepcopy(f)
            twin.tail = None
            clip.insert(index, twin)
            index += 1
        report.append({"clip_path": p, "name": clip.get("name"), "effects": [f.get("name") for f in filters]})
    return report


def set_custom_lut(root: ET.Element, clip_paths: List[str], reference: str,
                   input_space: str = "Rec. 709", output_space: str = "Rec. 709",
                   mix: Optional[float] = None) -> List[dict]:
    """Put Final Cut's Custom LUT effect on each clip, pointing at *reference* ("<md5>:<name>").

    An existing Custom LUT on a clip is replaced, never stacked.
    """
    from . import custom_lut as cl
    for label, space in (("input", input_space), ("output", output_space)):
        if space not in cl.COLOR_SPACES:
            raise ValueError(f"{label} color space must be one of {', '.join(cl.COLOR_SPACES)}")
    if mix is not None and (isinstance(mix, bool) or not isinstance(mix, (int, float)) or not 0 <= mix <= 1):
        raise ValueError("mix must be between 0 and 1")
    if len(set(clip_paths)) != len(clip_paths):
        raise ValueError("clip_paths lists the same clip twice")
    found, _ = paths(root)
    targets = []
    for p in clip_paths:
        clip = found.get(p)
        if clip is None or clip.tag not in _FILTER_CLIPS:
            raise ValueError(f"No clip at {p}")
        targets.append((p, clip))
    resources = root.find("resources")
    effect = next((e for e in resources.findall("effect") if e.get("uid") == cl.EFFECT_UID), None)
    if effect is None:
        taken = {e.get("id") for e in root.iter() if e.get("id")}
        n = 1
        while f"r_lut{n}" in taken:
            n += 1
        effect = ET.Element("effect", {"id": f"r_lut{n}", "name": cl.EFFECT_NAME, "uid": cl.EFFECT_UID})
        first_media = next((i for i, c in enumerate(resources) if c.tag in ("asset", "media")), len(resources))
        resources.insert(first_media, effect)
    ref = effect.get("id")
    value = cl.lut_param_value(reference)
    config = cl.effect_config()
    report = []
    for p, clip in targets:
        for old in [c for c in clip if c.tag == "filter-video" and c.get("ref") == ref]:
            clip.remove(old)
        lut = ET.Element("filter-video", {"ref": ref, "name": cl.EFFECT_NAME})
        ET.SubElement(lut, "data", {"key": "effectConfig"}).text = config
        ET.SubElement(lut, "param", {"name": "LUT", "key": "3", "value": value})
        ET.SubElement(lut, "param", {"name": "Input", "key": "100/101", "value": cl.COLOR_SPACES[input_space]})
        ET.SubElement(lut, "param", {"name": "Output", "key": "100/102", "value": cl.COLOR_SPACES[output_space]})
        if mix is not None:
            ET.SubElement(lut, "param", {"name": "Mix", "key": "99990", "value": f"{mix:g}"})
        index = len(clip)
        for i, child in enumerate(clip):
            if child.tag in _AFTER_VIDEO_FILTERS:
                index = i
                break
        clip.insert(index, lut)
        report.append({"clip_path": p, "name": clip.get("name")})
    return report


def set_project_name(root: ET.Element, name: str, new_uid: bool = True, project: Optional[str] = None) -> dict:
    """Rename a project, and by default give it a fresh uid.

    Final Cut matches an imported project to the library's by uid: an edited export that keeps the old name and
    uid imports looking like the old version. *project* picks one by its current name when the file holds several.
    """
    import uuid
    if not isinstance(name, str) or not name.strip() or any(c in name for c in "/:\x00"):
        raise ValueError("name must be a nonempty project name without / or :")
    projects = [p for p in root.iter("project") if project is None or p.get("name") == project]
    if len(projects) != 1:
        raise ValueError(f"Found {plural(len(projects), 'project')}{' named ' + repr(project) if project else ''}; pass project to pick one")
    target = projects[0]
    before = {"name": target.get("name"), "uid": target.get("uid")}
    target.set("name", name.strip())
    if new_uid:
        target.set("uid", str(uuid.uuid4()).upper())
    return {"previous": before, "name": target.get("name"), "uid": target.get("uid")}


def _split_duration(clip: ET.Element, assets: dict, label: str) -> Fraction:
    try:
        if clip.get("duration"):
            return _t(clip.get("duration"))
        asset = assets.get(clip.get("ref")) if clip.tag == "asset-clip" else None
        if asset is not None and asset.get("duration"):
            # Implicit: what is left of the media after the clip's own in-point.
            used = _t(clip.get("start")) - _t(asset.get("start")) if clip.get("start") else Fraction(0)
            return _t(asset.get("duration")) - used
    except (ValueError, ZeroDivisionError) as exc:
        raise ValueError(f"Cannot determine {label} duration: {exc}") from exc
    raise ValueError(f"Cannot determine {label} duration")


def set_split_edit(root: ET.Element, clip_path: str, audio_lead: int = 0, audio_lag: int = 0) -> dict:
    """Make a split edit on a primary-storyline clip: its audio starts *audio_lead* frames before its picture
    (a J-cut, the next scene heard first) and/or runs *audio_lag* frames past it (an L-cut).

    Written the way Final Cut exports a split edit: ``audioStart`` and ``audioDuration`` on the clip, in its
    local time, overlapping the neighbouring clip's audio. Pass 0 and 0 to remove a split. The picture cut, the
    clip's length and every other clip stay where they are. Refused when the source has no media there (handle),
    when the overlap would run past the neighbouring clip, and on retimed clips (local time is not source time).
    """
    from .rational import format_exact_seconds
    for name, value in (("audio_lead", audio_lead), ("audio_lag", audio_lag)):
        if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= 300:
            raise ValueError(f"{name} must be a whole number of frames, 0..300")
    _, parents = paths(root)
    clip = resolve(root, clip_path, tags=("asset-clip",))
    spine = parents.get(clip)
    sequence = parents.get(spine) if spine is not None else None
    if spine is None or spine.tag != "spine" or sequence is None or sequence.tag != "sequence" or clip.get("lane"):
        raise ValueError(f"{clip_path} is not on a sequence's primary storyline")
    if clip.find("timeMap") is not None:
        raise ValueError(f"{clip_path} is retimed; a split edit on a retimed clip is not supported")
    assets = _assets(root)
    asset = assets.get(clip.get("ref"))
    if asset is None or asset.get("hasAudio") != "1" or clip.get("srcEnable") == "video":
        raise ValueError(f"{clip_path} has no audio to split")
    formats = {f.get("id"): f for f in root.iter("format")}
    fmt = formats.get(sequence.get("format"))
    if fmt is None or not fmt.get("frameDuration"):
        raise ValueError("The sequence's frameDuration is required")
    frame = _t(fmt.get("frameDuration"))
    start = _t(clip.get("start", asset.get("start")))
    lead, lag = audio_lead * frame, audio_lag * frame
    media_start = _t(asset.get("start"))
    before = {"audioStart": clip.get("audioStart"), "audioDuration": clip.get("audioDuration")}
    if lead or lag:
        duration = _split_duration(clip, assets, "target clip")
        media_end = media_start + _t(asset.get("duration")) if asset.get("duration") else None
        if start - lead < media_start:
            raise ValueError(f"Only {float(start - media_start):.3f}s of media before the in-point; "
                             f"a {audio_lead}-frame lead needs {float(lead):.3f}s")
        if media_end is not None and start + duration + lag > media_end:
            raise ValueError(f"Only {float(media_end - start - duration):.3f}s of media after the out-point; "
                             f"a {audio_lag}-frame lag needs {float(lag):.3f}s")
        # A neighbouring audition is as long as its active take, its first child.
        siblings = [c[0] if c.tag == "audition" and len(c) else c
                    for c in spine if c.tag != "transition" and c.get("lane") is None]
        i = siblings.index(clip)
        if lead and (i == 0 or lead >= _split_duration(siblings[i - 1], assets, "preceding clip")):
            raise ValueError("The lead would run past the start of the clip before it")
        if lag and (i + 1 >= len(siblings) or lag >= _split_duration(siblings[i + 1], assets, "following clip")):
            raise ValueError("The lag would run past the end of the clip after it")
        clip.set("audioStart", format_exact_seconds(start - lead))
        clip.set("audioDuration", format_exact_seconds(duration + lead + lag))
    else:
        clip.attrib.pop("audioStart", None)
        clip.attrib.pop("audioDuration", None)
    return {"clip_path": clip_path, "name": clip.get("name"), "audio_lead_frames": audio_lead, "audio_lag_frames": audio_lag,
            "audioStart": clip.get("audioStart"), "audioDuration": clip.get("audioDuration"), "previous": before}
