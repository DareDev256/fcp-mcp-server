# Tool reference

The 15 groups, the operations each one dispatches to, the prompts that ship with the server, generative fill, MCP tasks and skills, timestamp parsing and the environment variables. This page was moved out of the README in 0.40.0 without cuts. Back to the [README](../README.md).

Contents: [Groups](#tools), [All operations](#all-124-operations), [Built-in prompts](#pre-built-prompts), [Prompt cookbook](#prompt-cookbook), [An example health check](#an-example-health-check), [Generative fill](#generative-fill--quote-then-confirm-then-insert-v0260), [Tasks, questions and skills](#tasks-questions-and-skills-over-mcp-v0360), [Claude Code skill](#claude-code-skill), [Timestamp parsing](#timestamp-parsing--how-import-tools-place-markers), [Environment variables](#environment-variables).

## Tools

As of v0.19.0, the MCP tool list Claude sees by default is **15 grouped
verbs**, not 124 flat tool names:

| Group | Covers |
|-------|--------|
| `inspect` | Read-only understanding — stats, clips, markers, keywords, EDL/CSV, pacing, keyframes |
| `diagnose` | Finding problems — flash frames, gaps, duplicates, health score |
| `edit` | Changing clips — markers, trim, reorder, transitions, speed, split, silence removal, keyframes |
| `mark` | Markers and chapters — batch add, SRT/VTT import, beat import |
| `generate` | Building new structure — rough cuts, montages, A/B roll, templates |
| `transcript` | Local Whisper transcription and transcript-driven cuts; `transcript_pack` puts the whole shoot on one page; `backend: elevenlabs` opts into speaker labels and audio events (audio leaves the machine) |
| `deliver` | Getting the timeline out — NLE export, reformat, relink, push-to-FCP |
| `preview` | **Seeing** the edit — a 720p proxy (timecode and names burned in on request), a labelled contact sheet of every clip, a filmstrip+waveform check read from the SOURCE MEDIA, and `look`: the source frames either side of every cut (or only the cuts that changed), for the agent to check its own cuts; every picture comes back inline |
| `watch` | Closing the round-trip — notice the operator's Cmd-E export and diff it against the last one |
| `index` | The analysis cache — status with its age, warm every source in a timeline, clear. Nothing depends on it; `FCP_MCP_INDEX=off` and every tool still answers, only slower |
| `scenes` | Shot boundaries from the pixels — list cuts per clip in source and timeline time, drop a marker on each, or split the clips there. PySceneDetect when installed, ffmpeg otherwise |
| `organize` | Library housekeeping — bulk keywords, ratings and roles over a clip selection; `organize_auto` proposes keywords from captions and transcripts; `history` reads the operation ledger and `undo` moves the last outputs aside (never deletes) |
| `find` | "Find the shot where…" — a router over transcript words, metadata and offline vision captions that names the tier on every hit; `find_index` warms every source; `find_to_timeline` assembles the hits into a selects reel; `find_footage` lists a drive's video and photos by shoot day, read only, never a private folder |
| `view` | **See the cut inline** — `view_timeline` returns the timeline as an exact rational-time payload that MCP Apps hosts render as an interactive timeline (`ui://fcp/timeline`); `view_clip` is the inspect button. Read-only |
| `gen` | **Generative fill behind a money gate** — `gen_quote` prices a job (fal Kling/Wan, Gemini Omni Flash; Runway/Luma honest stubs); `gen_fill_gap` / `gen_broll` / `gen_extend_clip` refuse without `quote_id` + `confirm=true`, a key, and a price under `FCP_MCP_GEN_MAX_USD`; the result is ffprobed, attached as a `generated` lane clip with a marker, DTD-checked and journaled |

Each call has the same shape: `{"action": "trim_clip", "args": {...}}`. The
`action` is one of the 124 operation names below; `args` is whatever that
tool always took. The group dispatches straight into the same handler — the
behavior is identical, only the schema Claude sees up front is smaller. An
unknown or cross-group action returns an error listing the valid actions for
that group, so a wrong guess is recoverable in one turn.

**Grouping is what's advertised, not what's callable.** `call_tool` resolves
every one of the 124 operation names from a handler registry that doesn't care
what `list_tools` chose to show — an existing MCP config that calls `trim_clip`
directly keeps working with no changes. If you'd rather also see the flat tool
schemas (e.g. for debugging, or a client that doesn't like the grouped shape),
set:

```bash
FCP_MCP_LEGACY_TOOLS=1
```

This advertises the 78 flat schemas alongside the 15 groups — 93 tools in
total. The 33 operations that were born as group actions (`preview`, `watch`,
`index`, `scenes`, `organize`, `find`, plus `import_edl_json`) have no flat
schema and are reached through their group.
The flat tools will not be removed before a 1.0 release.

## All 124 Operations

The 124 operations below are what the 15 groups in [Tools](#tools) dispatch
to — every `action` value the groups accept. The 78 flat-schema operations are
still callable directly with `FCP_MCP_LEGACY_TOOLS=1`.

| Category | Tools | What It Does |
|----------|------:|--------------|
| **Analysis** | 11 | Stats, clips, markers, keywords, EDL/CSV, pacing |
| **Multi-Track** | 3 | Connected clips, compound clips, secondary lanes |
| **Roles** | 4 | List, assign, filter, export stems |
| **QC & Validation** | 4 | Flash frames, duplicates, gaps, health score |
| **Keyframes** | 5 | Read, set, delete and batch-edit intrinsic keys; author adaptive Bezier paths and easing; [usage and limits](keyframes.md) |
| **Speed Curves** | 3 | Inspect, set and reset variable speed; [usage and limits](retiming.md) |
| **Editing** | 9 | Markers, trim, reorder, transitions, speed, split |
| **Batch Fixes** | 3 | Auto-fix flash frames, rapid trim, fill gaps |
| **Comparison** | 2 | Diff two timelines — added/removed/moved/trimmed; what changed since the version you approved |
| **Reformat** | 1 | Aspect ratio conversion (9:16, 1:1, 4:5, custom) |
| **Silence** | 2 | Detect and remove silence candidates (XML heuristics) |
| **Media Intelligence** | 3 | Real silence detection + auto-removal (ffmpeg), musical beat detection (librosa) |
| **NLE Export** | 2 | DaVinci Resolve v1.9, FCP7 XMEML v5 |
| **Generation** | 4 | Rough cuts, montages, A/B roll, multicam interviews |
| **Beat Sync** | 2 | Import beat markers, snap cuts to beats |
| **Import** | 3 | SRT/VTT subtitles, YouTube chapters → markers; video-use `edl.json` → FCPXML |
| **Audio** | 1 | Add audio clips, music beds at any lane |
| **Clip edits** | 7 | Final Cut audio enhancements (Voice Isolation, Loudness, Noise/Hum Removal, EQ preset) by clip_path; replace a clip's media in place with a new asset and format; rename or delete markers; copy one clip's Final Cut-written effects onto others; put Final Cut's Custom LUT on clips from a .cube; rename the project with a fresh uid so Final Cut imports it as new; J/L split edits (audio leads or trails the picture by whole frames) |
| **Compound** | 2 | Create/flatten compound clips |
| **Templates** | 2 | Pre-built timeline structures (intro/outro, lower thirds, music video) |
| **Effects** | 1 | List FCP transition effects with UUIDs |
| **Media** | 1 | Bulk relink moved/renamed media (rewrite `media-rep` src paths) |
| **Transcript Intelligence** | 7 | Local Whisper transcription, transcript-driven cuts, filler-word and retake removal, the one-page transcript pack, captions from a transcript, captions to SRT |
| **Live (macOS)** | 2 | Push FCPXML into the running FCP (zero-click Apple-event import); list open libraries |
| **Preview** | 6 | Proxy render (burn-in, poster), labelled contact sheet, single frame, filmstrip+waveform check from the source media, text timeline, a per-cut filmstrip from the source media (`look`); pictures inline as image blocks |
| **Watch** | 6 | Fetch the open project, or a saved one, out of Final Cut Pro; start/status/stop an export watch folder; pull the latest export and diff it |
| **Index** | 3 | Analysis cache status (with age), build, clear |
| **Scenes** | 3 | Detect shot boundaries, mark them, split on them |
| **Organize** | 12 | Bulk keywords/ratings/roles, auto-proposed keywords, operation history, hash-checked undo; learn silence settings from a finished cut and keep them as named profiles; record an approval; one receipt page per run |
| **Find** | 4 | Shot search across transcript, metadata and vision tiers; warm the index; assemble a selects reel; list a drive's footage by shoot day (`find_footage`, read only) |
| **View** | 2 | The MCP Apps timeline payload (`view_timeline`) and the clip inspector (`view_clip`) |
| **Generative fill** | 4 | Quote a job, then fill a gap, add B-roll or extend a clip against a confirmed quote |
| | **124** | |

<details>
<summary><strong>Full tool reference (click to expand)</strong></summary>

#### Analysis — 11 tools
`list_projects` · `analyze_timeline` · `list_clips` · `list_library_clips` · `list_markers` · `find_short_cuts` · `find_long_clips` · `list_keywords` · `export_edl` · `export_csv` · `analyze_pacing`

#### Multi-Track — 3 tools
`list_connected_clips` · `add_connected_clip` · `list_compound_clips`

Clips disconnected from the storyline (Final Cut Pro 13) are marked in the list, and every edit leaves them at their
place in time.

#### Roles — 4 tools
`list_roles` · `assign_role` · `filter_by_role` · `export_role_stems`

#### QC & Validation — 4 tools
`detect_flash_frames` · `detect_duplicates` · `detect_gaps` · `validate_timeline`

#### Editing — 9 tools
`add_marker` · `batch_add_markers` · `insert_clip` · `trim_clip` · `reorder_clips` · `add_transition` · `change_speed` · `delete_clips` · `split_clip`

#### Batch Fixes — 3 tools
`fix_flash_frames` · `rapid_trim` · `fill_gaps`

#### Comparison · Reformat · Silence
`diff_timelines` · `changes_since` · `reformat_timeline` · `detect_silence_candidates` · `remove_silence_candidates`

#### NLE Export — 2 tools
`export_resolve_xml` (DaVinci Resolve FCPXML v1.9) · `export_fcp7_xml` (Premiere Pro / Resolve / Avid XMEML v5)

#### Generation — 4 tools
`auto_rough_cut` · `generate_montage` · `generate_ab_roll` · `multicam_interview` (cameras lined up by sound and cut to whoever is talking, as a real multicam; [how to use it](multicam.md))

#### Beat Sync — 2 tools
`import_beat_markers` · `snap_to_beats`

#### Import — 3 tools
`import_srt_markers` · `import_transcript_markers` (supports SMPTE `HH:MM:SS:FF` with frame-accurate placement) · `import_edl_json` (video-use `{sources, ranges, grade?}` → FCPXML; `ranges[].source` is a key into `sources`, not a path — *v0.17.0*; each source on its file's timecode clock — *v0.33.0*)

#### v0.6.0 — Audio, Compound, Templates, Effects — 6 tools
`list_effects` · `add_audio` · `create_compound_clip` · `flatten_compound_clip` · `list_templates` · `apply_template`

#### v0.8.0 — Media — 1 tool
`relink_media` (bulk-rewrite `asset`/`media-rep` src paths with `dry_run` preview — relink a moved drive without opening FCP)

#### v0.10–0.12 — Media Intelligence — 3 tools
`detect_media_silence` (analyzes each clip's real source audio with ffmpeg silencedetect and maps silence spans into timeline time) · `remove_media_silence` (cuts detected silence out of the timeline with ripple — clips split around silence, padding keeps edits breathing, non-destructive output) — both require ffmpeg, degrade gracefully without it · `detect_beats` (musical beat + tempo detection via librosa, writes a beats JSON that chains into `import_beat_markers` + `snap_to_beats`; needs the optional `[intelligence]` extra)

#### v0.13.0 / v0.18.0 — Transcript Intelligence — 7 tools
`transcribe_media` · `edit_by_transcript` · `remove_filler_words` · `transcript_pack` (v0.18.0 — one page of everything said; every one of the four takes `backend: "elevenlabs"` for speakers and audio events) · `transcript_to_captions` · `captions_to_srt` · `remove_retakes`

`remove_retakes` takes `filepath` and an optional `clip_name` on the primary storyline. It compares
cached word timestamps from `transcribe_media`, looking for similar runs of at least four words on
the same clip within `window_seconds` (30 by default). The preview gives the original timeline
timecodes for both takes. `apply: true` ripples the earlier takes out into a new FCPXML copy and
accepts `output_path`. Set `split` to `j` or `l` and `frames` to the audio overlap in whole frames
(six by default). Split edits require enough media and room at the new join. Run retake removal
before retiming a clip, splitting its audio, or attaching connected clips to it.

`transcript_to_captions` reads cached word timestamps from `transcribe_media` and writes captions
into a new FCPXML copy, attached to their clips on the primary storyline: at most two lines of 42
characters, one to six seconds each, breaking at sentence ends and pauses. `format` is `iTT`
(default) or `SRT`, `language` a tag such as `en` or `fr-CA`. Clips that are retimed, conformed to
another frame rate, without a cached transcript or too short for their speech are skipped and named
in the reply. A project that already has captions in that language is refused.
`captions_to_srt` writes a timeline's captions, these or Final Cut's own, as an `.srt` timed from
the start of the timeline. Pass `language`, `format` or both when the timeline holds more than one set.

#### v0.9.0 — Live Mode (macOS + Final Cut Pro) — 2 tools
`push_to_fcp` (zero-click FCPXML import into the running FCP via Apple event) · `list_fcp_libraries` (enumerate open libraries/events/projects)

#### v0.17.0 — Preview — 6 group actions
`preview_render` · `preview_sheet` · `preview_frame` · `preview_check` · `preview_timeline` · `look` (v0.40.0: one filmstrip per cut, `ends: <clip>` on the left and `starts: <clip>` on the right, frames read from the source media on the timeline's own frame grid; every cut, `cuts: [n]`, or the cuts whose join changed against `before`, an earlier file; frames of retimed, compound, multicam and synced clips are marked not exact in red)

Since v0.28.0 the proxy is exactly as long as the timeline, and every instant
of it is the timeline's own picture or a black substitute the report names.
A transition becomes an ffmpeg `xfade` (dissolve, dip to colour, wipe, slide)
drawn on the clips' handles the way Final Cut draws it, so it moves nothing;
gaps keep their time; stills loop; timecoded media is read on its own clock;
connected clips are placed by their resolved timeline position and drawn at
their conform, scale and position on a canvas of the sequence's shape. A clip
whose file has no picture where the timeline needs one is shown black or left
off its lane, by name, instead of failing the render. After rendering, the
artifact's own duration is read back against the timeline and each lane clip
is looked for in the frame (`Seen in the render` / `NOT drawn`), so "drawn"
is a measurement. Since v0.30.0 the proxy has sound too: every clip's audio is placed at its
timeline instant over a silent bed the timeline's length, crossfaded at
transitions, with `adjust-volume` applied, and the file's audio track is
checked like its picture. What the proxy cannot render is printed with it:
crop, corner pin, blend modes, effects, rotation, keyframed transforms,
titles, pan, EQ and audio effects. Since v0.32.0 the proxy is 1280x720 by
default and every preview picture is labelled and returned inline (see
[Proof you can read](PREVIEW.md#proof-you-can-read-v0320)).

#### Watch — 6 group actions
`fetch_open_project` · `fetch_project` · `watch_start` · `watch_status` · `watch_stop` · `watch_pull`

`fetch_open_project` takes `directory` and `project` (refuse unless this is the open one).
`fetch_project` takes `library`, `project`, `event` and `directory`; with one library open in Final Cut,
`library` can be left out. Without `directory` both save in `FCP_WATCH_DIR`, then `FCP_PROJECTS_DIR`,
then `~/Movies/Fetched from Final Cut`. See [how they work](HOW-IT-WORKS.md).

#### v0.18.0 — Index — 3 group actions
`index_status` · `index_build` · `index_clear`

#### v0.18.0 — Scenes — 3 group actions
`detect_scenes` · `scenes_to_markers` · `scenes_split`

#### v0.19.0 — Organize — 6 group actions
`organize_keywords` (add / remove / replace over a selection by glob name, keyword or role) · `organize_rate` (favorite / rejected / clear) · `organize_roles` · `organize_auto` (proposes keywords from cached captions and transcripts; never transcribes; `apply=true` writes) · `history` (the operation ledger as a table with ages) · `undo` (moves the last N recorded outputs to `<journal>/undone/` — never deletes, refuses on hash mismatch) · `approve` (records that the user approved a cut as it is now: path and sha256, no file changes) · `receipt` (one page about the last run: asked, done, changed, checks, undo; `write=true` saves it as HTML beside the project)

#### v0.19.0 — Find — 4 group actions
`find_shots` (tiered router — transcript, metadata, vision — with the tier and a `why` on every hit; at most 20 live captions per call) · `find_index` (warm transcripts, scenes and opt-in captions for every source, reporting each as done / skipped / unavailable) · `find_to_timeline` (assemble the hits into a `_found` selects reel under the diversity constraint) · `find_footage` (v0.40.0: a drive under /Volumes or a folder in your home folder, its video and photos by shoot day, newest first; read only; refuses private folders such as Library or .ssh; stops at `FCP_MAX_FOOTAGE_VISITS` names or 25 s and says so; files in iCloud are listed, not probed)

</details>

## Pre-Built Prompts

Select these from Claude's prompt menu (⌘/) — they chain multiple tools automatically.

| Prompt | What It Does | Grouped calls it drives |
|--------|-------------|-------------------------|
| **qc-check** | Full quality control — flash frames, gaps, duplicates, health score | `diagnose` → `validate_timeline`, `detect_flash_frames`, `detect_gaps`, `detect_duplicates`; then `edit` → `fix_flash_frames`, `fill_gaps` |
| **youtube-chapters** | Extract chapter markers formatted for YouTube descriptions | `inspect` → `list_markers`, `analyze_pacing` |
| **rough-cut** | Guided rough cut — shows clips, suggests structure, generates | `inspect` → `list_library_clips`, `list_keywords`; then `generate` → `auto_rough_cut` |
| **timeline-summary** | Quick overview — stats, pacing, keywords, markers, assessment | `inspect` → `analyze_timeline`, `analyze_pacing`, `list_keywords`, `list_markers` |
| **cleanup** | Find and auto-fix flash frames and gaps | `diagnose` → `validate_timeline`; then `edit` → `fix_flash_frames`, `fill_gaps` |

Every call takes the grouped form — the tool name is the group, and the
operation goes in `action`:

```json
{ "action": "validate_timeline", "args": { "filepath": "/path/to/project.fcpxml" } }
```

## Prompt Cookbook

Copy-paste these into Claude Desktop. Each one maps to a real tool chain under the hood.

**Analysis**
```
"Give me a full breakdown of ProjectX.fcpxml — clips, duration, frame rate, markers, everything"
"Show me pacing analysis for my timeline — where are the slow sections?"
"Export an EDL and CSV of all clips with timecodes"
```

**QC & Fixes**
```
"Run a health check on my timeline and fix anything under 2 frames"
"Find all gaps and flash frames, then auto-fix them"
"Are there any duplicate source clips I can consolidate?"
```

**Markers & Chapters**
```
"Add chapter markers from this transcript: [paste transcript]"
"Import markers from my-subtitles.srt onto the timeline"
"List all markers and export them as YouTube chapter timestamps"
```

**Generation**
```
"Build a 60-second rough cut from clips tagged 'Interview' — medium pacing"
"Generate a montage from all B-roll clips with accelerating pacing"
"Create an A/B roll: Interview_A as primary, B-roll cuts every 8 seconds"
```

**Cross-NLE & Reformat**
```
"Export this timeline for DaVinci Resolve"
"Convert to FCP7 XML so I can open it in Premiere"
"Reformat my 16:9 timeline to 9:16 for Instagram Reels"
```

### Under the Hood

When you say *"Run a health check on my wedding edit"*, Claude chains these tools:

```
analyze_timeline  →  stats, frame rate, resolution
detect_flash_frames  →  clips under threshold duration
detect_gaps  →  unintentional silence/black
detect_duplicates  →  repeated source media
validate_timeline  →  structural health score (0-100)
```

Each tool returns structured text that Claude synthesizes into the summary you see. No magic — just batch XML queries that would take 20 minutes by hand.

### Music videos and connected clips

A music video is usually built by laying an audio bed and hanging every visual
off it as a connected clip, so the spine holds one `<gap>` and the entire edit
lives on lanes. `snap_to_beats` and `detect_flash_frames` work on that shape:
snapping runs lane by lane, does not ripple the clips after the one it moves,
skips (and names) any move that would collide with a neighbour in the same
lane, and leaves the audio bed alone unless you pass `include_audio_lanes`.
On the primary storyline a cut is rolled: one clip gains the frames the other
gives up, picture and sound together, so the timeline keeps its length and a
split edit keeps its overlap. A cut without spare media, next to a transition,
or beside a retimed or rate-conformed clip is skipped and named.
It reports cuts considered, moved, already on a beat, out of reach, and
skipped — so "nothing moved" is something you are told rather than something
you discover in Final Cut.

`reorder_clips`, `rapid_trim`, `fix_flash_frames` and `fill_gaps` are still
primary-storyline only.

## An example health check

```
You:    "Run a health check on my wedding edit"

Claude: ✓ Analyzed WeddingFinal.fcpxml
        ├─ 247 clips · 42:18 total · 24fps · 1920×1080
        ├─ 3 flash frames detected (clips 44, 112, 198)
        ├─ 2 unintentional gaps at 12:04 and 31:47
        ├─ 14 duplicate source clips
        └─ Health score: 72/100

You:    "Fix the flash frames and gaps, then add chapter markers from
         this transcript"

Claude: ✓ Extended adjacent clips to cover 3 flash frames
        ✓ Filled 2 gaps by extending previous clips
        ✓ Added 18 chapter markers from transcript
        → Saved: WeddingFinal_modified.fcpxml
```

*Illustrative: this exchange was written to show how a request turns into tool calls. It is not a recorded run, and its file, clip counts and score are made up.*

Import the modified XML back into Final Cut Pro. Every change is non-destructive — your original file is never touched.

## Generative fill — quote, then confirm, then insert (v0.26.0)

The `gen` tool fills a gap, adds B-roll over a clip, or extends a clip past
its out point with generated video. **It spends money, so the order is
fixed and the gate is not optional:**

```json
gen {"action": "gen_quote", "args": {"provider": "fal", "seconds": 7, "prompt": "a street at dusk, handheld"}}
→ Quote 61585b429a17 — fal/kling-2.5, 10s billable for 7.00s requested
   Estimated: $0.70 (prices as of 2026-11-12, 0 days ago; read on the vendor's own page; third-party figures, NOT verified against an invoice)
   Cap: $5 per call (FCP_MCP_GEN_MAX_USD)

gen {"action": "gen_fill_gap", "args": {"filepath": "…/cut.fcpxml", "prompt": "a street at dusk, handheld",
                                         "seconds": 7, "quote_id": "61585b429a17", "confirm": true}}
```

Generation refuses — naming the fix each time — without `confirm=true`,
without a quote id, with a quote whose job changed (the quote is recomputed
from provider, model, billable seconds and prompt; a stale id cannot buy a
different job), without the provider's key in the environment, and above
the per-call cap `FCP_MCP_GEN_MAX_USD` (default `5`). Kling and Wan bill 5
or 10 seconds, so a 7-second gap is a 10-second job and the quote says 10;
Gemini Omni 1.2 Flash makes 3 to 15 second clips and is quoted as at least
one 10-second call (11 to 15 s quoted as 15). Prices are the upper end of
what each provider's own page said on `prices_as_of` (2026-11-12): every
quote names its source page, says how many days old the table is, and prints
UNVERIFIED for a figure no vendor page states. None is checked against an
invoice, and a test fails the daily CI run when the table is over 45 days
old.

Providers: `fal` (`kling-2.5` default, `wan-2.5`) and `gemini` (`omni-1.2-flash`)
generate; `runway` (Aleph 2.0) and `luma` (Ray Modify) are video-to-video and
quote but refuse as not implemented rather than pretend. Keys come from
`FAL_KEY`, `GEMINI_API_KEY`, `RUNWAY_API_KEY`, `LUMA_API_KEY` only, travel in
one auth header, are never written or logged, and every reply is redacted;
the transport refuses to send a key in a URL or body. What comes back is
ffprobed for its **real** duration and frame rate (the model never invents
an fps), saved under `generated/` beside the project through the sandboxed
output path so the journal records it, attached as a connected clip with
`videoRole="generated"` and a marker naming prompt and provider, snapped to
the sequence's frame grid, DTD-validated, and reported with the output
file's sha256. `gen_broll` and `gen_extend_clip` condition the generation on
a frame of the source clip when the media is present and say so when it is
not.

## Tasks, questions and skills over MCP (v0.36.0)

On the 2026-07-28 protocol (`mcp` 2.x; Claude Code 2.1.331 negotiates it with
this server over stdio) three things change for the person at the keyboard:

- **The server asks you, not the model.** Three gates used to refuse and name a
  flag the model could pass: shipping a deliver action with no matching
  `preview_render`, spending money on `gen`, and choosing which open library
  `push_to_fcp` imports into. With a client that supports MCP elicitation,
  each now puts the question to you in a dialog ("Ship it anyway?", "Spend about
  US$<the quoted price>?", "Which library?"). Your answer is what passes the gate,
  and a shipped-unreviewed file says it was your call. Without a dialog (an
  older client, `claude -p`) the old refusal stands, word for word.
- **Long work runs in the background.** `transcribe_media`, `index_build`,
  `find_index`, `find_shots`, `detect_scenes`, `scenes_split`, the media
  silence and beat scans, `preview_render`, `preview_check`,
  `export_role_stems` and the three `gen_*` generators run as MCP tasks when
  the client asks for them: Claude keeps working while a render runs, the
  progress each one reports becomes the task's status line, and a task that
  needs your answer waits for it without blocking the conversation.
- **The workflows ship with the server.** Six skills are served over MCP
  (the `io.modelcontextprotocol/skills` extension): `rough-cut`,
  `qc-and-deliver`, `push-to-final-cut`, `transcript-edit`,
  `generative-fill` and `organize-and-undo`. In Claude Code they appear as
  `/fcp:rough-cut` and so on, with no install step. Each lists its files with
  sha256 digests, and every action a skill names is checked against the live
  tool table by the test suite. Clients without the extension can read them as
  `skill://<name>/SKILL.md` resources; the server instructions name them.

Verified 2026-11-24 in an interactive Claude Code 2.1.331 session against this
build: the skills listed under `/fcpdev:`, the review dialog shipped and
refused on the person's answer, `preview_check` ran as a task, and a gated
`export_role_stems` task stopped for the question and resumed on the answer.
Not verified in Claude Desktop or VS Code, where Claude Code's own docs say
tasks are off unless enabled for the account and a task's question is not
shown.

## Claude Code skill

A `final-cut-pro` skill ships in `skill/`, wrapping this server with the
workflow order (`inspect` → `diagnose` → read `preview://` → `edit`) and the
FCPXML gotchas that don't fit in a tool description. Install it alongside the
MCP server:

```bash
git clone https://github.com/DareDev256/fcp-mcp-server
ln -s "$PWD/fcp-mcp-server/skill" ~/.claude/skills/final-cut-pro
```

## Timestamp Parsing — How Import Tools Place Markers

All subtitle and transcript import tools (`import_srt_markers`, `import_transcript_markers`) funnel through a single internal function: **`_parse_timestamp_parts()`** in `server.py`. Understanding it matters when timestamps don't land where you expect.

### Supported Formats

| Format | Example | Parts | Result |
|--------|---------|-------|--------|
| **Minutes:Seconds** | `1:30` | 2 | 90.0s |
| **H:MM:SS** | `1:05:30` | 3 | 3930.0s |
| **HH:MM:SS.ms** | `00:02:15.500` | 3 | 135.5s |
| **SMPTE** (HH:MM:SS:FF) | `01:00:10:12` | 4 | 3610.5s @ 24fps |

The SMPTE 4-part format converts the frame component to fractional seconds: `frames / frame_rate`. The default rate is **24fps** — pass `frame_rate=` to override for 25fps (PAL) or 30fps (NTSC) projects.

### The Import Pipeline

```
SRT / VTT / YouTube chapters / plain transcript
        │
        ▼
  parse_srt()  /  parse_vtt()  /  parse_transcript_timestamps()
        │                │                      │
        └────────────────┴──────────────────────┘
                         │
                    split on ':'
                         │
                         ▼
             _parse_timestamp_parts(parts, frame_rate=24.0)
                         │
                         ▼
                   total seconds (float)
                         │
                         ▼
               marker placed on timeline
```

### Edge Cases

- **Unrecognized part counts** (1 part, 5+ parts) return `None` — the marker is silently skipped, not placed incorrectly
- **Zero frame rate** — falls back to base seconds (frames ignored) rather than dividing by zero
- **Milliseconds** — only carried in 3-part format via `float()` on the seconds component (`"15.500"` → `15.5`)
- **Frame rounding** — SMPTE frames are divided exactly (`12/24 = 0.5`), not rounded to the nearest frame boundary. The resulting float is converted to FCPXML's rational `TimeValue` downstream, preserving precision

### Why This Matters

#### Learn from a finished cut
`learn_from_edit` · `save_edit_profile` · `list_edit_profiles` · `delete_edit_profile` (actions of `organize`)

`learn_from_edit` takes `rough` and `finished`, each a path or a list of the same length, and an optional
`transcript` (a `_transcript.json`) that names what was said in the source you took out. It compares the
two in source time, so blading or moving a clip is not a change, and reports pauses cut and put back, the
air kept on each side, source taken out and restored, what plays in a new order, and every clip it could
not read. When ten or more pause edits can be tested on the audio, it may propose `noise_db`, `min_silence`
and `padding` for the silence actions, scored on pauses that were not used to choose them. If the rough
was not cut with the default settings, pass the ones it was cut with, or their `profile`.

It saves nothing. `save_edit_profile` (`name`, any of the three settings, `note`, `replace`) writes a profile;
`detect_media_silence` and `remove_media_silence` use one only when the call passes `profile`, and the
reply lists each value and where it came from. `delete_edit_profile` moves the file aside.
`scripts/benchmark_learn_from_edit.py` measures all of this on simulated editors.

Before v0.6.20, the 4-part SMPTE parser silently dropped frames — `01:00:10:12` became `3610.0s` instead of `3610.5s`. At 24fps, that's up to **~0.96 seconds** of drift per marker. If you imported a subtitle file with SMPTE timecodes, every marker was slightly off. This was subtle enough to pass QC but visible when scrubbing.

## Environment Variables

| Variable | Required | Default | Description |
|----------|----------|---------|-------------|
| `FCP_PROJECTS_DIR` | No | `~/Movies` | Root directory for FCPXML discovery via `list_projects`. Confines **listing only** — it does not restrict which files you can open |
| `FCP_PROJECTS_DIRS` | No | unset | Sandbox roots, separated like `PATH` (`:` on macOS/Linux) — e.g. `~/Movies:/Volumes/Scratch/Projects`. This is the **only** variable that confines reads, and it is fully opt-in. Symlinked library media (Final Cut's default "leave files in place" import) stays readable |
| `FCP_MAX_DISCOVERY_FILES` | No | `10000` | Cap on files collected by one `list_projects` directory walk. The walk stops at the cap and the result says it is incomplete |
| `FCP_MAX_FOOTAGE_VISITS` | No | `200000` | Cap on names (files and folders, media or not) one `find_footage` walk looks at. The walk also stops at `FCP_MAX_DISCOVERY_FILES` files found or after 25 s, and the result says which and that it is incomplete |
| `FCP_MAX_BATCH_MARKERS` | No | `10000` | Cap on markers written by one batch or import operation. Excess markers are reported as dropped, never silently skipped |
| `FCP_MAX_TRANSCRIPT_CHARS` | No | `1048576` | Cap on inline transcript text passed to `import_transcript_markers` |
| `FCPXML_DTD_DIR` | No | FCP app bundle | Directory of Apple `FCPXMLv*_*.dtd` files for DTD validation (auto-detected from the installed Final Cut Pro) |
| `FCP_MCP_LEGACY_TOOLS` | No | unset | Set to `1` to advertise the 78 flat tool schemas alongside the 15 grouped tools |
| `FCP_WATCH_DIR` | No | unset | Default folder `watch_start` observes for Final Cut Pro XML exports |
| `FCP_MCP_AUTOPUSH` | No | unset | Set to `1` so every write also imports into the running Final Cut Pro. Off by default — repeated imports accumulate library churn, which is your call to make |
| `FCP_MCP_INDEX` | No | `~/.fcp-mcp/index.db` | Where the analysis cache lives. `off` disables it entirely; every tool still works, it just recomputes. Any other value is a path |
| `ELEVENLABS_API_KEY` | No | unset | Enables `backend: "elevenlabs"` on the transcript tools. Sent as the `xi-api-key` header and nowhere else; never read unless that backend is requested |
| `FCP_MCP_JOURNAL` | No | `~/.fcp-mcp/journal/` | Where the operation ledger lives (paths and hashes, never content). `off` disables it — `history`/`undo` then say so and the `deliver` review gate refuses to certify anything |
| `FCP_MCP_PROFILES` | No | `~/.fcp-mcp/profiles/` | Where the silence settings saved with `save_edit_profile` live, one private file each. `off` disables them. Any other value is a folder |
| `FCP_MCP_VLM_MODEL` | No | `mlx-community/Qwen2-VL-2B-Instruct-4bit` | Hub id of the MLX vision model `find` captions shots with. Loaded offline only; a missing model is reported with its `hf download` command, never fetched |
| `FCP_MCP_GEN_MAX_USD` | No | `5` | Per-call ceiling on the estimated cost of a `gen` generation. A quote over it says so; generation refuses. A malformed value raises rather than defaulting |
| `FAL_KEY` | No | unset | Enables `gen` provider `fal` (Kling 2.5, Wan 2.5). Sent as `Authorization: Key …` to queue.fal.run only; never read unless a `gen` action runs |
| `GEMINI_API_KEY` | No | unset | Enables `gen` provider `gemini` (Gemini Omni 1.2 Flash; Omni 1.1 routes to it from 2026-12-03 and Veo 3.1 preview left the Gemini API on 2026-10-22). Sent as `x-goog-api-key` to generativelanguage.googleapis.com only |
| `RUNWAY_API_KEY`, `LUMA_API_KEY` | No | unset | Reserved for the video-to-video providers, which quote but are not implemented in this release |
