"""edit.set_audio_enhancements and edit.replace_media: clip_path-addressed writes.

Both publish like the keyframe actions: one save to a staging folder, Apple
DTD validation when Final Cut's DTDs are installed, then an exclusive publish
to a new path under the input's folder.
"""

from __future__ import annotations

import json
from types import SimpleNamespace

from mcp.types import Tool

from fcpxml import clip_edits
from fcpxml.words import noun
from tools import _common
from tools import keyframes as _kf

MAX_CLIPS = 500
_FILE = {"type": "string", "description": "Input FCPXML or .fcpxmld bundle."}
_OUTPUT = {"type": "string",
           "description": "New output under the source directory; existing paths are refused. Defaults to a numbered sibling."}
_CLIP_PATH = {"type": "string",
              "description": "Exact clip_path from inspect.list_keyframes (unique even when clip names repeat)."}
_FRACTION = {"type": ["number", "null"], "minimum": 0, "maximum": 1}

ACTION_SCHEMAS = {
    "set_audio_enhancements": {
        "type": "object", "additionalProperties": False,
        "required": ["filepath", "clip_paths"],
        "properties": {
            "filepath": _FILE,
            "clip_paths": {"type": "array", "minItems": 1, "maxItems": MAX_CLIPS, "items": _CLIP_PATH,
                           "description": "asset-clip or clip paths to change; all are checked before any is written."},
            "voice_isolation": {**_FRACTION, "description": "Voice Isolation amount, 0..1 (0.35 = 35%). null removes it."},
            "loudness": {"type": ["object", "null"], "additionalProperties": False,
                         "required": ["amount", "uniformity"],
                         "properties": {"amount": {"type": "number", "minimum": 0, "maximum": 1},
                                        "uniformity": {"type": "number", "minimum": 0, "maximum": 1}},
                         "description": "Loudness enhancement, each 0..1. null removes it."},
            "noise_reduction": {**_FRACTION, "description": "Noise Removal amount, 0..1. null removes it."},
            "hum_reduction": {"type": ["integer", "null"], "enum": [50, 60, None],
                              "description": "Hum Removal at 50 or 60 Hz. null removes it."},
            "eq": {"type": ["string", "null"], "enum": [*clip_edits.EQ_MODES, None],
                   "description": "Equalization preset, e.g. voice_enhance. null removes it."},
            "output_path": _OUTPUT,
        },
    },
    "edit_markers": {
        "type": "object", "additionalProperties": False,
        "required": ["filepath", "edits"],
        "properties": {
            "filepath": _FILE,
            "edits": {"type": "array", "minItems": 1, "maxItems": 500, "items": {
                "type": "object", "additionalProperties": False, "required": ["match"],
                "properties": {
                    "match": {"type": "string", "description": "The marker's exact current text."},
                    "clip_path": {**_CLIP_PATH, "description": "Only look at markers on this clip."},
                    "value": {"type": "string", "description": "New marker text."},
                    "note": {"type": "string", "description": "New note; empty string removes it."},
                    "delete": {"type": "boolean", "description": "Delete the marker instead."},
                    "all": {"type": "boolean", "description": "Apply to every marker with this text (else exactly one must match)."},
                }}},
            "output_path": _OUTPUT,
        },
    },
    "copy_filters": {
        "type": "object", "additionalProperties": False,
        "required": ["filepath", "from_clip_path", "to_clip_paths"],
        "properties": {
            "filepath": _FILE,
            "from_clip_path": {**_CLIP_PATH, "description": "The clip whose video effects Final Cut wrote (e.g. a Custom LUT applied in Final Cut)."},
            "to_clip_paths": {"type": "array", "minItems": 1, "maxItems": MAX_CLIPS, "items": _CLIP_PATH},
            "names": {"type": "array", "minItems": 1, "items": {"type": "string"},
                      "description": "Effect names to copy, e.g. [\"Custom LUT\"]. Default: every video effect on the source."},
            "replace": {"type": "boolean", "default": True,
                        "description": "Replace a target's existing effect of the same kind instead of stacking a second."},
            "output_path": _OUTPUT,
        },
    },
    "set_custom_lut": {
        "type": "object", "additionalProperties": False,
        "required": ["filepath", "clip_paths", "lut_path"],
        "properties": {
            "filepath": _FILE,
            "clip_paths": {"type": "array", "minItems": 1, "maxItems": MAX_CLIPS, "items": _CLIP_PATH},
            "lut_path": {"type": "string", "description": "The .cube file."},
            "lut_id": {"type": "string", "pattern": "^[0-9a-f]{32}$",
                       "description": "Final Cut's id for this LUT, read from an export. Default: the id Final Cut already wrote for a LUT of this name in the timeline, else a placeholder (shows Offline until chosen once)."},
            "name": {"type": "string", "description": "Name shown in Final Cut (default: the file name)."},
            "input_space": {"type": "string", "enum": ["Rec. 709"], "default": "Rec. 709"},
            "output_space": {"type": "string", "enum": ["Rec. 709"], "default": "Rec. 709"},
            "mix": {"type": "number", "minimum": 0, "maximum": 1, "description": "Effect mix, 0..1 (default: Final Cut's, full)."},
            "output_path": _OUTPUT,
        },
    },
    "set_project_name": {
        "type": "object", "additionalProperties": False,
        "required": ["filepath", "name"],
        "properties": {
            "filepath": _FILE,
            "name": {"type": "string"},
            "new_uid": {"type": "boolean", "default": True},
            "project": {"type": "string"},
            "output_path": _OUTPUT,
        },
    },
    "set_split_edit": {
        "type": "object", "additionalProperties": False,
        "required": ["filepath", "clip_path"],
        "properties": {
            "filepath": _FILE,
            "clip_path": _CLIP_PATH,
            "audio_lead": {"type": "integer", "minimum": 0, "maximum": 300, "default": 0,
                           "description": "J-cut: frames the audio starts early."},
            "audio_lag": {"type": "integer", "minimum": 0, "maximum": 300, "default": 0,
                          "description": "L-cut: frames the audio runs late. 0 and 0 removes a split."},
            "output_path": _OUTPUT,
        },
    },
    "replace_media": {
        "type": "object", "additionalProperties": False,
        "required": ["filepath", "clip_path", "src"],
        "properties": {
            "filepath": _FILE,
            "clip_path": _CLIP_PATH,
            "src": {"type": "string", "description": "The new media file. It gets its own asset and probed format."},
            "output_path": _OUTPUT,
        },
    },
}
_DESCRIPTIONS = {
    "set_audio_enhancements": (
        "Set Final Cut's audio enhancements (Voice Isolation, Loudness, Noise Removal, Hum Removal, EQ preset) "
        "on clips chosen by clip_path, written as <audio-channel-source> children the way Final Cut exports them. "
        "Omit a key to leave it, pass null to remove it. Writes a new file after available Apple DTD validation."
    ),
    "edit_markers": (
        "Rename, re-note or delete existing markers and chapter markers, chosen by their exact text "
        "(optionally only on one clip_path). Each edit must match exactly one marker unless all is true; "
        "all edits are checked before any is applied. Writes a new file after available Apple DTD validation."
    ),
    "copy_filters": (
        "Copy the video effects Final Cut wrote on one clip onto other clips, exactly as written: the way to "
        "spread an effect whose settings Final Cut encodes (a Custom LUT's file reference) across a timeline. "
        "Writes a new file after available Apple DTD validation."
    ),
    "set_custom_lut": (
        "Put Final Cut's built-in Custom LUT effect on clips by clip_path, encoded the way Final Cut writes it. "
        "Final Cut resolves a LUT by its own id (not the file's MD5): the id it already wrote for a LUT of this name "
        "in the timeline is reused, or pass lut_id. A LUT Final Cut never loaded gets a placeholder and shows Offline "
        "until chosen once; export and run again. Replaces an existing Custom LUT. "
        "Writes a new file after available Apple DTD validation."
    ),
    "set_project_name": (
        "Rename the project and, by default, give it a fresh uid: Final Cut matches an imported project by uid, so an "
        "edited export that keeps the old name and uid looks like the old version. project picks one by current name. "
        "Writes a new file after available Apple DTD validation."
    ),
    "set_split_edit": (
        "Split edit on a primary-storyline clip: its audio leads its picture (J-cut) and/or trails it (L-cut) by "
        "whole frames, written as Final Cut's audioStart/audioDuration. Cuts and lengths stay put; needs source "
        "handles and refuses retimed clips. Writes a new file after available Apple DTD validation."
    ),
    "replace_media": (
        "Point one asset-clip at a new media file while keeping its place, length, in-point, speed, volume, fades, "
        "markers and connected clips. The file gets a new asset with its own probed format, so a 4K render replacing "
        "a 1080p one is 4K to Final Cut (relink_media keeps the old asset, and Final Cut keeps the old file). "
        "Refuses a file shorter than what the clip reads. Writes a new file after available Apple DTD validation."
    ),
}


def tool_schemas() -> list[Tool]:
    return [Tool(name=name, description=_DESCRIPTIONS[name], inputSchema=schema)
            for name, schema in ACTION_SCHEMAS.items()]


def group_schema_extensions(actions: list[str]) -> dict:
    """Nothing: the advertised schema has a budget that only moves down
    (tests/test_schema_budget.py). The group lists these actions by name;
    their arguments are checked on call and spelled out in the flat schemas."""
    return {}


def _full_group_schema_extensions(actions: list[str]) -> dict:
    clauses = [{
        "if": {"properties": {"action": {"const": action}}, "required": ["action"]},
        "then": {"properties": {"args": schema}, "required": ["args"]},
    } for action, schema in ACTION_SCHEMAS.items() if action in actions]
    return {"allOf": clauses} if clauses else {}


def _check(arguments: dict, action: str) -> None:
    schema = ACTION_SCHEMAS[action]
    if not isinstance(arguments, dict):
        raise ValueError("Arguments must be an object")
    unknown = set(arguments) - set(schema["properties"])
    if unknown:
        raise ValueError(f"Unknown {noun(len(unknown), 'argument')}: {', '.join(sorted(unknown))}")
    for key in schema["required"]:
        if key not in arguments:
            raise KeyError(key)


async def _write(arguments: dict, action: str, suffix: str, work) -> list:
    _check(arguments, action)
    filepath, editor = _kf._editor({"filepath": arguments["filepath"]})
    result = work(editor.modifier)
    output = _kf._output_path(filepath, arguments.get("output_path"), suffix=suffix)
    validation = _kf._publish(SimpleNamespace(modifier=editor.modifier), filepath, output)
    return _common.text_result(json.dumps({"output_path": str(output), "result": result, "validation": validation},
                                          ensure_ascii=False, allow_nan=False))


async def handle_set_audio_enhancements(arguments: dict) -> list:
    spec = {k: arguments[k] for k in ("voice_isolation", "loudness", "noise_reduction", "hum_reduction", "eq")
            if k in arguments}
    paths = arguments.get("clip_paths")
    if not isinstance(paths, list) or not 1 <= len(paths) <= MAX_CLIPS or not all(isinstance(p, str) for p in paths):
        raise ValueError(f"clip_paths must list 1..{MAX_CLIPS} clip_path strings")
    return await _write(arguments, "set_audio_enhancements", "_audio",
                        lambda modifier: clip_edits.set_audio_enhancements(modifier.root, paths, spec))


async def handle_replace_media(arguments: dict) -> list:
    src = arguments.get("src")
    if not isinstance(src, str) or not src or "\x00" in src:
        raise ValueError("src must be a nonempty path without null bytes")
    # Same sandbox as every read: media outside FCP_PROJECTS_DIRS is refused when it is set.
    _common.tools.server_module()._enforce_read_roots(src, "Media path")
    return await _write(arguments, "replace_media", "_replaced",
                        lambda modifier: clip_edits.replace_media(modifier, arguments["clip_path"], arguments["src"]))


async def handle_edit_markers(arguments: dict) -> list:
    edits = arguments.get("edits")
    if not isinstance(edits, list) or not 1 <= len(edits) <= 500:
        raise ValueError("edits must list 1..500 marker edits")
    return await _write(arguments, "edit_markers", "_markers",
                        lambda modifier: clip_edits.edit_markers(modifier.root, edits))


async def handle_copy_filters(arguments: dict) -> list:
    targets = arguments.get("to_clip_paths")
    if not isinstance(targets, list) or not 1 <= len(targets) <= MAX_CLIPS or not all(isinstance(p, str) for p in targets):
        raise ValueError(f"to_clip_paths must list 1..{MAX_CLIPS} clip_path strings")
    return await _write(arguments, "copy_filters", "_effects",
                        lambda modifier: clip_edits.copy_filters(modifier.root, arguments["from_clip_path"], targets,
                                                                 arguments.get("names"), arguments.get("replace", True)))


async def handle_set_custom_lut(arguments: dict) -> list:
    from fcpxml import custom_lut
    targets = arguments.get("clip_paths")
    if not isinstance(targets, list) or not 1 <= len(targets) <= MAX_CLIPS or not all(isinstance(p, str) for p in targets):
        raise ValueError(f"clip_paths must list 1..{MAX_CLIPS} clip_path strings")
    lut = arguments.get("lut_path")
    if not isinstance(lut, str) or not lut or "\x00" in lut:
        raise ValueError("lut_path must be a nonempty path without null bytes")
    _common.tools.server_module()._enforce_read_roots(lut, "LUT path")
    placeholder = custom_lut.lut_reference(lut, arguments.get("name"))
    md5, _, name = placeholder.partition(":")
    srv = _common.tools.server_module()
    known = custom_lut.known_lut_ids(srv.FCPXMLModifier(srv._validate_filepath(arguments["filepath"], (".fcpxml", ".fcpxmld"))).root)
    lut_id = arguments.get("lut_id") or known.get(name) or md5
    source = "given" if arguments.get("lut_id") else "final_cut" if known.get(name) and known[name] != md5 else "placeholder"
    reference = f"{lut_id}:{name}"
    result = await _write(arguments, "set_custom_lut", "_lut", lambda modifier: {
        "lut": reference,
        "clips": clip_edits.set_custom_lut(modifier.root, targets, reference, arguments.get("input_space", "Rec. 709"),
                                           arguments.get("output_space", "Rec. 709"), arguments.get("mix")),
        "id_source": source,
        "note": ("Final Cut's own id for this LUT: it resolves on import." if source != "placeholder" else
                 "Placeholder id: Final Cut shows this LUT Offline. Choose the .cube once in any clip's Custom LUT, "
                 "export, and run set_custom_lut again on that export to give every clip Final Cut's id.")})
    return result


async def handle_set_project_name(arguments: dict) -> list:
    return await _write(arguments, "set_project_name", "_named",
                        lambda modifier: clip_edits.set_project_name(modifier.root, arguments["name"],
                                                                     arguments.get("new_uid", True), arguments.get("project")))


async def handle_set_split_edit(arguments: dict) -> list:
    return await _write(arguments, "set_split_edit", "_split",
                        lambda modifier: clip_edits.set_split_edit(modifier.root, arguments["clip_path"],
                                                                   arguments.get("audio_lead", 0), arguments.get("audio_lag", 0)))
