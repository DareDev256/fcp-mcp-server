# Preview pictures and the inline timeline

What the `preview` and `view` groups draw: the `preview://` page, the labelled proof pictures (sheet, check, proxy, scenes, text timeline) and the MCP Apps timeline a host renders inside the conversation. For `look`, new in 0.40.0, see the [README](../README.md#look-the-agent-checks-its-own-cuts). Moved out of the README in 0.40.0 without cuts. Back to the [README](../README.md).

## See the timeline before you touch it

Reading the `preview://<path>` MCP resource (any FCPXML path the server can
already reach) returns the `view` app below with the timeline inlined, served
as `text/html`: the same lanes, ruler, markers and timecodes, drawn at once in
any browser or resource viewer with no host and no fetch. Outside an MCP Apps
host it is read only; the edit buttons wait for one. (Until 0.32 this was a
separate static render; there is now one timeline picture.)

![Timeline preview: a 30-second gym-session cut as the preview:// page draws it in 0.34, the whole cut in the track: an overview minimap, four chapter markers on the ruler, a red flash flag one frame before Press, grey lane tags, a Bench clip connected on lane 1, six storyline clips each named inside, with a filmstrip over its own waveform band and a blue role stripe, a translucent cross dissolve into Finish, on a true-black page](assets/timeline-preview.png)

*A 30-second gym-session cut (`demo/fixtures/gym_session.py`: the author's own
footage, with synthesised tones for sound), drawn from its FCPXML and its
media at 1440 px, dark: the whole cut in the track, every clip named inside,
the filmstrip over each clip's waveform band (one -60..0 dBFS scale), the
1-frame flash before Press in red, the 0.5 s cross dissolve over the cut into
Finish. `scripts/readme_timeline.py` refuses to save it when a clip has no
filmstrip or waveform or a marker is missing.*

## Proof you can read (v0.32.0)

Every picture the preview tools make carries the edit's names, timecodes and
cuts, drawn by the server (one bundled bitmap font, no Pillow, no ffmpeg
`drawtext`), and comes back as an MCP image block beside its path, so the
model reads the cut instead of being told about it. Each one is sized for
Claude's vision input: long edge at most 1,568 px and at most 1,568 patches of
28 px ([vision docs](https://platform.claude.com/docs/en/build-with-claude/vision),
"Resolution and token cost", read 2026-11-13), capitals at least 14 px tall
where they are seen, at most 12 frames a page. Lengths are whole frames
everywhere they add up (`121f`): a start plus a length is the next start.
Ranges are in-out with the out-point exclusive, as Final Cut's are, and the
length after them (`00:00:05:01–00:00:06:11 · 34f`). One colour rule on
every picture: cyan text is a record time and cyan marks are the cut;
source times are white or grey; red is a failure.
Below, the same calls on the author's own gym session, 0.31.0 above each
picture and 0.32.0 under it.

**`preview_sheet`**: every video clip, connected ones badged with their lane
(`#5 L1`) and saying what they play over (`over #4`), each with its length,
record timecode and source in-point (the three takes of one lift told
apart), the dissolve as a bowtie in the gutter on its cut and a `dissolve
12f in` line; one red badge per flash, as diagnose counts it, on the card
whose picture flashes (`flash 1f 00:00:20:03 · src 00:00:17:23`), the clip
that ends early saying so (`ends 1f before #6`) and two cards that show the
same frames saying that too (`dup 66f with #5`); and a header with the
duration, frame rate, clip count and the file's `sha256` prefix. `layout: "phone"` draws two columns for a
390 px screen (shown here); a page that does not hold every clip says where
the rest are.

![preview_sheet before and after: 0.31.0's six loose unlabelled frames above 0.32.0's phone sheet with numbers, names, lengths, record and source timecodes](screenshots/2026-11-13_before-after-sheet-032.png)

**`preview_check`**: the source media in two bands, each its frames over its
own ruler and its own waveform on that band's time axis, as Final Cut stacks
a filmstrip over a waveform; ruler labels hang from their ticks. With
`filepath`, what the edit removed is dimmed and drawn as a grey bar on the
ruler, the cut's out-point is marked on its band and its in-point on its
own, and under a rule, off the band grid, the join as played: the last and
first kept frames side by side, each captioned with where it plays and what
it is in the file (`rec 00:00:10:00` over `src 00:00:05:00`), the removed
range with its length and how much of the silence the edit kept each side,
read from the edit. The waveform is rectified, RMS over peak in dB, with 0,
-20 and -40 dB labelled at the band's edge, each label centred on its tick,
and the dashed line labelled with the threshold the silence detector used
(`-40 silence`); silences are named with their length (and, in the next
band, where they end), and no label sits on a line.

![preview_check before and after: 0.31.0's untimed strip and flat bar above 0.32.0's two bands with rulers, removed frames, the cut pair and dB levels](screenshots/2026-11-13_before-after-check-032.png)

**`preview_render`**: 1280x720 by default, a poster frame inline and a link
to the MP4. `burn_in: true` writes a second file with one opaque chip on
every frame, inside 5% action safe: the record time and frame (`REC
00:00:18:00 · f432`), what is on screen, top layer first, its source file and
timecode, and the source of the clip it covers (`over Squat.mov
00:00:15:20`), added after the lane check has read the clean render. 0.31.0's frame is from a render that
had fallen back: a dissolve after hard cuts failed the full graph, so the
dissolve was dropped and the sound with it (fixed in 0.32.0).

![preview_render before and after: 0.31.0's 854x480 frame above 0.32.0's 1280x720 frame burned with REC 00:00:18:00 Bench (L1) over Squat and SRC Bench.mov 00:00:00:21](screenshots/2026-11-13_before-after-proxy-032.png)

**`detect_scenes`**: the frame before and the frame after each cut it finds,
each with its own timecode, the detector's score against its threshold, and
the scenes with their lengths. **`preview_frame`** with `burn: true` names the
file, the source timecode and the frame number.

![detect_scenes before and after: 0.31.0's table of times above 0.32.0's before and after frames, scores and scene list](screenshots/2026-11-13_before-after-scenes-032.png)

**`preview_timeline`** prints the file's `sha256` prefix, a ruler, a legend,
the markers, lanes above and below the spine, then an EDL whose every value
sits under its own header: every clip in record order (`AV` for picture and
sound, record in and out, length in frames, the transition into it as CMX
writes it, `D 12f`, source file, source in and out), with the markers
(`^`, name and kind in the note), the dissolve's span (`D`) and any flash in
the picture (`!`) as rows at their place. **`validate_timeline`** leads
with its verdict (`FAIL · 1 FAIL, 2 WARN, 1 INFO`), then reads by a ✓ PASS
/ ⚠︎ WARN / ✗ FAIL / · INFO column, what each check found, and where;
checks flash frames in the composited PICTURE as well as clip lengths (a
connected clip ending one frame before the next cut leaves a frame of the
spine showing) and offers the fix the media allows first, with its cost;
splits duplicate frames (WARN, with the record ranges where the shared
frames play) from a reused source (INFO); checks transition handles against
the real media, offline media, each source's frame rate and size
against the sequence (a 3x upscale is a WARN), and each asset's clock against
its file's timecode track (an asset Final Cut would put on another clock is a
FAIL: its clips import empty, #45); names what it does not check
(loudness, true peak, black or frozen frames, audio sync); counts only the
checks that ran; and prints a fix only for what failed, as the grouped call
that runs it. **`analyze_timeline`** gives edits and cuts per minute apart,
the shortest picture actually on screen, the audio (channels and rate per
file, measured), and every count diagnose prints.

## See the cut inline — the MCP Apps timeline (v0.26.0)

The `view` tool turns the same timeline into something a host renders
**inside the conversation**. Call `view` with `view_timeline` and a
filepath; a host that speaks MCP Apps opens the `ui://fcp/timeline`
resource in a sandboxed iframe and posts the result into it. Which hosts do
that, and which get text, is in [Where the timeline draws](../README.md#where-the-timeline-draws).

![The MCP Apps timeline in 0.34 on an 18-minute two-camera interview: an overview minimap in role colours, a ruler with chapter, standard, to-do and completed marker glyphs each named, grey lane tags, the whole 18 minutes in the track, lower thirds as purple Titles bars above the camera cuts, each cut a filmstrip over its waveform band with a blue dialogue stripe, a music bed named Theme with a green stripe and whooshes with teal effects stripes below, a cyan playhead, and a compact selection panel](screenshots/2026-11-15_034-interview-1440.png)

*The app in headless Chromium, 1440 px, on `demo/fixtures/interview.py` (two
synthetic cameras, 44 cuts, lower thirds, markers of all four kinds; ffmpeg
test patterns and sine tones, no person). Light theme:
`docs/screenshots/2026-11-15_034-interview-1440-light.png`. Phone width:
`docs/screenshots/2026-11-15_034-interview-390.png`. The gym cut and the
music video at 1440, 430 and 390 are beside them.*

What it shows (one look since 0.34, open like Final Cut's timeline): the
cut's fit region at open (the whole cut, or a music video's picture; at
phone width a long cut zooms in to a 64 px median clip and scrolls), and an
overview minimap of the whole cut (lanes in role colours, a tick per
marker, the flash, a window round the part in view); every lane (the
storyline, connected lanes above, sound lanes below, each connected clip
with its stem and anchor dot on the storyline), with grey lane tags on a
desktop; clips 88 px tall (titles and sound 72 px, every clip 56 px on a
phone) with a filmstrip over the waveform's own band (one -60..0 dBFS
scale, a column per peak), and a 3 px stripe in Final Cut 12.4's own role
colour (read from the installed app by `scripts/fcp_role_colours.m`, the
same in both themes); titles in the Titles colour; transitions as an
overlay filled with the transition's colour, named in the ruler; a glyph per
marker kind (standard, chapter, an open square for a to-do, a filled one
with a check for a completed to-do), always with its name, or in a bracketed run where the names
cannot all fit; gaps; a flash frame in red, the only red; a timecode ruler
with frame ticks and a playhead on top that snaps to cuts; no mark drawn
over another (the playhead, once moved, is a cursor over them). A clip's name is inside it, whole, or not drawn, and
the hint strip counts the names shown ("4 of 58 names shown · tap or zoom"
on the interview at 390); a tap shows a clip's name, start and length in a strip above the
ruler, the record times in cyan. Click a clip for its details; drag on the ruler for a range. It
follows the host's theme, then the OS's. The buttons call back into the
server through the host: **Inspect** (`view_clip`) and **Find similar
shots** (`find_shots`) are reads; **Add marker at playhead** (`mark`) and
**Delete clip** (`edit`) are the ordinary edit actions, so the journal, the
project guard and the review gate apply exactly as they do from chat, and
the app re-renders from the new output file when the edit returns.

The payload is exact: every position and duration is a
`numerator/denominator` string straight from the model's Fractions, and
the tests round-trip both fixtures through it. It travels as the result's
`structuredContent`, which the MCP Apps spec hands to the app and keeps out
of the model's context; a host without MCP Apps gets the summary and the
clips in record order as text.
The shell loads nothing from the network. Two honest limits: the in-iframe
protocol (`ui/initialize`, `ui/notifications/tool-result`, `tools/call`)
follows the spec text and the `@modelcontextprotocol/ext-apps` client and
has been driven by the official `ext-apps` reference host and a stub host,
and is not yet captured in Claude Desktop; and on `mcp` 1.x
the tool carries `_meta.ui` and the resource is served, but the SDK has no
slot to advertise the extension capability, so a host that insists on the
handshake needs `mcp` 2.x.
