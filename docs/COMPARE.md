# When to use it, and how it compares

What this server is good for, what it is not, the other ways to drive Final Cut Pro with an agent, and how it sits beside SpliceKit and CommandPost. Moved out of the README in 0.40.0 without cuts. Back to the [README](../README.md).

## When To Use This

| Good For | Not Ideal For |
|----------|---------------|
| Batch marker insertion (100 chapters from a transcript) | Fine-tuning cuts (faster directly in FCP) |
| QC before delivery (flash frames, gaps, duplicates) | Colour, framing and motion (nothing here grades) |
| Data extraction (EDL, CSV, chapter markers) | Sound mixing beyond stems and role splits |
| Template generation (rough cuts from tagged clips) | Anything needing a scrub through the actual cut |
| Automated assembly (montages from keywords + pacing) | |
| Timeline health checks (validation, stats, scoring) | |
| Logging and search before the edit (scenes, transcript, shot search) | |

**Client notes or Frame.io comments to place?** [frameio-to-final-cut-pro](https://github.com/DareDev256/frameio-to-final-cut-pro) (Cut Review, built on this server's parser) writes them into the cut as Final Cut to-do markers on the right clips, then shows which notes the recut touched.

**Generating b-roll, inserts or title plates with AI?** The [Ultimate Image & Video Prompt Generator](https://prompts.tdotssolutionsz.com) builds the prompt for Veo, Kling, Seedance or Nano Banana, and its [face blur](https://prompts.tdotssolutionsz.com/blur-face-in-photo) cleans a still on your device before it goes in the cut.

## How It Compares

Several projects and apps now connect AI agents to Final Cut Pro. This table compares three approaches:

| | **fcp-mcp-server** (this) | [SpliceKit](https://github.com/elliotttate/SpliceKit) | [CommandPost](https://commandpost.fcp.cafe/) |
|---|---|---|---|
| Approach | Parses/writes FCPXML + official Apple events only | Patches FCP's binary to expose internal APIs | Accessibility scripting + Lua |
| Raw live control | Push-to-FCP, library inspection | Deepest (full internal API) | Deep (UI-level) |
| Survives FCP updates | **Yes — no patching** | Re-patch per FCP version | Mostly |
| Works on managed/corporate Macs | **Yes** | No (requires binary patching) | Varies (Accessibility perms) |
| Works without FCP installed | **Yes** (pure XML mode) | No | No |
| MCP server | **Yes, active** (this repo) | Yes (last release v3.3.9, 2026-08-29) | In development for CommandPost v3 ([FCP Cafe](https://fcp.cafe/), 2026-11-27) |
| Requires | Python 3.10+ | Patched FCP binary | CommandPost app |

Other routes to the same editor, described from their own pages (checked
2026-12-03; prices move, so follow the link). None was tested by this project:

| Tool | What it is | Price on its page |
|---|---|---|
| [Spellshot](https://spellshot.ai) | An AI editing extension inside Final Cut Pro | Free with your own agent, or US$20 a month |
| [AskEditor](https://askeditor.com/blog/claude-final-cut-pro) | A Mac app, in beta, that edits the open project | Free plan; paid from US$20 a month |
| [Cutler](https://cutler.miracontents.com) | A Mac app that builds a first cut and hands Final Cut a project | One-time licence, free trial |
| [ButterCut](https://buttercut.io) | Claude skills for selects and rough cuts, for several editors | Free core; Pro US$49 a year |
| [Jumper](https://getjumper.io/ai-agents/final-cut-pro) | Footage search over MCP; [works alongside](WITH-JUMPER.md) | Commercial, with a trial |
| [dreliq9/fcp-mcp](https://github.com/dreliq9/fcp-mcp) | Another open source Final Cut Pro MCP server | Free |

The editing apps' own makers, checked 2026-11-12: DaVinci Resolve 21.1 ships
a native MCP server ([Blackmagic's 21.1 notes](https://www.blackmagicdesign.com/support/content/readme/baf7c071c0524fbf8ccc961925c9f443),
updated 2026-09-08; reported as Studio only by secondary sources). Adobe says
MCP integrations come to Creative Cloud customers in early 2027
([Adobe, 2026-11-10](https://blog.adobe.com/en/publish/2026/11/10/explore-new-ways-create-across-creative-cloud-adobe-firefly-while-advancing-craft-precision-choice-control)).
Apple's Final Cut Pro [release notes](https://support.apple.com/en-us/102825)
through 13.0 list no MCP server (checked 2026-12-03), so FCPXML and
Apple events remain the sanctioned way in.

SpliceKit's runtime depth is genuinely impressive — if you're on your own Mac and comfortable patching FCP, it can do things XML never will. This project stays on the no-patch side so it runs anywhere, survives every FCP update, and can be trusted with client libraries. Full ecosystem analysis: [capability audit](CAPABILITY-AUDIT-2026-06.md).

## Ecosystem — XML Mode Today, Live Mode Next

This server is the **safe, offline layer** of FCP automation: no patched binaries, no
private APIs, runs on managed Macs, works without Final Cut Pro installed. It composes
with the live-control side of the ecosystem rather than competing with it:

- **[SpliceKit](https://github.com/elliotttate/SpliceKit)** by [@elliotttate](https://github.com/elliotttate)
  with [@latenitefilms](https://github.com/latenitefilms) — live in-process control of a
  patched FCP copy with its own ~200-tool MCP server. The deep edit engine here and the
  live hands there are complementary by design; an optional bridge to SpliceKit's local
  JSON-RPC endpoint is on this project's roadmap (see below).
- **[CommandPost](https://commandpost.fcp.cafe)** by [@latenitefilms](https://github.com/latenitefilms) —
  nine years of accessibility-layer FCP automation with a built-in WebSocket control
  surface; another candidate live backend.

The full ecosystem analysis and the dual-mode architecture plan live in
[docs/CAPABILITY-AUDIT-2026-06.md](CAPABILITY-AUDIT-2026-06.md).
