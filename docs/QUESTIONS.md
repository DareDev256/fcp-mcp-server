# Claude and Final Cut Pro: the questions editors ask

Answers for fcp-mcp-server, checked 2026-12-03.

## Can Claude edit in Final Cut Pro?

Apple ships no Claude connection or MCP server for Final Cut Pro; the
[release notes](https://support.apple.com/en-us/102825) through 13.0 list none.
This project works on Final Cut Pro's XML. Ask it to fetch your open project
(`fetch_open_project` presses `File > Export XML…` for you, or do that by hand), ask for
the job, and `push_to_fcp` sends the new file back into the running Final Cut Pro.

## Does it work with Final Cut Pro 13.0?

Partly checked. Final Cut Pro 13.0 (2026-11-18) moved FCPXML to 1.15. Reading a
1.15 file and adding a marker to it is tested against Apple's 1.15 DTD,
including Natural Motion Blur, hold and bezier keyframes and gap flags. A clip
with a fixed Natural Motion Blur amount can be retimed; an animated amount is
refused with a reason.

One real round trip passed on 2026-12-03 with 0.37.1, on a generated test clip:
Final Cut 13.0 exported the XML, a marker was added and a clip's speed changed,
and Final Cut imported the result and exported it again with both intact.

From 0.37.2 a new speed keeps the frame sampling a retimed clip already had.
`frame-blending` and `optical-flow` came back unchanged from Final Cut 13.0. The
new `vsa-motion-blur` mode is written to the file, but in one test at 150% Final
Cut exported the clip as `nearest-neighbor`, so check Video Quality after you
import. Camera footage has **not** been checked yet.

On 2026-12-23, in 13.0.1, captions from `transcript_to_captions` and both kinds of retake cut
opened in Final Cut on a generated clip, and the J-cut came back out unchanged. The new
`Trim > Detect Edits` leaves ordinary cuts in the XML, so every tool here reads them as it
reads any cut. [The run](fetch-validation.md).

On 2026-12-26, also in 13.0.1, a compound clip with a dissolve inside it, flattened by
`flatten_compound_clip` on a generated clip, went into Final Cut and came back out with every
cut and the dissolve in the same place.

## Does it work on my multicam project?

To build one: give `multicam_interview` the camera files and each person's mic, and it
lines them up by sound, cuts to whoever is talking and writes a real multicam
([how, and what was checked in Final Cut Pro](multicam.md)).

For a multicam you already have: multicam clips in the XML are read, including connected multicam clips on a gap
storyline, and the media tools open the angle files. That is reading and media
analysis; it is not a promise that every edit works inside a multicam angle. If
yours reads wrong, [open an issue](https://github.com/DareDev256/fcp-mcp-server/issues)
with a small XML sample.

## What does it cost?

The server is free and MIT licensed. You need an MCP client, and the AI plan or
model behind it is yours to pay for. The optional `gen` tools call paid video
services; they quote first and wait for a confirmation.

## How hard is setup?

One terminal command, for Claude Code:

```bash
claude mcp add fcpxml -e FCP_PROJECTS_DIR=~/Movies -- uvx fcp-mcp-server
```

[Quick Start](../README.md#quick-start) covers other clients.

## Can it transcribe my language?

Local transcription uses Whisper (the `[transcribe]` extra) and can write SRT.
On 2026-12-03 a short Japanese sample and a short Mandarin sample were each
detected and transcribed correctly with the `small` model. Both were clean
synthetic voices, so real footage will do worse. The default filler words are
English; pass your own list in `fillers` for another language.

## What leaves my Mac?

XML editing and local transcription run on your Mac. Your AI client receives
what the tools return, which can include file names, clip names and transcript
text. Choosing the ElevenLabs transcription backend uploads the media file, and
the `gen` tools send requests to the service you pick. Both are opt-in.

## What about footage search?

See [using it with Jumper](WITH-JUMPER.md).
