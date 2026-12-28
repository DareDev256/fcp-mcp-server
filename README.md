<img src="docs/assets/logo-400.png" width="120" height="120" alt="fcp-mcp-server logo: a red and white clapperboard over a timeline">

# AI tools for Final Cut Pro: fcp-mcp-server

**Edit Final Cut Pro by talking to Claude, and watch the cut change.**

Reads and writes FCPXML, no&nbsp;plugin,&nbsp;no&nbsp;patch

[![PyPI](https://img.shields.io/pypi/v/fcp-mcp-server?label=PyPI&color=D70015&labelColor=000000)](https://pypi.org/project/fcp-mcp-server/)
[![tests](https://img.shields.io/github/actions/workflow/status/DareDev256/fcp-mcp-server/test.yml?branch=main&label=tests&color=D70015&labelColor=000000)](https://github.com/DareDev256/fcp-mcp-server/actions/workflows/test.yml)
[![License: MIT](https://img.shields.io/static/v1?label=license&message=MIT&color=D70015&labelColor=000000)](LICENSE)

Python 3.10+ · Final Cut Pro for Mac 10.4 to 12.4 ([compatibility](#compatibility), 13.0 partly checked) · [Questions editors ask](docs/QUESTIONS.md)

```bash
claude mcp add fcpxml -e FCP_PROJECTS_DIR=~/Movies -- uvx fcp-mcp-server
```

[![A staged close-up of the real ui://fcp/timeline view, drawn large on black, with a caption naming each of Claude's tool calls and its result: the finished cut rewinds and empties, view_timeline draws the imported cut in, then the camera pushes in as the long squat set splits and its pieces slide together (the rests cut), as a marker lands on each lift, and as a B-roll clip marked MOCK is laid in on lane 1 over the long set](docs/assets/hero-watch-claude-cut.gif)](docs/assets/hero-watch-claude-cut.mp4)

Staged close-up of the real app's results · [unedited recording →](docs/assets/hero-unedited-recording.mp4)

Then open your project in Final Cut Pro and ask Claude to fetch it and work on it. (`File → Export XML…` by hand works too.)

If it saves you an edit, a star on GitHub is how the next editor finds it.

**You:** Cut the rest between sets, mark every lift, and put B-roll over the
long set.

**Claude**, on four clips already imported with `generate · import_edl_json`:

<!-- hero-calls: the calls demo/hero/build.py records, in its order -->
1. `view · view_timeline` draws the timeline inline (`ui://fcp/timeline`)
2. `edit · remove_media_silence` cuts the rests out of the long squat set
3. `mark · batch_add_markers` puts a marker on each lift
4. `gen · gen_quote` prices the B-roll under the per-call cap; nothing runs
   until `confirm=true`
5. `gen · gen_broll` lays the clip on lane 1 over the long set
6. `organize · history` lists every journaled output, each one undoable
<!-- /hero-calls -->

<details>
<summary>What is real in this recording, and what is staged</summary>

*What is real: the timeline is the `ui://fcp/timeline` app as the server
serves it, drawing the real `view_timeline` results of the real calls above,
and every change is the app's own animation from one result to the next. What
is composed: the stage (only the view's ruler and lanes, drawn large on
black), the captions, the timing, the empty beat before the first call (the
app is handed the imported cut with its clips taken out, so they leave) and
the camera's push onto each edit. The
footage is the author's own gym session (its audio is a test tone, so the
rests are real silence), and the B-roll provider is mocked: the clip is named
"B-roll (mocked)" and carries a MOCK badge. The
[unedited recording](docs/assets/hero-unedited-recording.mp4) is the same
run (the same results, notes and thumbnails, checked by a test) with the app
inside a chat client. [MP4](docs/assets/hero-watch-claude-cut.mp4),
[poster](docs/assets/hero-still.png), recorded with
[`demo/hero/build.py`](demo/hero/build.py).*

</details>

日本語・中文: 日本語と中国語の短い合成音声は、ローカルのWhisperで文字起こしできました (2026-12-03)。ドキュメントは英語です。中文短句(合成语音)可在本机用 Whisper 转写;中文说明见 [README.zh-CN.md](README.zh-CN.md),完整文档为英文,欢迎用中文提 issue。

## What it does

**See it.** `view` returns the timeline as exact rational-time JSON, and a
host with MCP Apps draws it inline, like Final Cut's timeline: an overview of
the whole cut, filmstrips with their waveforms, Final Cut's role colours, a glyph
per marker kind, a playhead that snaps to cuts, buttons that call the other
tools.

**Cut it.** 15 grouped tools, 124 operations: trims, splits, silence removal,
markers from transcripts and beats, rough cuts, keyframes and speed ramps,
transcript edits, cross-NLE export, and a push into a running Final Cut Pro.

**Trust it.** Every write is journaled with its sha256 and can be undone.
`deliver` refuses an unreviewed cut, `expected_sha256` refuses a file that
changed under the model, and generation is quote-then-confirm under a
per-call cap. 195 adversarial-input security tests, `defusedxml` everywhere,
sandboxed writes, no private APIs, and a [disclosure channel](SECURITY.md).

The tool counts come from `len(server.TOOL_GROUPS)` and `len(server.TOOL_HANDLERS)`. The security test count comes from `python -m pytest tests/test_security.py --collect-only -q` on macOS arm64 with Python 3.12 and the dev extra installed.

## What you can ask

Each request below is one sentence to Claude. The right column is what runs: the tool is the group, the
operation is its `action` (`find.find_footage` is the `find` tool with `"action": "find_footage"`).

| You say | What runs |
|---|---|
| "What did I shoot on the SSD yesterday?" | `find.find_footage`: the drive's video and photos by shoot day, read only |
| "Cut the silences out of the interview." | `edit.remove_media_silence`, from the real audio (ffmpeg) |
| "Look at every cut you made before you say it is done." | `preview.look`: frames either side of each cut, read from the source media |
| "Run a health check and fix the flash frames." | `diagnose.validate_timeline`, then `edit.fix_flash_frames` |
| "Add chapter markers from this transcript." | `mark.import_transcript_markers` |
| "Build a 60-second rough cut from the Interview clips and push it into Final Cut." | `generate.auto_rough_cut`, then `deliver.push_to_fcp` |

More prompts, and the chain of calls behind each one: [docs/TOOLS.md](docs/TOOLS.md#prompt-cookbook).

## New in 0.48.0

**Know what changed since the client said yes.** Tell Claude a cut is approved. Later, ask what changed since then and
get one plain sentence per change: "Wide shot" was trimmed at the end, "Hands" went from 100% to 200%. Ask for a
receipt and the whole run fits on one page: asked, done, changed, checked, and how to undo each step.

## New in 0.47.0

**It can learn how you cut pauses.** Finish a rough cut by hand, export the XML, and ask what you changed. It names the
pauses you cut or put back, the air you kept, and what you took out or moved, then may propose silence settings that
match, tested on pauses it did not learn from. Nothing is saved or used until you name it. So far it is measured on
simulated editors only. Usage: [Learn from a finished cut](docs/TOOLS.md#learn-from-a-finished-cut).

## New in 0.46.0

**Two fixes worth cutting again for.** At 23.98, 29.97 and 59.94 fps, cuts made from silence, a transcript or filler
words landed early, by 0.6 s ten minutes into a clip. They land on the frame now: run them again from the original if
you used them at those rates. And a clip whose sound you detached in Final Cut Pro 13 was black and silent in previews
and missing from exports; both halves are read now. Details in [CHANGELOG.md](CHANGELOG.md).

## New in 0.53.1

**Security release.** If you set `FCP_PROJECTS_DIRS`, upgrade: previews could read media outside those folders. Media a
project keeps on another drive now needs that folder in the list. Details in [CHANGELOG.md](CHANGELOG.md).

## New in 0.53.0

**Multicam interviews.** Give Claude the camera files and each person's mic. It lines them up by sound, cuts to whoever is
talking, and gives Final Cut Pro a real multicam: click a clip, pick another angle, and the sound does not move. It says
what it could not line up instead of guessing. [How to use it](docs/multicam.md).

## New in 0.52.0

**Break a compound clip apart by name.** `generate.flatten_compound_clip` used to answer "Clip not found" for compounds
in a file Final Cut Pro exported. It finds them now, keeps every cut and dissolve inside in place, and leaves the
compound alone, with the reason, when breaking it apart would lose something. By
[@kolinabir](https://github.com/kolinabir). Details in [CHANGELOG.md](CHANGELOG.md).

## New in 0.51.0

**Multicam, synchronized and title clips stay in line.** Editing a storyline that holds one used to leave it behind while
the clips after it moved. Now everything shifts together, and beat markers land on any clip. If you cut one of those with
an earlier version, check it for overlaps. Details in [CHANGELOG.md](CHANGELOG.md).

## New in 0.50.0

**Disconnected clips stay put.** Final Cut Pro 13 can disconnect a clip from the storyline so it holds its place in time.
Every editing tool here now respects that, and names what it kept. Splitting a clip or cutting silence also no longer
repeats the B-roll connected to it. Details in [CHANGELOG.md](CHANGELOG.md).

## New in 0.49.0

**Snapping cuts to beats keeps your timeline whole.** `mark.snap_to_beats` now rolls each storyline cut: one clip gains
the frames the other gives up, sound included, so nothing after it moves and the length stays the same. A cut it cannot
roll exactly is left alone and named. By [@lukeye1215](https://github.com/lukeye1215). This changes the tool's output;
details in [CHANGELOG.md](CHANGELOG.md).

## New in 0.45.0

**Ask for the project you have open.** `watch.fetch_open_project` presses `File > Export XML` for you, saves the file
under a new name, and puts the app you were in back in front. It needs macOS's Accessibility permission once, never
edits the project, and refuses if a dialog is open or the wrong project is in the timeline. With Final Cut Pro 13 or
later, `watch.fetch_project` reads a saved project out of a library without touching the screen. What was tried, and
what was not: [the run](docs/fetch-validation.md).

## New in 0.44.0

**Detached sound is heard once.** If you detach a clip's audio, or use only a clip's picture or only its sound,
previews no longer play it twice, and the counts and checks read it right. The FCP7 XML export now keeps the
storyline's sound when music sits below it, and writes a voiceover above it as sound. Export again if you sent
one of those. Details in [CHANGELOG.md](CHANGELOG.md).

## New in 0.43.0

- **Cut the retakes.** `transcript.remove_retakes` finds a line you said twice and shows both takes with their
  timecodes. Add `apply: true` to cut the earlier one into a new copy, with an optional J- or L-cut at the join.
- **Captions both ways.** `transcript.transcript_to_captions` puts Final Cut captions on your clips from a
  transcript. `transcript.captions_to_srt` writes a timeline's captions out as an `.srt`.
- **Install it as a plugin** in Claude Code or Codex. See [Install](#install).
- **Export fixes.** FCP7 XML in and out points now count from the start of the file, and the Resolve export keeps
  compound clips. Export again if you sent either one from a camera file with timecode.

Details in [CHANGELOG.md](CHANGELOG.md).

## New in 0.42.0

A proxy listed before the original no longer stands in for your footage: clips read the original's path, and
`relink_media` moves both. Found by [@HeyImBG](https://github.com/HeyImBG). `insert_clip` at the start keeps a
timecoded spine's origin, and `reformat_timeline` resizes every project in the file. Details in
[CHANGELOG.md](CHANGELOG.md).

## New in 0.41.1

Frame counts and timecodes on timelines that are not 24 fps: a 13-second 59.94p clip now reads `780f` and
`00:00:13:00`, not `312f`. Reported by [@TheRAHA27](https://github.com/TheRAHA27). Details in
[CHANGELOG.md](CHANGELOG.md).

## New in 0.41.0

Two fixes from contributors. A fresh `[transcribe]` install transcribes again (PyAV 19 had broken it), thanks to
[@scottdsauer](https://github.com/scottdsauer). `export_edl` now writes each clip's own source out point, thanks to
[@agerescue](https://github.com/agerescue). Details in [CHANGELOG.md](CHANGELOG.md).

## New in 0.40.0

### find_footage: what is on a drive

Ask what you shot and when. `find.find_footage` walks a drive under /Volumes, or a folder in your home folder,
and lists its video and photos by shoot day, newest first, with each file's length, size and time. It only
reads. It refuses private folders such as Library, Keychains and .ssh, and it does not enter bundles, hidden
folders or symlinks. It lists 200 files unless you ask for more (2,000 at most), stops after looking at
200,000 names or after 25 seconds, and says so when it stops. A file that iCloud holds but this disk does not
is listed and never downloaded. The defaults are `LIMIT` and `LIMIT_MAX` in `tools/footage.py`,
`WALK_SECONDS` in `fcpxml/footage.py` and `FCP_MAX_FOOTAGE_VISITS` in `server.py`.

![The find_footage reply for /Volumes/SSD/fcp-mcp-demo, kind video: 4 videos on 1 shoot day, 2026-12-09, a Wednesday. squat.mp4 18.1 seconds, press.mp4 5.0, finish.mp4 5.5 and bench.mp4 5.5, each with its size, time and path](docs/assets/find-footage-reply.png)

*The real reply on the repo's own demo footage, 2026-12-09, on 0.40.0: the four clips in
[`demo/hero/footage`](demo/hero/footage), copied to a folder on an external drive. Their shoot day is the day
they were checked out, since the day is the file's modified date. The server answers in text; the picture sets
that text in type for this page, word for word.*

<details>
<summary>The same reply as text</summary>

```text
find_footage: 4 videos in /Volumes/SSD/fcp-mcp-demo on 1 shoot day, newest first (day = the file's modified date). Read only: nothing was written there.
2026-12-09 Wednesday: 4 videos
  video      18.1s    341 KB  07:54  /Volumes/SSD/fcp-mcp-demo/squat.mp4
  video       5.0s    117 KB  07:54  /Volumes/SSD/fcp-mcp-demo/press.mp4
  video       5.5s    150 KB  07:54  /Volumes/SSD/fcp-mcp-demo/finish.mp4
  video       5.5s    123 KB  07:54  /Volumes/SSD/fcp-mcp-demo/bench.mp4
```

</details>

### look: the agent checks its own cuts

`preview.look` draws one filmstrip per cut. On the left are the last frames of the clip that ends at the cut,
on the right the first frames of the clip that starts there. Each frame is read from the source media at the
time the edit plays it, with its record and source time under it. Ask for every cut, the cuts you name, or
only the cuts that changed since an earlier file of the same timeline. Up to four pictures come back inline in
one call (`IMAGE_BLOCKS_MAX` in `tools/preview.py`), so Claude reads the cut before it says the edit is done.
A retimed, compound, multicam or synced clip is not read at the exact frame Final Cut shows, and the picture
says so in red.

![look on cut 2 of 2 at record 00:00:06:00: three frames of Site film ending at 00:00:05:29, a cyan cut line, and three frames of Discord cut starting at 00:00:06:00, each frame with its record time in cyan and its source time in grey](docs/assets/look-cut.png)

*The real reply on two versions of a three-clip rough cut made from the author's own films, 2026-12-09, on
0.40.0. Only the second cut changed between the versions, so only that cut comes back. The first line of the
text reply:*

```text
look: 1 cut of 2 in rough-v2.fcpxml (changed against rough-v1.fcpxml); every frame read from the source media, 3 a side, 6f apart.
```

## Install

The command at the top is the whole install for Claude Code. With beat detection (librosa) and transcript
editing (local Whisper):

```bash
claude mcp add fcpxml -e FCP_PROJECTS_DIR=~/Movies -- uvx --from "fcp-mcp-server[intelligence,transcribe]" fcp-mcp-server
```

As a plugin, the server and its FCPXML skill come in one step:

```bash
# Claude Code 2.1.275 or later
/plugin install fcpxml-mcp --marketplace DareDev256/fcp-mcp-server

# Codex
codex plugin marketplace add DareDev256/fcp-mcp-server
codex plugin add fcpxml-mcp@fcp-mcp-server
```

[Glama](https://glama.ai/mcp/servers/DareDev256/fcp-mcp-server) lists every tool with its quality score, so you can
look before you install.

[![fcp-mcp-server MCP server](https://glama.ai/mcp/servers/DareDev256/fcp-mcp-server/badges/score.svg)](https://glama.ai/mcp/servers/DareDev256/fcp-mcp-server)

<details>
<summary>Claude Desktop, a team <code>.mcp.json</code>, or from source</summary>

Project-scoped: commit a `.mcp.json` so your whole team gets it:

```json
{
  "mcpServers": {
    "fcpxml": {
      "command": "uvx",
      "args": ["fcp-mcp-server"],
      "env": { "FCP_PROJECTS_DIR": "/Users/you/Movies" }
    }
  }
}
```

### Claude Desktop

Add to `~/Library/Application Support/Claude/claude_desktop_config.json`:

```json
{
  "mcpServers": {
    "fcpxml": {
      "command": "uvx",
      "args": ["fcp-mcp-server"],
      "env": { "FCP_PROJECTS_DIR": "/Users/you/Movies" }
    }
  }
}
```

### From source (contributors)

```bash
git clone https://github.com/DareDev256/fcp-mcp-server.git
cd fcp-mcp-server
pip install -e .
# then point your MCP client at: python /path/to/fcp-mcp-server/server.py
```

</details>

### Use it

Export XML from Final Cut Pro (`File → Export XML…`), open your MCP client, and ask it to work with your timeline.

<details>
<summary>Where the timeline draws, host by host</summary>

### Where the timeline draws

`view` returns a timeline an MCP Apps host draws inline (`ui://fcp/timeline`)
from the result's structured payload. Every other client gets the text: a
summary line and the clips in record order (since 0.34 the JSON, thumbnails
and all, rides as `structuredContent` and stays out of the text: 609
characters for a five-clip cut, where 0.33 sent 36,701). `preview` returns
images and an MP4 path everywhere. Checked 2026-11-12; a host listed by its
vendor but not yet captured here says so.

| Host | What you get | Source |
|---|---|---|
| Claude Desktop | the timeline, inline | listed by the [MCP Apps overview](https://modelcontextprotocol.io/extensions/apps/overview); **not verified in Claude Desktop** for this release (the capture steps are in [`scripts/capture-claude-desktop.md`](scripts/capture-claude-desktop.md)) |
| Claude on the web (claude.ai) | the timeline, inline | listed by the MCP Apps overview; not captured here |
| VS Code GitHub Copilot, Microsoft 365 Copilot, Goose, Postman, MCPJam, Archestra.AI | the timeline, inline | listed by the MCP Apps overview; not captured here |
| `ext-apps` basic host (the reference host) | the timeline, inline, with Inspect and Find calling back into the server | run here on 2026-11-12 against 0.30.0 |
| Claude Code | text: the summary and the clip list; `preview` images | Claude's [MCP Apps quickstart](https://claude.com/docs/connectors/building/mcp-apps/quickstart): "Claude Code calls the tool as text and doesn't render the UI" |
| ChatGPT | unconfirmed | not named on the MCP Apps overview |
| any other MCP client | text | |

On `mcp` 1.x the tool carries `_meta.ui` and the resource is served, but the
SDK cannot advertise the extension in the handshake; a host that insists on
it needs `mcp` 2.x.

</details>

### Requirements

- **Python 3.10+** · **Final Cut Pro for Mac 10.4+** (FCPXML 1.8+; the iPad app has no FCPXML path) · **Claude Desktop** or any MCP client
- **Dependencies** (auto-installed): `mcp` (1.21.1+, including 2.x), `defusedxml`
- **ffmpeg** (optional) — needed for silence analysis (`detect_media_silence`, `remove_media_silence`), the preview pictures and `look`; `find_footage` reads lengths with its `ffprobe`
- **`[scenes]` extra** (optional) — adds PySceneDetect for `scenes` detection when read roots are unset. Scene detection uses FFmpeg when read roots are set or PySceneDetect is unavailable for automatic detection.
- **`[find]` extra** (optional, Apple Silicon) — adds `mlx-vlm` + `numpy` so `find` can caption shots offline; without it `find` answers from transcript and metadata and says vision is unavailable.
- **`[intelligence]` extra** (optional) — adds librosa for `detect_beats`; everything else works without it. Install via `uvx --from "fcp-mcp-server[intelligence]" fcp-mcp-server` or `pip install "fcp-mcp-server[intelligence]"` (from source: `pip install -e '.[intelligence]'`).
- See [Compatibility](#compatibility) for full version matrix

## Tools

Fifteen groups: `inspect`, `diagnose`, `edit`, `mark`, `generate`, `transcript`, `deliver`, `preview`, `watch`,
`index`, `scenes`, `organize`, `find`, `view` and `gen`. What each covers, all 124 operations, the built-in
prompts, the environment variables and the timestamp formats are in [docs/TOOLS.md](docs/TOOLS.md).

Every call takes the grouped form — the tool name is the group, and the
operation goes in `action`:

```json
{ "action": "validate_timeline", "args": { "filepath": "/path/to/project.fcpxml" } }
```

<details>
<summary>Recorded against a running Final Cut Pro</summary>

![fcp-mcp-server demo: Final Cut Pro on the left, a terminal on the right. A timeline is read back, a marker is placed on every cut, and roles are assigned across ten clips, with Final Cut open the whole time](docs/assets/demo-live-fcp.gif)

*Real v0.25.0 output against a running copy of Final Cut Pro. A ten clip
timeline is read back off the document, a marker is placed on every cut, and
dialogue, music and effects roles are assigned across the clips. Final Cut is
open on the left the whole time and is never touched by hand. Screen recorded
from [`demo/session.sh`](demo/session.sh), which calls the same handlers an MCP
client calls; each import is verified by polling Final Cut until the project
appears, so a delivered Apple event is never reported as a landed import.
The earlier terminal only demo is still at `docs/assets/demo.gif`.
Re-record it with `vhs demo/demo.tape`; the media is synthesised by ffmpeg at
run time, so there is no fixture to keep.*

</details>

## Docs

| Page | What is in it |
|---|---|
| [Tool reference](docs/TOOLS.md) | The 15 groups, all 124 operations, built-in prompts, prompt cookbook, generative fill, MCP tasks and skills, timestamp parsing, environment variables |
| [Preview pictures](docs/PREVIEW.md) | The `preview://` page, the labelled proof pictures, the MCP Apps timeline |
| [How it works](docs/HOW-IT-WORKS.md) | What Claude reads, the round trip, Live mode, design rules, the code layout, the tests |
| [When to use it](docs/COMPARE.md) | What it is good for, and how it compares with SpliceKit, CommandPost and other tools |
| [Roadmap](docs/ROADMAP.md) | What shipped release by release, and what is open |
| [Questions editors ask](docs/QUESTIONS.md) | Claude and Final Cut Pro, the questions editors ask, answered |
| [Workflows](docs/WORKFLOWS.md) | Production recipes: what to ask Claude and which tools fire, for QC, beat-synced assembly, cross-NLE handoffs and documentary A/B roll |
| [Keyframes](docs/keyframes.md) and [speed curves](docs/retiming.md) | Animation and retiming actions, with their limits |
| [With Jumper](docs/WITH-JUMPER.md) | Jumper finds the footage over MCP, this server refines the cut |
| [MCP ecosystem](docs/MCP_ECOSYSTEM.md) | How this server composes with GitNexus, filesystem and memory MCP servers |
| [Capability audit](docs/CAPABILITY-AUDIT-2026-06.md) | The June 2026 audit of Final Cut automation and the XML plus Live plan |
| [CHANGELOG](CHANGELOG.md) | Every release from v0.1.0 |

### Keyframes and speed curves

Contributed by [@travisoa](https://github.com/travisoa) in
[#26](https://github.com/DareDev256/fcp-mcp-server/pull/26): the `inspect`
and `edit` groups include five video/audio animation actions and three speed
curve actions, imported into Final Cut Pro 12.4 without warnings. See
[keyframe usage](docs/keyframes.md) for installation and animation, and
[speed curves](docs/retiming.md) for holds, sampled ramps, ripple and reset.

## Compatibility

| Component | Supported Versions |
|-----------|--------------------|
| FCPXML format | reads v1.8 – v1.14, and 1.15 in part (below) · writes v1.13 (modified files keep their source version) |
| Final Cut Pro | **for Mac** 10.4+ through 12.4. 13.0 (2026-11-18, FCPXML 1.15): one export, edit and import round trip passed on a generated test clip (a marker and a speed change, 2026-12-03). From 0.37.2 a new speed keeps a retimed clip's frame sampling; in the one `vsa-motion-blur` test Final Cut changed it to `nearest-neighbor` on import. Captions, retake cuts and a J-cut opened in 13.0.1 (2026-12-23). Camera footage is not yet checked · flat `.fcpxml` and `.fcpxmld` bundles (sidecars preserved). Final Cut Pro for iPad has no documented FCPXML import or export, so it is not supported |
| Python | 3.10 to 3.15 |
| MCP protocol | Spec versions are dates; the installed `mcp` SDK negotiates one. `mcp` 1.28.1 speaks up to 2025-11-25 and `mcp` 2.3.0 up to 2026-07-28, the current spec (checked 2026-11-12). Tasks, elicitation by `InputRequiredResult` and skills over MCP need 2026-07-28, so `mcp` 2.x; on 1.x elicitation still works over `elicitation/create` |
| `mcp` SDK | 1.21.1 through 2.x — both the decorator API and the `add_request_handler` API that replaced it. CI tests the declared floor and 2.x on every push |
| **Export targets** | |
| → DaVinci Resolve | FCPXML v1.9 |
| → Premiere Pro / Avid | FCP7 XMEML v5 |

## Security

Every tool handler is hardened against adversarial input — critical for MCP servers where prompts may be LLM-generated, not human-typed.

Found a vulnerability? Report it privately via the repo's **Security → Report a vulnerability** tab — see [SECURITY.md](SECURITY.md).

<details>
<summary>The security matrix, layer by layer</summary>

| Layer | Protection |
|-------|------------|
| **File I/O** | Path traversal blocked, null bytes rejected, symlinks resolved, 100 MB size limit |
| **Output sandbox** | All generation, write, export, beat sync, subtitle, and reformat handlers enforce `_validate_output_path(anchor_dir=...)` — restricts writes to descendants of the source file's directory, blocking LLM-generated path escapes |
| **Subprocess bounds** | `_ensure_video_asset()` bounds-checks duration (0 < d ≤ 3600s), fps (1–240), width/height (even, ≤ 7680×4320) before `subprocess.run()` — blocks `inf`/`NaN`, negative values, odd dimensions, string injection, and oversized resolutions that could hang or exhaust ffmpeg |
| **Speed validation** | `handle_change_speed` validates speed is positive and ≤100 before any math — prevents ZeroDivisionError crash and nonsensical results |
| **Sandbox roots** | `FCP_PROJECTS_DIRS` is opt-in and accepts multiple roots separated like `PATH`. Confined decoding checks the actual file against those roots. Project-file validation accepts paths that are either inside a root as given or resolve into one, which supports Final Cut library links. It checks the extension on the resolved file |
| **Directory listing and watching** | Project listing, footage discovery, and `watch_start` use the allowed folders from `FCP_PROJECTS_DIRS` when set. The legacy `FCP_PROJECTS_DIR` can restrict directory selection with read roots unset. With both unset, callers can name a directory subject to each tool's discovery rules |
| **Confined media decoding** | With read roots set on macOS or Linux, the server passes seekable descriptors for checked media to FFmpeg and FFprobe, including media referenced by a project. The server can read back its own generated previews from its cache. Install **FFmpeg 6.1 or newer** with the `fd` protocol enabled in both binaries. Confined decoding accepts supported self-contained formats and refuses playlists. Scene detection uses only FFmpeg and accepts explicit thresholds greater than 0 and at most 1. Transcription and beat detection receive temporary WAVs decoded by confined FFmpeg |
| **Resource caps** | The `list_projects` walk **stops** at `FCP_MAX_DISCOVERY_FILES` (10,000) rather than collecting and slicing, so pointing it at `/` cannot walk the filesystem; marker batches and imports stop at `FCP_MAX_BATCH_MARKERS` (10,000); inline transcript text stops at `FCP_MAX_TRANSCRIPT_CHARS` (1 MB), cut on a line boundary so a timestamp is never split. Every cap returns an explicit `⚠️ TRUNCATED` notice naming what was dropped — a partial result is never presented as a complete one |
| **XML parsing** | `defusedxml` with explicit `forbid_entities/external=True` blocks XXE, billion laughs, entity expansion, and remote DTD attacks in the parser, writer, exporter, and rough cut. Pretty-printing uses `defusedxml.minidom`. Ruff `S314` flags unsafe ElementTree parsing in CI |
| **JSON depth limit** | Iterative BFS depth checker rejects payloads nested beyond 50 levels — immune to RecursionError even at ~1000 nesting |
| **Symlink resolution** | `_validate_filepath` calls `Path.resolve()` *before* the extension whitelist runs, so a symlink named `innocent.fcpxml` that points at `/etc/passwd` is rejected on its resolved suffix — a symlink cannot smuggle a disallowed target past the file gate |
| **Marker strings** | Sanitized via `_sanitize_xml_value()` — null bytes, control chars stripped before write |
| **Role values** | Stripped of control characters before XML attribute assignment |
| **Resource URI parsing** | `file://` and `preview://` URIs have their scheme removed with `str.removeprefix()` (leading match only, so a path containing the scheme string is not mangled) and are then `urllib.parse.unquote()`d before validation — so percent-encoded traversal, percent-encoded null bytes, and ordinary spaces in filenames are all decoded first and then run through the same `_validate_filepath` gate as every other path |
| **Output suffixes** | Path separators and special characters stripped — no traversal via suffix injection |
| **Marker types** | `completed` attribute strict-matched (`'0'`/`'1'` only) — rejects `"true"`, `"1 OR 1=1"`, whitespace-padded values |

195 security-specific tests in `test_security.py` (`pytest tests/test_security.py --collect-only -q`) cover XXE, path traversal, `preview_render` output paths and ffmpeg URL outputs (GHSA-wcpc-pq5j-rgff), sandbox root confinement (single and multi-root), resource caps (discovery walk, marker batch, inline transcript), output path anchoring, input validation, subprocess bounds, minidom hardening, JSON depth limits, role sanitization, ffmpeg parameter bounds, symlink resolution, resource-URI decoding, `preview://` rejection paths, symlinked Final Cut library media, and write-handler sandbox enforcement. CI runs Ruff with `S314` for unsafe ElementTree parsing, `S105` for hardcoded passwords, and `S108` for insecure temporary paths. Test fixtures under `tests/` are exempt from these three rules. Security events (null bytes, sandbox escapes, unhandled exceptions) are logged via Python `logging` for audit trails.

</details>

## Known issues

<details>
<summary>Open issues and their workarounds, and the ones fixed in earlier releases</summary>

| Issue | Impact | Workaround |
|-------|--------|------------|
| **Still images crash FCP** | PNG/JPEG assets referenced directly in FCPXML crash Final Cut Pro on import (`addAssetClip` null pointer). Confirmed across multiple format configurations, dimension matching, and element types. | Convert stills to short MOVs before referencing: `ffmpeg -loop 1 -i image.png -c:v libx264 -t 2 -pix_fmt yuv420p -r 24 output.mov`. This is an FCP limitation, not an FCPXML spec issue. |
| **An authored timeline imports empty on timecoded media (0.32.0 and earlier)** | `import_edl_json`, `apply_template` and `add_audio` with a `src` wrote every new asset at `start="0s"`, and `insert_clip` / `add_connected_clip` / `add_audio_clip` started a new clip at `0s` whatever its asset's clock. Final Cut puts an asset on its file's timecode track (an iPhone ProRes or camera `.mov`), so the clips asked for media before the file began and Final Cut showed them empty, with no warning (#45). | Fixed in v0.33.0 — upgrade. On an old install, author from media without a timecode track, or set `<asset start>` to the file's timecode and add it to each clip's `start`; 0.33's `validate_timeline` names the value per file. |
| **A multicam edit reads as an empty project (0.22.1 and earlier)** | FCP exports connected-clip multicam edits as a spine of gaps with `mc-clip`/`caption` in lanes; the parser dropped both, so `list_clips` was empty, `validate_timeline` scored 100 % and the media tools opened nothing. | Fixed in v0.23.0 — upgrade. On an old install, `list_connected_clips` still shows nothing for these; there is no in-version workaround. |
| **"Connection closed" on a PyPI install of 0.19.2–0.21.0** | `tools/` was missing from the published package, so the server raised `ModuleNotFoundError` at import, before it could answer `initialize`. The MCP client reports only "Connection closed". A git checkout never showed it. | Fixed in v0.21.1 — upgrade (`uvx` picks it up on the next run; `pip install -U fcp-mcp-server` otherwise). The publish workflow now installs the built wheel into a clean venv and runs `initialize` + `tools/list` before anything ships. |

<details>
<summary><strong>Fixed in earlier releases</strong> — kept because the symptom still turns up on old installs</summary>

| Issue | Impact | Workaround |
|-------|--------|------------|
| **Non-standard timebases** | FCP rejects time values with denominators outside its standard set (e.g. `100800/57600s`). Cross-denominator arithmetic previously produced these. | Fixed in v0.5.29 — TimeValue arithmetic now uses LCM, and speed changes snap to frame boundaries in 2400-tick timebase. |
| **Malformed frameDuration crash** | A `frameDuration` with zero or negative denominator (e.g. `"0/0s"`) in the writer's `_detect_fps` would silently produce 0.0 fps, causing downstream ZeroDivisionError in speed/trim operations. The parser already validated this correctly. | Fixed in v0.6.23 — writer now validates both numerator and denominator, falling back to 30.0 fps. |
| **Duplicate clip names corrupt edits** | When multiple spine clips share the same name (e.g. `Interview_A` ×4), operations using the name-indexed dict silently target the wrong clip (last-indexed instead of first). Affected: `delete_clip`, `add_marker_at_timeline`, `trim_clip`, `change_speed`, `split_clip`, `add_transition`, `reorder_clips`. | Fixed in v0.6.37–0.6.39 — all methods now resolve clips via `_resolve_clip()` which walks the spine directly, returning the first match. |

</details>

</details>

## Testing

```bash
uv run --extra dev pytest tests/ -v    # or: python3 -m pytest tests/ -v
ruff check . --exclude docs/           # lint, must pass before committing
```

The repository has 142 test files (`find tests -maxdepth 1 -name 'test_*.py' | wc -l`).
With the dev extra on macOS arm64 and Python 3.12, `python -m pytest tests/ --collect-only -q`
collects 4,000+ tests. Some CI jobs run selected files with additional dependencies.
See the testing guide for coverage and mutation checks. [docs/HOW-IT-WORKS.md](docs/HOW-IT-WORKS.md#testing)

<details>
<summary>Why this exists</summary>

After a decade directing music videos (Chief Keef, Migos, Masicka), I noticed the same editing bottlenecks on every project: counting cuts manually, extracting chapter markers one by one, hunting flash frames by scrubbing, building rough cuts clip by clip.

These are batch operations that don't need visual feedback. Export the XML, let Claude handle the tedium, import the result. That's the entire philosophy.

</details>

## Reporting a Problem

You do not need a GitHub account, and you do not need to be a programmer.

- **GitHub:** [open an issue](https://github.com/DareDev256/fcp-mcp-server/issues) — best for anything with a traceback or a sample FCPXML.
- **Email:** [dev@jamesdare.com](mailto:dev@jamesdare.com) — read directly, answered directly. If Claude did the diagnosis for you, paste its findings as-is; that is exactly how the v0.21.1 packaging bug was reported and it was correct in every particular.

**If the client only says "Connection closed"**, the server died before it could answer. Run it by hand to see the real error:

```bash
uvx fcp-mcp-server          # or: python server.py from a checkout
```

A Python traceback here (import error, missing dependency) is the whole story; send that.

Want to try builds before they ship? Say so in the email — pre-release wheels go out to a small list of working editors.

## Status & Contributing

**Actively maintained** — live-verified against FCP 12.2, with external contributions already merged and credited: [@mikegrant25](https://github.com/mikegrant25) (sandbox security fix, #6), [@RossKeddy](https://github.com/RossKeddy) (reported the `preview_render` output-path bypass, [GHSA-wcpc-pq5j-rgff](https://github.com/DareDev256/fcp-mcp-server/security/advisories/GHSA-wcpc-pq5j-rgff), fixed in 0.36.1), [@jardelapp](https://github.com/jardelapp) (audio duration probing, #7), [@ICeZer0](https://github.com/ICeZer0) (audio enhancements, media replacement and marker editing, #62), [@Bouliw](https://github.com/Bouliw) (Final Cut Pro Trial support, #56), [@AyushPaul26](https://github.com/AyushPaul26) (the 59.94p contact-sheet test, #81), [@lukeye1215](https://github.com/lukeye1215) (beat snapping as roll edits, #93), and Marty Hou, documentary editor, who reported the v0.19.2–0.21.0 packaging failure by email. The diagnosis he forwarded was produced with Claude on his own machine, checked against the published artifacts rather than from memory, and held on every point — his words, recorded here the way he asked for them.

PRs welcome. If you're a video editor who codes (or a coder who edits), let's build this together.

## Credits

Built by [@DareDev256](https://github.com/DareDev256) — former music video director, now building AI tools for creators.

## More from the same author

- **[frameio-to-final-cut-pro](https://github.com/DareDev256/frameio-to-final-cut-pro) (Cut Review):** Frame.io comments and client notes go into Final Cut Pro as to-do markers on the right clips, then one page shows which notes the recut touched. Built on this server's parser, free, no upload: `uvx cutreview`.
- **[Ultimate Image & Video Prompt Generator](https://github.com/DareDev256/Ultimate-Image-Video-Prompt-Generator):** a prompt workbench for nine image and video engines, every suggestion credited to the creator it came from. [Live](https://prompts.tdotssolutionsz.com).
- **[clickfix-protection-macos](https://github.com/DareDev256/clickfix-protection-macos):** defensive tools for macOS against paste-this-command (ClickFix) attacks, written after one came at me.
- **[jackpoint](https://github.com/DareDev256/jackpoint):** one command installs Claude Code, Gemini CLI, Codex CLI and other AI coding tools on a Mac, for people who have never used a terminal.

Everything else is on [my GitHub profile](https://github.com/DareDev256).

## License

MIT — see [LICENSE](LICENSE).

<!-- MCP registry ownership marker -->
`mcp-name: io.github.DareDev256/fcpxml-mcp-server`
