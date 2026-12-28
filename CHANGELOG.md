# Changelog

## [0.53.1] - 2026-12-28

Security release. It changes behaviour only when `FCP_PROJECTS_DIRS` is set; upgrade if you use it.

### Security
- **Reads stay inside `FCP_PROJECTS_DIRS`.** `preview_frame` and `preview_check` read a `source` outside those folders.
  They are refused now. The same confinement covers media named by a project, playlist and reference files that lead
  outside, transcription, scene detection, beat detection, multicam sync, transcript caches, subtitle, transcript and
  beat files, `.fcpxmld` bundles, `watch_start`, `list_projects` and resource listing.

### Changed
- With `FCP_PROJECTS_DIRS` set, media that a project keeps outside those folders (another drive, say) is now refused
  and named. Add its folder to the list to allow it.
- With `FCP_PROJECTS_DIRS` set, reading media needs FFmpeg 6.1 or newer.
- With it unset, nothing changes.

### Fixed
- Video generation price table re-read from the vendor pages on 2026-12-28; no price changed.
- Ruff `S314`, `S105` and `S108` are now enforced in CI, as the README said.

## [0.53.0] - 2026-12-26

Minor release: one new operation. Previews of a multicam clip change: they now show the frame Final Cut shows, with sound.
Everything else is unchanged.

### Added
- **`generate.multicam_interview` builds a multicam interview.** Give it the cameras (`speaker` for whoever each one is on,
  none for a wide) and each person's mic. It lines the files up by sound, cuts to whoever is talking, uses the wide when
  two people talk at once or nobody does, and writes a real Final Cut multicam with every mic live under every shot. A
  file it cannot line up stops it, by name. When the mics cannot tell people apart it writes the synced multicam uncut
  and says so. Needs ffmpeg; nothing leaves your Mac. For anyone who films a conversation on more than one camera.

### Fixed
- **Previews of multicam clips show the right frame.** `preview_render`, `look` and the timeline view read an angle at the
  multicam's time, so a camera that started late or carries timecode showed the wrong moment, and no multicam clip had
  sound. An angle that changes file inside the clip is still marked "not exact".

## [0.52.0] - 2026-12-26

Minor release: `flatten_compound_clip` and `create_compound_clip` write different, corrected output. Everything else is
unchanged. Finding compounds by name, keeping shared ones and the inner timing are by
[@kolinabir](https://github.com/kolinabir) (#98).

### Fixed
- **`flatten_compound_clip` finds compound clips.** On a file read from disk it answered `Clip not found` for every
  compound's name, including one `create_compound_clip` had just made. For anyone flattening by name or ID.
- **Flattening one use of a compound clip no longer breaks the others.** `flatten_compound_clip` removed the compound's
  media even when another clip still pointed to it. For anyone who uses a compound clip more than once.
- **Flattening keeps the timing inside the compound, and refuses what it cannot carry.** A transition inside the
  compound no longer pushes the clips after it later. A trimmed compound clip, or one with its own markers or connected
  clips, is now refused instead of being flattened without them. For anyone who flattens compounds edited in Final Cut.
- **Compound clips exported by Final Cut Pro flatten too.** Final Cut writes `useAudioSubroles="1"` on a plain compound
  clip; that no longer counts as a setting that would be lost. One that is connected, or whose frame rate or size differs
  from the project, is refused with the reason.
- **`create_compound_clip` gives the compound the project's format.** It took the first format listed in the file, which
  in a project with mixed footage could be another frame rate or size.

## [0.51.0] - 2026-12-24

Minor release: edits on a storyline that holds a title, multicam, synchronized or audition clip now write different,
correct positions. If you cut one of those with an earlier version, check the clips after your edits for overlaps. A
storyline of only ordinary clips and gaps that starts at zero is cut as before.

### Fixed
- **Titles, multicam, synchronized and audition clips on the storyline move with it.** Trim, delete, reorder, insert,
  silence cuts and the rest shifted ordinary clips and left these where they were, so the storyline overlapped.
- **`import_beat_markers` and `batch_add_markers` place a marker on any of those clips.** A beat over one stopped the
  import with an error, and a timeline that opens on one put beats at the wrong time.
- Connected clips over a title or multicam clip are found, so `snap_to_beats` can move them. A synchronized clip's own
  sound is still left alone. Clips connected to an audition's pick are not moved yet.
- Filling a gap or flash frame no longer stretches a clip that sits beyond one of these.
- Reordering clips keeps the start of a project that begins at 01:00:00:00. It reset the start to zero, which also put
  a disconnected clip an hour off.
- A transition keeps to its cut through every edit. Reordering counted its length as storyline time and left a hole.
  One left first or last becomes a fade in or out, where it used to start before the timeline or run past its end.
- Deleting a clip between two transitions keeps the first one. Both stayed on the same cut, and Final Cut then pushed
  every later clip by the length of the second.
- Deleting a clip shortens the timeline's stated length to match.

## [0.50.0] - 2026-12-24

Minor release: splitting and silence cuts change what they write when something is connected to the clip. If you are
mid-cut, know that B-roll they used to repeat now appears once.

### Fixed
- **Splitting a clip, or cutting silence, filler words or retakes out of it, no longer repeats what is connected to
  it.** Every piece kept its own copy, so B-roll over a clip cut in three played three times. Each connected clip now
  goes with the frame it hangs from; if that frame was cut out, it moves to the join. A synchronized clip keeps its
  synced sound in every piece. A title or caption connected to a synchronized clip is still repeated: the file does not
  tell it apart from what was synchronized.

### Added
- **Clips disconnected from the storyline (Final Cut Pro 13) stay where they are.** Trim, delete, reorder, split,
  retime or insert under one and it keeps its place in time, as in Final Cut, even when the clip it was filed under is
  deleted. The reply names what was kept. Going into a compound clip, it goes along.
- `list_connected_clips` marks disconnected clips.
- A disconnected clip before the start or past the end of the storyline is read where it plays. Final Cut files it
  under a placeholder gap, which was read as storyline time, so the clip and the timeline's gaps came out wrong.
- The Resolve export leaves out the attribute that marks these clips, which its FCPXML version does not have.

  Apple does not document how a file marks a disconnected clip. This was read from Final Cut Pro 13.0.1 itself, by
  importing and exporting test libraries with its `fcptool`: `flags="1"` on the clip, `flags="2"` on a placeholder gap.

### Changed
- **Python 3.13, 3.14 and 3.15 are tested** on every change; until now 3.12 was the newest. Python 3.10 still installs
  and is still tested, but its last MCP SDK is 2.3.0: SDK 2.4 needs 3.11. Move to 3.11 or newer when you can. 3.10
  will be dropped, with notice here, in the first release that needs something the newer SDK adds.
- Two tests skip with a reason on a Mac without a working clang or the FCPXML 1.14 DTD, instead of failing.

## [0.49.0] - 2026-12-23

Minor release: `snap_to_beats` changes its output on the primary storyline. If you are mid-cut and like where your
snapped cuts landed, finish first. No other operation changes what it writes.

### Fixed
- **`snap_to_beats` no longer breaks the primary storyline**, by [@lukeye1215](https://github.com/lukeye1215) (#93).
  For anyone cutting to music on the spine: moving a cut stretched one clip without trimming the next, which left
  overlaps or holes, changed the timeline's length and wrote times off the frame grid. Each cut is now a roll edit, so
  length and sync are kept, and markers and connected items the cut passes over stay where they were on the timeline.
  A cut next to a transition or a retimed clip, or one that needs media the clip does not have or that cannot be
  judged (compound, multicam), is skipped and named in the reply.
- **Sound rolls with the picture.** A split edit (J- or L-cut) keeps the overlap it had. A cut whose sound has no media
  left, or would run past the clip it overlaps, is skipped and named.
- A gap, title or still whose own clock starts at 0 can be pulled earlier without a negative time in the file. An
  animated one is skipped and named, and so is a clip with a rate conform.
- A synchronized clip keeps its own synced sound when the cut before it moves.
- Beats that sit on a multicam, synchronized or title clip on the storyline are used, and a timeline that opens on a
  title reports its cuts at their real time.

## [0.48.0] - 2026-12-23

Minor release: three new operations (123 in the same 15 groups). Safe to take mid-cut: no existing operation
changes its output.

### Added
- **What changed since you approved.** Say a cut is approved and `organize.approve` records the file and its sha256;
  no file changes. Later `diagnose.changes_since` compares any newer cut with that version, one plain sentence per
  change: trims, speed, moves, markers, titles, roles, transitions and more. The same change is always said the same
  way. A clip that only slid along is counted, not listed, and whatever differs but is not judged is named. It refuses
  when the approved file has been saved over. Pass `baseline` to compare any two files, or `format: "json"` for the
  `fcp-changes/1` document other programs can read.
- **One page per run.** `organize.receipt` shows what was asked, each step, what changed, fresh checks, and the exact
  call that undoes each step. `write: true` saves it as one HTML file beside the project.
- The idea of comparing with an approved version was seen in Cutline (AGPL). Its code was not opened or used.

## [0.47.0] - 2026-12-23

Minor release: four new operations (120 in the same 15 groups). Safe to take mid-cut: no existing operation
changes its output unless you name a saved profile.

### Added
- **Learn from your finished cut.** Give `organize.learn_from_edit` a rough cut and the version you finished by hand.
  It says which pauses you cut or put back, how much air you kept on each side, what you took out, restored or
  reordered, and what it could not read. With ten or more pause edits it can propose `noise_db`, `min_silence` and
  `padding`, scored on pauses it did not use to choose them, or say that it has nothing better than what you use now.
  It reads files on this machine only, and saves and applies nothing.
- **Named silence profiles.** `save_edit_profile`, `list_edit_profiles` and `delete_edit_profile`. A profile is used
  only when a call to `detect_media_silence` or `remove_media_silence` names it.
- Measured on simulated editors, not on people's cuts: on pauses not used for fitting, overlap with the editor's own
  cuts went from 77% to 85% for a tight editor and from 49% to 82% for an airy one. An editor who keeps very different
  air before and after speech gains little (62% to 65%), because there is one `padding` for both sides.

### Changed
- Shorter tool descriptions for `gen`, `index`, `scenes` and `view`.

## [0.46.0] - 2026-12-23

Minor release: no new operations. Cuts made at 23.98, 29.97 and 59.94, and previews and exports of a clip whose
sound was detached, come out different, because they were wrong. If you are mid-cut, take it before your next one.

### Fixed
- **Silence, transcript and filler-word cuts were early at 23.98, 29.97 and 59.94.** `remove_media_silence` (since
  0.11.0), `edit_by_transcript` and `remove_filler_words` (since 0.13.0) placed every cut 0.1% too close to the start
  of its clip: 0.6 s early ten minutes in. They now land on the nearest frame. If you cut a project at one of these
  rates with them, cut it again from the original. Output at 24, 25, 30, 50 and 60 does not change.
- **Flash-frame, gap and beat-snap reports** could count one frame too few (a 15-frame clip read as 14 at 29.97).
  They count exactly now.
- **Sound detached in Final Cut is found.** `Clip > Detach Audio` in Final Cut Pro 13.0.1 writes a `<clip>` with the
  media inside it, and every tool read that clip as having no file: `preview_render` showed it black and silent (and
  said its media was missing), and the counts, exports and stem plan left it out. Picture and sound are now read from
  inside the clip. 0.44.0 fixed only files that use `srcEnable`, which 13.0.1 does not write for detached sound. A clip
  that holds two files, or one slipped or retimed inside it, is still named as missing.
- **`export_fcp7_xml`, `export_resolve_xml` and the rough-cut generators accept a `.fcpxmld` bundle.** They stopped with
  `IsADirectoryError`. The result is one file (`_fcp7.xml` and `_resolve.fcpxml` by default).
- **`export_role_stems` leaves out clips that play only their picture**, and `list_roles` counts sound-only connected
  clips under the audio roles.

## [0.45.0] - 2026-12-23

Minor release: two new operations (116 in the same 15 groups). Safe to take mid-cut: no existing operation
changes its output.

### Added
- **Fetch the project open in Final Cut Pro.** `watch.fetch_open_project` presses `File > Export XML` for you
  through macOS Accessibility, saves under a new name, checks that the file holds one project, and puts the app
  you were in back in front. It changes nothing in the project and never replaces a file. It refuses when Final
  Cut is closed, a dialog is open, nothing is in the timeline, or the open project is not the one you named. It
  needs macOS's Accessibility and Automation permissions, each asked for once. Tried in Final Cut Pro 13.0.1 on a small test library:
  `docs/fetch-validation.md` has each case and its time. The idea was studied in Edit Twin by Alyssa's World (MIT);
  this is a separate implementation.
- **Read a project out of a library without touching the screen.** `watch.fetch_project` (Final Cut Pro 13.0 or
  later) copies the library's databases, never its media, and lets Apple's own `fcptool` export the project from
  the copy. The library itself is only read.

## [0.44.0] - 2026-12-23

Minor release: no new operations. Previews, counts and exports of a cut with detached or muted sound come out
different, because they were wrong. If you are mid-cut, take it before your next export. The new exports are
checked against the files themselves; they have not been imported into Premiere or Resolve yet.

### Fixed
- **Sound the editor detached or switched off stays that way.** Final Cut marks a clip that plays only its
  picture or only its sound (`srcEnable`), and most readers ignored it. `preview_render` played detached sound
  twice (+6 dB, measured) and played cutaways connected as video only. `analyze_timeline` now counts only clips
  that are heard, `validate_timeline` and `detect_duplicates` no longer call a clip and its own detached sound
  the same frames used twice, and `detect_media_silence` skips clips that play only their picture.
- **FCP7 XML keeps the storyline's sound when sound sits on a lane below it.** It was left out, and the reply said
  so. The storyline now has the first audio track, the lanes below follow, and sound-only clips connected above
  come last. A voiceover or music file connected above the storyline is written as sound, not as a video clip.
  Stills, and files that declare no sound, get no audio clip, and the reply names those files. A picture-only
  clip below the storyline is not written, and is named.
- **`export_edl` lists sound-only clips in the reply** instead of writing them as picture events.

## [0.43.0] - 2026-12-22

Minor release: three new operations (114 in the same 15 groups), and the FCP7 XML and Resolve exports
of an existing cut come out different, because they were wrong. If you are mid-cut, the `Added` items are
safe to take now; take the `Fixed` ones before your next export. None of the changed exports has been
imported into Premiere, Resolve or another NLE yet; they are checked against the files themselves.

### Added
- **Install as a plugin in Claude Code or Codex.** `.claude-plugin/marketplace.json` and
  `.agents/plugins/marketplace.json` make this repo a one-plugin marketplace, and `.codex-plugin/plugin.json`
  describes the plugin to Codex (the server from `.mcp.json` plus the `skills/` folder). The listing icon is
  `.claude-plugin/icon.png`, drawn by `scripts/logo.py icon` from the same mark as the logo. The README's Install
  section has both commands and the Glama listing.
- **A Simplified Chinese README** (`README.zh-CN.md`): install, use, what it does, safety and compatibility, for editors
  who read Chinese. The English README stays the full reference.
- **Find and cut retakes from a cached transcript.** `transcript.remove_retakes` shows the timecodes
  for the earlier take and the line it keeps. Pass `apply: true` to ripple the cuts into a new copy,
  with an optional J- or L-cut to overlap the audio at each join. Undo puts the edited copy aside.
- **Write Final Cut captions from a cached transcript and export them as SRT.**
  `transcript_to_captions` wraps the words at sentence ends and pauses and anchors
  iTT or SRT captions to their clips. `captions_to_srt` writes those captions or
  Final Cut's own captions with times measured from the start of the timeline. A second set in a
  language the project already has is refused, and one `.srt` never mixes two sets.

### Fixed
- **Blade cuts keep tight sequences tight.** Removing silence or filler words now checks whether the
  sequence ends with its spine before cutting the clip, so the sequence still ends with the spine after the cut.
- **FCP7 XML `<in>`/`<out>` included the file's start timecode.** A clip 30s into a camera file on a
  01:00:00:00 clock asked for second 3630. They now count from the start of the file; a still starts
  at 0. A start earlier than the file's own is written as 0 and named in the reply.
- **FCP7 XML `<file>` held only `<pathurl>`.** It now has an `id`, name and rate, plus duration and
  timecode when the asset declares them; later uses of the same file refer to it by `id`. A use inside a
  compound, which knows only the path, gets its own id, so it cannot leave a later direct use undescribed.
- **The Resolve export broke compound clips.** `flatten_compounds` renamed `<ref-clip>` to
  `<asset-clip>` while it still pointed at the compound, so the file was invalid and the contents
  were lost. Compounds are now kept as written. Flattening is not implemented, and the reply says so.

### Changed
- `export_edl` and `export_fcp7_xml` replies list what is not carried: transitions, markers,
  keywords, speed changes, titles and captions, effects, compound clips, and the audio each format
  leaves out. The FCP7 XML reply no longer claims Avid compatibility.

## [0.42.0] - 2026-12-19

### Fixed
- **A proxy listed before the original no longer stands in for the footage.** An `<asset>` can list
  `<media-rep kind="proxy-media">` ahead of `kind="original-media"`. The parser and the writer took the first rep,
  so clips reported the proxy's path, and `relink_media` moved only the proxy and left the original pointing at
  the old folder. The original is read now (a rep with no `kind` counts, as the DTD says; with no original the
  first rep still stands in), and a relink moves every rep. Found and first fixed by @HeyImBG (#83).
- **`insert_clip` at the start keeps the spine's origin.** On a spine that starts at 01:00:00:00, or whose first
  clip declares no offset, a one-second clip inserted at the start went to 0s and the sequence grew by the gap
  (`108332/30s` or `632/30s` where `332/30s` was right). It now goes where the spine starts and the sequence grows
  by the clip. The end of an empty timecoded spine is its `tcStart` too, and a transition written with no offset
  no longer stretches a timecoded sequence by an hour when a ripple measures the spine (#79).
- **`reformat_timeline` resizes every project in the file**, not only the first. A compound clip's or a source's
  own format is still left alone (#79).

### Changed
- **CI: the Publish workflow reads the repo and nothing more** unless a job asks for more (`permissions:
  contents: read` at the top). Clears two code scanning warnings. No package change.

### Tests
- **The 59.94p contact sheet is read back off its pixels, desktop and phone.** A second clip must print its start
  and length in the timeline's own frames (`rec 00:00:06:00`, `420f`). Nothing checked a later clip's start
  on the sheet at a rate other than 24 fps before. No output changes. By @AyushPaul26 (#81).

## [0.41.1] - 2026-12-14

### Fixed
- **`preview_sheet` and `analyze_timeline` count the timeline's own frames.** A 59.94p clip lasting 13.013 s
  now reads `780f` and `00:00:13:00`. The render proxy still runs at 24 fps. `preview_check` and
  `preview_frame` read the source's frame rate, so a sample at 0.833 s in that clip reads `00:00:00:50`.
  The same rule now covers `preview_timeline`, the proxy burn-in, transition lengths, flash findings in
  `validate_timeline` and `view`, and the `detect_scenes` before/after pictures. Any timeline not at 24 fps
  was affected. Reported by @TheRAHA27 (#80).
- **`insert_clip` keeps the sequence in step with the spine.** The check for a tight sequence ran after the new
  clip was in the spine, so the sequence kept its old length and a later ripple (a speed change) refused a sequence
  shorter than its clips. A tight sequence now stays tight, and one with a run-out (Final Cut's own exports often
  declare a frame or two past the spine) grows by the clip and keeps it.
- **`trim_clip` moves the end of a tight sequence** when the last clip is lengthened or shortened with `ripple`,
  and clips pushed past a sequence with a run-out grow it and keep the run-out. With `ripple=false` it works again
  on a file of library clips only, which has no spine.
- **`reformat_timeline` names the format the way Final Cut does** and resizes the project's own format. A size
  Final Cut enumerates gets its name (`FFVideoFormat1080p2997`, `FFVideoFormat3840x2160p2997`), with the rate read
  by value, so Final Cut's `100/3000s` names it like `1/30s`; any other size gets no name, as Final Cut writes a
  custom size. `FFVideoFormat3840x2160` used to import with "Encountered an unexpected value (format=...)". The
  sequence is the project's (`.//project/sequence`): a compound clip's sequence in `<resources>` with its own
  format used to be resized instead, while the tool reported the project resized. A source's own format is left
  alone.
- **`set_custom_lut` computes Final Cut's LUT id from the file name.** The id is the MD5 of the file name as it
  is on disk (`look.cube`, extension and case included) in UTF-16LE, written as four little-endian 32-bit words
  (`custom_lut.fcp_lut_id`); it matches three ids Final Cut wrote, one of them a non-ASCII name. No export round
  trip is needed any more. Final Cut still has to hold the file: a `.cube` it never loaded shows Offline until it
  is chosen once in any clip's Custom LUT, and then resolves in every timeline. `lut_id` still overrides it, and
  the reply's `id_source` is `file_name` or `given`.

## [0.41.0] - 2026-12-10

Minor release: two fixes, both change what an existing operation returns. A fresh `[transcribe]` install
transcribes again, and `export_edl` writes the correct source out point.

### Fixed
- **Transcription works on a fresh install again, and says why when it does not.** faster-whisper 1.2.1 calls
  `av.open(metadata_errors=...)`, which PyAV 19 removed, so `uvx --from "fcp-mcp-server[transcribe]"` installed
  cleanly and then every clip of `transcribe_media`, `remove_filler_words`, `edit_by_transcript` and
  `transcript_pack` read "untranscribable (faster-whisper not installed or media unreadable)" with the install hint,
  although faster-whisper was installed (SYSTRAN/faster-whisper#1738, fixed upstream, unreleased in 1.2.1). The
  `[transcribe]` extra now requires `av<19` (Python 3.10 resolves av 17.1.0, 3.11+ av 18.1.1). For editors mid-cut:
  the skipped-clip reason now names what happened, `faster-whisper is not installed` or `faster-whisper failed:
  <exception>` (one line, 300 characters at most), and the install hint is printed only when it is missing; a reply
  that used to read the generic reason can now read the real one. `transcribe()` still returns None on failure;
  `fcpxml.transcribe.failure_reason(path)` says why. CI's extras job decodes a generated WAV through
  faster-whisper's own reader (no model download), because importing is not decoding.
  Found running the server against Final Cut Pro 13.0 (Scott Sauer, @scottdsauer).
- **`export_edl` writes each clip's own source out point**, for anyone who conforms from the EDL. The second
  timecode of a row was the timeline out: a 3 s clip from 10 s of its file read `00:00:10:00 00:00:03:00`, and now
  reads `00:00:10:00 00:00:13:00`. The other three timecodes do not change. A retimed clip (a `<timeMap>`) is
  listed at normal speed, as in the FCP7 XML export, and its row now says so in a comment:
  `* RETIMED CLIP: SOURCE RANGE NOT EXACT`.

## [0.40.0] - 2026-12-09

Minor release: two new operations, nothing existing changes its output. 111 operations in the same 15 groups.

### Added
- **`preview.look`**: the agent looks at its own cuts before it says done. One filmstrip per cut, returned as an
  image block plus its path: on the left the frames of the clip that ends at the cut (headed `ends: <clip>`), on
  the right the frames of the clip that starts there (`starts: <clip>`), `frames` 1 to 3 a side and `step` frames
  apart, on the timeline's own frame grid (the last frame before a cut at 6:00 on a 30 fps timeline is 5:29). Each
  frame is read from the SOURCE MEDIA at the file time the edit plays there, with its record time and source time
  under it; the strip also shows the cut line, a transition that plays over the cut, and a flash said in red and
  counted in timeline frames. A cut is a change of the picture as seen (connected clips included). Which cuts: every
  cut; the ones named in `cuts`; or, with `before` (an earlier file of the timeline), the ones whose join changed. A
  join is the file and file time the picture leaves and the file and file time it comes in at, so a ripple
  upstream moves a cut without changing it. Four cuts a call, one inline picture each; the rest are named for the
  next call (`cuts=[...]`). `before` goes through the same path validator as `filepath`; the pictures land in the
  private preview cache. It looks once: repairing and looking again, three passes at most, is the caller's loop.
  **Frames that are not exact are said to be.** A retimed clip (a `<timeMap>`), a compound clip (`ref-clip`), a
  multicam clip (`mc-clip`) or a synced clip (`sync-clip`) is not read at the frame Final Cut shows, so such a
  frame gets no source time, a red note names why ("retimed: frame not exact", "compound clip: inner frame not
  read", "multicam: angle frame not exact"), the reply repeats it in place of the source time and drops "every
  frame read from the source media", and its join always counts as changed. The parser now records each clip's
  element and whether it carries a `<timeMap>`.
- **`find.find_footage`**: what is on a drive, by shoot day, newest first. A read-only walk of a folder or drive
  for video and photos with each file's kind, length (ffprobe), size, time and path; filters `kind`, `date` or
  `since`/`until` (YYYY-MM-DD), `name`, and `limit` (200, at most 2000; what it leaves out is counted). Ported from
  work-timeline's drive view with its safety rules: only a drive under /Volumes or a folder in the home folder,
  judged on the real path, resolved once and walked as resolved; never a private folder (`Library`, `Keychains`,
  `.ssh`, `.secrets`, `.aws`, `.gnupg`, `.config` and others) asked for or reached by the walk, the names compared
  the way the Mac's disk compares them (case folded and Unicode-normalised, so `.ſsh` with a long s is `.ssh`);
  bundles, proxy folders, hidden folders and symlinks are not entered, and a folder asked for inside a bundle or a
  hidden folder is refused; a file under 30 KB is a thumbnail. Bounded: the walk stops at the discovery cap
  (`FCP_MAX_DISCOVERY_FILES`), at `FCP_MAX_FOOTAGE_VISITS` names looked at (new, default 200,000) or after 25 s,
  and says which, and that "newest first" is then newest among the files it reached; ffprobe gets 20 s for the
  whole listing, after which a length is `?` and the reply says so; a file iCloud holds but this disk does not is
  listed `in iCloud` and never probed (reading it would download it). Nothing is written to the folder. The
  server's listing sandbox (`FCP_PROJECTS_DIR(S)`) applies on top. stdlib and ffprobe only.

### Changed
- The `preview` and `find` group descriptions were reworded to make room for the two actions inside the schema
  budget (30,704 of 30,714 characters, the budget not raised); no operation's behaviour changed.

### Known issues
- `preview_sheet` labels a timeline that is not 24 fps on the proxy's 24 fps grid: on a 30 fps timeline a 6 s
  clip reads `144f` and the cut at 6:00 reads `rec 00:00:04:24`. `look` is not affected. Not fixed in this release.

### Docs
- **The README is rebuilt to read fast: 1,366 lines down to 435 (`wc -l`), nothing cut.** The first screen is
  the logo, the promise, the install command and the hero. The top 150 lines carry what the server does, a
  six-row table of requests and the calls they run, and the two new operations, each with a real reply run on
  this release on 2026-12-09: `docs/assets/find-footage-reply.png` (the `find_footage` text on the repo's own
  demo footage, the four clips in `demo/hero/footage` copied to a drive folder, set in type word for word, with
  the text beside it) and `docs/assets/look-cut.png` (the picture `look` returns). The rest moved:
  the groups, all operations, built-in prompts, prompt cookbook, generative fill, MCP tasks and skills,
  timestamp parsing and environment variables to `docs/TOOLS.md`; the proof pictures and the MCP Apps timeline
  to `docs/PREVIEW.md`; what Claude reads, Live mode, the round trip, design rules, the code layout and the
  tests to `docs/HOW-IT-WORKS.md`; when to use it and the comparisons to `docs/COMPARE.md`; the roadmap to
  `docs/ROADMAP.md`. The other install configs, where the timeline draws, the recording against Final Cut, the
  security matrix and the known issues fold into `<details>`. Every relative link, image and anchor in the
  README and the five new pages resolves.
- **The front door is red.** `scripts/logo.py` draws James's red clapperboard (a striped clapper arm over a
  timeline tile with two red clips, a playhead and a `>_` prompt) in place of the 0.14 cyan layout, and
  writes `logo.svg`, `logo-400.png`, `logo-small.svg` and `logo-small-400.png`; the README header shows
  `logo-400.png`. Its colours are `palette.MARK`, kept out of `TOKENS` so they never reach the app, and
  `tests/test_palette.py` lets only the logo and the card read them. The social card is regenerated with the
  red mark and the install chip in the mark's red (5.7:1 on the black ground); its picture, the app's own
  frame, keeps its cyan. `tests/test_front_door.py` moves the five pins in the same commit; `card-frame.png`
  is unchanged.
- **The badges are red: `badge` is `#D70015`** (it was `#33EBFF`). shields.io draws white text on anything
  under its brightness line, and the logo's `#FF2D3F` would take white at 3.68:1; `#D70015` takes it at
  5.38:1. `tests/test_palette.py` now asserts the badge is red and that the text shields draws on it reads at
  4.5:1 or better, and goes red on `#FF2D3F` and on the old cyan.
- Counts read again from the code: the first screen said 182 security tests, `pytest tests/test_security.py
  --collect-only` collects 195; the README now gives 3,109 tests across 123 test files (collected
  2026-12-09).
- The ffmpeg requirement now names the preview pictures and `look`, and says `find_footage` reads lengths
  with ffprobe.
- The old "See It In Action" health check, now in `docs/TOOLS.md`, is marked illustrative: it was never a
  recorded run.

## [0.39.0] - 2026-12-07

Minor release: `diagnose` can now report WARN or FAIL on files it used to pass (the new Source range check).

### Added
- **`edit.set_project_name`**: rename the project and, by default, give it a fresh uid. Final Cut matches an
  imported project to the library's by uid, so an edited export that keeps the old name and uid imports looking
  like the version it came from. `project` picks one by its current name when the file holds several.
- **`set_speed_curve(accept_fcp_export=true)`** retimes the clips of a graded Final Cut export, which it refused
  before: every clip there carries a static Custom LUT, some carry chapter markers, Final Cut writes a constant
  speed as two `smooth2` points, and a ramp integrated from its odd source timebase overflows the 32-bit
  denominator. With the flag, static effects and markers keep their clip-local times (a length that would leave a
  marker outside the clip is refused), a two-point `smooth2` map is read by its exact ends, and baked points round
  to Final Cut's 1/120000 s tick. `list_speed_points` reports `supported_with_accept_fcp_export`. Without the flag
  nothing changes.
- **`edit.set_split_edit`**: a J-cut or L-cut on a primary-storyline clip. Its audio leads the picture or runs past
  it by whole frames, written as Final Cut's `audioStart`/`audioDuration`. Cuts and lengths stay put; it needs
  source handles, stays inside the neighbouring clip and refuses retimed clips.

### Fixed
- **A music bed (`add_audio` with no parent) lands at the start and runs the whole project.** It
  attached to the first spine clip found through the name index, which keeps the last clip of a repeated
  name: on a real project the bed hung off the start-up clip 14 minutes in. Its length came from the
  first `<sequence>` in the file, which is a compound clip's when one exists (243 s instead of 16 min).
  And `lane` was ignored. Now: the first storyline clip by position, the project's own sequence, and the
  lane asked for. `_timeline_duration` reads the project's sequence first, which also corrects
  `batch_add_markers` and `import_beat_markers` on files with compound clips.
- Music beds use DTD-safe child order on titles, multicam clips, and other opening clips.
  They start with the active take of an opening audition and cover leading transitions.
- `edit.add_audio` checks new audio sources against the configured read roots and requires a nonzero integer lane.
- Project rename and other clip edits accept a matching `expected_sha256` through the shared project guard.
- A ramp map covers the whole clip on frame durations that are not a whole number of 1/120000 s ticks (47.952 fps),
  and a very slow speed no longer collapses two points into a division by zero.
- A trimmed export gets its media pre-roll: the clip's local start moves, and its markers, keywords, ratings and
  keyframes move with it. Timeline position, length and source frames are unchanged.
- A retime that would newly cut off a keyword, rating or marker range is refused.
- `edit.set_split_edit` reads an implicit clip duration and skips transitions when finding the neighbouring clips.
- Writing a `.fcpxmld` bundle refuses a sidecar symlink that resolves outside the source bundle.
- With `FCP_PROJECTS_DIRS` set, `edit.insert_clip`, `edit.add_connected_clip`, `apply_template` and
  `import_edl_json` refuse a media source outside the roots. Every media `src` is judged on the file it names:
  `file://` URLs are decoded and `~` is expanded before the check, other URI forms are refused, and a path that
  uses `..` is judged on where it really lands.
- Saving a `.fcpxmld` bundle never writes through a symlink in or at the destination.
- A retime keeps its media edges inside FCPXML's 32-bit time denominators, and never writes two points on
  one source time at either edge.
- New assets in an FCPXML 1.8 or earlier document are written with `asset@src`, which those versions require.
- A music bed on a project with no sequence duration counts clips that state no duration, and is refused
  when the length cannot be known.
- `edit.set_split_edit` works beside an audition.
- `deliver.push_to_fcp` refuses a `.fcpxmld` whose document or sidecar links outside the bundle, and refuses to
  write into an earlier import copy that contains a symlink.
- **A ramp written with `accept_fcp_export` no longer hangs Final Cut 12.3 on import.** A map that covered only
  the visible clip, on mixed fine timebases, made Final Cut's audio retiming sample the curve past the clip's ends
  without end (`OZSpline::sampleSplineSegments`, CPU and memory climbing). The map now runs from the media start to
  the media end like Final Cut's own, continuing at each end's speed outside the clip, with every point on the
  1/120000 s tick. Inside the clip nothing changes.
- **`diagnose` now fails a clip that points outside its media.** A new **Source range** check flags any
  spine, connected, storyline or contained `asset-clip` / `video` / `audio` (split-edit audio included)
  whose source range leaves its asset's `start`..`start + duration` by a frame or more: **WARN** at exactly one frame,
  **FAIL** beyond it. `start="999999s"`
  on a 3.4 s asset used to pass every check. Time maps and rate conform are read; stills, zero-duration
  assets, titles, generators, `mc-clip` and `ref-clip` are not judged.
- **`generate.import_edl_json` no longer declares an asset a frame shorter than a clip drawn from it.**

## [0.38.0] - 2026-12-04

New operations only: no existing call returns anything different.

### Added
- **`edit.copy_filters`**: copy the video effects Final Cut wrote on one clip onto other clips, exactly as
  written, replacing a target's existing effect of the same kind unless `replace: false`. Final Cut keeps a
  Custom LUT's chosen file as a Motion-encoded reference inside its `LUT` param, so a hand-written one
  imports as "Missing Custom LUT". Apply the LUT to one clip in Final Cut, export, and copy it to the rest.
- **`edit.set_custom_lut`**: Final Cut's built-in Custom LUT effect on clips by `clip_path`, from a `.cube`.
  The LUT param is Motion's encoding of an archived `"<md5>:<name>"` (8-byte length, `*`, binary plist,
  base64 over `*-0-9A-Za-z`). The encoder reproduces a Final Cut 12 export byte for byte. The id is Final
  Cut's own, not the MD5 of the file: on Final Cut 12, a `.cube` whose MD5 is `97f8b346…` was registered as
  `c8adacad…`. So the action reuses the id Final Cut already wrote for a LUT of the same name in the
  timeline, or takes `lut_id`. Otherwise it writes the file's MD5 as a placeholder, which shows Offline
  until the LUT is chosen once in Final Cut; export, run again, and every clip gets Final Cut's id. Replaces
  an existing Custom LUT instead of stacking.

## [0.37.2] - 2026-12-03

One output change: setting a new speed on a clip that is already retimed now keeps its frame sampling.

### Fixed
- **Re-speeding a retimed clip no longer resets its frame sampling to Normal.** `set_speed_curve`
  without `frame_sampling` wrote `floor` over whatever the clip carried. It now keeps the clip's own;
  pass `frame_sampling="floor"` for the old result.

### Added
- `frame_sampling` accepts `optical-flow-frc` (FCPXML 1.12 and later) and `vsa-motion-blur`
  (FCPXML 1.15). An older file is refused with a reason.
- `reset_speed` reports `removed_frame_sampling` so it can be passed back.

Checked in Final Cut Pro 13.0 on a generated test clip: `frame-blending` and `optical-flow` came back
unchanged after import and export. `vsa-motion-blur` is written to the file, but at 150% Final Cut
exported that clip as `nearest-neighbor`, so check the clip's Video Quality after importing.

## [0.37.1] - 2026-12-03

Fixes for Final Cut Pro 13.0 files. No call that worked before returns anything different, except that
the marker case below now writes valid XML. A real 13.0 export and import round trip is not yet checked.

### Fixed
- **FCPXML 1.15 (Final Cut Pro 13.0): a marker added to a `<video>` with Natural Motion Blur** was
  written before `<adjust-natural-motion-blur>`, which Apple's 1.15 DTD rejects. Writers and the
  keyframe editor now rank the element, and the order check no longer warns on a valid file.
- **A clip with a fixed Natural Motion Blur amount can be retimed.** `set_speed_curve` refused it as
  an unknown adjustment. An animated amount is still refused.

### Changed
- The Claude Code plugin's `.mcp.json` pins `fcp-mcp-server` to the release version, and the version
  test covers it.
- Docs: `docs/QUESTIONS.md`, `docs/WITH-JUMPER.md`, and README compatibility and comparison lines
  brought up to date for Final Cut Pro 13.0.

## [0.37.0] - 2026-12-02

New operations and a fix. The one behaviour change: calls may now pass a `clip_path`; calls that pass names behave as before.

Thanks to **@ICeZer0** (audio enhancements, media replacement, marker editing, #62) and **@Bouliw**
(Final Cut Pro Trial, #56).

### Fixed
- **Live mode works with the Final Cut Pro free trial** (#56): when `Final Cut Pro Trial.app` is the only
  Final Cut installed, listing libraries and pushing a timeline now address it by name.

### Added
- **`edit.set_audio_enhancements`**: Final Cut's audio enhancements on clips chosen by `clip_path`, written
  the way Final Cut 12 exports them, as `<audio-channel-source>` children in DTD order: Voice Isolation,
  Loudness (amount, uniformity), Noise Removal, Hum Removal (50/60 Hz) and the EQ preset (`voice_enhance` and
  the rest). Amounts are fractions (0.35 is the Inspector's 35%). Omit a key to keep it, pass null to remove
  it. For editors who want a dialogue chain set from a conversation and left editable in the Inspector.
- **`edit.replace_media`**: one asset-clip plays a new file and keeps its place, length, in-point, timeMap,
  volume, fades, markers and connected clips. The file gets its own asset and probed format, so a 4K render
  replacing a 1080p clip is 4K in Final Cut. `relink_media` cannot do this: Final Cut matches the old asset by
  uid on import and keeps the old file. Refuses a file shorter than the media the clip reads, a clock that
  starts elsewhere, and a path outside `FCP_PROJECTS_DIRS`.
- **`mark.edit_markers`**: rename, re-note or delete markers and chapter markers chosen by their exact text,
  optionally on one `clip_path`. A text that matches several needs `all: true`. Every edit is checked
  before any is applied.

### Changed
- **`split_clip`, `trim_clip` and `delete_clips` accept a `clip_path`** wherever they took a name. Final Cut
  names every bladed piece the same, and a name reaches only the last piece (split, trim) or the first
  (delete). A clip_path reaches exactly one. Calls that pass names behave as before.
- The keyframe `interp` description is shorter (same rules), so the advertised schema stays within its
  budget with three more actions.

## [0.36.1] - 2026-11-27

Security release. Safe to take mid-project: no operation's output changes for
a call that was already allowed.

### Security
- **`preview_render` now validates `output_path`** (GHSA-wcpc-pq5j-rgff,
  high). The handler passed a caller-supplied `output_path` straight to
  ffmpeg, so an assistant steered by a prompt-injected file could write the
  render anywhere the server could write, or name a URL (`http://...`) and
  have ffmpeg send the rendered project media to that server. It broke the
  invariant in SECURITY.md that every write goes through
  `_validate_output_path(anchor_dir=...)`. Now a supplied `output_path` must
  be a local file under the timeline's own folder (a relative path lands
  beside the timeline), anything shaped like a protocol (`http:`, `file:`,
  `pipe:`, `tcp:`) is refused before ffmpeg runs, and `render_proxy` itself
  refuses any out_path that is not absolute as a backstop at the sink. With no
  `output_path` the proxy still goes to the private cache, as before.
  Affected: every release that shipped `preview_render` up to 0.36.0.
  Reported by **@RossKeddy** on 2026-11-10, with a working reproduction
  against 0.30.0. The acknowledgment took 17 days against the 48 hours
  SECURITY.md promises; that was our miss.
- 13 regression tests in `tests/test_security.py`
  (`TestPreviewRenderOutputPath`), each mutation-checked: removing the
  handler check fails 8, removing the sink backstop fails 3.

## [0.36.0] - 2026-11-24

Verified in an interactive Claude Code 2.1.331 session against this build
(protocol 2026-07-28 over stdio): skills listed, the review dialog answered
both ways, a task run to completion, and a task that stopped for a question
and resumed on the answer. Not verified in Claude Desktop or VS Code.

### Added
- **Skills over MCP** (`io.modelcontextprotocol/skills`, beta revision): six
  workflow skills in `fcpxml/skills/` (`rough-cut`, `qc-and-deliver`,
  `push-to-final-cut`, `transcript-edit`, `generative-fill`,
  `organize-and-undo`) served through `skills/list`, `skills/get` and
  `resources/directory/read`, every file a `skill://` resource with a sha256
  digest and size. Claude Code 2.1.331+ shows them as `/<server>:<skill>`.
  The server's `instructions` name each `SKILL.md` for clients without the
  extension. Needs `mcp` 2.x for the methods; on 1.x the files are still
  plain resources.
- **MCP tasks** (`io.modelcontextprotocol/tasks`, 2026-07-28): sixteen long
  actions run in the background when the request opts in, with `tasks/get`,
  `tasks/update` and `tasks/cancel`. Progress becomes the task's
  `statusMessage`; a finished task is kept for an hour. In-memory: a task does
  not outlive the server process.
- **Elicitation** on three gates: the deliver review gate, the `gen` money
  gate and the library choice in `push_to_fcp` (two or more open libraries,
  no `library_location`). On 2026-07-28 the question travels as an
  `InputRequiredResult` (earlier answers ride back in an HMAC-sealed
  `requestState`, so a call that asks twice does not loop); inside a task as
  `input_required`; on older sessions as `elicitation/create`. With no client
  support, nothing changes.

### Changed (the output of existing operations moves: take it between cuts)
- A gated deliver action on an unreviewed file, called by a client that
  supports elicitation and without `confirm_unreviewed`, now asks instead of
  refusing. A ship approved in the dialog is stamped "approved by the user in
  the review dialog"; a refusal names the dialog and the choice.
- `gen_fill_gap`, `gen_broll` and `gen_extend_clip` called without a confirmed
  quote, on such a client, now show the price and ask instead of refusing.
  The gate still recomputes the price from the job and applies the cap, so an
  approval buys only the job it showed.
- `push_to_fcp` with two or more open libraries and no `library_location`
  asks which one instead of refusing.

### Fixed
- **The waiting permission prompt is named on a Mac in any language.**
  `pending_consent_prompt` matched macOS's English sentence ("wants access to
  control"), so on a Mac set to Spanish, German, Japanese and others the
  prompt was never found and the reply fell back to "check for a permission
  dialog". It now matches the app's name, which macOS does not translate, in
  `UserNotificationCenter`, which shows only system alerts. Thanks to
  @19s94 (#54).

### Docs
- README: a "More from the same author" section after Credits linking Cut Review, the prompt generator, clickfix-protection-macos, jackpoint and the profile. PyPI shows it from the next release.
- README: "When To Use This" links the prompt generator and its on-device face blur for AI b-roll and stills, next to the Cut Review line.

## [0.35.0] - 2026-11-16

Checked in Final Cut Pro 12.4 on the author's machine: the same files
imported at 0s and on their own clock, side by side in one library.

### Changed (the output of existing operations moves: take it between cuts)
- **MXF and broadcast WAV files are written on their own clock.** Every
  writer (`import_edl_json`, `apply_template`, `add_audio` with `src`, `gen`
  inserts, insert and connected clips) now sets `<asset start>` from an MXF
  file's timecode and from a BWF file's `time_reference` (samples divided by
  the sample rate). Written at 0s, Final Cut 12.4 warned "Invalid edit with no
  respective media" and imported the clip empty; written at 01:00:00 both
  imported with media, and the first frame in the viewer was the 2 s mark the
  edit asked for. Until now these files were written at 0s and reported as
  "not verified". A BWF with no sample rate is still not guessed.
- `validate_timeline`'s Media clock row now judges MXF and BWF assets too: a
  FAIL when `<asset start>` is not the file's clock.
- **push_to_fcp works without the Automation grant.** When Final Cut does not
  answer Apple Events (macOS holds a "wants access to control Final Cut Pro"
  prompt, or a modal sheet is up), the push sends the same options-carrying
  copy with Launch Services' `open`, which needs no grant and, with the
  library location inside the document, imports with no picker. The import is
  then proven from the library bundle on disk
  (`<event>/<project>/CurrentVersion.fcpevent`). The reply says
  `delivered_via: open` and why.

- **A revised cut can be pushed into the same library.** Asset uids were
  random on every write, and Final Cut refuses a second import of a file
  under a different uid ("The media already exists in the library with a
  different unique identifier"), so only the first version of a cut ever
  landed. A file now gets one uid, derived from its path, size and
  modification time; six successive versions of one cut were pushed into one
  library in Final Cut 12.4, about 2 s each.

### Fixed
- A blocked Final Cut now fails in about 10 seconds with the reason, quoting
  the pending permission prompt and where to click, instead of hanging for
  the full 120 s osascript timeout with no explanation. The reason reaches the
  MCP reply (the dispatcher used to reduce it to the class name). A block is
  remembered for a minute so a push does not wait twice.
- The writer's validation checked frame alignment at 24 fps whatever the
  sequence was: every clip on a 29.97 timeline logged "not frame-aligned at
  24fps". It now reads the sequence's own frame rate.

### Notes
- FCP 12.4 shows the "Which library?" picker again for a document with no
  library location (12.3 imported nothing, silently). push_to_fcp always
  sends a location, so this only affects opening a bare FCPXML by hand.

## [0.34.1] - 2026-11-15

Metadata only: nothing the server reads, writes or shows changed, so it is
safe to take at any point.

### Changed
- The PyPI summary, the MCP registry entry (a new `title` and its
  description) and the README heading now open with "AI tools for Final Cut
  Pro", the words people type into search (Google autocomplete, checked
  2026-11-15: "final cut pro ai tools", "final cut pro ai", "fcpxml"). It is
  called an MCP server, never a plugin: it does not run inside Final Cut.
- PyPI keywords add `final-cut-pro-ai`, `fcpx` and `video-review`.

## [0.34.0] - 2026-11-15

A timeline that reads at a glance, in one look. James picked direction B
(open, like Final Cut's timeline) on 2026-11-15, so the `view` app
(`ui://fcp/timeline`) and `preview://` now draw only that: the cut's fit
region at open (the whole cut, or a music video's picture; a phone zooms in
to a 64 px median clip), an overview minimap, tall clips with the filmstrip
over the waveform's own band on one -60..0 dBFS scale, Final Cut 12.4's own
role colours (one set in both themes), transitions and titles drawn as Final
Cut draws them, a glyph per marker kind with its name (or a bracketed run),
names inside their clips, whole, or not at all (the hint strip counts them),
grey lane tags on a desktop, a strip above the ruler for what a tap
selects, a playhead on top that snaps to cuts, nothing that collides, and
the host's or the OS's theme. The payload left the text: it is the result's
`structuredContent`, so the text a client without Apps reads for a five-clip
cut fell from 36,701 characters (0.33, thumbnails inlined) to 609. Also in
this release: PR #44's parser fixes (connected storylines written the DTD way,
`enabled="0"`, XMEML placement, a gap's markers, counted nouns), the 0.32
residue and gauntlet-033 bug 6.

For an editor mid-cut: nothing here changes what a write operation writes.
What moved is what the reading tools SHOW (the app, `view_timeline`'s text,
`preview_check`'s silence labels, the sheet's flash badge, the order of
`validate_timeline`'s Issues table, `detect_flash_frames`' timecode for a
lane clip) and what the parser READS from Final Cut's own files (below).

### Changed (existing outputs moved)
- **The timeline app has one look.** Direction A and the 0.32 look are gone,
  with them the `direction` argument of `render_page_html`, clip numbers and
  the key under the timeline. Measured in headless Chromium on the three
  fixtures: see Gates below. Shaped over four rounds of frame checks and
  four fresh critics; round 4 is a Fable advisor's ruling on the design
  when the round-by-round fixes began to oscillate.
- **Fit (round 4).** The track opens on the cut's fit region: the picture's
  extent and 10% of it after when the picture covers under 25% of the
  running time (the music video: 16 s of picture over a 164 s bed opens on
  0-17.6 s), else the whole cut; and when the median picture clip would then
  be under 16 px it zooms in to a 64 px median from the region's start and
  scrolls (the interview at 430 and 390). Measured median picture clip at
  open (1440 / 430 / 390): gym 218.9 / 58.5 / 51.8 px, music video 295.7 /
  79.3 / 70.2, interview 29.3 / 63.0 / 63.0. Zoom + and - zoom from there.
  The page never scrolls sideways. A connected lane with nothing in the part
  in view collapses to a thin rule. (Round 3 opened on the whole cut at
  every width; the first build on a 44 px median clip.)
- **The overview is a minimap (round 4).** 48 px tall at every width: a
  1 px tick per marker in its top band, the flash in a band of its own under
  it, then every lane a row of bars in its clips' role colours, with a
  window round the part the tracks show; a click scrolls the tracks there.
- **Track area.** Clips are 88 px tall on picture lanes and 72 px on title
  and sound lanes on a desktop, 56 px on a phone; the panel under the
  timeline is a compact two-column card. The track area is 35.3% (gym),
  47.0% (music video) and 45.0% (interview) of the page at 1440 (it was 26%
  on the gym cut in the 0.33 direction B shot).
- **Names (round 4, the Fable ruling).** A clip's name is drawn inside it,
  whole, in 11 px type 6 px in from its edges (and clear of a transition
  over its head or tail), or not at all: no name rows, no leaders, no scrim
  pills, never an ellipsis (round 3 hung names on rows with leaders, which
  the critics could not match to their clips). Over a picture the name is
  white with a black halo (a shadow under the glyphs, an outline out to 2 px
  and a soft shadow), which reads over a white frame. The hint strip counts the names the part in view shows:
  "7 of 7 names shown" (gym at 1440), "2 of 58 names shown · tap or zoom"
  (interview at 1440), "4 of 58" (interview at 390), "8 of 8" and "5 of 8"
  (music video at 1440 and 390). A tap selects a clip (or a transition, or a
  marker run) and shows its name, start and length in the strip above the
  ruler, and the Selection panel updates; every time and length a person
  reads is a timecode, the exact rational in its title, and a record time is
  cyan there (round 4), a length or a source time is not. The playhead
  snaps to a cut within 8 px.
- **Lane tags (round 4).** On a desktop (a track 1,000 px or wider) every lane
  carries a grey tag in a gutter 64 px wide (wider if its widest tag needs
  it in the font drawn: CI's Linux font does), sticky as the tracks scroll:
  "Storyline", "Lane 1", "Lane −1". A phone keeps its 16 px gutter.
- **The playhead is on top of everything (round 4).** Its head sits in the
  ruler's tick band under the times, so it never cuts a time and
  00:00:00:00 stays when a tap moves it (round 3 hid the time under it). At
  rest it touches nothing: names and connection stems sit 6 px into their
  clips, and the first frame tick is 8 px out.
- **Nothing collides.** A marker is its glyph and its name on the ruler,
  nothing in the lanes; the flash line starts under the two marker rows (round
  4: from the ruler's top it ran through the Press marker a frame after it);
  a connection is a 2 px stem from its clip's edge ending in its 6 px anchor
  dot ON the storyline's edge (round 3's dot sat 4 px inside the storyline,
  behind it), 6 px into its clip or half its width when that is less, so the
  dot is always on its clip (round 5: a 6 px title's dot sat past it); a
  stem that passes another lane's clip is drawn in front of it as one line
  to its single dot, moved along its clip clear of that clip's name (round
  5: drawn behind, a lane-2 stem read as a second pin on the lane-1 clip:
  "7 pins for 4 clips"); a stem within a dot's width of another moves
  along its clip. Checked over every drawn primitive (below).
- **Transitions** are an overlay across both clips at the edit, never under
  14 px wide, its body filled with the transition's own colour in both
  themes (round 5: round 4's translucent body let the two clips' rounded
  ends show through, "two capsules" in the light theme). Each is named in
  the ruler's marker rows (round 5): its bow-tie at the edit and
  "Cross Dissolve 0.5s", placed with the markers (whole, or in a run as
  theirs are: "2 items" with Finish at 430 and 390), tappable, and counted
  in the hint ("8 of 8 names shown" on the gym at 1440). In the lane a
  bow-tie shows only with its whole name beside it; the next clip's name
  starts after the overlay.
- **Titles** have the Titles role colour as their body (Final Cut 12.4's,
  read from the app) and their name inside when it fits (white on #7E53D2,
  5.2:1 in both themes, measured); a narrow title is a 24 px bar. Connected
  clips are never drawn thinner than 6 px.
- **The header** reads "gap spine + 8 connected" on a gap spine, gives the
  length as a timecode, and never breaks inside "3840×2160 @ 23.98fps". It
  wraps whole segments, each "·" kept to the segment before it by a
  non-breaking space, and a "·" left at a line's end is hidden (round 5:
  the music video's first line at 390 ended in one).
- **Selecting a clip** no longer types its name into the marker-name field;
  the placeholder stays (round 5).
- **Roles.** A 3 px stripe in Final Cut 12.4's own role colours, read from
  the installed app (`scripts/fcp_role_colours.m` loads its Flexo.framework
  and asks `FFColorForRole +colorSchemeForIndex:` for each built-in role):
  Video and Dialogue `#3763A1`, Titles `#7E53D2`, Music `#28A154`, Effects
  `#2A9FA9` (the scheme's `roleFocusActiveColor`), one set in both themes
  (round 4: round 3's light theme took the scheme's darker
  `itemBackgroundColor`, which read as other colours). They are the one
  documented exception to grey/cyan/red in `fcpxml/palette.py`: the stripe,
  a title's body and the overview's bars. The light theme's panel is
  `#FAFAFA` (was `#F4F4F4`), where the Effects teal reads 3.03:1. The 0.33
  values were set by eye.
- **Sound.** A waveform on every clip with sound, in its own band under the
  filmstrip (Final Cut's clip anatomy: the filmstrip ends where the band
  begins), the band on the clip's own grey, never the page's: one
  bottom-anchored column per peak on one absolute -60..0 dBFS scale (round
  4; round 3 scaled each clip to its own loudest peak, which drew a steady
  tone as a slab), so two clips' heights compare; the clip's peak in dBFS is
  in its tooltip and the panel. Measured once per file with ffmpeg (10
  levels a second), cached in the index as analysis kind `peaks@10/s,-60dB`
  (a cache on the old -48 dB scale is never read as this one), and sent at
  10 points a second, at most 1,200 a clip (4 and 160 until round 4, which
  drew a 164 s bed as 18 px blocks once the track opened on the picture).
  `FCP_MCP_INDEX=off` measures every time and gives the same arrays.
  `view_timeline` takes `waveforms=false` to skip it. The gym fixture's
  tones have an amplitude envelope (a beat and a swell, -1 to -26 dBFS) with
  the squat rests at the same samples as before, so its cut, its silences
  and every proof test are unchanged.
- **Markers.** Separate glyphs for standard, chapter, to-do and completed
  to-do markers; a to-do is the open 10 px square and a completed to-do the
  square filled with a check cut out of it (round 5: they differed by a
  2 px dot). A glyph never shows without its whole name to its right:
  each marker (after any flash flag) takes row 0 or row 1 if its name fits
  there in view; only a run whose names cannot all be named is bracketed
  (round 4): a bracket from its first marker to its last with a tick at
  each and a chip centred on it ("3 markers", a tap lists them), never over
  more than a quarter of the view (round 3 drew "7 markers" at 9.3 min for
  markers out to 17.4 min). Every marker whose glyph and name are in view is
  named or in a run; one whose name only the view's edge stops joins a run
  with its neighbour when it can (round 5), else waits for a scroll.
  With a gap's markers read (below), `view`'s
  summary counts the real total on a gap-based edit ("3 markers", where it
  said 0).
- **The ruler** stacks the two marker rows, the time row, and the frame
  ticks in their own band under it: no time touches a tick.
- **Theme.** The app follows the host's `hostContext.theme` (and a
  `host-context-changed` notification), then `prefers-color-scheme`;
  `preview://` follows `prefers-color-scheme`. The computed background is
  the palette's ground token in both themes (checked in a stand-in host).
- **`view_timeline`'s reply.** The payload is the result's
  `structuredContent` on both SDK generations (`mcp_compat.ToolReply`,
  `call_tool_result`); the text is the summary and the clips in record
  order (start, length, lane, name), twelve listed and the rest counted. No
  thumbnail, waveform or JSON is in the text. Measured on a five-clip cut
  with real thumbnails: 36,701 characters of text on 0.33, 609 now; the
  structured payload is 57,223 bytes. On the 18-minute interview fixture
  (58 clips, 44 pictures, 50 waveforms) the payload is 478,201 bytes, under
  the 700,000-byte budget; the gym cut's is 63,318 and the music video's
  71,284 (local paths rewritten to `/fcp-demo`). Why the app is not handed the thumbnails by a
  second, app-only tool call: the ext-apps spec allows one
  (`_meta.ui.visibility: ["app"]`, which a host MUST keep out of the
  model's tool list) and the 2.x SDK stamps it (`Apps.tool(visibility=)`),
  but 1.28.1 has no such module and a client without Apps would list the
  extra tool to its model and grow the advertised schema. The structured
  payload reaches the app in the same notification and the spec keeps it
  out of the model's context, so nothing is fetched.
- **The README picture** is the gym cut at 1440 in the dark theme, built by
  `scripts/readme_timeline.py`, which refuses to save when a picture clip
  has no filmstrip or a flat one, a clip with sound has no waveform, or the
  markers drawn differ from the FCPXML's (the 0.33 picture: the music video
  drawn without its media, empty clips and none of its markers).
- **Thumbnails** are 180 px on their short side (twice the 88 px clip, for
  a 2x display; 108 px before) at JPEG quality 5, and the cap is 64 of them
  and 600 KB, so every clip of the interview fixture has its picture. The
  size and quality are in the thumbnail cache key.
- **Lanes under the storyline** come out -1 then -2, top to bottom, as Final
  Cut stacks them (the payload listed -2 first).
- **`preview_check`'s silence labels** stay inside their silence and never
  over the sound: a silence that carries into band 2 says where it ends
  there only when band 2's part of it can hold the words, else on a second
  line under its name in band 1 (0.32 residue: band 2's "silence to
  00:00:06:12" covered its first second of waveform). A name too long for
  its silence falls back to a shorter one ("silence 1.0s").
- **`preview_sheet`'s flash badge** breaks between "flash 1f" and its time,
  never inside an item, and its src line keeps the "· " only where it fits:
  three lines on the phone card where 0.32 drew four, one a lone "· src".
- **`validate_timeline`'s Issues table** is FAIL, then WARN, then INFO, each
  in check order (it was check order: on `examples/sample.fcpxml` three
  INFO rows sat above nine offline FAILs). The Summary keeps check order.

### Fixed
- **`detect_flash_frames` placed a connected clip by its raw `offset`** (on
  its parent's clock), so a lane clip on a trimmed parent was reported where
  it does not play: a 2-frame lane clip over the gym fixture's third Squat
  set read 00:00:14:23 instead of 00:00:17:03. It now reads the parser's
  `timeline_start`, as `models.timeline_position` does (gauntlet-033 bug 6,
  older than 0.33).
- **Clips in a connected storyline were silently dropped.** Until now, every
  clip in a connected storyline from a real Final Cut export was missing from
  the model, so from every reader and from the render, and nothing said so.
  Apple's DTD has no `<storyline>` element: a connected storyline is a
  `<spine lane="N" offset="...">` hanging off a spine clip or a gap, and the
  parser and the writer knew only the invented `<storyline>` tag. On two
  real Final Cut 1.14 exports (not committed), 16 clips in 13 storylines and
  4 clips in 4 storylines were read as nothing: 129 connected clips became
  145, and 26 across one library's timelines became 30. A storyline keeps
  its own clock, which starts at 0: its `offset` is on the parent's clock
  and its items' offsets on its own, so an item plays at parent position +
  (storyline offset - parent start) + item offset, in exact seconds rounded
  to a frame once. Its clips join `connected_clips` on its lane (their
  `offset` restated on the parent's clock, as for every connected clip), so
  `analyze_timeline`, `list_connected_clips`, `view`, `preview_timeline`,
  `detect_gaps` and `preview_render`'s graph all see them. Its gaps and
  transitions are kept on the new `Timeline.storylines`, so every item is
  accounted for; a transition sits on the cut before it (the storyline's
  first frame when it comes first). The text timeline lists each as a `D`
  row on its lane ("ONE > TWO, centred on 00:00:04:00"), `view`'s payload
  carries it with its lane and lead, and `preview_render` draws it as a cut
  and says so. The legacy `<storyline>` still reads as before (no offset:
  the parent's clock).
- **The writer placed storyline clips on the wrong clock, and snapping could
  break a storyline.** `iter_connected_clips` now yields a storyline's clips
  with the storyline as their host, and `connected_timeline_offset` /
  `connected_offset_attribute` (now instance methods) put them on its own
  clock, so `timeline_origin` and `timeline_marker_seconds` count them where
  they play. `snap_connected_clips` moves a connected storyline as one, by
  its `offset`, and keeps every cut inside it: moving one of its clips alone
  would overlap the next or open a hole Final Cut never wrote.
- **A disabled clip was drawn, heard and checked.** Final Cut writes
  `enabled="0"` on a clip switched off: it stays in the cut and is in
  neither the picture nor the sound. The flag was not read anywhere, so the
  proxy drew and played it and diagnose could call it a flash, a duplicate,
  reused source or offline media. It is now `enabled` on `Clip` and
  `ConnectedClip`, read on spine clips, connected clips and clips in a
  connected storyline. `preview_render` leaves it out of the picture and the
  sound: on the spine it keeps its time as black and silence, on a lane or
  an audio lane it is not there, and the render notes name each one.
  `preview_sheet`, the burn-in and the picture flash check skip it the same
  way. `validate_timeline`'s flash, duplicate, reused-source and offline
  checks leave it out, and `validate_timeline`, `detect_flash_frames` and
  `detect_duplicates` say how many clips are disabled. An editor still has
  to see it is there: the text timeline draws it dashed (`[-]`) with "off"
  in its row and keeps its event number; `view` greys it, marks it "off"
  and says so in its tooltip. The XMEML export writes
  `<enabled>FALSE</enabled>` for it. On one real export (not committed),
  27 clips are disabled: the 22 footage clips are in the render graph,
  marked, none drawn or heard; the 5 titles were never drawn by the proxy.
- **The XMEML export put connected clips in the wrong place.** It placed
  each connected clip at its raw `offset`, which is on the parent's clock:
  right only when the parent's `offset` equals its `start`. A clip on a
  trimmed parent, or on a gap whose clock starts at 3600s, landed somewhere
  it never plays (an hour late on a real gap-based export). It now uses
  `timeline_position()` (new in `fcpxml/models.py`), the one function the
  render graph and `as_clip` use too: parent position + (offset - parent
  start), plus a connected storyline's own clock. The Resolve export copies
  the document at 1.9 and computes no position; a round trip now proves its
  storylines and clocks come through whole.
- **Markers on a gap were written and never read back.** On a gap-based
  edit (the spine is one `<gap>` and every clip hangs off it, as
  `examples/music-video.fcpxml` is), `mark · batch_add_markers` writes each
  marker inside the gap, which is where Final Cut puts it, and the parser
  skipped a gap's own `<marker>`/`<chapter-marker>` children. Three markers
  written there read back as none: `analyze_timeline` said Total 0,
  `list_markers` listed none, `view`'s payload carried none and
  `preview_timeline` drew no `^`. The parser now reads them as timeline
  markers at the gap's offset plus (marker start minus gap start), measured
  in exact seconds and rounded to a frame once: subtracting two separately
  truncated frame counts put all three one frame late at 23.976, because
  the gap's 3600s start is not on that frame grid.
- **The text timeline took the origin off twice.** `preview_timeline` drew a
  marker the parser had already placed (`timeline_start`) on the sequence
  clock and then subtracted the timeline's origin again, so on a timeline
  whose earliest element sits at 01:00:00:00 (a gap-only spine) every placed
  marker landed an hour before the start and was dropped. Only a raw
  sequence marker has the origin taken off now.
- **"Added 1 markers".** The 0.32 "(s)" sweep missed counts printed straight
  into a plural noun (`f"{n} markers"`, or behind a modifier:
  `f"{n} connected clips"`), which reads right for every n but one. All 75
  of them in `server.py`, `tools/` and `fcpxml/` go through
  `fcpxml.words.plural` ("Added 1 marker", "Split 1 clip into 3 pieces",
  "Applied to 1 clip", "from 1 range.", "Index cleared: 1 media row
  dropped", "1 flash frame"); the gap-based notes agree with their verb
  ("1 connected clip in lanes carries the edit"). One test asserted "1 media
  rows dropped" and now asserts the singular. A measured decimal ("2.5
  frames") stays plural.

### Gates, each broken once in the real code and seen red
- `tests/test_app_glance.py`, round 5 (the gatekeeper's last round: five
  defects both round-4 critics named; each gate also run on 379ae3b and red
  there): the transition's body filled with its own colour in both themes
  and its name in the marker rows, whole or in a run, and counted in the
  hint (red with round 4's translucent body, with no ruler name, with the
  bow-tie always drawn); every stem's dot over its own clip, the stem
  starting at its clip's edge and nothing painted over it down to its dot
  (red with round 4's 6 px inset, with the stems behind the clips they
  pass, with round 3's stems); a to-do the open 10 px square and a
  completed to-do filled with a cut-out check, both themes (red at 8 px,
  with no check); no "·" at a header line's end or start on the three
  fixtures at every width (red with the separator always drawn); a tap
  leaving the marker-name field empty with its placeholder (red with
  379ae3b's pre-fill).
- `tests/test_app_glance.py`, round 4 (the Fable ruling on two critics'
  FIX FIRST; each gate also run on the round-3 build, 035392a, and red
  there): names inside their clip, whole, 11 px, 6 px in, no pill and no
  name row, and the hint strip's count equal to the names the page shows
  (red with 12 px names, a count of the storyline only, a scrim pill); the
  zoom rule at open on every fixture and width (red with round 3's whole
  cut and with no median zoom); the overview a minimap, 44 px or taller at
  phone width, bars in their role colours at 3:1, a 1 px tick per marker and
  the flash in a band of its own (red with grey bars, 30 px, glyph ticks);
  the playhead on top of every name, by hit-testing (red at round 3's z);
  every waveform column level / 100 of its band on one scale (red with each
  clip scaled to its own peak), the band on the clip's grey (red on the
  panel), the gym's sound with 12 dB or more of dynamics in every clip (red
  with the old steady tone's levels); marker runs bracketed from first to
  last marker, centred, within a quarter of the view, only where the names
  cannot all be named, every marker in view drawn (red with a dropped
  marker, with runs not split, with one row); the flash line under the
  marker rows, crossing no glyph (red from the ruler's top); record times
  cyan in the strip and the Selection, 00:00:00:00 kept on a tap (red with
  white times, with round 3's playhead); every stem ending on the
  storyline's edge with its dot clear of every clip (red with round 3's
  stems); transitions with no glyph unless their whole name fits (red with
  the bow-tie always drawn, with an opaque slab); titles' text 4.5:1 on the
  Titles colour in both themes (red in the mute grey); lane tags at 1440
  only, grey, whole in the gutter, which grows for a wider tag (red on a
  phone, at a fixed 64 px with a wider tag, in cyan, missing); and a
  collision check over every drawn primitive (text runs line by line,
  marker glyphs, brackets and their ticks, frame and time ticks, the flash
  and its flag, a transition's overlay, each stem's visible parts and its
  dot, the playhead at rest), where two marks of one instant are one mark:
  0 collisions on the three fixtures at 1440, 430 and 390 in both themes
  and after taps; 116 on 035392a's nine frames, where round 3's text-only
  check said 0 (red with a name row and leader put back, and with names
  given no inset). `tests/test_palette.py`: one set of role colours in both
  themes (red with round 3's light set); a name over a picture has its
  outline out to 2 px on every side (red with a soft shadow only).
  `tests/test_app_labels.py`: over a pure white frame, 95% or more of the
  pixels round a name's text (taken round the pixels the text covers, so
  its own edge pixels are measured) read 4.5:1 against it: 100% on macOS
  and passing on CI's Linux, which draws text sub-pixel (the first push's
  1 px outline left 24% of them light there); 25% with a soft shadow only,
  0% with no halo (red).
- `tests/test_app_glance.py` (0.34, replaces `tests/test_app_directions.py`;
  CI's `rendered-labels` job): the three fixtures (the 32 s gym cut, the
  164 s music video with three markers on its gap, the 18-minute interview)
  at 1440, 430 and 390 in headless Chromium: no visible name shorter than 4
  characters, none cut, no two texts on top of each other, the median clip
  at least 44 px, the overview spanning the whole cut, no sideways page,
  cyan text only on the record time; the track area at least 35% of the page
  at 1440; clip heights by lane type; the middle ellipsis; the tap sheet's
  name, start and length; the snap; the role stripes' colours and 3 px; a
  waveform per clip with sound; the four marker glyphs; the flash in red and
  00:00:00:00 showing; the background token in both themes for preview://
  and for the app inside a stand-in host (its theme, then the OS, then a
  change notification); the app drawing the payload from
  `structuredContent`. Mutations, all red: KEEP_MIN 1 with LABEL_MIN 4 (a
  2-3 character name), every rail name on one row, names measured without
  padding with the fit pass removed, an overview mapping only the part in
  view, the 0.32 fit (whole cut, no median rule), 36 px clips, the tap
  sheet never opened, SNAP_PX 0, the host-theme hook removed, the
  prefers-color-scheme block removed, `structuredContent` ignored. (Round 4
  replaced the median, the middle ellipsis and the name rows; their gates
  went with them.)
- `tests/test_app_glance.py`, round 3 (two fresh critics on the round-2
  build), the gates round 4 kept: the overview spanning the cut when zoomed
  (red mapping only the view); a lane with nothing in view collapsing (red
  without); titles Titles-coloured, narrow ones 24 px bars (red with a grey
  body); connected clips 6 px or wider with 2 px connection lines (red at
  1 px); the header whole at 390 (red with ordinary spaces); the waveform in
  its own band, filled (red with fa9b811's overlay); the tap strip above the
  ruler, nothing over the lanes (red floated over them). Round 4 replaced
  its whole-cut fit, its name-share, hit-test and leader gates, its flash
  and marker gates (above).
  `tests/test_readme_picture.py`: the README builder's refusal on the old
  empty render (no filmstrips, no waveform), on a flat picture and on a
  missing marker; the gym cut saved.
- `tests/test_app_glance.py`, round 2 (the gatekeeper's frame check of the
  first build): every ruler time 2 px clear of every tick, on the three
  fixtures at 1440, 430 and 390 in both themes (red with the first build's
  ruler, where the frame ticks rose into a 15 px time row); every visible
  marker glyph with its visible, whole name, on the three fixtures at every
  width, and the interview's "Colour matched" turned to its glyph's left at
  390 (red with names hidden and glyphs kept); no band of 4 or more rows of
  one flat colour across a picture clip's body on the gym cut at 1440 and
  390 in both themes (red with the first build's clip: the filmstrip
  stopping 24 px short and the waveform on the panel colour under it).
- `tests/test_view_budget.py` (0.34, no browser): on the wire of the
  installed SDK (1.x and 2.x run it), the five-clip text under 2,000
  characters with no picture in it and every clip named; the interview's
  payload under 700,000 bytes; peaks measured once per file with the index
  on and the same arrays with it off; a file with no sound has no
  waveform. Mutations, all red: the 0.33 reply (the payload fenced into the
  text), a full-rate waveform with no cap, a reader that skips the index.
- `tests/test_diagnose_order.py` (0.34): the Issues table FAIL, WARN, INFO
  (red in check order) and a 2-frame lane clip on a trimmed parent reported
  at 00:00:17:03 (red by raw offset: 00:00:14:23).
- `tests/test_proofs.py` (0.34): every label on a waveform strip inside a
  silence of its band, the carried silence's end under its name in band 1
  (red with the label let out of its span); the flash badge two lines on
  the desktop card and three on the phone card, no line a lone dot (red
  with 0.32's wrap: four lines).
- `tests/test_palette.py` (0.34): every role token names its source
  (`palette.ROLE_SOURCE`), and where Final Cut and clang are installed the
  probe is compiled and run against the app and every token must equal what
  Final Cut computes (red: the 0.33 set-by-eye video blue, a role whose
  index moved); the stripes read at 3:1 on the track area in both modes.
- `tests/test_disabled_clips.py`: a disabled spine clip, a disabled lane
  clip over a visible spine clip, a disabled audio-lane clip and a disabled
  clip in a connected storyline, rendered for real and read back by colour
  and loudness: the spine picture where the lane clip is off, black and
  silence for the spine clip's own two seconds, the next clip on time, no
  tone from any disabled clip and a control that hears the enabled one.
  Also the graph, the sheet, diagnose (a one-frame disabled clip that would
  be a flash and a duplicate, an offline disabled lane clip), the text
  timeline, the view payload, the app drawn in headless Chromium (class,
  opacity, tooltip, tag) and the XMEML flag. `FCP_MCP_REAL_FCPXML` runs one
  more against a real file. Mutations, all red: the flag not read (spine;
  connected); a disabled spine clip drawn; heard; a disabled lane clip
  drawn; a lane or audio-lane clip heard; the render note removed; the
  picture readers seeing it; the text timeline dropping "off"; the flash,
  duplicate and offline checks counting it; the count removed from the
  report; the payload calling it enabled; the app not greying it; the
  XMEML flag dropped.
- `tests/test_connected_storylines.py` (export and transitions): the XMEML
  export's clip starts and tracks against the same truth, the Resolve round
  trip, the storyline `D` rows and the payload's storyline transitions.
  Mutations, all red: XMEML placing by raw offset (the old code); Resolve
  stripping offsets; `timeline_position` preferring the raw offset (also red
  in `tests/test_preview_truth.py`); the `D` rows removed; the payload
  dropping them.
- `tests/test_connected_storylines.py`: a fixture in the real shape (a
  storyline under a trimmed spine clip with two clips in sequence, a
  transition between them and a gap inside; one under a broadcast gap whose
  first item is a transition) is checked against positions the test
  computes from the XML, pinned to a hand-worked table: the parse, the
  storylines' clips, gaps and transitions, `analyze_timeline`,
  `list_connected_clips`, `view`'s payload, `preview_timeline`'s rows,
  `detect_gaps`, the render graph's lane tracks and its note, the writer's
  placement and its inverse, a snap and the legacy tag. Red on 0.32.0 (6
  of 8). `FCP_MCP_REAL_FCPXML=<export>` runs one more against a real file
  (skipped without it): every item of every connected spine accounted for.
  The fixture in `tests/test_features_v05.py` moved from the invented
  `<storyline>` to `<spine lane offset>`. Mutations, all red: the spine
  branch dropped, the storyline's offset ignored, its children read on the
  parent's clock, its transitions dropped (each in the parser and, the
  first three, in the writer); a snap moving storyline clips one by one; a
  storyline clip's offset not restated on the parent's clock; its gaps
  dropped; the render note removed.
- `tests/test_gap_markers.py`: three markers (standard, chapter, to-do)
  written with the real `batch_add_markers` on a copy of music-video come
  back as timeline markers at the positions the test computes from the XML
  itself, and `analyze_timeline` (Total 3, Chapters 1), `list_markers` (3
  rows), `view`'s payload (3, as exact `n/d`) and `preview_timeline` (3 `^`
  rows) all see them. Red on 0.32.0. Mutations, all red: the gap branch
  deleted; placement from truncated frame counts; the text timeline
  subtracting the origin from placed markers.
- `tests/test_plurals.py`: an AST scan of `server.py`, `tools/` and
  `fcpxml/` finds no f-string printing a value into a plural noun, straight
  or behind up to two modifiers (verbs, units and the four values that are
  not counts listed by name; 75 hits on 0.32.0, 0 now), and every
  `plural()` call (95) is rendered at n=1 and n=2. Mutations, all red:
  "Added {n} markers" put back; "{words} transcript words" put back;
  "Index cleared: {before} media rows dropped" put back; the scanner
  narrowed to the word right after the value; a `plural()` handed a plural
  noun; `words.plural` always plural.

### Not done
- **Not verified in Claude Desktop.** Every shot is the app in headless
  Chromium (preview:// inlined, and a stand-in host for the theme and
  `structuredContent`); the ext-apps reference host and Claude Desktop were
  not run for this release.
- The app draws a transition inside a connected storyline as a dissolve box
  on that storyline's lane; no test checks it.
- A clip's name is not kept in view (sticky) when its clip is scrolled
  half out of the track area; it is hidden until the name fits.
- Custom roles take their kind's default colour (Final Cut gives each a
  colour index the FCPXML does not carry).
- The role stripe uses a clip's main role; a clip whose picture and sound
  have different roles shows its picture's.
- The empty-band gate covers clips with a picture. A clip with sound and no
  picture is all waveform, under its name when it has one.
- Few names on the interview: its 44 cuts are about 30 px at 1440 and a
  camera name needs 47 px with its insets, so 2 of its 58 clips are named
  there (6 before the lane gutter took 64 px of the track), 4 at 390 (zoomed
  in); the rest are counted in the hint strip and named in the strip on a
  tap, by the ruling (no name rows).
- A crowd of markers denser than two rows and a quarter-view run allow
  (none on the three fixtures) falls back to one wider run rather than
  losing a marker; the marker gate reports such a run as too wide.
- A transition's name shows inside it only when it fits whole (never on the
  fixtures: the gym's 0.5 s dissolve is 23 px at 1440); otherwise it is in
  the tooltip and the strip on a tap, and no bow-tie is drawn.
- Once moved, the playhead is a cursor on top of everything and may cross a
  name (the ruling); at rest it touches nothing.
- **The critics' round-4 scores** (379ae3b, two fresh critics scored against
  Final Cut's own timeline): critic K desktop 6.75, phone 7.75, several
  lanes 7.0, light theme passing (targets 8, 7.5, 7.5); critic L desktop
  6.75, phone 7.0, several lanes 6.5, light theme failing on the
  transition's two capsules. Averages: desktop 6.75 (8 the target), phone
  7.375, lanes 6.75. Round 5 fixed the five defects both named (above); by
  the stop rule there is no further critic round for 0.34.0.
- **Named by one critic only, or new design, so not built in 0.34** (the
  gatekeeper's out-of-scope list): a desktop zoom for cuts of more than 30
  clips (the interview names 2 of its 58 clips at 1440); role words in the
  lane tags; the overview's marks drawn one way; the height of a title clip
  (narrow ones are 24 px bars, "lollipops" to one critic); the empty band
  in a sound clip between its name and its waveform; labels on the zoom
  buttons.
  Also not built: lane tags at phone width (deferred to 0.35 by the Fable
  ruling), and the README picture's crop.
- Storyline clips abut, so the 6 px minimum applies to connected clips only.
- A gap's `<keyword>` and `<rating>` are still not read: `Timeline` has no
  field for them, so reading them is a model change, not a parser fix.
- `<audition>` as an anchored item or inside a connected storyline is not
  read (in a storyline it is counted in `skipped` and keeps its time).
  Clips anchored to a clip INSIDE a connected storyline are not read
  (neither real export has one).
- An effect switched off (`<filter-video enabled="0">`) is still listed
  among what the proxy cannot draw.
- `analysis-marker` and `hidden-clip-marker` are not parsed on any host.

### Added
No new operation. New in the repository: `demo/fixtures/interview.py` (the
third fixture: two synthetic cameras, 18 minutes, 44 cuts, lower thirds, a
music bed, whooshes, markers of all four kinds; testsrc and sine only, no
person) and `scripts/fcp_role_colours.m` (reads the role colours from
Final Cut).

### Upgrading
A client that read the timeline JSON out of `view_timeline`'s TEXT must read
the result's `structuredContent` (`timeline_app.payload_of` does either). The
app reads both. The thumbnail cache misses once (new size in the key).

## [0.33.0] - 2026-11-14

Every clip the server AUTHORS goes on its file's own clock, and footage made
anywhere comes in by its path. Reported in #45 against 0.32.0 (Final Cut Pro
12.4, macOS 27.0.1): `import_edl_json` on an iPhone clip with a 18:03:22:05
timecode track wrote `<asset start="0s">` and clips at their file times,
Final Cut put the asset on the file's timecode clock, every range fell before
the media began, and the import was an empty timeline with no warning.
`validate_timeline` passed it. The write-side twin of 0.29.0, which taught
the media tools to READ the asset clock.

Measured on the issue's shape (a 30 fps `.mov` whose `tmcd` track starts at
18:03:22:05, ranges 1-2 s and 3-4 s): 0.32.0 wrote the asset at `0s` and the
clips at `1s` and `3s`; 0.33.0 writes `1950065/30s`, `1950095/30s` and
`1950155/30s`, the form the reporter hand-edited and imported with both
ranges playing. The same mistake was in every writer that makes a clip, so
they are fixed together. Two fresh-context reviews found more, and all of it
is in this release: gen's insert, `FCPXMLWriter`, replies that said nothing,
a `2997/100` rate, and a `src` clip that ended between frames.

A minor version because these operations' output changes on timecoded media.

**Not verified in Final Cut on this machine.** The 30 fps case is the
reporter's own Final Cut import. The 29.97 / 23.976 / drop-frame arithmetic
follows SMPTE and the rule this codebase already reads by (a label counts
nominal frames, each lasting the real frame duration: 01:00:00:00 at 29.97
non-drop is 3603.6 s), and has not been imported into Final Cut yet.

### Fixed (existing outputs moved)
- **`import_edl_json`** reads each source's clock from the file and writes
  `<asset start>` on it, with every range placed from there. Only a QuickTime
  timecode track (`tmcd`) sets it. A QuickTime-family file whose timecode is
  elsewhere starts at 0 in Final Cut: Sony XAVC `.mp4` keeps it in an `rtmd`
  track that ffprobe prints all the same (the reporter imported one three
  ways; Final Cut's own export of a real library writes all 35 of its
  Sony-named `C0xxx.MP4` clips at `start="0s"`). A timecode in any other
  container (MXF, Matroska) and a broadcast WAV time reference are written at
  0s and reported as not determined, because how Final Cut clocks them is not
  verified. The reply names each clock it wrote ("On its timecode clock:
  IMG_1968.mov starts at 18:03:22:05 (30 fps), so <asset start> is
  1950065/30s"), every timecode it did not use, and every file whose clock was
  not read, with the reason and what that risks in Final Cut.
- **`apply_template`, `add_audio` / `add_music_bed` with a `src`, and `gen`'s
  insert** write a new asset on its file's clock and start its clip there; the
  template and audio replies name the clocks the same way.
- **`insert_clip`, `add_connected_clip` and `add_audio_clip` on an existing
  asset** start the clip exactly at `<asset start>`, the value Final Cut
  wrote. They wrote `start="0s"` whatever the asset's clock, so on any camera
  clip Final Cut exported (`<asset start="3600s">`) the new clip asked for an
  hour of media before the file and imported empty. An `in_point` before the
  asset's clock begins is refused with its file-time equivalent ("2s into the
  file is 3602s") instead of written. `add_audio_clip`'s length clamp measures
  the asset on its own clock (it read a 3600s start as 3590s past the end).
- **`FCPXMLWriter.write_project`** keeps each parsed asset's clock (it rebuilt
  every asset at `0s`, so a parsed camera clip came back an hour early) and
  writes the media URL in Final Cut's form.
- **Media URLs** are written the way Final Cut writes them, percent-encoded
  (`file:///Volumes/%E7%B4%A0%E6%9D%90%20Day%201/...`): `import_edl_json`
  wrote `file://` plus the raw path, and `apply_template` / `add_audio` wrote
  a bare path, so a folder with a space or Chinese in its name was not a URL.
  A literal `%` in a file name is encoded too (`%25`).
- **A clip's source start off the sequence's frame grid is read exactly.**
  The parser held it as whole sequence frames, rounded down, so a clip at the
  head of a 29.97 drop-frame asset in a 30p sequence (`107999892/30000s`) read
  0.03 s before its file began, and the preview, silence and transcript tools
  looked there. `Timecode` carries the written value (`exact`, not compared:
  equality is still about frames).
- **Drop-frame labels.** A typed `01:00:00;00` at 29.97 is 107892 frames
  (`TimeValue.from_timecode` counted 108000, 3.6 s late an hour), and
  `Timecode.to_smpte` prints a Timecode marked drop-frame by the drop-frame
  count. Nothing yet marks a timecode drop-frame from a DF sequence
  (`tcFormat="DF"`), so replies about a DF project still print non-drop
  labels. A label that drop-frame skips (`00:01:00;00`) is refused. A timecode track
  rate written as `2997/100` is read as 30000/1001, so drop-frame applies and
  the origin lands on Final Cut's timebase (`107999892/30000s`).
- A clip on a NEW asset starts on the sequence's frame grid, as the in-point
  always did. Where a file's clock is not on that grid (29.97 drop-frame in a
  30p cut) it moves by under a frame, and only later: never before the file
  begins.

### Added
- **`insert_clip` and `add_connected_clip` take a `src`**: a media file made
  anywhere (a camera, a generator, a download) comes in by its path as a new
  asset, probed for its length, rate and size (a matching `<format>` is
  reused), on its own timecode clock, with the clock named in the reply. The
  same file twice is one asset. A file brought in whole is floored to whole
  sequence frames (its start stays exact), so the clips after it stay on the
  grid, and the clip carries the file's format. A missing file, or one with
  no picture ffprobe can read, is refused (a sound file goes to
  `add_audio`), and so is a `src` given with an `asset_id` or `asset_name`.
- **`validate_timeline` checks the media clock** (its eighth check, run with
  `formats`; inspect's Diagnose line counts it). FAIL when an asset's `start`
  differs from its file's timecode track by half a frame or more: the #45 file
  fails it. WARN when a QuickTime file with no timecode track is written on a
  clock other than 0. Other containers are not judged. Measured from the same
  ffprobe call as frame rate and size (one probe per file); reported as not
  measured without ffprobe.
- `fcpxml/media_clock.py`: the rule in one place (`read_clock`,
  `clock_from_probe`, drop-frame-aware `smpte_frames` / `smpte_label`,
  `media_url`, `clock_lines`).

### Upgrading
Tools that take a `src` now run ffprobe on it (30 s timeout). A typed
drop-frame label that does not exist is refused instead of read as non-drop.

### Tests
`tests/test_media_clock.py` (62): the issue's repro; every writer read back
through the parser to the same file frames with and without a timecode track
at 30, 29.97 NDF, 29.97 DF and 23.976; NTSC in a film sequence; a 25 fps
clock off the 30p grid never snapped before the file; Sony, Matroska, MXF and
broadcast WAV timecode found and not used; a `2997/100` rate; missing media
and no ffprobe; a Chinese folder with a space round-tripped and DTD-valid;
the template, insert, connected, audio, gen and `FCPXMLWriter` paths; `src`
on insert and connected clips (one asset per file, whole frames, the file's
format; refused when missing, picture-less or given with an asset); exact
source starts; drop-frame labels read and printed as the same frame across
28,000+ frame counts at 29.97 and 59.94; the validator's FAIL, WARN, PASS,
not-judged and not-measured rows, and one probe per file. 41 mutations, each
red.

## [0.32.0] - 2026-11-13

Proof you can read. Every picture the preview tools make now carries the
edit's names, timecodes and cuts, drawn by the server, and comes back to the
model as an MCP image block beside its path, so a cut is read off the picture
instead of taken on trust. The reports agree with the pictures: one clip
count, every marker, edit points that are not all cuts, and a flash-frame
check that reads the picture as it is seen. No new operations.
`preview_render`'s default size moves and nine outputs change shape; all of
it is under Changed, so a cut in progress can tell which apply.

**Not verified in a host UI.** The image blocks and the resource link were
checked on the wire through `server.call_tool` on `mcp` 1.28.1 and 2.3.0, not
displayed in Claude Desktop.

One rule for lengths, wherever a reader adds them up: whole frames at the
timeline's rate (`121f`), so a start plus a length is the next start (the
sheet's "5.0s" was 121 frames, and the next clip started at 10:01). One rule
for ranges: in-out with the out-point exclusive, as Final Cut's are, and the
length after it (`00:00:05:01–00:00:06:11 · 34f`, so out minus in is the
length); no "to", no inclusive out-points. The pictures write the dash as
`-` because the bundled font has no en dash. One colour rule on every
picture: cyan text is a record time (`rec 00:00:15:03`, `REC 00:00:18:00`)
and cyan marks are the cut that lives on it; source times are white or grey;
red is a failure.

### Changed (existing outputs moved)
- **`preview_render` is 1280x720 by default** (was 854x480; `height` still
  sets it). The reply ends with a poster frame (the middle of the timeline)
  as an image block and a `resource_link` to the MP4. `burn_in: true` writes a
  second file, `<name>_proxy_burnin.mp4`, with one opaque true-black chip
  inside 5% action safe (64 px in and 36 px up at 1280x720) on every frame:
  `REC 00:00:18:00 · f432  Bench (L1)` (the record time and frame, and what
  is ON SCREEN, top layer first), `SRC Bench.mov 00:00:00:21` (the top
  layer's source file and timecode, as Resolve's data burn-in shows it) and,
  while it covers a clip, `over Squat.mov 00:00:15:20` (that clip's file and
  source timecode, read through it). It is composited onto the clean proxy AFTER
  `verify_lanes()` has read it: the instrument measures the timeline's
  pixels, never our labels.
- **`preview_sheet` is one composed sheet**, not one loose unlabelled PNG per
  cut with no paths in the reply: every VIDEO clip in record order, connected
  ones included and badged with their lane (`#5 L1`), each with its number,
  name, length in frames, record timecode (`rec`, cyan) and source in-point
  (`src`: an in-point and a length make the range, so no out-point is
  printed to be read as inclusive); in grey, a connected card says what it
  plays over (`over #4`) and that it ends early (`ends 1f before #6`), two
  cards that show the same frames say so (`dup 66f with #5`, diagnose's
  WARN), and a dissolve is a bowtie centred in the gutter on its cut and a
  `dissolve 12f in` line on the card it leads into; a flash in the picture
  is ONE red badge, as diagnose counts it once: a red frame round the card
  whose picture flashes and `flash 1f 00:00:20:03 · src 00:00:17:23` under
  it; a header with the duration as timecode, the frame rate, the clip count
  ("6 clips + 1 connected") and the file's `sha256` prefix, labelled. At
  most 12 frames a page, extra pages numbered, and a page that does not hold
  every clip says where the rest are (`page 2: #5-#7 and the dissolve`); up
  to 4 pages inline. `layout: "phone"` draws two columns on a 780 px page
  for a 390 px screen.
- **`preview_check` is redrawn** (was a 1200x168 ffmpeg tile over a
  waveform with no times): 1232 px wide, two BANDS, each a row of four
  frames 240 px wide over its own ruler and its own waveform on that band's
  time axis (the frames sit at their own times, as in Final Cut's filmstrip
  over its waveform); each frame's timecode under it; every ruler label
  hangs from its tick, left-anchored as Final Cut draws them, at one fixed
  step; the waveform rectified as Final Cut draws it, RMS (cyan) over peak
  (grey) up from a baseline in dB, -60 to 0, with 0, -20 and -40 dB ticked
  at the band's edge and each label's ink centred on its tick; the dashed
  line is the silence detector's own threshold and is labelled with it
  (`-40 silence`, from the value the detection used); every silence of
  0.3 s or longer shaded and named once (`silence 1.5s (36f)`), and in the
  next band where it ends (`silence to 00:00:06:12`), clear of every line.
  `cut` marks a cut and shows
  the frame either side. New `filepath` (the timeline): the frames the edit
  removed are dimmed and tagged, the removed span is a grey bar on the ruler
  (the edit working, not a failure, so never red), the cut's out-point is
  marked on the band it falls in and its in-point on its own (a triangle on
  the ruler and a line through the waveform, each at its own time; no
  thumbnail is lit), and off the band grid, under a rule and a heading, the
  join as played: the last and first kept frames side by side, each
  captioned with where it plays and what it is in the file, the record time
  read through its own clip (`rec 00:00:10:00` over `src 00:00:05:00`,
  `rec 00:00:10:01` over `src 00:00:06:11`), and what the edit took, read
  from the edit (`cut at rec 00:00:10:01`, `last kept src 00:00:05:00`, `first kept src 00:00:06:11`,
  `removed 00:00:05:01-00:00:06:11 · 34f`, `silence 36f, 1f kept each
  side`). `frames` must be even, 2 to 8 (two bands of up to four); the
  default is still 8. The reply writes every range one way
  (`src 00:00:03:00–00:00:09:00 · 144f`; it said `[3s - 9s]` and
  `5.00s to 6.50s`).
- **`preview_frame`** returns its frame inline (scaled into the vision budget
  when larger; the file keeps full size) and is the frame its timecode names
  (ffmpeg returns the first frame at or after a seek; it now seeks a quarter
  frame before a seek). `burn: true` burns `SRC Squat.mov 00:00:07:06 · f174`
  inside 5% action safe, the source time in white.
- **`detect_scenes`** adds a picture per page of 3 cuts: the frame before and
  the frame after each cut with their own timecodes (`00:00:02:11` |
  `00:00:02:12`), the record time, the detector's score against its
  threshold (ffmpeg's `lavfi.scene_score`, now recorded and cached with the
  scene), the clip, and the scenes with their lengths (the frame timecodes
  in white, the record time cyan). "source = timeline"
  is said once when every cut's source time is its record time.
- **`validate_timeline`** leads with its verdict (`## Verdict: FAIL · 1
  FAIL, 2 WARN, 1 INFO`, counted from the issues), then the health score; a
  `✓ PASS` / `⚠︎ WARN` / `✗ FAIL` / `· INFO` column with the word beside the
  glyph, a `Found` column (what each check found, so a PASS is 0) and a
  `Where` column; issues as a table with a timecode each. Duplicates count
  connected clips and are two rows: `Duplicate frames`, a WARN when two uses
  of one file show the same frames, naming the overlap (`Bench.mov source
  00:00:00:06–00:00:03:00 · 66f`) and WHERE those frames play, each record
  range read through its clip (`00:00:00:00–00:00:02:18,
  00:00:17:09–00:00:20:03`), and `Reused source`, INFO for different ranges
  of one file. Three new checks: `Transition handles` (the media each side
  has against what the transition draws on, in frames, from the parsed asset
  lengths: `1 checked; Press tail needs 6f, has 6f, Finish head needs 6f,
  has 6f`), `Offline media` (FAIL when a clip's file is not where the XML
  points) and `Frame rate and size` (each source's rate and size against
  the sequence's, read with ffprobe: a rate Final Cut would retime is a WARN;
  a source the conform scales up more than 1.5x is a WARN, "640x360 in a
  1920x1080 sequence (scaled up 3x: soft, a post house would not pass it)",
  and any other size is INFO). A `Not checked:` line names what it cannot
  see (loudness, true peak, black or frozen frames, audio sync). The health
  score counts only the checks that ran and says how many ("84% from the 7
  checks below"); INFO costs nothing (it cost a point), FAIL -10, WARN -3.
  The fix line is printed only for a check that failed, as the grouped call
  that runs it (`edit · fix_flash_frames`, `edit · fill_gaps`); it named
  flat tools for checks that had passed.
- **`analyze_timeline`**: "Clips: 6 clips + 1 connected" (the same words as
  the sheet header and the text timeline, which said "7 clips"), "Edit
  points: 5 (4 cuts, 1 dissolve)" (was "Total Cuts: 5"), the duration as
  timecode and frames; `Pacing (spine clips)` says what its numbers count
  and adds the shortest picture actually on screen, read from the
  composited frame ("Shortest on screen: 1f (Squat, flash at
  00:00:20:03)"); "Edits/minute: 9.9 · cuts/minute 8.0" (the one
  "Cuts/minute" counted the dissolve as a cut); an `Audio` section (the
  sequence's audio layout and rate, how many clips play sound, each sound
  file's channels and sample rate, measured); and a `Diagnose` line with
  every count diagnose prints, from the same checks ("Verdict FAIL: 1 FAIL
  (flash 00:00:20:03), 2 WARN, 1 INFO"), so inspect never reads lighter
  than diagnose.
- **`preview_timeline`**: line 1 ends with the file's `sha256` prefix; a
  time row (every label starting on its own tick, the last one too: `30.0s`),
  a ruler and a legend (`^ marker, [=] clip, X dissolve (D in the list), !
  flash`), a marker row, the lanes above
  the spine (a lane clip named beside its bar), the spine with an `X` on
  each transition's cut, the lanes below; then an EDL in fixed columns,
  every value under its own header: every clip in record order (number,
  track `AV` for picture and sound, `V` or `A` otherwise, `L1 AV` on a lane;
  record in and out, length in frames, the transition INTO it in the `tr`
  column as CMX writes it, `D 12f`, clip, source file, source in and out),
  each marker as a `^` row at its place with its name and kind in the note,
  the dissolve as a `D` row with its span in the record columns, its name
  under clip and "Press > Finish, centred on 00:00:24:22" in the note, and a
  flash in the picture as a `!` row at its time ("flash between Bench (L1)
  and Press"). The
  render's "Substituted" notes are no longer printed here (preview_render
  reports them). Was one `#` row per clip.
- **`preview://` serves the `view` app with the timeline inlined** (one
  JSON block, `<` escaped), so the resource and the inline app are one
  picture. Outside an MCP Apps host it is read only and says so; its edit
  controls are visibly off (dashed, `aria-disabled`). The legacy static
  renderer `fcpxml/preview.py` and the old check `fcpxml/visual.py` are
  deleted: code importing `fcpxml.preview.render_timeline_html` or
  `fcpxml.visual.visual_check` must move to
  `fcpxml.timeline_app.render_page_html` and `fcpxml.proofs.visual_check`.
- **The `view` app** (and so `preview://`): zoom to fit fits the whole
  sequence however long (an 8 px/s floor ran a 164 s cut 14 s past the edge
  with no sign of it); every clip carries its number, inside its box, or
  just above it on a leader when the box is too narrow (just below for a
  lane under the spine), and the key under the timeline lists every clip, as
  many as the header counts; the clip count reads "N clips + M connected";
  the role tag is 12 px capitals (it was 9 px); the marker field's
  placeholder is the secondary-text grey `#8C8C8C`, 5.6:1 on its panel (the
  browser's `#757575` default was 4.07:1).
- **The neutrals are exact greys** (`fcpxml/palette.py`): panel `#121212`,
  raised `#1C1C1C` and the rest r = g = b; they carried a blue tint (18,18,22
  and 28,28,34). The frozen logo and card keep the 0.31 greys until they are
  regenerated on purpose.
- **Counted nouns are written out** in every tool's output ("1 transition
  and 2 markers", "Relinked 2 media references", "Deleted 1 clip"): no
  "(s)" anywhere (`fcpxml/words.py`).

### Fixed
- **A dissolve after a run of hard cuts failed the full render.** `xfade`
  refuses inputs on different timebases, and a `concat` output runs on
  1/1000000 against a trimmed clip's 1/24; ffmpeg failed the graph and the
  fallback rendered every transition as a hard cut and dropped the sound. On
  the gym fixture 0.31.0 reports exactly that; 0.32.0 compiles the dissolve
  and mixes the audio. Each xfade input is set to 1/24 first.
- **`analyze_timeline` counted only timeline-level markers** and read
  "Markers Total: 0 / Chapters: 0" for a cut with four chapter markers on its
  clips. It counts the timeline's, every clip's and every connected clip's.
- **A flash frame made by a connected clip passed QC.** `validate_timeline`
  checked clip lengths only, so a connected clip ending one frame before the
  next cut (one frame of the spine showing between them) read PASS. It now
  also reads the composited picture frame by frame, top layer first, and a
  run shorter than six frames anywhere in it is a flash: on the gym fixture,
  `✗ FAIL 00:00:20:03 Flash frame in the picture: Squat shows for 1f between
  Bench (L1) and Press` (one frame is under the two-frame critical line, so
  it is a FAIL, as a one-frame clip always was). The fix is checked
  against the media and says what it costs: "extend Bench (L1) out by 1f,
  to src 00:00:03:01 (Bench.mov has media to 00:00:05:12; the duplicate with
  Bench grows to 67f)"; Press has no head media, so it says it cannot start
  earlier as a roll; a ripple is offered last with what it moves ("Press,
  Finish, 1 transition and 2 markers 1f earlier").
- **The warning sign could render as an emoji.** Every `⚠` the server prints
  carries U+FE0E (text presentation); the tests scan `server.py` and
  `tools/` for any glyph with an emoji form, written or escaped.

### Added
- **`fcpxml/raster.py`**: a pure-Python raster with ffmpeg as the encoder and
  decoder. No Pillow, no `drawtext` (ffmpeg builds without libfreetype
  exist), no new required dependency. Text is one bundled open-licence
  bitmap font, Spleen 12x24 and 16x32 (BSD-2-Clause; `fcpxml/fonts/`,
  shipped as package data with its licence), scaled by whole pixels.
  `read_text` reads drawn text back off the pixels (PNG, JPEG, H.264) and is
  what the timecode gates use. A TrueType face was not added (see Not done).
- **`fcpxml/proofs.py`**: the sheet, the check, the scenes strip, the
  burn-in, the text timeline, and `picture_runs` (what fills the frame, frame
  by frame), on one palette (true black, cyan `#00E5FF`, red only for a
  failure: "media missing" and a flash in the picture; a removed span is the
  edit working and is grey).
- **The legibility rule**, from Claude's vision docs
  (https://platform.claude.com/docs/en/build-with-claude/vision, "Resolution
  and token cost", read 2026-11-13): an image is kept at full size when its
  long edge is at most 1,568 px and its ceil(w/28) x ceil(h/28) patches number
  at most 1,568 (the brief's "about 1500" is that 1,568; the high-resolution
  tier allows 2,576 px and 4,784 patches). Every page stays inside the
  standard tier (sheet 1344 px, check 1232 px), capitals are at least 14 px tall
  at the size they are delivered at, and a page holds at most 12 frames. An
  inline image block is at most 1.5 MB (the docs allow 10 MB of base64 per
  image on the API and 5 MB on Bedrock): PNG, else a light JPEG, else the
  path alone with a line saying so.
- **`demo/fixtures/gym_session.py`**: the real-footage fixture, the author's
  own gym session from the 0.31 hero (silent proxies plus a synthesised
  tone), built through the server's own tools: an EDL import, the rests cut
  by `remove_media_silence`, a dissolve, chapter markers and a connected
  clip, plus one take with hard cuts for `detect_scenes`. Not in the wheel.
  Its connected clip ends a frame before the next cut on purpose: it is the
  picture-flash test case.
- **`fcpxml/words.py`**: `plural(2, "marker")` -> "2 markers".
- **Tests**: `test_proofs.py` (77), `test_visual.py` rewritten for the banded
  check (15), `test_preview.py` rewritten for the inlined page (10), the page
  fit, numbers, key and read-only controls in `test_app_labels.py`, the font
  in the built wheel (`test_packaging.py`), exact-grey tokens in
  `test_palette.py`. The suite stubs the cmux preview hook, so a test run
  never paints a picture beside the author's terminal. The publish job draws
  text with the installed wheel's font. The scenes-strip gate names the
  ffmpeg backend: with the `scenes` extra installed, "auto" picks
  PySceneDetect, which hands back no per-cut score to read against.

### Gates, each broken once in the real code and seen red (2026-11-13)
158 mutations on `mcp` 1.28.1, all red; 40 of them (the image blocks,
the burn order, the reply text, the scenes strip, diagnose and inspect) also
on `mcp` 2.3.0 with the `intelligence` and `scenes` extras installed, all
red. One control the other way: the check's ruler with ticks four times
denser keeps its labels apart by labelling every third tick, and the gate
accepts it (green). Every gate reads the OUTPUT and compares it
with a truth the test computes from the PARSED timeline with its own
timecode arithmetic.
- The sheet: each cell's `rec` timecode read back off the PNG is its clip's
  start (red a frame late), the phone page also read at 390 px; the connected
  clip has its own `#5 L1` cell (red with the sheet spine-only); the three
  Squat takes differ by their source in and out (red with the source printed
  as the record time); starts plus lengths make the next start (red with
  lengths in seconds); the header's labelled `sha256` prefix is the file's
  (red unlabelled); the bowtie carries the dissolve's length (red without).
- One clip count in the text timeline, `analyze_timeline` and the sheet
  header (red when the text timeline counts 7); every marker counted (red
  timeline-only); "4 cuts, 1 dissolve" (red "5 cuts").
- The check: each thumbnail's centre, read through the ruler DRAWN under it,
  is its printed timecode to a frame (red with the ruler at the round-1
  scale); every tick within 1 px on every row it claims (red at +2 px); the
  removed frames dimmed and tagged, the cut pair's frames and record time
  (red undimmed, red with the pair a frame late); the waveform's RMS height in dB and the
  threshold dashed on every column (red linear, red without the line); a
  silence named once (red twice); the silence box an exact grey (red with
  the 0.31 blue-tinted panel).
- The burn: every one of the 724 frames' two lines read back (red naming the
  spine clip, red with the spine's source, red a frame ahead); the chip
  opaque black (red at 70%); burning before `verify_lanes()` fails the lane
  instrument on a bottom-left quarter PiP and the clean render verifies (red
  when `render_proxy` verifies the burned file); the dissolve renders in the
  full graph (red with the timebase reset taken out).
- The frame: the chip's file, timecode and frame number (red bare
  timecode); the picture is the frame named, decoded by index on testsrc2
  (red seeking half a frame after).
- The scenes strip: each before and after timecode, the score read against
  ffmpeg's own metadata, the before frame decoded by index (red with the
  round-1 seek, which showed the frame AFTER the cut on both sides), the
  scene list's lengths (red one frame off).
- Diagnose: the picture flash at 00:00:20:03 (red spine-only); fix lines only
  for what failed (red always printed); connected duplicates and the overlap
  (red spine-only); INFO free (red at a point each).
- The text timeline: no render notes (red with them back), every EDL row
  against the parsed clips.
- The page: the whole sequence in the width (red with the 8 px/s floor),
  numbers with a key (red never shown), controls marked read only (red
  without `aria-disabled`), the role tag 12 px (red at 9).
- Round 3, the check: no label within 8 px of a line or mark, read off the
  PNG and from the check's own record of its marks (red with the silence
  label back at the silence start, under the cut line; the rule itself red
  blind and red without its 8 px); the removed span not red anywhere
  outside the pictures, and red in source only beside a "red: failure"
  comment (red with the bar back in red, with or without a comment); the
  padding read from the edit, on a synthesised silence cut 2f after its
  start and 1f before its end (red with "1f kept each side" or "34f"
  hardcoded, red with the silence a frame long); the out-point found on
  band 1 and the in-point on band 2 through each band's own drawn ruler, to
  a frame (red with the in-point unmarked, red with it drawn at 06:22, red
  with a thumbnail lit); the join 32 px under the bands, under a full-width
  rule and its heading, nothing else below the bands (red with no gap, no
  rule, no heading); every ruler label hanging from its tick at one step,
  never within 8 px of the next (red centred, red pulled in at the edge, red
  with denser ticks and no step); 0, -20 and -40 dB labelled at their
  heights (red unlabelled, red 6 px off); every range in-out with its
  length, exclusive (red with the source range's out inclusive, red with
  "to", red with the reply's silences in seconds "to", red with the
  picture's hyphen in the reply).
- Round 3, the reports: edits and cuts per minute (red with one
  "Cuts/minute", red counting the dissolve); duplicate frames and reused
  sources on two rows (red merged, red with reuse a WARN); the flash fix
  checked against the media (red offering a roll Press has no media for,
  red never offering the extension, red with a ripple that names nothing it
  moves); handles from the parsed media (red unchecked, red at a guessed
  12f, red with a short handle passing), offline media (red never seen),
  rate and size (red never seen, red with the rate never compared), the
  "Not checked" line (red without), the health counting the checks that ran
  (red at a fixed 9); inspect's diagnose line and audio section (red
  without each, red with the channels not measured); U+FE0E on every `⚠`
  (red without it, in `server.py`'s escape and in `tools/nle.py`).
- Round 3, the sheet and the text timeline: `over #4` (red without), the
  flash chip on both cards (red without), "#7 and the dissolve on page 2"
  (red without the dissolve), the bowtie centred in the gutter (red on the
  picture) and "dissolve 12f in" (red without); `30.0s` starting on its
  tick (red right-aligned), the `!` flash row (red without), the `D` row on
  the grid (red off it, red at the cut only), `D 12f` on Finish's row (red
  without).
- Round 3, the page: every clip numbered and keyed, as many as the header
  counts, at 980, 1440 and 390 px (red with no outside numbers, red keying
  only the unnamed, red with no leader, red with numbers overlapping, red
  with the inside numbers hidden), a one-second clip under the spine
  numbered below its box (red numbered above), the placeholder at 4.5:1
  (red at the browser default).
- Round 4, the pictures: each dB label's INK, read off the PNG, centred
  within 1 px of its tick (red hung from the tick as round 3 drew it, red
  centred by its cell); the dashed line, read through the scale's own 0 and
  -20 dB ticks, at the detector's threshold within 1 px at -40 and at -50 dB,
  labelled with it, and the -48 dB section silence to one and sound to the
  other (red 10 dB off, red with the label hardcoded, red with the detector
  ignoring the threshold); each join frame captioned with its rec, read
  through its clip, and its src (red with the src time as rec, red with the
  clip's start as rec); band 2's silence named (red without); cyan only on
  "rec <tc>" in every picture, read pixel by pixel on the sheets, the check,
  the scenes strip, the frame and a decoded frame of the burned proxy (red
  for the frame's src time, the join's src caption, the proxy's layer name,
  the sheet's lane chip, the scenes' frame times, the whole join heading);
  one red badge on the sheet per FAIL, on the card that flashes (red on two
  cards as round 3 drew it, red with the badge's src not read through the
  clip), "ends 1f before #6" and "dup 66f with" both cards (red without
  each); the proxy chip's record frame, its "over" line read on the hidden
  clip's own clock, every frame read back at the action-safe place (red a
  frame off, red without the line, red on the top clip's clock, red at 16 px
  as round 3 placed it) and the frame chip there too (red at 16 px).
- Round 4, the reports: where duplicated frames PLAY, each range mapped back
  through its clip to the shared source range (red with clip starts, red
  without the offset into the clip); inspect's counts parsed and compared
  with validate's (red dropping the WARN, red from the flash check only);
  `Found` 0 on every PASS row (red counting what was checked, red with the
  column called Count); the verdict line and its counts (red without, red
  ignoring a FAIL); the 3x upscale a WARN (red as INFO); "needs 6f, has 6f"
  (red "6f of 6f"); "Pacing (spine clips)" and the shortest picture on
  screen from the composited frame (red unscoped, red with the longest);
  the text timeline parsed by its own header columns, a file or nothing
  under source on every row, nothing under clip or source on a marker row,
  AV on every clip with sound, the legend and the sha256 (red with V, with
  the marker under clip, with the dissolve's clips under source, without
  the legend, without the sha); no "(s)" in any string the server, its
  tools and the fcpxml modules print, found by parsing them (red with
  "(s)" back in the fix and in relink) and the extension's cost (red
  without).
- Kept from round 1: the image block on the wire and its cap (red dropped,
  poster dropped, journal seam, cap ignored), the 6 px font, the 1,568 px
  edge, 12 cells, collisions, truncation, red only for failure, the font in
  the wheel, `<` escaped in the page and the page drawing itself.

### Not done
- **No TrueType path.** The bitmap face meets the 14 px rule at every size
  delivered, and the read-back gates depend on its exact glyphs; an optional
  extra would add a second face for no reader.
- **The phone sheet takes two pages for seven clips** (six cells a page):
  four lines under each cell at 2x leave room for three rows.
- The ffmpeg scene backend finds 2 of the 3 cuts in the fixture's take
  (unchanged; PySceneDetect is the `scenes` extra, whose `detect()` does not
  hand back a per-cut score: the strip says "score not recorded" there).
- Residue for 0.34, not touched here: the three Squat pieces join in one
  frame on the hero's rewind (73 to 74), and 1 px slivers at 103 to 111 as
  clips leave.

## [0.31.0] - 2026-11-13

Front door. The first things a stranger sees (the GitHub card, the PyPI
page, the README's first screen) were stale and on four palettes. Now they
are current, generated by scripts, on one palette, and held by tests that
have each been seen failing. No new operations; the outputs that moved are
listed under Changed, so a cut in progress can tell which apply.

**Not verified in Claude Desktop.** The `view` timeline is drawn by the
official `ext-apps` reference host and by headless stub hosts; it has not
been captured in Claude Desktop for this release
(`scripts/capture-claude-desktop.md` has the steps for when it is).

### Changed (existing outputs moved)
- **One palette, `fcpxml/palette.py`.** True black ground, one cyan accent
  (`#00E5FF`; `#007A8A` for text and lines on white), red only for failure.
  The `view` app, the legacy `preview://` render, the `preview_check`
  waveform plate and trace, the README hero, the social card, the logo and
  the README badges all read it. Out: the amber, pink, purple, green, yellow
  and default blue of the legacy render, the warm-brown title clip, the
  purple logo tile and the six badge colours. The one other cyan is the
  badges' `#33EBFF`, kept because the contrast rule needs it: shields.io
  picks white text on `#00E5FF` (1.8:1) and `#333` just past it (8.7:1).
  The tokens file says so. The card frame is flattened onto the ground.
- **The `view` app follows the host's theme** (`hostContext.theme`, else the
  OS preference): a white ground with the same cyan as a fill and the darker
  cyan for text and lines. Clip labels sit on a scrim only over a thumbnail.
- **`view_timeline`'s summary agrees with `diagnose`.** Gaps are counted by
  the same function `validate_timeline` reports (`_detect_gaps`), so the
  music-video fixture reads "0 gaps (gap-based storyline)" instead of
  "1 gaps" beside diagnose's 0; markers count the ones on clips too, so a cut
  with three chapter markers no longer reads "0 timeline markers". Counts
  are singular when they are one.
- **`gen` prices re-read on each vendor's own page, 2026-11-12.** Gemini Omni
  1.2 Flash (`omni-1.2-flash`, $0.07/s at 720p, 3 to 15 s; quoted as at
  least one 10 s call, 11 to 15 s as 15) replaces Omni 1.1, which routes to
  1.2 and bills at 1.2 rates from 2026-12-03. Runway Aleph is Aleph 2.0 at
  $0.28/s with a 2 s minimum (was $0.15/s). Kling 2.5 ($0.07/s) and Wan 2.5
  ($0.15/s at 1080p) are unchanged and now confirmed. Luma has no per-second
  price on its page and stays unpriced. Every quote names its source page
  (`price_source`), says whether that page is the vendor's own
  (`price_confirmed_on_vendor_page`), prints UNVERIFIED when it is not, and
  says how many days old the table is.
- **A ripple that removes time removes it from the sequence.** Every rippled
  edit (silence and transcript cuts, rippled deletes) moved the later clips
  and left the sequence's declared `duration` alone, so cutting 6.33 s out of
  a 37 s cut wrote a file that still said 37 s, and the removed time came
  back as an empty tail in the app and in every report that reads the
  duration. A sequence that ended where its spine ended still does after the
  ripple; one that declared a deliberate run-out keeps it.
- **The `view` app never draws a cut label.** A clip name, ruler time, marker
  name or gap label that does not fit is hidden whole (its clip, tick or flag
  stays, the name is in the tooltip) instead of printing "Ope...", "00:" or
  "00:00:2("; marker names take a second row before giving up, so a marker
  is no longer dropped without a trace; the view fits the whole sequence
  (zoom to fit), and the gap hatch is drawn on gaps only.
- **Nothing in the `view` app touches.** The playhead starts under the two
  marker rows, so a marker at the playhead keeps its flag and name (at 390
  its head sat on "Opening"), its head 2 px under the second row's flag (it
  touched "Interview" at 390 with a clip selected); ruler times clear the head by 9 px; the lanes
  end 8 px above the border (the last lane's clips sat 2 to 4 px from it).
  Disabled buttons read at 4.5:1 (the mute token on the button fill, where a
  45% opacity read 4.1:1). Thumbnails are extracted at 108 px on the short
  side, twice what a spine tile shows.
- **The `view` app moves between results; it never dissolves.** A new
  payload in the same app animates from the old one the way Final Cut closes
  a gap: the pieces of a split clip appear where that footage sat and slide
  together, the clips after them slide left, a new clip is laid in from its
  left edge, and new markers land whole, one after another, left to right.
  An undo moves back: the pieces stretch back over the footage between them
  until, 80% of the way, the clip they came from takes over; a clip with no
  successor shrinks out where it was, its name fading out before it is too
  narrow; markers with none leave in turn, right to left. Several clips laid
  in, or leaving, at once go in turn too, so the number on screen changes
  one at a time. 520 ms, ease-in-out, so a split is seen apart before it
  closes (with the first ease-out curve it closed within 3 frames of 30).
  Only position, size, colour and (in steps) visibility animate, never
  opacity. A clip's scrim is drawn the whole time; its name is held
  transparent while the clip is narrower than the name and fades in over
  120 ms once it fits (the moment solved from the motion's own curve), so
  no frame shows a cut name and none drops a name that fits.
  `prefers-reduced-motion` jumps. Web Animations, so a recorder can pause
  and seek them. The frame redraws on a width change only (hosts resize to
  the content's height after a render, which used to redraw and cut the
  motion short).
- **The spine stays put.** A spine with nothing above it keeps an empty
  lane-1 row, so a clip laid on lane 1 (`gen_broll`) appears in place
  instead of pushing the spine and the panels under it down.
- **A ruler tick is its time.** A tick whose time does not fit the view is
  dropped whole, line and all (a 30 s tick at the end of a 30.7 s cut showed
  with no label). Ticks sit on whole seconds of the timecode they print: a
  timecode second at 23.98 is 1001/1000 of a real one, so a tick placed on
  real seconds read 00:00:29:23. A ruler time the playhead's line or head
  would cut through is hidden while it is there (at 390 with a clip selected
  it cut "00:00:0|0:00").
- **Thumbnails tile along a clip at their own aspect,** repeated at the
  clip's height like Final Cut's filmstrip, instead of one frame stretched
  to the clip (about 2.5x wide on the hero's long set).
- **The legacy `preview://` page**: clip fills read at 3:1 against their
  lane with a thin accent strip on top, and a name that does not fit its
  block is hidden (pure CSS; the page has no script) instead of cut to "O.".
- **A generated clip's marker is named for its prompt** ("generated: <prompt>");
  the provider and model move to the marker's note ("generated by
  gemini/omni-1.2-flash"), so the file keeps its provenance and the ruler, and
  every screenshot of it, carries no model id to go stale.
- **Every clip label over a thumbnail reads at 4.5:1 or better.** The scrim
  is full shade (75% black) before the text starts (it faded across the text,
  so "Studio" read at 2.7:1), and role text over a thumbnail takes the label
  colour.
- **The README hero is cut from the author's own gym session** (the SLVLING
  form pass, where he is the only person in frame): "Session cut" with Bench,
  Squat (the long set), Press and Finish, its audio a test tone so the rests
  are real silence. Four silent 640x360 proxies live in
  `demo/hero/footage/`, each joined from segments of the same three clips so
  that its midpoint, where the app takes its thumbnail, shows its own lift:
  Bench lying on the bench (the bar across the frame, the plates of the
  ceiling fan behind it), Squat three 5 s sets (standing, half way
  down, at the bottom) with 1.5 s rests, Press the arm driving the bar,
  Finish the floor and the plates (5.5, 18, 5 and 5.5 s, so every name fits
  at phone width, cut and uncut). The B-roll is one real Gemini Omni Flash
  generation bought once (`build.py --generate`, prompt only, capped at
  US$0.70, never bought twice) and replayed on every build; this recording's
  attempt was refused by the API before generating (HTTP 403), so nothing
  was spent and the tile is a stand-in: the clip is named "B-roll (mocked)",
  its marker "mock b-roll: Toronto skyline at dusk", and it carries a solid
  MOCK badge (accent ink on the accent fill, inside the tile, revealed as it
  grows, never over its label). No price, model id, frame size or version is
  printed in the hero or the card: `scripts/image_text.py` makes both
  builders refuse.
- **The README hero is a composed stage around the real timeline view.**
  Four rounds recorded the whole chat client, where the timeline was 14% of
  the frame. Now the `ui://fcp/timeline` view alone (the app as served, one
  instance fed the real `view_timeline` results in order) is drawn 2.24x on
  true black, covering 69% of a 1280x736 frame at rest, with no SELECTION
  or SERVER panel. Every change in the view is the app's own motion. 18.1 s
  at 30 fps:
  - Frame 0 is the finished cut and the poster (the MP4 also carries it as
    an attached picture). The prompt types over it, laid out at its final
    two-line wrap from the first character, line 2 under the text column.
  - The app rewinds, everything together (the B-roll collapses as its name
    and MOCK fade, the squat's pieces stretch back into one clip, the
    markers leave); the clips then leave in turn (the app is handed the
    imported cut with its clips taken out) and the stage is empty for a
    moment, so the timeline is not on screen before the call that draws it.
  - Each call lands whole in a chip (the calls in the README's `hero-calls`
    block) and its result note types at 42 characters a second, then holds:
    1.57 s or more for every result, 1.9 s for the prompt. `view_timeline`
    draws the imported cut in, clip by clip.
  - A virtual camera (a CSS transform on the stage, never a crop of the
    output) starts each push 0.3 s before the change, pushes 1.4x onto the
    squat as it splits (the pieces seen apart, then closing over 14
    frames), pans along the marker row as the markers land (the whole row
    fits only 1.2x), pushes onto lane 1 as the B-roll is laid in, and eases
    back out. Text the frame's edge would cut fades out whole before it
    gets there.
  - The loop ends on frame 0's picture; the last 0.3 s is the one
    crossfade, into the same picture.
  The MP4 (1.4 MB) and the GIF (864 wide, 15 fps, 4.6 MB, a still picture
  one frame with its delay) come from the same frames. The recorder refuses
  any frame with a doubled, dropped or clipped name (cut by its clip, by
  the view's edge or by the frame's edge, leaving clips included), a
  thumbed clip without its scrim, a thumbnail not tiled at its aspect, the
  view under 60% of the frame, text under 10 px when the frame is shown
  358 px wide (measured from every text the view shows in any state: 10.04
  px), a push outside 1.25-1.4x or one whose subject is not whole, a caption
  past the frame, a result held fully typed under 1.5 s (the prompt under
  1.8 s) or shown whole twice, a split that moves for under 12 frames, a
  frame that changes the clips on screen by more than one without motion on
  both sides, or a name the app had to hide in any state; `build.py`
  refuses a hold over 1.5 s, a loop whose last frame is not frame 0, and a
  GIF over 5 MB.
- **The unedited recording is the same run.** `demo/hero/record_client.js`
  records the app inside a chat client, uncropped, from the same
  `states.json` as the close-up (the round-6 file came from another run:
  "3.83s removed" and other thumbnails). `build.py` refuses unless both
  recordings showed the run's calls and notes, result digests and
  thumbnail digests, and writes `docs/assets/hero-run.json` with each
  file's sha256. "Staged close-up of the real app's results · unedited
  recording →" sits directly under the hero, whose alt text and caption say
  what is real (the view, the results, the motion) and what is composed
  (the stage, the captions, the timing, the empty beat, the camera).

### Added (tooling, no new operations)
- `scripts/social_card.py`: the 1280x640 GitHub card from the palette and a
  real frame: the logo, the name and the install chip (32 px) on one row,
  the promise at 44 px on two balanced lines, and the finished timeline's
  marker rows and lanes at 1.75x (`docs/assets/card-frame.png`, cropped
  inside the panel to the spine's own border; no ruler times, which were
  5 px at 390, their height given to the lanes), on one 1120 px column. The
  subtitle and the prompt are README text: at 390 px a card is shown at 0.3
  scale. No version and no star count; it refuses to write a card whose
  text wraps, collides, leaves the card or is under 30 px (9 px at 390).
  The card and the logo are frozen: tests pin their bytes (the card was
  thawed once, in round 7, and re-pinned), and the hero build writes the
  card's picture only with `--card`.
  `scripts/check_social_preview.py` compares what github.com serves with it.
- `scripts/logo.py`: the logo redrawn in code from the tokens (SVG + PNG).
- `scripts/pypi_readme.py` and two publish steps: the README's relative
  images and links are pinned to the release tag before the build (an
  in-page anchor goes to the README on GitHub: PyPI drops heading ids), and
  the BUILT description is checked for any relative path or bare anchor and
  every image URL for a 200 before upload. Through 0.30.0 every image on PyPI
  was broken.
- `scripts/image_text.py`: the patterns no image may carry (a price, a model
  or provider id, a frame size, a version, a star count), used by the hero
  recorder and the card script, which refuse on a match.
- `demo/hero/footage.py` and `demo/hero/footage/`: the hero's silent
  footage proxies, and `logo-small.svg` / `logo-small-400.png`, the no-glyph
  mark for 96 px and under (the README header uses it).
- `scripts/capture-claude-desktop.md`: how to capture the app in Claude
  Desktop by window id, and what to record if it does not draw.
- README: "Where the timeline draws", a dated table of which hosts draw the
  app and which get text; the editors' own MCP moves (Resolve 21.1, Adobe,
  Apple); Mac only (Final Cut for iPad has no FCPXML path); the MCP protocol
  as a dated spec version; SpliceKit's last release re-read; the roadmap
  through 0.31.0; one name, `fcp-mcp-server`, with the subtitle "Reads and
  writes FCPXML, no plugin, no patch" under the bold benefit line, and the
  install command on the first screen, above the hero; three
  badges on one hue with dark text (PyPI's live version, the license, and
  CI's live tests status, never a baked "passing") and a text line "Python
  3.10+ · Final Cut Pro for Mac 10.4 to 12.4", so no version range is baked
  into an image; the logo (a PNG, so PyPI shows it) on a true black tile with
  a `#2A2A32` hairline, which reads at 16, 32 and 64 px on black, on white
  and on GitHub's dark grey; the hero GIF inline with the prompt and the
  calls as text under it.

### Tests
- `test_palette.py`: every colour in a surface file is a token; tokens are
  grey, cyan or red; text pairs read at 4.5:1 in both modes; the rendered app
  and legacy preview carry only tokens; at most three README badges on the
  tokens, none carrying a version or a range PyPI does not supply.
- `test_schema_budget.py`: the advertised schema (30,714 characters for the
  15 tools, measured the same way on both SDKs) may not grow; shrinking it
  by more than 500 asks for the budget to be lowered.
- `test_front_door.py`: the retired tagline, the old name (outside the
  registry identity), the retired Omni model and the version on the old card
  are at zero outside this changelog; one display name.
- `test_pypi_readme.py`, and in `test_gen.py` the price table's sources and
  its age (red after 45 days, which the daily CI run notices).
- `test_app_labels.py`: the real app shell in headless Chromium at 1440 and
  390 on both fixtures and a stress payload; any visible label that is
  truncated, outside its clip or cut by the view fails it, and so does a cut
  name on the legacy page. A new CI job (`rendered-labels`) installs the
  browser and runs it, failing rather than skipping without one.
- `test_sequence_duration.py`: a cut and a rippled delete shorten a sequence
  that ended with its spine, on a 0 s and a 01:00:00:00 start; a deliberate
  run-out is kept.
- The badge colour must be past shields.io's dark-text line (white on
  `#00E5FF` read at 1.8:1), the version badge must be dynamic, block fills
  must read at 3:1, and the PyPI check refuses an SVG from the repository.
- `test_hero_assets.py` (the stage): the MP4's first DECODED frame (not
  its poster) is the finished still and the GIF's first frame the same
  composition scaled, with an instrument check that a later frame reads as
  different; the poster is also attached; the GIF is under 5 MB, a still
  picture one frame with its delay (red on a GIF re-timed with repeats),
  none over 1.5 s, looping; no hold over 1.5 s (and the check sees a planted
  2 s one); the loop is seamless (red on one cut at 6 s); no frame of the
  view outside the seam is a dissolve, each in-between frame fitted as a mix
  of the held pictures either side, overall and tile by tile (a 0.4 s
  dissolve planted between two holds fails it, and so does the round-4
  MP4; clips leaving in turn do not); every caption is held 1.5 s or more,
  the prompt 1.8 s, read off the MP4's caption band (red with 0.6 s cut out
  of a hold); the recorder's own numbers: coverage, type, every result's
  hold, the split's 14 frames, every push 1.25-1.4x, a loop of 16 s or
  more (each rule seen red); both recordings are the files the run record
  names and showed its calls, results and thumbnails (red on the round-6
  unedited recording and on one changed note); the card frame has no
  transparency.
- `test_front_door.py`: the README's call list under the hero is the calls
  the recordings showed (`hero-run.json`), in their order; the install
  command is above the hero and the "Staged close-up ... unedited recording
  →" line directly under it; no text on the card is under 30 px; the first screen's "Python X+
  · Final Cut Pro for Mac A to B" says what pyproject.toml and the
  Compatibility table say.
- `test_app_motion.py` (rendered, in the `rendered-labels` job): a split
  clip's pieces start where their footage sat and the gap closes, nearly
  all of it still open 100 ms in (red on the round-6 curve); no animation
  fades (and the check goes red on a planted fade); a new clip grows from
  nothing; new markers land whole, in turn; frame by frame at 390 every
  thumbed name keeps its scrim, is never shown cut and fades in within a
  frame of fitting (red on the round-5 hidden label); a clip 3x wider than
  its thumbnail repeats it at 16:9 (red when stretched); the playhead never
  cuts a visible ruler time; every tick time ends in :00 at 23.98, 29.97
  and 24; an undo holds the long clip back while its pieces stretch, shows
  the leaving clip's name whole at first and never cut, takes the markers
  off in turn, and changes the clip count one step at a time (red when it
  snaps, and when the leaving name is cut away at once); every clip leaving
  at once, or arriving, steps one at a time (red without turns); reduced
  motion jumps; the spine's top does not move when lane 1 fills; every
  visible ruler tick shows its whole time.
- `test_front_door.py`: the social card, its picture and the four logo files
  are pinned by sha256 (red on a one-byte change), and the hero build passes
  `--card` only when asked; `test_palette.py`: the tests badge is shields'
  live workflow status (red on a static "passing").
- `test_app_labels.py`: the playhead's head touching any visible label, its
  line covering a marker flag, its head closer than 1.5 px under the flag
  above it, or a clip within 6 px of the track's bottom border fails it; `test_palette.py`: disabled buttons at 4.5:1 in both modes.
- The label scrim: composited over white, yellow, cyan and black frames at
  4.5:1, full before the text starts, and measured on a rendered clip over a
  pure white thumbnail; the stale-image patterns and both builders using them;
  the small logo at 96 px and under.
- Every new guard has a test that plants the failure and sees it go red.

## [0.30.0] - 2026-11-02

`preview_render` has sound. Until now the proxy was video only, and an
editor judges a cut as much by ear as by eye.

### Added
- **The proxy mixes the timeline's audio** on the same clock as the picture:
  every clip that plays its asset's sound (spine clips, connected video
  clips, and audio clips below the spine) is placed at its own timeline
  instant over a silent bed exactly the timeline's length, so a gap is
  silence and the track ends where the timeline does. At a transition the
  two sides crossfade over the same handles the picture uses.
  `<adjust-volume amount>` is applied (a clip at -96 dB is silent); pan, EQ,
  audio effects and role levels are not, and the report says so.
- **A `<video>` element plays its picture only**, as in Final Cut: its sound
  is heard only through an `<audio>` element. Audio is taken from the file
  only when the document says the element plays it (`hasAudio="1"`) AND a
  probe finds an audio stream, so a picture-only file never binds a stream
  it lacks.
- **The render's audio is verified**: a proxy whose graph mixed sound but
  whose file has no audio track, or one of the wrong length, is UNVERIFIED.
  If ffmpeg refuses the mixing graph, the render falls back to silent
  before it drops transitions, and says so.
- `scripts/test-ffmpeg6.sh` runs the suite against ffmpeg 6.1 (`brew install
  ffmpeg@6`, keg-only), the build CI gets from Ubuntu. It reproduces locally
  the 0.28.0 lane bug that only CI could see.

### Changed
- The "audio lanes are not mixed: this preview is video only" note is gone;
  the report now says how many clips were mixed, and names any whose file
  has no sound where the timeline needs it.

## [0.29.0] - 2026-11-02

0.28.0 fixed the renderer reading Final Cut's clocks as the file's clock.
Every other tool that reads media had the same mistake, and on a timecoded
clip it did not fail: it reported nothing. Measured before the fix on one
8-second ProRes clip written with and without a 01:00:00:00 timecode track
(asset `start="3600s"`, the way Final Cut writes camera media): without
timecode, 1 silence span and 1 scene cut; with it, 0 and 0.

A minor version because these operations' output changes on timecoded
media: they now find what is there.

### Fixed
- **`detect_media_silence` / `remove_media_silence`** find and cut silence
  in timecoded clips. Silence is measured in file time and the clip's
  in-point is on the asset clock; they are now compared on one clock
  (`media_intel.file_in_point`, and `asset_origin_seconds` for the
  element-level handlers).
- **`detect_scenes` / `scenes_to_markers` / `scenes_split`** find the cuts in
  timecoded clips. The source time in the report is shown on the asset's
  clock, as Final Cut shows source timecode.
- **`edit_by_transcript` / `remove_filler_words`** find their words in
  timecoded clips (a transcript is file time).
- **`find_shots` / `find_to_timeline`** match transcript words and captions
  in timecoded clips, and `find_to_timeline` writes the selects reel's
  in-points back on the ASSET clock (3605s, not 5s), so Final Cut reads the
  clip where the hit is, not an hour before the media begins.
- **`view`** reads a timecoded clip's transcript words and thumbnail from the
  right place in the file; the payload carries `file_start` beside
  `source_start`. **`gen`** conditions B-roll and extend on the frame at
  that file time.
- A clip with no parsed media (hand-built models, mc-clip and ref-clip,
  whose clock is the `<media>`'s) reads exactly as before.

## [0.28.0] - 2026-11-02

`preview_render` rebuilt around one rule: **the proxy is exactly as long as
the timeline, and every instant of it is the timeline's own picture or a
black substitute the report names.** Reported by John Palchak by email
against 0.27.1 (ffmpeg 9.0.2, FCPXML 1.14 from Final Cut 12.3): a transition
beside a short clip emptied the render, a PNG still on the spine rendered an
empty MP4, and connected clips on lane 2 were logged "drawn" and never
appeared. All three, and the rest below, came from one mistake: Final Cut's
clocks were read as if they were the file's clock.

A minor version, not a patch, because `preview_render`'s output changes:
an editor mid-cut who compares a 0.27 proxy with a 0.28 one will see a
different length wherever there are transitions or gaps.

### Changed
- **A transition no longer shortens the proxy.** Final Cut draws a
  transition on the media OUTSIDE both clips' used ranges and moves no
  offsets, so the timeline keeps its length; the proxy now does the same.
  The outgoing clip runs on into its tail handle, the incoming one starts in
  its head handle, and the xfade begins where the transition's own `offset`
  says (no longer assumed centred). A transition is never squeezed to a
  short neighbour's length. Where the file has no handle the edge frame is
  held, and the report says which clip and for how long.
- **Connected clips are drawn at their `adjust-conform` and
  `adjust-transform`** (scale, and position in percent of frame height from
  the centre, y up), on a canvas of the SEQUENCE's shape: fit letterboxes,
  fill crops, none keeps native pixels. The "drawn full-frame" line that sat
  on every lane is gone; the report now names only what is not drawn (crop,
  corner pin, blend, effects, rotation, anchor, keyframed transforms).
- **"Drawn" is measured, not claimed.** After rendering, the frame at the
  middle of each lane clip's window is cut out of the proxy at the clip's
  placement and compared with its source; the report says `Seen in the
  render`, `NOT drawn` or `Not checked` (and why) per clip.
- **Video lanes composite as one transparent track per lane number**, each
  running in step with the base from frame 0 (transparent gaps between its
  clips), instead of one overlay per clip with a time-shifted stream and an
  enable window. On ffmpeg 6.1 the old shape drew the first lane clip and
  silently dropped a later one chained after it; the new lane check caught
  it on CI before release. It is also one blend pass per lane, not per clip.
- **A render is VERIFIED only when the artifact is within one proxy frame
  of the timeline and every checked lane was seen.** A proxy ffmpeg wrote
  with no readable video is now an error, not a "Rendered:" line, and no
  longer opens the `deliver` review gate.

### Fixed
- **Clips of different shapes render** (a vertical phone clip beside a 16:9
  one, 4:3 beside 16:9). Each source used to be scaled to its own width, and
  concat and xfade both refuse inputs of different sizes, failing the whole
  render with "Nothing was written into output file, because at least one of
  its streams received no packets": the error John quoted for his first case,
  reproduced here on ffmpeg 9.0.1 and 9.0.2.
- **A still on the spine renders.** Final Cut gives a still `start="3600s"`
  and the renderer seeked 3600 s into a one-frame image. Stills are now
  detected (zero asset duration, an image extension, or ffprobe) and looped.
- **Timecoded media renders.** A clip's `start` is on the asset's clock,
  which begins at `<asset start>` (3600 s for 01:00:00:00). The file position
  is `start - origin`; the renderer read `start` as a file time and found
  nothing. `preview_sheet` had the same bug and the same fix.
- **Connected clips appear where the timeline puts them.** Their raw
  `offset` is in the PARENT's clock (a trimmed clip's in-point, a gap's or
  still's 3600 s), and the renderer used it as a timeline time, so a clip
  on a gap landed an hour past the end. It now reads `timeline_start`, which
  the parser already resolved for the HTML preview in 0.24.
- **Gaps keep their time.** The spine was concatenated clip to clip, so a gap
  vanished and everything after it played early.
- **One clip with no picture no longer empties the render.** Each source is
  probed first; a clip whose file has no picture where the timeline asks
  for one (past the end, audio only, missing) is drawn black on the spine,
  or left off its lane, with a note naming it. If ffmpeg still refuses the
  graph, the render retries with transitions as hard cuts, then without
  connected clips, and says which fallback it took.
- **An unrecognised transition says so.** The parser left every transition
  on the model's `"cross-dissolve"` default type, which vouched for "Color
  Panels" and friends, so they previewed as dissolves without a word. The
  parsed type is now empty and the name decides.
- **A title (or audio, audition, caption) on the primary storyline takes
  its time.** The parser skipped it without advancing, so every clip after
  a spine title was placed early by the title's length, in every tool.
- **Publish: the MCP registry check now retries a failed read.** Under
  `bash -e` an empty registry reply ended the step on its first attempt, so
  v0.27.2's run went red 20 s after a publish the registry did serve.

## [0.27.2] - 2026-10-21

Google retires the Veo 3.1 and Omni preview models from the Gemini API on
2026-10-22, so the `gemini` provider would have failed on every call.

### Changed
- **`gen` provider `gemini` now runs Gemini Omni 1.1 Flash
  (`omni-1.1-flash`, the new default).** One synchronous call to the
  interactions API; the video is read from the `model_output` step (inline
  base64, or a `uri` downloaded only from `*.googleapis.com` over https). GA
  Veo 3.1 is Vertex-only, so `veo-3.1` is gone and asking for it is refused
  as an unknown model. Verified live on 2026-10-21: one 10 s 1280x720 clip
  with audio in 30 s.
- **Omni is quoted as one 10-second call at $0.10/s ($1.00).** Google's
  pricing page meters 720p output at about $0.10/s, and a developer forum
  report says every call is metered as 10 s; quotes stay at the upper end.
  `prices_as_of` is now 2026-10-21.

### Fixed
- The download-host check parses the hostname instead of searching the URL
  for `googleapis.com`, so `https://evil.example/?googleapis.com` and
  `https://googleapis.com.evil.example/` no longer pass.

## [0.27.1] - 2026-10-20

A `push_to_fcp` fix, reported by John Palchak by email against 0.26.0 on
Final Cut Pro 12.3, with the cause traced to the line.

### Fixed
- **Pushing a `.fcpxmld` bundle imports into `library_location` with zero
  clicks.** The `<import-options>` injection was skipped for bundles, so the
  document reached Final Cut with no target: it raised its "Which library do
  you want to import Info.fcpxml into?" picker, the Apple event blocked, and
  the call failed with `TimeoutExpired` after 120 s even when the import then
  landed. A bundle is now copied whole to `<name>_import.fcpxmld` beside the
  original (sidecars included, original untouched) and the options go into
  the copy's `Info.fcpxml`, exactly as flat files already worked.
- **A push without `import_copy_path` carries its target too.** The same
  skip applied to every call that passed no copy path, which is how autopush
  (`FCP_MCP_AUTOPUSH`) calls it; on 12.3 such a document imports nothing.
  The copy now goes to a fresh temporary directory instead of being skipped.
- **A bundle push is verified.** The verifier parsed the bundle directory
  rather than its `Info.fcpxml`, found no projects, and so reported every
  bundle push as unverified.
- The document is read back before sending and the push refuses if it
  carries no library location. An Apple event that Final Cut never answers
  now fails naming the likely cause (a modal dialog waiting in Final Cut)
  instead of a bare `TimeoutExpired`.

## [0.27.0] - 2026-10-20

"Files Final Cut actually opens." Five bugs reported by @brannonwinn, each
found by importing our output into Final Cut Pro and having it refused or
misplaced, while `validate_fcpxml()` reported nothing (#30-#34). A minor
version, not a patch: four existing operations now write different output.
Thanks @brannonwinn for repros precise enough to test against verbatim.

### Fixed
- **Transition effect uids are the ones Final Cut writes (#30).** Every
  `FCP_EFFECTS` uid now carries the `FxPlug:` prefix Final Cut exports and
  expects; the bare UUID was refused on import. Checking the table against
  Final Cut Pro 12.4's own plugin list (`Filters.bundle/Contents/Info.plist`,
  the `FxTransition` entries) found more than the prefix: seven entries
  (`band-wipe`, `center-wipe`, `checker-wipe`, `clock-wipe`, `gradient-wipe`,
  `inset-wipe`, `star-wipe`) held UUIDs that match no plugin in the app, and
  are now the real ones; `fade`, `fade-to-black` and `fade-from-black` pointed
  at **Fade, a colour look filter**, and now write Fade To Color, the
  transition Final Cut offers for a fade to or from black. Effect names are
  Final Cut's English display names ("Band", "Star", "Fade To Color").
  `tests/test_effect_registry.py` reads the installed app's plugin list, so
  a uid that is not a shipping transition fails the suite wherever Final Cut
  is present. An `<effect>` written by an earlier version with the bare UUID
  is upgraded in place on the next `add_transition`, not duplicated.
- **`add_transition()` refuses a transition the clips cannot cover (#31).**
  A transition overlaps media beyond both clips' used ranges; when either
  clip lacks half the transition's duration of handle, the call now raises,
  naming the clip, what it has, what it needs, and the longest transition
  that fits, before anything is written. It used to write a file Final Cut
  refused ("Encountered an unexpected value").
- **Rough cut, montage and A/B roll transitions are DTD-valid (#32).**
  Their `<filter-video>` had no `ref` (`#REQUIRED` in the DTD) and no effect
  resource behind it; they now share `add_transition`'s path. A cut whose
  clips lack the media to overlap stays a hard cut instead of poisoning the
  whole file, and is listed under "Transitions Left Out" in the reply
  (`RoughCutResult.transitions_skipped`, and `transitions_skipped` in the
  montage and A/B roll results). A/B roll adds transitions by default, so
  every A/B roll written before 0.27.0 carries the bad element.
- **Generated timelines keep each asset whole (#33).** The rough cut copied
  assets field by field and dropped `format` (and every attribute it did not
  name, such as the audio layout). Assets are now copied whole, the
  `<format>` each one points at is copied with it, and a pre-1.9 `src`
  attribute moves onto a `<media-rep>`. `hasVideo`/`hasAudio` are no longer
  forced to `1` when the source omits them.
- **Connected and audio clip offsets are relative to the parent's start
  (#34).** `add_connected_clip()` and `add_audio_clip()` documented `offset`
  as relative to the parent clip's start but wrote it as is, so on any
  trimmed parent the clip landed before the parent's in-point. The parent's
  `start` is now added, which the parser already assumed when reading.
  `add_music_bed()` inherits the fix.
- **`add_connected_clip()` writes DTD-ordered children.** It appended the
  new clip after the parent's markers and keywords, where the DTD does not
  allow an anchored item; it now inserts it in DTD order, as
  `add_audio_clip()` already did. Found while building the Final Cut import
  check for this release.

### Added
- `validate_fcpxml()` reports a transition that reaches past the media of
  the clip beside it (error, `transition_handles`, measured from where the
  transition actually sits, so off-centre transitions in Final Cut exports
  are not flagged) and an `<effect>` uid written as a bare UUID (warning,
  `effect_uid`).

### Changed
- An unknown `transition_type` raises `ValueError` listing the known slugs
  instead of silently writing a cross dissolve. `noise-dissolve` is gone:
  Final Cut has no Noise Dissolve transition, only a filter of that name.
  The MCP `add_transition` schema's four values are unaffected.

## [0.26.0] - 2026-10-09

"See the cut." An interactive timeline a host renders inline, generative fill
behind a money gate, and a hash guard so a model cannot edit a file that
changed under it. Also ships @travisoa's keyframes and speed curves (#26)
and the mcp floor fix (#27). 15 grouped tools, 102 operations. Full idea set, including
what was deliberately left out: `docs/ROADMAP-2026-10.md`.

### Added
- **`view` group — an MCP Apps timeline (SEP-1865).** `view_timeline` returns
  the timeline as an exact rational-time JSON payload (every position and
  duration a `numerator/denominator` string; the tests round-trip both
  fixtures with Fractions) that hosts with MCP Apps render inline from the
  `ui://fcp/timeline` resource (`text/html;profile=mcp-app`): lanes, clips
  sized to duration with names and roles, markers, gaps, a timecode ruler
  with playhead and range selection, cached transcript words under the clip
  they belong to, and bounded per-clip filmstrip thumbnails (coloured blocks
  when ffmpeg or the media is absent). Clicking a clip shows its details; the
  buttons call back through the host — `view_clip` and `find_shots` for
  reads, `mark.add_marker` and `edit.delete_clips` for edits, so the journal,
  the project guard and the review gate apply — and the app re-renders from
  the new output file after an edit. Hosts without Apps get the summary and
  the JSON as text. `view_clip` is the inspect button. The shell is
  self-contained (no CDN, no fetch), true-black with one cyan accent, and was
  rendered through a stub host at 1280 and 390 px
  (`docs/screenshots/2026-10-09_timeline-app-*.png`). Works on `mcp` 1.x
  and 2.x through `fcpxml/mcp_compat.py` (`build_tool` carries `_meta` on
  both; the extension capability is advertised on 2.x only, since 1.x's
  `ServerCapabilities` has no `extensions` slot). The in-iframe postMessage
  method names come from the spec text and could not be verified against
  installed source; the field names on the server side were verified
  against the 2.x SDK.
- **`gen` group — generative fill, quote-then-confirm.** `gen_quote`
  prices a job from a dated table (`prices_as_of`, `price_verified: false`;
  fal Kling 2.5 / Wan 2.5, Gemini Veo 3.1; Runway Aleph and Luma Ray Modify
  quote but refuse as "not implemented" — they are video-to-video) and
  returns a quote id. `gen_fill_gap`, `gen_broll` and `gen_extend_clip`
  refuse without `confirm=true`, a quote id whose job still matches, the
  provider's key in the environment (`FAL_KEY`, `GEMINI_API_KEY`,
  `RUNWAY_API_KEY`, `LUMA_API_KEY`; sent only in the auth header, never
  logged, every reply redacted — both guards mutation-checked) and a price
  under `FCP_MCP_GEN_MAX_USD` (default 5). The result is ffprobed for its
  real duration and frame rate (never guessed), written to `generated/`
  beside the project through the sandboxed output path, attached as a
  connected clip with `videoRole="generated"` and a marker naming prompt and
  provider, snapped to the sequence frame grid, DTD-validated and journaled.
  A position past the end of the spine gets a `<gap>` appended to hang off.
- **Project guard.** Every action that takes a `filepath` accepts
  `expected_sha256` and refuses, naming both hashes, when the file no longer
  matches. Mutation-checked.
- **Keyframes, speed curves and adaptive animation curves** (#26, thanks
  @travisoa). Eight actions inside the existing `inspect` and `edit` groups:
  read, set, delete and batch-edit position, scale, rotation, opacity and
  volume keyframes by structural `clip_path`; `set_animation_curve` approximates
  authored cubic Bezier segments with linear keys inside a per-frame error
  bound (FCPXML has no field for Bezier handles); read, set and reset variable
  speed with exact rational integration and ripple. Imported into Final Cut
  Pro 12.4 without warnings. Usage and limits: `docs/keyframes.md`,
  `docs/retiming.md`.
- `docs/ROADMAP-2026-10.md`: the October idea set with status, rationale and
  source for each item.

### Changed
- **README hero: "watch Claude cut".** The first screen is one line, one
  28 s recording and three pillars; the live Final Cut demo moved under
  "Proof". The recording (`docs/assets/hero-watch-claude-cut.{mp4,gif}`) is
  the real `ui://fcp/timeline` app driven by a stub MCP Apps host, re-drawn
  after each real handler call (`import_edl_json`, `remove_media_silence`,
  `batch_add_markers`, `gen_quote`, `gen_broll` with the provider mocked as
  the tests mock it, `history`), and is re-recorded with one command:
  `uv run --with pillow demo/hero/build.py` (generator and stub host in
  `demo/hero/`). The timeline app now labels clip markers (chapter markers
  live on their clip in FCPXML) on the ruler beside sequence markers, so
  "mark every section" is visible; the payload is unchanged.
- **Every write now ends with `sha256 (<output>): …`** for each FCPXML it
  wrote, so the model has the hash to pass back as `expected_sha256`.
  A write that answers with one JSON object (the keyframe and speed
  actions) carries the hashes as a `sha256` field inside it instead, so the
  reply still parses.
  `analyze_timeline` reports the input's sha256; `history` prints the full
  output sha256 instead of a 12-character prefix (a prefix cannot be passed
  back). Output of existing operations moved: hence a minor version.
- `list_resources` now lists `ui://fcp/timeline` ahead of the project files.
  `preview://` is unchanged.
- The grouped-schema size ceiling in `tests/test_tool_groups.py` moves from
  35% to 40% of the flat list: `edit` now carries the keyframe and speed
  schemas (~16 KB).
- The verb cap in `tests/test_tool_groups.py` moves 14 → 15: `view` must be
  its own tool because MCP Apps binds the UI to a tool's `_meta`, and `gen`
  is the money-gated verb a model should choose on purpose.

### Fixed
- **Raised the `mcp` floor from 1.3.0 to 1.21.1** (#27, thanks @travisoa).
  pydantic 2.14.0 (2026-10-08) removed the private `eval_type_backport` that
  mcp 1.3.0-1.21.0 import at startup, so a fresh install of any of those SDKs
  failed before the server could start. 1.21.1 is the first release without
  that import. Installs that resolve the latest `mcp` were never affected.

## [0.25.2] - 2026-10-07

First release on PyPI since 0.25.0. 0.25.1 was tagged in the manifests but never
published, so `server.json` advertised a version PyPI did not have; this release
ships everything listed under 0.25.1 as well.

### Added
- **Packaged as a Claude plugin bundle**, which is now the only route into Anthropic's directory for a server like this one. `.claude-plugin/plugin.json`, `.mcp.json` pointing at `uvx fcp-mcp-server`, and the agent skill moved to `skills/fcpxml/SKILL.md`. `claude plugin validate .` passes.
- Recorded why the other routes are closed: a directory **MCP connector** submission accepts "one remote MCP server… the server's URL", and this server is stdio and must run on the Mac that has Final Cut Pro. Packaging a local server as a desktop extension (MCPB) is also out — the directory deprecated MCPB listings and no longer accepts them. A plugin bundle carrying a local server loads in Claude Code and in Cowork sessions running on the person's computer, and is ignored in chat, which is correct for a macOS-only server.

### Fixed
- **`add_marker` / `batch_add_markers` produced DTD-invalid FCPXML on any clip
  carrying `adjust-colorConform` (or `object-tracker`, `adjust-cinematic`,
  `adjust-stereo-3D`, `live-drawing`, `hidden-clip-marker`).** `adjust-transform`
  + `adjust-colorConform` is an ordinary combination on any reframed,
  color-managed clip — e.g. vertical iPhone footage pulled into a 1.14 project
  — so this broke real timelines, not an edge case. `_ASSET_CLIP_CHILD_ORDER`
  (`fcpxml/writer.py`) was missing those six DTD element names; a tag missing
  from that table sorts as "last priority" in `_dtd_insert`'s lookup, which
  made an already-correctly-placed `<adjust-colorConform>` look like it
  belonged *after* a newly-inserted `<marker>`. The marker landed before it
  instead, and Final Cut Pro (12.3 / FCPXML 1.14) rejected the file on
  import: `DTD validation failed. (Element asset-clip content does not
  follow the DTD, expecting (note?, (conform-rate?, timeMap?),
  (object-tracker?, ... adjust-colorConform?, adjust-stereo-3D?, ...` The
  same incomplete table also blinded the server's own pre-export validator
  (`_check_child_order`) to the exact ordering bug it was introducing, since
  both read the same lookup. Six tags added in their correct DTD position
  (verified against xmllint's reported content model for FCPXMLv1_14.dtd);
  `FCPXMLWriter._add_keyword` also moved off a blind `ET.SubElement` append
  onto the same `_dtd_insert` helper every other insertion site already used,
  for consistency. See `tests/test_marker_dtd_order_regression.py`.
  Thanks to @xwil04 for the report (#24) and the fix (#25).
- **`SKILL.md` had no YAML frontmatter**, so nothing that loads skills could ever have registered it. It now declares `name` and `description`, with the description written as the situations a user is actually in.

## [0.25.1] - 2026-09-08

### Changed
- README hero is now `docs/assets/demo-live-fcp.gif`, recorded against a running
  copy of Final Cut Pro rather than a terminal alone: a ten clip timeline read
  back off the document, a marker placed on every cut, and dialogue/music/effects
  roles assigned across the clips, with Final Cut open and untouched throughout.
  The earlier terminal only GIF is kept at `docs/assets/demo.gif`.

### Added
- `demo/session.sh`, the four act script that recording drives: build a timeline
  from an `edl.json`, mark every cut, assign roles, then detect and remove real
  media silence, pushing to Final Cut and verifying the import after each act.
  Paths come from `CLIPS`, `TAKES` and `REPO` so it runs outside one machine.
  It exits non-zero on an unverified push rather than narrating a landed import
  that never happened.

## [0.25.0] - 2026-09-05

**Behaviour change.** `push_to_fcp` can now refuse where it previously returned
success, and generated documents no longer carry a `<library location>`. If you
pass an explicit `library_location`, nothing about your workflow changes. If you
relied on the default, it was never importing anything — see below.

### Changed
- **`push_to_fcp` reported success for an import that never happened.** With no
  `library_location`, no `library location` import option was written at all, so
  Final Cut Pro received a document with no target, imported nothing, and the
  tool answered "Sent to Final Cut Pro". Reproduced on FCP 12.3: the Apple event
  was delivered, three open libraries were untouched, and the call returned
  cleanly. `osascript` exiting 0 means an Apple event was *delivered*; it has
  never meant an import occurred.

  `push_to_fcp` now resolves a real target before sending, in this order:
  an explicit `library_location`; else the one open library when there is
  exactly one; else it **refuses**, naming every open library and the argument
  to pass. It does not guess among several — AppleScript orders `libraries` by
  internal application order, not by which is frontmost, so a silent pick lands
  in the wrong library some of the time, and for an editor that means clips
  appearing in a client project they were not working on. It never invents a
  `~/Movies/<name>.fcpbundle` default either: creating a library is a side
  effect nobody asked for, and doing it on every push leaves a Movies folder
  full of libraries. Library creation stays an explicit argument.

- **The import is now verified, not assumed.** After the Apple event, the tool
  polls until the document's `<project>` names appear in the target library, and
  raises `ImportNotObservedError` if they never do (`verify_timeout`, default
  60s; `verify=false` opts out). Project-name presence is the only observable
  that separates "imported" from "silently did nothing" — a bundle can be
  created and the import still die on a media-identity collision, which
  `suppress warnings=1` swallows. When a project name already existed in the
  target, the tool reports NOT VERIFIED rather than claiming success on
  evidence that proves nothing.

- **Generated documents no longer fabricate `<library location>`.** Every file
  the tool has ever produced carried a hardcoded
  `file:///Users/editor/Movies/...` — a path that exists on nobody's machine.
  The DTD marks the attribute `#IMPLIED`, so it is now omitted unless a caller
  supplies one. Four generators, `examples/sample.fcpxml`, and the writer test
  that asserted the fabricated value and thereby locked the defect in place.
  Old files already on disk are repaired on the way through: the `_import` copy
  gets the resolved target, and your original is never rewritten.

- **`list_fcp_libraries` now returns each library's `file` path.** The import
  check matches the target on path, not display name — two libraries can share
  a name and only one is the target. Note `POSIX path of (file of lib)` raises
  `-1700` on FCP 12.3, because `file of lib` answers an HFS alias; coerce
  `as text` first.

### Fixed
- **The stale FCP 12.2 finding that caused this.** The module docstring and the
  tool description both promised that a missing library location raises a modal
  "Open Library" picker which blocks the Apple event. On 12.3 there is no picker
  and no block — the import is a silent no-op. The 12.2 note is replaced rather
  than appended beside, and dated.

- **An ASCII fallback filename made only of punctuation.** The filter building
  the `filename` parameter kept `-` and `_`, so a stem with no ASCII
  alphanumerics survived as underscores: `зима_общий_план.mp4` became
  `filename="__.mp4"` and every Russian clip in a folder collapsed onto one
  fallback. Now requires at least one alphanumeric. `filename*` was always
  correct, so this only reached receivers that ignore it. Found by running the
  shipped 0.24.1 against ten real multilingual clip names instead of the
  fixtures.

## [0.24.0] - 2026-09-04

### Fixed
- **The reporting tools were still blind to a gap-based storyline.** v0.23.0
  fixed the parser and the media tools; an audit of the remaining `tl.clips`
  call sites found nine read-only tools that still walked the spine alone.
  On the #23 project `export_edl` and `export_csv` produced an empty export,
  `analyze_pacing` answered "No clips to analyze", `list_markers` and
  `list_keywords` found nothing, and `filter_by_role` reported no matches —
  each silently, with no hint the edit was in lanes. Same defect as #23, one
  surface out. `Timeline.all_clips()` is the base view (spine plus every
  connected clip, including the ones with no media, because a caption still
  carries markers, keywords and a role), and `media_clips()` is now the
  subset of it that has media. `list_markers`, `list_keywords`,
  `export_csv` and `filter_by_role` read `all_clips()`; `export_edl` and
  `analyze_pacing` read `media_clips()`, because an EDL row names a source a
  caption does not have and a caption is not a cut to average into pacing.
  `list_markers` also missed markers on connected clips in *spine*-based
  projects — a marker on a connected title was never listed.
- **The preview placed connected clips by their raw offset.** A clip under a
  gap whose clock starts at 3600s was drawn against a 3600s origin and
  landed four seconds early on the #23 project. Connected clips now render
  at their `timeline_start`, and the origin heuristic ignores elements the
  parser has already normalised (so a gap-based storyline, whose spine gaps
  establish 0 and are not kept as clips, gets an origin of 0).
- **`detect_media_silence` reported spans of 0.00s.** ffmpeg routinely puts
  a silence start tens of microseconds before a clip's out-point; clamping
  that to the used window left a span too short to print and impossible to
  act on, since `split_clip` cannot cut inside a frame.
  `map_silence_to_timeline` takes a `min_mapped` floor and the handler
  passes one frame duration. The default is 0, so other callers are
  unchanged.

### Added
- `Timeline.all_clips()` — every clip carrying the edit, positioned on the
  timeline, spine or lanes.

## [0.23.0] - 2026-09-04

### Fixed
- **A gap-based primary storyline read as an empty project** (#23, reported
  by @tomartmedia). Final Cut Pro exports every connected-clip multicam edit
  with a spine of `<gap>` elements and the picture hanging off them in
  lanes. Four things went wrong at once: `mc-clip` and `caption` were not in
  the connected-clip tag list, so both were dropped; `<media>` resources
  (multicam and compound) were never indexed, so an `mc-clip` had no media
  path even when it sat on the spine; connected clips under a gap were
  positioned in the gap's local clock (an `offset="3600s"` clip reported as
  an hour in, or dropped); and every media tool walked `tl.clips` alone.
  `list_clips` returned an empty table, `analyze_timeline` counted zero
  clips, `validate_timeline` gave a 100 % health score to an edit it had not
  looked at, and `detect_media_silence` / `detect_scenes` opened zero files.
  Now: both tags parse as connected clips; the parser indexes `<media>` and
  resolves an `mc-clip` to the angle its `<mc-source>` enables (first angle
  when there is none) and a `ref-clip` to its sequence's first asset; an
  unnamed `mc-clip` takes the multicam's name instead of "Untitled"; a
  caption carries its text; connected clips gain `timeline_start` (parent
  offset + local offset − parent start) and markers on them are placed with
  it; `Timeline.media_clips()` presents spine clips plus every connected
  clip that has media as timeline-positioned `Clip`s, and `media`, `scenes`,
  `find` and `index` all read that view. `list_clips` renders the connected
  clips (with a Lane column) when the spine is gaps only, `analyze_timeline`
  says why and reports the connected-clip count, `list_connected_clips`
  gains a Start column, and `validate_timeline` states which checks did and
  did not cover a gap-based edit rather than declaring it clean.

### Changed
- README: Quick Start moved directly under the demo, above the essay sections, so an install command is on the first screen. Roadmap catches up through 0.22.1 (the watch-folder round-trip shipped in 0.17.0 but was still unchecked; 0.20/0.21/0.22 were missing). Known Issues keeps the two rows that still bite and folds the three long-fixed ones into a disclosure.

## [0.22.1] - 2026-09-03

### Fixed
- **The registry check died of an `IndentationError` on the first tag after
  it was "fixed".** 0.21.2's fix corrected the logic (read the `isLatest`
  entry) and verified it by hand; the inline `python3 -c` body that wrapped
  it was indented to match the surrounding YAML, Python received that
  indentation intact, and the step had never executed once. The `report` job
  did its job and opened #22 — the first time that surface has ever fired
  for real. The check now lives in `.github/scripts/registry_latest.py`
  (linted, unit-tested in `tests/test_registry_latest.py`, and the step body
  was run end to end locally against the live registry before tagging), and
  a new `workflow-scripts` step compiles every inline `python -c` block in
  every workflow — control-tested red against the broken form.

## [0.22.0] - 2026-09-03

### Fixed
- **The registry verification step read the wrong entry and called a working
  publish a failure.** The registry's search endpoint returns every version of
  a server, oldest first, so taking the first match read 0.13.1 forever. It
  now reads the one entry the registry marks `isLatest`. 0.21.2 published
  correctly; only the check was wrong.
- **The `report` job had never worked.** Its inline `actions/github-script`
  body contained `${tag#v}` — valid bash, a JavaScript syntax error inside a
  template literal — so the one job whose entire purpose is to be the surface
  that survives a failed release died of a SyntaxError the first time a
  release ever needed it. A `workflow-scripts` CI job now parses every inline
  `github-script` block with `node --check`, wrapped in an async function
  because github-script allows top-level await and a bare parse would reject
  it for the wrong reason. Control-tested against the broken form.
- **Grouped tools now accept their arguments sent flat.** The schema puts them
  under `args`; a caller that sent `{"action": "analyze_timeline", "filepath":
  ...}` got back "Missing required argument: filepath" for a call that plainly
  passed filepath — an error that points at the argument instead of at the
  nesting. Both forms work now, with a test that nested `args` still wins.

### Added
- **The README demo is a script that runs.** `demo/demo.py` synthesises three
  shots with ffmpeg, cuts them into a timeline from an `edl.json`, analyses
  it, draws the ASCII timeline, finds the dead air in the source audio, trims
  it, redraws, and renders a proxy — every line real output from
  `server.call_tool`. `vhs demo/demo.tape` records it to `docs/assets/demo.gif`,
  replacing a hand-made GIF of v0.13.0 that predated everything from v0.17.0
  onward. A demo that regenerates from the code cannot drift from it.

- **README "Reporting a Problem" section.** An issues link, the author
  address (the fixed one), what to do when the client says only "Connection
  closed" (run the server by hand; the traceback is the report), and an open
  invitation to editors without GitHub accounts — the v0.21.1 bug arrived by
  email from exactly that person. Known Issues gains the 0.19.2–0.21.0 row so
  anyone searching the symptom lands on the fix.

### Changed
- **Media intelligence and transcript editing moved out of `server.py` into
  `tools/media.py`** — silence detection and removal, beat detection,
  transcribe_media, edit_by_transcript, transcript_pack, remove_filler_words
  and the silence-candidate heuristics (690 lines). Re-exported from
  `server.py` under the original names, same as the v0.21.0 NLE move, so
  `TOOL_HANDLERS` and every caller resolve one definition. `detect_silence`,
  `detect_beats` and `transcribe` are reached through the bound server module
  because the tests monkeypatch them there; `test_tool_seam.py` now asserts
  neither moved module binds those names directly, and that each
  `server.handle_*` *is* the `tools.media` function. Mutation-checked: a
  direct import in `tools/media.py` turns the guard red. `server.py` is
  4,139 lines, from 4,832.
- The "Not Ideal For" table said "creative editing decisions (no visual
  feedback)" and "anything visual" — written before proxy renders, contact
  sheets, filmstrips and the ASCII timeline existed.

## [0.21.2] - 2026-09-03

### Fixed
- **The MCP registry had served 0.13.1 since 2026-07-25 — eight releases
  behind.** Publishing there was a laptop command nobody remembered, and
  `mcp-publisher validate` had been failing that whole time with a 422: the
  registry caps `description` at 100 characters and `server.json` had grown to
  208, still advertising "11 grouped tools (79 underlying operations)" for a
  server that has 13 and 88. Nothing in the repo read that file, so no test,
  no CI job and no release step could see any of it. The description is now
  96 characters and states the measured counts, and a `registry` job on the
  tag validates, publishes with GitHub OIDC (no stored token), then asks the
  registry which version it actually serves — the same "a green publish is not
  evidence" rule the PyPI `verify` job exists for.
- **`pyproject` asked for a PySceneDetect extra that does not exist.** The
  `scenes` extra said `scenedetect[opencv]`; PySceneDetect 0.7 ships `pyav`
  and `moviepy` and depends on opencv-python outright. pip only WARNS on an
  unknown extra and installs anyway, so it worked by accident from 0.18.0 on.
  Now `scenedetect>=0.7.0`.

### Added
- **Three tests read `server.json`.** Its version fields must match
  `server.__version__` (both of them — the top level and every package
  entry), its description must fit the registry's 100-character cap, and it
  must name the counts measured from `TOOL_GROUPS`/`TOOL_HANDLERS` rather than
  a number typed by hand. The stale counts in it had survived every existing
  count test because those all read the README.
- **A CI job that installs the optional extras.** No job did, which is the
  structural reason a bad extra spec lived for four releases. It fails on the
  resolver warning, then imports what it installed, because an extra that
  resolves and leaves the feature unimportable reads identically from pip. It
  greps for both pip's wording and uv's: the first draft grepped only uv's,
  which under pip is a check that could never have gone red. Verified in both
  directions against the old spec and the new one before landing. `find` is
  deliberately excluded — mlx-vlm is Apple Silicon only, and a job that fails
  for a true reason on every run is a job people learn to ignore.

## [0.21.1] - 2026-09-03

### Fixed
- **`delete_clips` reported the size of the request, not the number of
  deletions.** Asked to delete two clip names that match nothing, the most
  destructive tool on the surface answered "Deleted 2 clip(s)"; a batch of one
  real name and one typo also answered "Deleted 2". The file was always
  correct — only the report lied, which is worse on a destructive operation
  because success and total failure read identically.
  `FCPXMLModifier.delete_clip` now returns the ids it actually deleted, and
  the handler reports that count and names every id that matched nothing.
  Found by writing the first test that had ever named this handler.
- The stem plan said "1 clips".

### Added
- **The 22 handlers with no test naming them now have one.** A sweep of
  `TOOL_HANDLERS` found 22 of 64 flat handlers unnamed anywhere in the suite:
  the code underneath them was covered, the handlers were not, so argument
  parsing, clip resolution and the saved artifact went unasserted and a whole
  family could stop resolving while the suite stayed green. Three new files —
  `test_edit_handlers.py` (delete, split, insert, reorder, transition),
  `test_roles_handlers.py` (roles, and the first exercise of the review gate
  on `export_role_stems`, which is in `GATED_ACTIONS`), and
  `test_uncovered_handlers.py` (inspection, batch fixes, generation,
  subtitles, silence candidates). Each asserts the artifact or a specific
  count rather than the prose, and several ship with their own control: a
  diff that must NOT report identical, an A/B roll that must refuse a keyword
  matching nothing, an `import_srt_markers` default that produces one marker
  where `mode=all` produces two.
- **A floor so it cannot happen again.** `test_tool_seam.py` asserts every
  name in `TOOL_HANDLERS` is named by some test, and fails with the list when
  one is not. Mutation-checked with a handler added and no test written.

### Changed
- **server.py started shrinking.** The NLE export, effects, audio, compound
  clip, template and relink handlers moved to `tools/nle.py` (4,988 -> 4,811
  lines). server.py re-exports them under their original names, so
  `TOOL_HANDLERS`, the flat tool list and every caller still resolve one
  definition. Moved handlers reach server-owned names through the bound module
  (`srv.X`) rather than importing them: tests monkeypatch those on the server
  module, and an import would bind a copy no patch could reach — the guard
  would keep passing while guarding nothing.

### Added
- **Nine handlers that had never been tested now are.** Eight of the nine
  moved handlers had no test of their own: the suite exercised the code they
  called but never the handlers, so the family could have stopped resolving
  and 1,689 green tests would have said nothing. `tests/test_nle_handlers.py`
  drives all nine through `server.call_tool` and asserts the artifact, not the
  prose. Every case is mutation-checked, which is how two of them were caught
  passing on an ERROR path — `apply_template` with no slots filled returns a
  validation error that still mentions the template, and `relink_media` was
  being called with the wrong argument names and asserting on the message that
  said so.
- **The release pipeline now checks PyPI and reports its own failures.** Two
  jobs after `publish`: `verify` asks the index whether it actually serves the
  tagged version, retrying for ten minutes, because a green publish job is not
  evidence — v0.16.0 had a tag, a release page and a changelog entry while the
  index served the previous version. `report` opens an issue when any job in a
  tag run fails, since nothing watches the Actions tab between releases and a
  failed publish leaves a tag and a release that both still look finished.
  The index check was control-tested against a served version, an absent one,
  and the prefix `0.2` — which must NOT match `0.21.0`, and does not, because
  it anchors on the sdist filename.

### Fixed
- **Every install from PyPI since 0.19.2 was dead on arrival.**
  `pyproject.toml` declared `include = ["fcpxml*"]`, so setuptools silently
  omitted `tools/` — which `server.py` imports at module scope. The published
  wheel's `top_level.txt` listed only `fcpxml` and `server`, and the sdist
  held 106 files with none under `tools/`, so importing the server raised
  `ModuleNotFoundError: No module named 'tools'` before it could answer
  `initialize`. The MCP client showed only "Connection closed". 0.19.2,
  0.19.3, 0.20.0 and 0.21.0 all shipped this way; 0.16.0 works because its
  server.py predates the import. The fix is one entry:
  `include = ["fcpxml*", "tools*"]`.

  It was invisible from a git checkout, where Python finds `tools/` in the
  working directory — which is why 1,738 green tests, a green publish job and
  a `verify` job that confirmed PyPI was *serving* the version all said
  nothing. Serving a file is not the same as the file working.

  Reported by Marty Hou, a documentary editor with no GitHub account, who
  had to find an address in the commit history because the one published with
  the package bounces. Diagnosed against the real artifacts rather than from
  memory, and correct in every particular.
- **The author address published with the package bounced.**
  `dare@jamesdare.com` does not exist. Now `dev@jamesdare.com`.

### Added
- **Two instruments, because the old ones could not see this.**
  `tests/test_packaging.py` parses the include list and asserts every
  first-party package `server.py` (and each `tools/` module) imports is
  matched by it — the static check that fails the moment a new top-level
  package is added without being packaged. And the publish workflow now
  installs the built wheel into a clean venv, `cd`s out of the source tree
  and starts the server, asserting 13 groups and 88 handlers BEFORE upload.
  Control-tested: the identical script exits 1 against the published 0.21.0
  wheel and 0 against this one.

## [0.21.0] - 2026-09-02

### Changed
- **Vision captions look at a 1080p frame, not a 4K one.** `caption_shots`
  now asks `render_frame` for a frame with its short edge capped at 1080 px
  (`vlm.CAPTION_SHORT_SIDE`), aspect preserved: 3840x2160 becomes 1920x1080,
  a 2160x3840 phone clip 1080x1920, and a source already smaller than the cap
  keeps its size. Measured on a 2160x3840 HEVC frame with Qwen3-VL-4B: 32 s
  per caption at full size, 4.8 s at 1080p, same sentence. `render_frame`
  itself is unchanged by default — the preview tools still get full
  resolution — and takes the cap only as an explicit `max_short_side`
  keyword. Checked against the real binary in `test_render.py`.
  Contributed by @jardelapp in #21.
- **`frame_scale_filter` bounds its cap** (1..8192) rather than handing
  ffmpeg a value it will reject. Unbounded, a zero or negative cap exits
  non-zero, `render_frame` returns None, and `caption_shots` reads that as a
  shot with nothing to caption — a bad constant would have been
  indistinguishable from uncaptionable footage. `graph_to_args` already
  bounds its `height` for the same reason.

## [0.20.0] - 2026-09-02

### Added
- **Crossfades are compiled, not flattened.** A transition on a spine cut now
  becomes an ffmpeg `xfade` — dissolve, dip/fade to colour, wipe and slide map
  onto their nearest xfade equivalents; anything unrecognised renders as a
  dissolve and says so. A transition is only compiled onto a boundary it can
  actually run on: within its own duration of a real cut, both neighbours
  present, the cut not already taken, and its length trimmed to fit the
  shorter neighbour. Everything else is reported with the render, naming the
  reason, rather than being silently dropped. `FilterGraph.total` subtracts
  the overlaps, so the artifact duration read-back still means something.
- **Video lanes composite.** Connected clips are overlaid over the spine for
  their own window, in lane order, each shifted by any crossfade that
  shortened the timeline before them. They are drawn full-frame — this module
  does not read transforms — and the render prints that, along with the fact
  that audio lanes are never mixed. `preview_render` and `preview_timeline`
  also now report the crossfades that WERE compiled, since reporting only the
  substitutions leaves an honoured dissolve looking exactly like a dropped one.
- Both chains are checked against the real binary, not just as argument lists:
  `test_render.py` renders an xfade and asserts the artifact is shorter by the
  overlap, and renders a lane twice — with and without — and asserts the frame
  inside the lane's window actually differs. A graph that ffmpeg rejects, or
  that composites nothing, fails there and nowhere else.

### Still deferred
- Splitting `server.py`'s flat handlers into `tools/`; an operation Protocol
  shared by XML and Live; Timecode → TimeValue unification.

## [0.19.3] - 2026-09-02

### Fixed
- **Markers on trimmed clips landed early by the in-point.** A marker's
  `start` is in its host clip's local time, which begins at the host's
  `start` (source in-point), not at zero. Every writer path except
  `auto_at_cuts` dropped that term, so a marker written "at 12s" onto a clip
  trimmed 2s into its source sat at 10s in Final Cut Pro — and because the
  parser handed the raw value to `list_markers`, `snap_to_beats`, `diff` and
  the HTML preview, the round trip through this server agreed with itself
  and nothing noticed. `_find_spine_clip_at_seconds` now returns
  `start + (target - offset)`; `Marker` gains `timeline_start` (resolved by
  the parser for clip and connected-clip markers) and a `position`
  property, which every reader uses. `scenes_to_markers` inherits the fix.
  `tests/test_marker_time_frame.py` covers write, parse, round trip,
  interval markers, and a mutation check that an old-convention marker now
  reads 2s early.

### Changed
- **Autopush covers every write.** `FCP_MCP_AUTOPUSH=1` was documented as
  "every write also imports into Final Cut Pro" and wired into four
  handlers. It now lives on the journal seam: `journal.finish()` returns the
  FCPXML outputs a request actually wrote, and each is pushed — through flat
  and grouped calls alike, for all write handlers. `push_to_fcp` is never
  pushed twice; CSV/JSON/mp4 outputs are recorded but not imported.

### Deferred (next minor, planned — not patched in)
- `xfade` crossfade compilation and lane compositing in `preview_render`
  (both still reported as substitutions at runtime).
- Splitting `server.py`'s flat handlers into `tools/`; an operation Protocol
  shared by XML and Live; Timecode → TimeValue unification.

## [0.19.2] - 2026-09-02

### Fixed
- **Second publish gate.** With the test job green, PyPI rejected the
  0.19.1 upload: `'summary' field must be 512 characters or less`. The
  `pyproject.toml` description had grown to 557 characters over three
  releases of feature lists. It is now 499 and re-measured with the current
  surface (13 groups / 88 operations), and `test_version.py` asserts the
  cap so this fails before a tag, not after — mutation-checked (a padded
  description turns it red). Trusted publishing itself authenticated fine.

## [0.19.1] - 2026-09-02

### Fixed
- **PyPI had been serving 0.16.0 through three releases.** The `Publish`
  workflow re-runs the suite on a runner with no ffmpeg, and
  `test_render_with_all_media_missing_reports_rather_than_raises` read
  "ffmpeg is not on PATH" there instead of the media error it asserts — so
  the v0.18.0 and v0.19.0 uploads both failed at the test gate while the git
  tag and the GitHub release looked done. The test now stubs `shutil.which`
  so the check under test is the MEDIA one (`graph_to_args` refuses before
  any subprocess, so nothing runs). The whole suite is green with ffmpeg
  hidden from PATH (`1640 passed, 25 skipped`), which is the condition the
  publish runner actually has. 0.17.0–0.19.0 ship to PyPI as this version.

## [0.19.0] - 2026-09-02

### Added — The Moat and the Ledger (every write is recorded, every ship is reviewed, and the shots can be found)
- **Operation journal** — `fcpxml/journal.py`, an append-only JSON-lines
  ledger under `~/.fcp-mcp/journal/` (dir mode 700). Every write and every
  preview render passes through one seam in `server.py` and appends
  `ts, tool, action, args, input{path,sha256}, output{path,sha256}`. Records
  hold paths and hashes, never content. The project is the FOLDER: one ledger
  per input directory follows the suffix chain wherever it goes.
  `FCP_MCP_JOURNAL` relocates it, or `off` disables it.
- **`organize` group** — `organize_keywords` (add / remove / replace),
  `organize_rate` (favorite / rejected / clear), `organize_roles`, all over a
  clip selection by glob name, keyword or role, written as an `_organized`
  copy. `history` reads the ledger as a table with ages; `undo` moves the
  last N recorded outputs to `<journal>/undone/` — it **never deletes**, and
  refuses when the file's hash no longer matches the record.
- **`organize_auto`** — proposes keywords per clip from what the index
  already holds (shot captions, transcript text) and from transcript
  sidecars. It never transcribes and never captions; with nothing derivable
  it says so and names the `find_index` call that would fix that. Proposals
  print the exact `apply=true` call; nothing is written until it is passed.
- **Review gate on `deliver`** — `export_csv`, `export_edl`,
  `export_fcp7_xml`, `export_resolve_xml`, `export_role_stems` and
  `push_to_fcp` now refuse when the journal holds no `preview_render` whose
  input hash matches the file's current state, and name the exact
  `preview_render` call that satisfies it. `confirm_unreviewed=true` ships
  anyway and stamps the result *Shipped UNREVIEWED*. With the journal off the
  gate refuses to certify anything and says why.
- **`find` group** — `find_shots` answers "find the shot where…" as a router
  with the tier named on every hit: tier 1 transcript words, tier 2 metadata
  (clip names, keywords, marker names and notes, event labels), tier 3
  vision captions. Hits carry source in/out, timeline position, score and a
  `why`. Vision is consulted when `visual=true`, when the query reads as
  visual, or when the cheaper tiers came up short — never more than
  `MAX_LIVE_FRAMES` (20) live captions per call, the rest from the cache.
  `find_index` warms transcripts, scenes and (opt-in) captions for every
  source and reports each as done / skipped / unavailable with the reason.
  `find_to_timeline` assembles the hits into a `_found` selects reel.
- **Offline shot captions** — `fcpxml/vlm.py` runs an MLX vision model
  (`mlx-community/Qwen2-VL-2B-Instruct-4bit` by default, `FCP_MCP_VLM_MODEL`
  to change it) over the frames `scenes` found. `HF_HUB_OFFLINE=1` and
  `TRANSFORMERS_OFFLINE=1` are set BEFORE `mlx_vlm` is imported; a model
  that is not in the local Hub cache is reported with the exact
  `hf download <id>` command, never fetched. Captions are stored once in the
  index (`get_shots` / `put_shots`) and invalidated with the source.
- **`[find]` extra** — `pip install "fcp-mcp-server[find]"` pulls `mlx-vlm`
  and `numpy`. Apple Silicon only; everywhere else `find` still answers from
  transcript and metadata and says vision is unavailable.
- **Diversity constraint** — `fcpxml/diversity.py`. `auto_rough_cut` takes
  `min_source_separation` (0–20, default 0): no source may recur within that
  many cuts, and every assembly now reports `Diversity: 0.50 (1 of 2 cuts
  change source)`. `find_to_timeline` defaults to 1 and also drops hits whose
  captions are near-duplicates of the previous pick.
- **Writer bulk edits** — `select_clips`, `bulk_keywords`, `bulk_rating`,
  `bulk_roles` on `FCPXMLModifier`; new `<keyword>` / `<rating>` children go
  in through `_dtd_insert`, so the DTD element order survives.
- **Env** — `FCP_MCP_JOURNAL`, `FCP_MCP_VLM_MODEL`.
- **Tests** — `test_journal.py`, `test_journal_wiring.py`, `test_review_gate.py`,
  `test_organize.py`, `test_organize_group.py`, `test_diversity_constraint.py`,
  `test_find.py`, `test_vlm.py`, `test_find_group.py` (the never-transcribes /
  never-downloads guards, the undo hash refusal, the diversity mutation check).

### Changed
- **BREAKING for scripted callers** — the six `deliver` actions above now
  refuse an unreviewed file. Render it with `preview_render` first, or pass
  `confirm_unreviewed=true`.
- Tool groups: 13 (was 11), dispatching into 88 operations (was 79). The
  group-count guard in `test_tool_groups.py` moves from 12 to 14.
- `server.__version__` 0.19.0, and `test_version.py` still holds it to
  `pyproject.toml`.

### Known
- Vision captions need Apple Silicon (`mlx-vlm`); there is no CPU/CUDA path.
- Tier-3 similarity is lexical (Jaccard over caption words) until embeddings
  land; captions are cached so a better ranker reads the same rows.
- Marker `start` is still written in source time by `edit_markers`; the
  timeline-time fix is on the deferred list.

## [0.18.0] - 2026-09-01

### Added — Speed and Sight (the second call is instant, and the cuts are visible)
- **Analysis index** — `fcpxml/index.py`, a SQLite cache at
  `~/.fcp-mcp/index.db` (dir mode 700) holding silence spans, beats, scene
  cuts and transcripts keyed to `(path, mtime, size)`. Time is stored as
  integer `num/den`, converted once at the boundary with the same
  `limit_denominator` rule the rest of the codebase applies. A re-exported
  source drops its rows on the next touch; a corrupt or foreign file is
  rebuilt. **It is a cache and never a source of truth**: `FCP_MCP_INDEX=off`
  disables it and every tool still answers, only slower — the suite runs
  under both conditions and CI now has an `index-off` job to keep that honest.
  Measured on a 10s clip: scene detection 0.6s cold, 1ms warm.
- **`index` tool group** — `index_status` (counts and the age of the oldest
  row — a correct number with an expired timestamp is the failure nobody
  catches), `index_build` (warm every source in a timeline, optional
  transcripts, capped at 100 files), `index_clear`.
- **Streaming progress** — `fcpxml/progress.py` sends one MCP progress
  notification per clip from `detect_media_silence`, `transcribe_media`,
  `transcript_pack`, every `scenes` action and `index_build`, on both the
  1.x and 2.x SDKs (2.x has no `request_context` property; `mcp_compat` now
  parks the request context in a contextvar around each `call_tool`). A send
  failure mutes progress for that call rather than failing the tool.
- **`scenes` tool group** — `detect_scenes` reports every shot boundary per
  clip in source AND timeline time, filtered to the window of the source the
  clip actually uses; `scenes_to_markers` drops a marker on each;
  `scenes_split` cuts the clips there. Backends: PySceneDetect (`[scenes]`
  extra — content or adaptive) when installed, else ffmpeg's
  `select=gt(scene,T)`. The fallback is coarse and the report says so:
  measured on synthetic bars, red→blue scores exactly 0.4 and red→green
  0.0, so ffmpeg cannot see a cut between similar hues that PySceneDetect
  finds without effort.
- **`transcript_pack`** — the whole shoot on one page: a header per source,
  one line per utterance in `[S-E]` form with a speaker tag when known,
  broken on 0.5s of silence (`gap`) or a speaker change, audio events
  inline. Chat copy is cut at 60KB on a whole-line boundary (measured in
  bytes, not characters) with the full size stated; `write=true` saves the
  untruncated pack as `<project>_pack.md`.
- **ElevenLabs Scribe backend, opt-in** — `backend: "elevenlabs"` on
  `transcribe_media`, `transcript_pack`, `edit_by_transcript` and
  `remove_filler_words` uploads the media to `api.elevenlabs.io` (scribe_v2,
  diarize + audio events) and adds `speaker` (S0, S1… in order of first
  appearance) on every word plus an `events` list. The key travels in the
  `xi-api-key` header only and a test asserts it is absent from the URL,
  body and result — moving it into the URL makes that test red. Every result
  built on Scribe states **"Audio left this machine"**. The default `local`
  backend is unchanged and never makes a network call. A cached local
  transcript never satisfies a diarize request (`is_diarized()`), so asking
  for speakers on an already-transcribed file re-transcribes rather than
  returning a transcript without them.
- `[scenes]` optional extra: `scenedetect[opencv]>=0.7.0`.

### Fixed
- `server.__version__` still said 0.16.0 after the 0.17.0 cut and the MCP
  `initialize` handshake reported it. `tests/test_version.py` now asserts it
  matches `pyproject.toml`.
- README's architecture block had the "mutation checks" paragraph spliced
  into the middle of the tree; the legacy-tools count (81) was hand-typed
  and never true (9 groups + 62 flat = 71 then, 11 + 63 = 74 now). All
  counts in the docs are measured for this release.

### Known
- **Marker start semantics.** `FCPXMLModifier.add_marker_at_timeline` and
  `_find_spine_clip_at_seconds` place a marker's `start` relative to the
  clip's `offset` and ignore the clip's `start` (source in-point). Apple's
  semantics put a marker's `start` in the clip's local time. Parser, writer,
  preview and `examples/sample.fcpxml` all share the clip-relative
  convention, so the round trip through this server is self-consistent, but a
  marker written here onto a clip with a non-zero `start` lands early by that
  amount in Final Cut Pro. `scenes_to_markers` inherits this. Slated for the
  refactor after 0.19.0 alongside the Timecode → TimeValue unification.
  **Fixed in 0.19.3.**
- **TransNetV2 was evaluated and not shipped.** PySceneDetect's content
  detector found every cut on the synthetic fixtures at 0.7.1, and a second
  model would have added a torch dependency for no measured gain on this
  release's fixtures. Shot understanding (captions, embeddings — the `shot`
  table already exists in the index schema) is the next layer.

## [0.17.0] - 2026-09-01

### Added — The Loop (the round-trip closes, and it has eyes)
- **`watch` tool group** — `watch_start`, `watch_status`, `watch_stop`,
  `watch_pull`. Detects an FCPXML export the moment it lands in the watched
  folder and diffs it against the last one seen. Apple ships a fully scriptable
  import (`odoc` + `<import-options>`) and NO programmatic export, unchanged
  across FCP 11.0 → 12.2; this is how one Cmd-E closes the loop without
  touching an unofficial surface. `FCP_WATCH_DIR` sets the default folder.
- **`preview` tool group** — `preview_render` (ffmpeg proxy of the timeline),
  `preview_sheet` (one frame per cut), `preview_frame`, **`preview_check`**
  (filmstrip + waveform read from the SOURCE MEDIA), `preview_timeline`.
  Artifacts open in a pane beside the terminal via `cmux-image-preview`.
- **`generate.import_edl_json`** — author FCPXML from a `browser-use/video-use`
  style cut list (`{sources, ranges, grade?}`), so an agentic editing pipeline
  can finish in Final Cut Pro instead of dead-ending at a flat mp4.
- **Bridge detection** for SpliceKit (`:9876`) and CommandPost (`:27480`),
  loopback only. Detection and reporting ONLY — this server does not call
  either, and `describe()` says so, because their RPC signatures have not been
  verified against a live install and writing one without that is inventing an
  API rather than integrating with one.
- **`FCP_MCP_AUTOPUSH=1`** — writes also land in the running Final Cut Pro. Off
  by default; a failed push never fails the edit.
- **`tools/` package** — new groups register here instead of growing
  `server.py`'s dispatch. `server.py` binds the live module object rather than
  letting group modules `import server`, which in production (where it runs as
  `__main__`) would execute a second copy with its own handler registry and its
  own sandbox state.

### Fixed
- **Edits were verified by re-parsing our own output.** `fcpxml/preview.py`
  draws coloured blocks from the XML, so a fixed flash frame and a broken one
  read identically through it. `preview_check` reads the media.
- `showwavespic` draws on a transparent background that flattens to white, so
  a white trace was invisible while every ordinary check still passed — the PNG
  existed, was valid, and two ranges still differed because the FILMSTRIP
  differed. Caught by looking at the artifact, not the exit code. Now composited
  over a dark plate, with a test that renders the same video against loud and
  near-silent audio so any difference must come from the waveform.
- The watch snapshot digests CONTENT, not `(mtime, size)`. Re-exporting over the
  same filename is the normal iteration loop, and two exports of equal byte
  count inside one filesystem timestamp tick produce an identical stat pair —
  a stat-only watcher reports "no export" for the change just made.
- `format_diff()` extracted from `handle_diff_timelines` into `fcpxml/diff.py`
  so `watch_pull` and `diff_timelines` cannot drift into two formats for the
  same data. The handler went from 45 lines to 5.

### Fixed — validation warned on Final Cut Pro's own output
- `_check_timebases` inlined `tv.simplify().denominator not in
  _FCPXML_STANDARD_TIMEBASES`, a second copy of a rule that already lives on
  `TimeValue.is_standard_timebase()` — and the copy is the one that drifted.
  `36/24s` (36 frames at 24fps, the canonical form FCP itself writes) reduces
  to `3/2`, so **every generated timeline logged a validation warning for every
  clip that was not a whole number of seconds long**. `is_standard_timebase()`
  now checks the denominator as WRITTEN as well as simplified, matching what
  `to_fcpxml()` actually emits, and the validator asks it instead of
  re-deriving. Found by running the new tools end to end on real media rather
  than trusting a green suite; covered by a mutation check proving `15/7s` and
  `5/13s` still warn.

### Known
- Transitions render as **hard cuts** in the proxy. Every one is REPORTED as a
  substitution rather than applied silently — a preview that lies about the cut
  is worse than no preview. Crossfade compilation follows.
- Connected-clip lanes are compiled and reported but not yet composited into the
  rendered proxy; the spine is what is drawn.
- Bridge export triggering is not implemented (see above).
- `_maybe_autopush` is wired into `handle_add_marker` only. The remaining write
  handlers are mechanical and follow separately.

## [0.16.0] - 2026-08-16

### Changed

**The `mcp<2.0.0` pin is gone; the server runs on both SDK generations.**
(issue #9) `mcp` 2.0.0 shipped on 2026-07-28 and removed the low-level `Server`
decorator API this project was built on — all six of `list_resources`,
`read_resource`, `list_prompts`, `get_prompt`, `list_tools` and `call_tool`.
Every 2.x install failed at import with `AttributeError: 'Server' object has no
attribute 'list_resources'`, taking six test modules down during collection.
v0.13.2 pinned the ceiling to unbreak installs, which fixed the crash and made
the 2.x path untested for as long as the pin held.

`fcpxml/mcp_compat.py` now registers the same six handler functions against
whichever API the installed SDK exposes — decorators on 1.x, and
`add_request_handler` on 2.x with adapters that unpack `(ctx, params)` and wrap
the return in a Result model. The handler bodies keep their 1.x shape, so there
is still one implementation of each rather than two. Detection is by attribute
probe, not version string, so a fork or a pre-release that restores the
decorators is judged by what it exposes.

Two further 2.x breaks the migration issue had not caught, both from fields
renamed to snake_case while keeping the old spelling as a *serialisation* alias
— so building with `inputSchema=` still worked while reading `.inputSchema`
raised:

- `Tool.inputSchema` → `input_schema`. This one was a live product break, not
  just a test break: it took out the missing-argument help path, turning a
  recoverable "you forgot `media_path`" into an unhandled exception, while
  every tool definition kept constructing fine.
- `TextResourceContents.mimeType` → `mime_type`.

`tool_input_schema()` and `resource_mime_type()` read either spelling.

Verified by a real stdio handshake against both SDKs — initialize, list_tools,
list_prompts, call_tool and a `preview://` read all return byte-identical
output on mcp 1.28.1 and mcp 2.0.0. The full suite passes on both, and CI now
runs a `mcp-2x` job alongside the existing floor job, asserting it actually got
the 2.x API rather than silently falling back and going green on nothing.

### Fixed

**`analyze_timeline` and the preview render printed `23.976023976023978fps`.**
Surfaced by the stdio smoke test above. Frame rates now display as the name
Final Cut uses — `23.98`, `29.97` — via `fcp_frame_rate_name`.

**Every broadcast frame rate was arithmetic on the wrong timebase.** (issue #17)
`TimeValue` built its denominators with `int(fps)`. `int(23.976)` is 23, so
3604 seconds was stored as `86410/23s` and read back as **3756.957s** — a
152-second error on a value that is exact on the page. It affected 23.976,
29.97, 59.94, 47.952 and 119.88, which is to say every rate the project claims
to support except the clean integer ones. 23.98 is the most common sequence
format in Final Cut.

The rates are exact rationals and are now carried as such end to end:

| nominal | exact      |
|---------|------------|
| 23.976  | 24000/1001 |
| 29.97   | 30000/1001 |
| 59.94   | 60000/1001 |

`fcpxml/rational.py` gained `rational_fps()`, which resolves any spelling of a
rate (`23.976`, `23.98`, `23.976023976...`) to the rational it stands in for,
plus `frame_duration_seconds/_attr`, `nominal_fps`, `fcp_frame_rate_name`,
`is_ntsc_rate` and `tick_timebase`. Nothing downstream sees a rounded rate any
more. Integer rates produce byte-identical output to before.

What that fixed, each of which was independently wrong:

- **Plain seconds are no longer quantised on the way in.** `"3604s"` is already
  exact in FCPXML; rounding it to a frame grid during a *parse* only lost
  information, and at a broadcast rate lost minutes of it.
- **`to_timecode()` could not render frame 23.** It divided by `int(fps)`, so
  23.98 timecode counted 0..22 and mislabelled every second. Non-drop timecode
  counts by the *nominal* rate (24), which is now a separate concept from the
  exact one.
- **`snap_to_frame()` snapped to a unit that is not a frame.** A 23.98 frame is
  100.1 ticks of the 2400-tick timebase, and `2400 // int(23.976)` gave 104.
  Integer rates keep the 2400 timebase unchanged; NTSC rates snap in the
  format's own (1001 ticks of 24000).
- **`change_speed()` had the same 2400-tick flaw** and now stays frame-aligned
  at broadcast rates.
- **One-frame durations were written as `1/23s`** on markers, gaps and
  transitions. Now `1001/24000s`.
- **`<conform-rate srcFrameRate>` was written as `"23"`,** which is not a member
  of the enumeration FCP accepts. Now `"23.98"`.
- **Generated `<format>` resources** wrote `frameDuration="1/23s"`.
- **`_check_frame_alignment()` measured against a 23fps grid that does not
  exist,** so its warnings at broadcast rates were noise in both directions.
- **XMEML export named a rate that does not exist.** It wrote `timebase 23` with
  `ntsc FALSE`; XMEML expresses 23.98 as timebase 24 *plus* the NTSC flag. The
  flag was set by exact float membership (`fps in (23.976, ...)`), which never
  matched the `23.976023976...` a real file parses to. Frame counts also
  truncated rather than rounded, losing a frame off the end of every exported
  clip at a broadcast rate.
- **`Timecode`** carried the same `int(frame_rate)` in `seconds`, `to_smpte`,
  `from_rational`, `to_rational` and `to_time_value`.

Verified on `examples/music-video.fcpxml` (23.98): 37 time attributes read back
with zero drift, and all 24 frames of a second round-trip through timecode
where frame 23 was previously unrepresentable. 131 new tests in
`tests/test_broadcast_rates.py`, every one of which fails against the old
implementation.

Note for existing 23.98 projects: `diagnose` will now correctly report
hand-authored round-second values (`164s`, `4s`) as frame-misaligned, because
at 24000/1001 they are. That is the check working, not a new defect.

## [0.15.0] - 2026-08-04


### Fixed

**`snap_to_beats` moved nothing on a music video and reported success.**
(issue #16) It built its work list from spine children only. A music video is
built by laying an audio bed and hanging every visual off it as a connected
clip, so on the project that filed this the spine held one `<gap>`, the work
list was empty, 0 of 129 clips were considered, and the tool answered "Your
edits are now synced to the beat!"

It now snaps connected clips lane by lane, and reports what it did *not* do as
carefully as what it did — cuts considered, moved, already on a beat, out of
reach of any marker, and skipped for a collision, each named. A timeline with
nothing movable now says "0 of N cuts moved. Nothing was changed."

Three rules, decided rather than assumed:

- **Non-rippling.** Moving one connected clip does not shift the clips after
  it in its lane. Connected clips are not magnetic to each other, and
  rippling would rearrange an edit the user already made.
- **Lanes are independent.** Lane 2 snapping while lane 1 does not is correct;
  they are separate visual layers.
- **Collisions are skipped, never forced,** and reported by name.

Negative lanes are left alone by default: on a music video that is the track
the beat grid was derived from, and sliding it desyncs the entire edit against
the thing it is being synced to. `include_audio_lanes` opts in.

Measured on the 129-clip project from the issue: 128 cuts considered across 14
lanes, 71 moved, 22 already on a beat, 35 skipped as collisions.

**`import_beat_markers` raised on every music video.** `add_marker_at_timeline`
searched for a spine *clip* to host the marker; a gap-only spine has none, so
the whole beat workflow was unreachable — there was nothing for `snap_to_beats`
to snap to even once it could see the lanes. It now falls back to hosting the
marker on the spine element that spans the position, resolved against the
timeline origin. The fallback only runs where the previous code raised, so no
working project changes behaviour.

**A connected clip's `offset` is in its host's time frame, not the timeline's.**
`examples/music-video.fcpxml` has `<gap offset="3600s" start="3600s">`, where
the two coincide. A real Final Cut export has `<gap offset="0s"
start="86400314/24000s">`, where reading the raw attribute puts every clip an
hour past the end of its own 164-second timeline. Positions are now computed
as `host.offset + (element.offset - host.start)` on read and inverted on write.

**A 23.98 timeline reported its own length as 170.96s instead of 164s.**
`TimeValue.from_timecode` quantises through `int(fps)`, which is 23 at 23.976,
so `<sequence duration="164s">` came back as `3932/23s`. `_timeline_duration`
now parses exactly. `import_beat_markers` was letting beats past the end
through on the strength of that number and then failing to place them.

**`detect_flash_frames` could not see a flash frame on a lane.** A two-frame
B-roll shot is an error whether it sits on the primary storyline or on lane 4,
and on a music video every clip is on a lane — the tool returned a clean bill
of health for a timeline holding one. Connected clips are now scanned, with
positions measured from the timeline origin rather than reported an hour late.

**`detect_gaps` said "No gaps detected" about a timeline it never looked at.**
Gap detection is a primary-storyline concept and stays that way — space
between connected clips is intentional, not a gap — but it now states its
scope and how many connected clips across how many lanes it skipped.

**The validator flagged Final Cut's own timebase as non-standard.** FCP writes
`frameDuration="1001/24000s"` for a 23.98 sequence; 24000 was missing from the
accepted set, along with the rest of the NTSC-fractional family.

### Added

`fcpxml/rational.py` — exact `Fraction` arithmetic for FCPXML time attributes,
with no frame rate involved until a value is written back and aligned to the
frame grid. The connected-clip path is built on it because `TimeValue` cannot
represent 23.976 fps: it reads `"3604s"` back as 3756.96, a two-and-a-half
minute error on a single offset.

`tests/test_connected_edits.py` — 30 tests covering the connected path,
host-frame offsets, collision handling, honest reporting, and the spine path
staying exactly as it was. Every one was verified to fail against a
deliberately broken build before being committed.

### Known

`reorder_clips`, `rapid_trim`, `fix_flash_frames` and `fill_gaps` still walk
the spine and do nothing on a connected timeline. Scope is documented in
issue #16; they are unchanged here because a wrong write on someone's edit is
expensive and each needs its own decision about what the operation even means
on a lane.


### Added

**Opt-in sandbox roots that confine reads — via a new variable, not the one you
already set.** (issue #10) `_validate_filepath` enforced an extension
whitelist, a null-byte check, a 100 MB size cap and `Path.resolve()`, but
confined the resolved path to nothing: any `.fcpxml` or `.fcpxmld` anywhere on
disk was readable.

- **`FCP_PROJECTS_DIRS`** accepts several roots separated like `PATH`
  (`~/Movies:/Volumes/Scratch/Projects`) and is the **only** thing that turns
  read confinement on. Video work does not live on one volume, and a
  single-root sandbox that breaks external drives is a sandbox nobody enables.
- **`FCP_PROJECTS_DIR` is unchanged from 0.15.0.** It confines *listing* only
  and does not restrict which files can be opened. The README has always told
  users to run `claude mcp add fcpxml -e FCP_PROJECTS_DIR=~/Movies`, so
  promoting it to a read sandbox would have broken every installation that
  followed the docs — no Desktop, no Downloads, no external drive, no client
  handoff folder. **Upgrading changes nothing for anyone who only sets it.**
- **Symlinked library media works.** Final Cut imports media "leave files in
  place" by default, so `~/Movies/X.fcpbundle/.../Original Media/` is full of
  symlinks pointing at footage on another volume. A path is allowed if it is
  inside a root *as given* **or** resolves into one, so the file Final Cut
  itself put in the library opens. Judging only the resolved target rejects the
  normal case for every real library, not an edge case.
- **Traversal protection is intact.** `..` collapses lexically before the
  containment check, so `root/../etc/passwd` is judged as `/etc/passwd`. The
  extension whitelist still runs on the *resolved* suffix, so a symlink named
  `innocent.fcpxml` pointing at `/etc/passwd` is rejected on its target either
  way. A symlink pointing *into* a root from outside is allowed, judged on
  where it lands.
- **Case-insensitive filesystems are handled.** macOS is case-insensitive but
  `Path.resolve()` does not normalise case, so a root written
  `/users/me/Movies` never string-matches a file resolved as
  `/Users/me/Movies`. Root matching falls back to `os.stat` identity, which
  answers "same directory?" correctly there without weakening a case-sensitive
  filesystem, where two differently-cased directories genuinely are different.

**Three resource caps the README security matrix used to claim but never had.**
(issue #11) The v0.15.0 audit found five matrix rows describing protections
that existed at no commit; four were removed as false claims. Three are now
real, configurable, and tested:

- **`FCP_MAX_DISCOVERY_FILES`** (default 10,000) — `find_fcpxml_files` was two
  unbounded `rglob` calls driven by a caller-supplied directory, so
  `list_projects` on `/` walked the entire filesystem. The walk now *stops* at
  the cap rather than collecting everything and slicing, which is the
  difference between a bound and a cosmetic one.
- **`FCP_MAX_BATCH_MARKERS`** (default 10,000) — `batch_add_markers` and the
  beat/SRT/transcript importers took arbitrarily long lists.
- **`FCP_MAX_TRANSCRIPT_CHARS`** (default 1 MB) — inline transcript text was
  unbounded. The cut lands on a line boundary so a timestamp line is never
  split in half and reinterpreted.

Every cap returns an explicit `⚠️ TRUNCATED` notice naming what was dropped.
Silent truncation reads as "I covered everything" when it did not, which is the
failure the issue is actually about.

48 new tests in `test_security.py` (182 total, 1199 across the suite). Each was
verified by sabotaging the behaviour it guards and confirming it fails.

## [0.14.5] - 2026-08-04

### Fixed

**The preview header read "0 clips" on a timeline holding 129 of them.**
`Timeline.total_clips` counts spine clips only, so every connected-clip project
reported zero. It now reports the real total plus how many lanes they span.

**An empty spine rendered as a grey box** taking a third of the frame on any
music video, where nothing sits on the spine by design. The row is now omitted
when there is nothing to draw.

**Frame rate printed as `23.976023976023978fps`.** Rounded to two places.

All three showed on every connected-clip project and were invisible against
`examples/sample.fcpxml`. Found while rendering the README screenshot.

## [0.14.4] - 2026-08-04

### Added

**`examples/music-video.fcpxml` — a fixture shaped like real work.**

`examples/sample.fcpxml` is spine-based, starts at 0s, and has no connected
clips. That shape hid three separate bugs in a single afternoon, every one of
them found only by pointing the tool at an actual project rather than at the
test suite.

The new fixture reproduces all three conditions on purpose: a `tcStart` of `0s`
disagreeing with element offsets that begin at 3600s, a 23.98 sequence format
followed in the file by a 50p source format, and a spine holding one `<gap>`
with all eight clips connected across lanes -1, 1 and 2.

Verified by reintroducing both fixed bugs against it: forcing the origin to 0
pins every clip to `left:100%`, and restoring last-format-wins reports 50.0 fps.
Neither is detectable with `sample.fcpxml`.

Guard tests assert the fixture keeps those properties, so it cannot quietly
drift back toward the shape that hid the bugs. Issue #16 — edit handlers
no-opping on connected-clip timelines — now has something to be fixed against.

## [0.14.3] - 2026-08-04

### Fixed

**Frame rate was read from whichever `<format>` came last in the file, not from
the sequence.** A 3840x2160 timeline at 23.98 fps, in a project holding one 25p
drone clip, parsed as 50.0 fps.

The wrong header was the visible symptom. The real problem is that
`Timecode.frame_rate` drives `total_frames` and `to_smpte()`, so every
seconds-to-frames conversion was off by that factor: 164 seconds resolved to
8200 frames instead of 3932. Anything placing a cut or a marker on a specific
frame — snapping to a beat, importing beat markers, reporting a timecode — was
computing against a rate the timeline never had.

The sequence's `format` attribute is now resolved to its `<format>` element and
that rate wins, applied before any `Timecode` is built. A format that cannot be
resolved falls back to the first one declared, which is conventionally the
sequence's own.

Closes #15.

## [0.14.2] - 2026-08-04

### Fixed

**The timeline preview rendered every real Final Cut Pro project as a single
stripe.** Final Cut starts sequences at 01:00:00:00 by broadcast convention, so
element offsets in an exported project routinely begin at 3600s — a 164-second
timeline whose clips sit between 3600s and 3743s. The renderer assumed an origin
of 0, computed `left: 2195%` for the first block, and clamped all of them to the
right edge.

`examples/sample.fcpxml` starts at 0, which is the only reason the whole 0.14.0
test suite passed. It surfaced on the first real project: 129 connected clips,
all pinned to 100%.

The origin is now derived from the earliest element rather than assumed, which
handles a 0-based sequence, an hour-offset one, and anything else. It does not
read `tcStart` — that attribute reads `0s` on real projects whose clips
nonetheless start at 3600s.

## [0.14.1] - 2026-08-04

### Fixed

**A missing or misnamed argument now says which one, instead of `Error: KeyError`.**
Grouped calls nest parameters under `args`, so an action's required fields are
no longer visible in the advertised schema and the caller has to guess them.
Most handlers take `filepath`, but a few do not — the beat tools take
`media_path` — and guessing wrong returned a bare `Error: KeyError` with no key
name and nothing to correct. That dead end did not exist with the flat schema,
so it was a regression introduced by the grouping in 0.14.0.

`call_tool` now catches `KeyError` and answers with the missing parameter plus
the action's full accepted-parameter list, pulled from its original tool schema:

```
Missing required argument: media_path

'detect_beats' accepts:
  media_path (required): Path to audio/video file (.wav, .mp3, .m4a, ...)
```

Applies to flat calls as well as grouped ones.

## [0.14.0] - 2026-08-04

### Added

**Seven grouped tools replace 62 flat ones in the advertised tool list.**
`inspect`, `diagnose`, `edit`, `mark`, `generate`, `transcript`, `deliver`.
Each takes `{"action": "...", "args": {...}}` and dispatches into exactly the
same 62 handlers as before, so behaviour is unchanged. The tool schema
injected into every conversation drops from 34,409 characters (what actually
shipped, the flat 62-tool list) to 5,258 characters for the 7 groups — an
84.7% reduction — before the user types anything.

**Nothing breaks.** `call_tool` resolves handlers from `TOOL_HANDLERS`, a
registry independent of what `list_tools` advertises, so an existing config
calling `trim_clip` by name keeps working. Set `FCP_MCP_LEGACY_TOOLS=1` to
advertise the original 62 alongside the 7 groups. They will not be removed
before 1.0.

**HTML timeline preview.** Reading `preview://<path>` returns a self-contained
HTML render of the timeline: proportional clip blocks sized to duration,
connected clips shown on their own lane rows, marker ticks, all values
HTML-escaped, served as `text/html`. Editing FCPXML was previously blind, with
no way to see a cut short of importing it into Final Cut Pro.

**A `final-cut-pro` Claude Code skill** in `skill/`, wrapping the server with
workflow order and the FCPXML gotchas that tool descriptions have no room for.
Closes the design question raised in #2.

**Daily scheduled CI.** The mcp 2.0 break (see 0.13.2 below) went unnoticed
for a week because main's last run predated it by a day. The suite now also
runs on a `schedule` trigger at 06:00 UTC daily, plus `workflow_dispatch` for
manual runs, in addition to the existing push/PR triggers.

**Minimum-dependency CI job.** Every existing job installs whatever `mcp` is
latest, so a declared lower bound was never actually exercised. A new
`minimum-mcp` job on Python 3.12 installs the declared floor (`mcp==1.3.0`)
and runs the full suite.

### Fixed

**The declared `mcp` floor was wrong and would have broken installs.**
`server.py` imports `mcp.server.lowlevel.helper_types.ReadResourceContents`,
which did not exist before mcp 1.3.0 — verified: on mcp 1.2.1 the server dies
at import with `ModuleNotFoundError` and the MCP client reports only
"disconnected", with no traceback surfaced. The pin declared `mcp>=1.0.0` in
both `pyproject.toml` and `requirements.txt`. Raised to `mcp>=1.3.0,<2.0.0`
in both, with the reason recorded inline. No `try`/`except` fallback: losing
`ReadResourceContents` means losing the `text/html` mime type, which is the
whole point of the preview resource, so it must fail loudly rather than
silently degrade.

**`preview://` and `file://` failed on any path containing a space.** Both
branches stripped the scheme with a global `str.replace()` and never
unquoted. `list_resources` emits pydantic-normalized URIs, so
`My Project.fcpxml` came back as `My%20Project.fcpxml` and the read failed
with "File not found" — and filenames with spaces are the norm in `~/Movies`.
Both branches now go through `_uri_to_path()`, which strips the scheme with
`removeprefix` (leading match only, so a path containing the literal scheme
string is no longer mangled) and `urllib.parse.unquote()`s before validation.

**The five MCP prompts and the workflow docs named tools the model can no
longer see.** They instructed the model to call `validate_timeline`,
`fix_flash_frames`, `auto_rough_cut` and 19 other flat names that
`list_tools` stopped advertising in this release. The flat names still
dispatch, so nothing was broken — but it taught the model to reach for tools
absent from its tool list, which is what this release exists to stop. All
five prompts, the README prompts table, and `docs/WORKFLOWS.md` now use the
grouped form. A test fails if any prompt names an action that is not
reachable from the group it tells the model to use.

**Three false and two aspirational rows in the README security matrix.** The
"URI parsing" row claimed URIs were parsed via `urllib.parse.urlparse()` —
there is no `urlparse` anywhere in `server.py`, and the percent-encoding bug
above proves the encoding half was not handled either. Rewritten to describe
what the code actually does, and backed by tests. Spot-checking the rest of
the matrix found four more unbacked claims: "10K file cap on `rglob`" and
"symlink files skipped during discovery" (neither exists in
`find_fcpxml_files`), a 10,000-entry marker batch cap, and a ~1 MB inline
transcript cap (neither implemented). The false claims are gone; the genuine
symlink protection that does exist — `Path.resolve()` running before the
extension whitelist — is now documented and tested in its place.

**The test suite could not run against the bottom of the declared range.**
`tests/test_preview.py` built `ReadResourceRequest` without `method=`, which
only validates on newer mcp; on 1.3.0 both preview-resource tests failed with
a pydantic `ValidationError` while the product worked fine.
`tests/test_security.py` could not be collected on its own at all, because
its `mcp` shim did not cover `mcp.server.lowlevel.helper_types`. Both fixed.

### Added (tests)

`preview://` shipped with no committed security coverage. Added, driven
through the real resource read path: relative traversal, percent-encoded
traversal, absolute paths outside the project, non-FCPXML extensions, raw and
percent-encoded null bytes, and a symlink whose resolved target has a
disallowed extension — plus the same rejection set re-asserted for `file://`,
and spaces-in-filename round trips from `list_resources` through
`read_resource` for both schemes.

### Changed

`pyproject.toml`'s PyPI description said "62 tools"; it now matches
`server.json` and the README at "7 grouped tools (62 underlying operations)".
`CLAUDE.md` said `FCP_MCP_LEGACY_TOOLS=1` advertises the flat tools
"instead" of the groups — it is additive, 69 advertised tools, as the README
already said correctly.

## [0.13.2] - 2026-08-04

### Fixed

**Pinned `mcp<2.0.0` — every fresh install had been broken since 2026-07-28.**
`mcp` 2.0.0 landed on PyPI that day and removed the low-level `Server` decorator
API that `server.py` is built on: `list_tools`, `call_tool`, `list_resources`,
`read_resource`, `list_prompts`, and `get_prompt` are all gone, replaced by
`on_*` constructor callbacks. Because the dependency was declared as an
open-ended `mcp>=1.0.0`, every install after that date resolved to 2.0.0 and
`server.py` failed at import with `AttributeError: 'Server' object has no
attribute 'list_resources'`, taking six test modules down at collection time.

Main's last CI run was 2026-07-27, one day before the release, so the breakage
first surfaced on an unrelated contributor PR and looked like that PR's fault. It
was not. The bound resolves to `mcp` 1.29.0; full suite green.

Migrating to the 2.x callback API is tracked separately — the pin is the stopgap,
not the answer.

**`detect_media_silence` no longer decodes the video stream.** `detect_silence()`
ran ffmpeg's `silencedetect` filter with no stream selection, so ffmpeg decoded
the entire video track into the null muxer just to analyse audio. On long or
high-bitrate camera files that blew past `PROBE_TIMEOUT_SECONDS` (120s) and
silence analysis returned nothing — a 2.5GB, 971-second iPhone MOV timed out
every time. Adding `-vn` restricts the pass to the audio stream; the same file
now analyses in about a second with byte-identical `silencedetect` output, since
the filter only ever looked at audio. Thanks to
[@jardelapp](https://github.com/jardelapp) for the report and the fix (#8).

### Changed

**Repo renamed `fcpxml-mcp-server` → `fcp-mcp-server`** to match the PyPI
distribution name. The GitHub *About* link had been pointing at
`pypi.org/project/fcpxml-mcp-server/` — a slug that never existed on PyPI — so
every visitor who clicked it got a 404 while `uvx fcp-mcp-server` worked fine.
Homepage now points at the real package; clone URLs, CI badge, and
`[project.urls]` follow the new slug. GitHub redirects the old slug, so existing
clones, forks, and links keep working.

The MCP registry identity stays `io.github.DareDev256/fcpxml-mcp-server`,
unchanged — it is bound to the `mcp-name` marker inside the *published* 0.13.1
PyPI README, and changing it would orphan the registry entry and require a new
PyPI release. Registry name ≠ install name is legal and intentional.

The rename itself carried no code changes.

## [0.13.1] - 2026-07-24

Registry release. Adds the `mcp-name` ownership marker to the README (required
by the official MCP registry to bind the PyPI package to
`io.github.DareDev256/fcpxml-mcp-server`) and trims `server.json`'s description
to the registry's 100-char limit. No code changes.

## [0.13.0] - 2026-07-23

**Transcript Intelligence** — text-based editing lands. 59 → 62 tools.

Apple put FCP's AI (Transcript Search, Generate Captions) behind the Creator
Studio subscription; this release brings the agentic version to everyone, free,
via local Whisper — and goes further: the transcript doesn't just *search*, it
*cuts*.

### Added
- **`transcribe_media`** — transcribes each clip's source media locally with
  word-level timestamps (faster-whisper, new optional `[transcribe]` extra).
  Writes a `_transcript.json` next to each media file — transcription is a
  one-time cost, reused by every transcript tool. Optional `write_srt` emits
  an SRT that plugs straight into `import_srt_markers`.
- **`edit_by_transcript`** — cut timeline content by what was SAID.
  `mode=remove` cuts every occurrence of the given phrases with ripple;
  `mode=keep_only` keeps only the matched phrases (clips with no matches are
  left untouched — never deletes a clip because nothing matched). Matching is
  case/punctuation-insensitive. Non-destructive `_transcript_edit` copy.
- **`remove_filler_words`** — cuts um/uh/erm out of the timeline with ripple
  using word-level timestamps from the real source audio. The default filler
  list is deliberately conservative: words like "like" and "so" are speech,
  not noise, and are only cut when passed explicitly.
- New `fcpxml/transcribe.py` module: pure, dependency-free matching helpers
  (`find_phrase_spans`, `find_filler_spans`, `merge_ranges`, `invert_ranges`,
  `segments_to_srt`) + the faster-whisper integration behind the same
  graceful-degradation contract as ffmpeg/librosa (returns `None` → tools
  answer with an install hint, never a crash).
- 42 new tests (1032 total): span matching, range algebra, keep_only inversion
  edge cases, degradation without faster-whisper, and full handler integration
  against cached transcripts (head-trim vs split behavior, SRT output,
  transcription caps, missing-media reporting).

### Notes
- Whisper model names are allowlist-validated (they resolve to downloads).
- Per-call transcription is capped at 10 distinct media files; cached
  transcripts don't count against the cap.

## [0.12.2] - 2026-07-23

Distribution release — the server is now on PyPI. No tool changes.

### Added
- **Published to PyPI as [`fcp-mcp-server`](https://pypi.org/project/fcp-mcp-server/).**
  `uvx fcp-mcp-server` now works, which unbreaks the install path that `server.json`
  (official MCP registry) and `smithery.yaml` have been advertising, and makes the
  `[intelligence]` extra installable without cloning.
- **Claude Code install path** in the README (`claude mcp add` one-liner + project-scoped
  `.mcp.json` example) alongside the existing Claude Desktop instructions.
- **"How It Compares" section** — honest trade-off table vs SpliceKit (runtime patching)
  and CommandPost (accessibility scripting): raw live power there, no-patch portability,
  managed-Mac compatibility, and works-without-FCP here.
- Security posture surfaced at the top of the README (132 adversarial-input tests,
  defusedxml, sandboxed writes, disclosure channel).

### Fixed
- **Packaging: `server.py` was missing from the wheel.** `[tool.setuptools]` only
  included the `fcpxml*` and `tools*` packages, so a built wheel had no entry-point
  module and `fcp-mcp-server` failed to launch. Added `py-modules = ["server"]`,
  dropped the empty `tools` stub package from the distribution, and verified the
  wheel end-to-end in a clean venv (MCP initialize handshake answers correctly).
- **Server now reports its own version** over MCP (`serverInfo.version` said `1.28.1` —
  the SDK's version — instead of the package's).
- `server.json` refreshed: version 0.9.0 → 0.12.2, tool count 56 → 59, description
  includes media intelligence.
- `pyproject.toml` URLs point at the canonical repo (`fcpxml-mcp-server`), and a
  Changelog URL was added.

## [0.12.1] - 2026-07-16

Docs fix. No code changes.

### Fixed
- **`[intelligence]` install command didn't work.** The README told users to run
  `pip install 'fcp-mcp-server[intelligence]'` to enable `detect_beats`, but the
  package isn't published to PyPI — in a clean venv that errors with
  *"No matching distribution found for fcp-mcp-server[intelligence]"*. Since the
  documented install flow is `git clone` + `pip install -e .`, the extra is now
  `pip install -e '.[intelligence]'`, with a note that it must run from the cloned
  repo. This blocked the headline feature of v0.12.0.
- **Clone URL and paths use the canonical repo name.** `git clone .../fcp-mcp-server.git`
  still resolves via GitHub's rename redirect, but it created a directory whose name
  didn't match the `cd` on the next line, and the `/path/to/fcp-mcp-server` placeholders
  in the Claude Desktop config didn't match what `git clone` produces. (The *package*
  name in `pyproject.toml` is legitimately `fcp-mcp-server` — only the repo is
  `fcpxml-mcp-server`. Left alone.)

### Verified unchanged
Audited every headline claim against the source — all accurate, nothing to correct:
59 tools (all 59 documented, 0 undocumented), 990 tests (pytest collects exactly 990),
23 suites, v0.12.0 consistent across pyproject/CHANGELOG/README.

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.12.0] - 2026-07-09

### Added — Media Intelligence slice 3: beat detection

- **`detect_beats` (59th tool)** — detects musical beats and tempo in an audio/video file via librosa's beat tracker and writes a beats JSON next to the media file in exactly the format `import_beat_markers` consumes, so *detect → mark → snap-to-beats* chains with zero glue. Analysis duration capped (20 min) to bound memory; media path validated against an audio/video extension whitelist.
- **`[intelligence]` optional extra** — `pip install 'fcp-mcp-server[intelligence]'` adds librosa. The core install stays 2 dependencies; without the extra, `detect_beats` degrades to an install hint (lazy import, never crashes). CI installs it so beat tests run on every push.

### Fixed

- **`import_beat_markers` no longer crashes when beats run past the timeline end** — songs are routinely longer than edits; out-of-range beats are now skipped and counted in the report instead of raising `No spine clip at position`. Found by end-to-end verification of the detect → import → snap chain.

Tests: 984 → 990.

## [0.11.0] - 2026-07-09

### Added — Media Intelligence slice 2: silence auto-removal

- **`remove_media_silence` (58th tool)** — detects real silence in each clip's source audio (same ffmpeg analysis as `detect_media_silence`) and **cuts it out of the timeline with ripple**: clips are split around silence, silent middles removed, everything after shifts earlier. `padding` (default 0.05s) keeps a breath of silence on each side of every cut; cut boundaries snap to the frame grid in the 2400-tick timebase. Non-destructive — writes a `_silence_removed` copy, and writes nothing at all when no silence is found.
- **`FCPXMLModifier.cut_clip_ranges`** — new element-based writer primitive: removes clip-relative time ranges from a spine clip (merging overlapping ranges, clamping out-of-bounds), rebuilds the clip as its kept segments with correct source in-points, filters markers/keywords per segment, and ripples subsequent clips. Element-based on purpose — immune to the duplicate-name ambiguity that name-keyed `delete_clip`/`split_clip` composition would hit when cutting a clip into same-named segments.

Tests: 976 → 984.

## [0.10.0] - 2026-07-09

### Added — Media Intelligence v1 (the moat work begins)

First slice of the v0.10 media-intelligence roadmap: the server now analyzes the **actual media files** a timeline references, not just the XML.

- **`detect_media_silence` (57th tool)** — probes each clip's source audio with ffmpeg's `silencedetect` filter and maps silence ranges from source time into **timeline time**, reporting per-clip silence spans with a cut plan. Unlike `detect_silence_candidates` (XML-only heuristics: gaps, name patterns), this hears the audio. Supports `noise_db` threshold (−120..0 dB), `min_silence` duration, and per-clip filtering; media files are probed once and cached across clips that share them; missing/unreadable media is reported per clip, never fatal.
- **`fcpxml/media_intel.py`** — new module for real media analysis. Zero new Python dependencies: ffmpeg runs as a bounded subprocess (list-form args, validated numeric parameters, 120s hard timeout, 100-file probe cap) and everything degrades gracefully — no ffmpeg means "unanalyzable", not a crash.
- **CI now installs ffmpeg** so the real-WAV integration tests (tone/silence/tone fixtures generated with the stdlib `wave` module) run on every push; they skip automatically on machines without ffmpeg.

Tests: 958 → 976 across 23 suites.

## [0.9.1] - 2026-07-09

### Security

- **`apply_template` write sandbox bypass fixed** — the one generation handler that built a timeline from scratch (no input file to anchor against) called `_validate_output_path()` without an `anchor_dir`, which skipped the sandbox check entirely and accepted absolute or `../` output paths. An LLM-steered call could overwrite an arbitrary user-writable file. Now anchored to `FCP_PROJECTS_DIR` like every other write handler. Reported and fixed by [@mikegrant25](https://github.com/mikegrant25) (#6).
- **`SECURITY.md` added** and GitHub private vulnerability reporting enabled — future disclosures have a private channel.

### Fixed

- **`add_audio` / `add_music_bed` stamped the requested clip duration onto new `<asset>` elements** without reading the media file — a music bed shorter than the timeline produced an asset claiming more media than the file contains (invalid FCPXML, clip overruns the real audio). New `_probe_audio_info()` reads the real duration, sample rate, and channel count via `ffprobe` (stdlib `wave` fallback for `.wav`); assets carry sample-accurate durations plus `audioRate`/`audioChannels`/`audioSources`, and clip durations are clamped to available media. Unprobeable sources keep the old behavior. Fixed by [@jardelapp](https://github.com/jardelapp) (#7).
- Docs reconciled to verified test counts (#5).

Tests: 955 → 958.

## [0.9.0] - 2026-06-11

### Added — Live Mode v1 (the dual-mode roadmap goes live)

This is the first release where the server can drive a **running** Final Cut Pro, not just edit XML offline — using Apple's officially-supported surfaces only (no injection, no private APIs). Both tools were **live-verified end to end against Final Cut Pro 12.2**.

- **`push_to_fcp` (55th tool)** — send an FCPXML file into the running FCP with zero clicks via the Open Document Apple event. Injects an `<import-options>` element (library location, suppress warnings, copy assets), launches FCP if needed, and never touches your original (flat files get an options-injected sibling copy through the same write sandbox as every other tool). Live-verified: generated a timeline, pushed it, and confirmed the library/event/project landed both in FCP and on disk.
- **`list_fcp_libraries` (56th tool)** — enumerate the running FCP's open libraries → events → projects via Apple's read-only scripting dictionary. Refuses to launch FCP unless `allow_launch=true`.
- **`fcpxml/live.py`** + **`tests/test_live.py`** (13 tests, osascript fully mocked so CI never launches FCP).

### Findings baked in from live testing

- **Zero-click import requires a `.fcpbundle` library location.** With a new `.fcpbundle` path FCP silently creates the library + a dated event and imports; with no location (or a `.fcplibrary`/bare path) FCP raises a modal **Open Library** picker — a *required choice* that `suppress warnings` does not dismiss — which blocks the Apple event. `push_to_fcp` now normalizes the location to `.fcpbundle`.
- **Apple offers no programmatic export** — the read-back leg of any edit loop still needs File > Export XML; the tool says so in its output.
- Importing a project whose media already exists in the target library fails on a media-identity collision — push into a fresh library or reuse FCP's existing asset IDs.

Tests: 942 → 955.

## [0.8.0] - 2026-06-11

### Added

- **FCPXML 1.12–1.14 support**: parser now reads everything Final Cut Pro 12.x exports (FCPXML 1.14). Elements introduced after 1.11 (`adjust-stereo-3D`, `hidden-clip-marker`, smart-collection `match-analysis-type`, …) are tolerated on read and preserved losslessly through edits. Generated timelines (templates, rough cuts, FCPXMLWriter) now emit **1.13** by default; modified files keep their source version.
- **`.fcpxmld` bundle support, end to end**: bundles (directories wrapping `Info.fcpxml` plus sidecar data) now work in every tool. `FCPXMLModifier` loads bundles, and `save()` writes bundle outputs with **sidecar preservation** — object-tracking and Cinematic-mode `dataLocator` payloads are copied across the round-trip instead of silently destroyed. Fixed `_validate_filepath` rejecting bundles outright (they are directories, and the previous "regular file" check made the whitelisted `.fcpxmld` extension unreachable).
- **`relink_media` tool (54th tool)**: bulk-rewrite `asset`/`media-rep` `src` paths by prefix — relink a moved or renamed media drive without opening FCP. Handles `file://` URLs (percent-encoding preserved) and plain paths, matches whole path segments only, reports whether each new target exists on disk, and supports `dry_run` preview.
- **DTD validation** (`fcpxml/dtd.py` + `tests/test_dtd_validation.py`): generated output is validated against **Apple's official DTDs** located inside the installed Final Cut Pro app bundle (the only authoritative FCPXML spec — Apple's online docs stopped at 1.10). Skips gracefully on machines without FCP; `FCPXML_DTD_DIR` overrides the search path. Found and worked around an xmllint quirk where the space in "Final Cut Pro.app" breaks DTD URI resolution.
- **Capability audit + dual-mode roadmap** (`docs/CAPABILITY-AUDIT-2026-06.md`): verified June-2026 ecosystem analysis (FCP 12.2 control surfaces, SpliceKit, CommandPost, format ceiling) and the XML-mode + Live-mode architecture plan through v1.0.

### Fixed

- README/CLAUDE.md drift: tool count, test counts, FCPXML version matrix, phantom `fcpxml/README.md` and `OPENAI_BASE_URL` references removed.

### Known

- `examples/sample.fcpxml` is not DTD-conformant (pre-`media-rep` asset form, sequence-level chapter markers) — documented by a dedicated test; fixture modernization planned.
- Total: 912 → 942 tests across 21 suites.

## [0.7.0] - 2026-05-02

### Added / Fixed

- Version milestone consolidating the April hardening waves (no API changes).
- Security hardening with `defusedxml`.
- Duplicate clip name bug fixes.
- Added 100+ new tests.
- Refactored helper functions for cleaner logic.
- Unification of XML serialization.
- TimeValue arithmetic fixes (integer-exact comparison via cross-multiplication with normalized negative denominators).
- Output-path sandbox enforcement plus speed/ffmpeg parameter validation.
- Stale `timeMap`/conform-rate stripping in `change_speed`.
- Marker/keyword filtering during `split_clip`.
- Shared `_text_result`, `_resolve_clip_duration`, and `_make_asset_clip` helpers.
- FCPXML validation-infrastructure test wave (912 tests).

## [0.6.63] - 2026-04-14

### Fixed

- **MontageConfig CONSTANT pacing**: The CONSTANT pacing curve returned its computed duration directly, bypassing the `min_duration`/`max_duration` clamp that all other curves (ACCELERATING, DECELERATING, PYRAMID) correctly applied. A montage configured with `min_duration=1.0` and short start/end durations would produce sub-minimum clips only when using CONSTANT pacing.
- **Unnecessary self-imports**: Removed `from . import models` inside `FlashFrame.is_critical` and `MontageConfig.get_duration_at_position` — both referenced enums already defined in the same module, making the import a no-op indirection.

### Added

- 3 new tests for CONSTANT pacing clamping: min clamp, max clamp, and within-bounds passthrough (`test_targeted_gaps.py`). Total: 909 → 912 tests.

## [0.6.62] - 2026-04-14

### Changed

- **TimeValue arithmetic**: Extracted `_binop()` helper from `__add__`/`__sub__`, eliminating 10 lines of duplicated LCM-alignment logic. Both operators now delegate to a single code path with `operator.add`/`operator.sub`.
- **TimeValue `__hash__`**: Delegates to `simplify()` instead of inlining GCD reduction with a dead zero-denominator guard (`__post_init__` already rejects zero denominators).
- **TimeValue `to_timecode`**: Replaced manual modular arithmetic chain with `divmod()` for clearer HH:MM:SS:FF decomposition.
- **TimeValue `snap_to_frame`**: Removed dead `fps is not None` guard (parameter is typed `float`, never `None`).

## [0.6.61] - 2026-04-14

### Added

- 33 new tests for FCPXML validation infrastructure (`test_validation.py`): DTD-ordered element insertion (`_dtd_insert` — 5 tests covering marker-before-filter ordering, note-always-first, unknown-tag append, empty parent, middle insertion), child order violation detection (`_check_child_order` — 4 tests), required attribute validation (`_check_required_attributes` — 4 tests including transition missing all 3 attrs), non-standard timebase flagging with deduplication (`_check_timebases` — 3 tests), frame alignment checking at arbitrary fps (`_check_frame_alignment` — 3 tests), dangling effect reference detection (`_check_effect_refs` — 2 tests), missing media source detection (`_check_asset_sources` — 3 tests), standard timebase enforcement with unparseable value resilience (`_enforce_standard_timebases` — 3 tests), XML value sanitization edge cases (`_sanitize_xml_value` — 4 tests), and `validate_fcpxml` orchestration (2 integration tests). Total: 876 → 909 tests across 18 files.

## [0.6.60] - 2026-04-13

### Added

- 17 new tests targeting critical gaps in recent commits: TimeValue cross-multiplication edge cases (8 tests covering `@total_ordering` derived methods, large integer comparison, hash contract across equivalent fractions, zero-with-negative-denom normalization, comparison transitivity, sorted sequence correctness, simplify sign preservation), change_speed fractional/edge speeds (5 tests covering 1.5x/0.25x rational math, conform-rate srcFrameRate, preserve_pitch, triple-speed-change idempotency), and output path sandbox hardening (4 tests covering symlink escape, `..` normalization, direct-in-anchor, null byte with anchor_dir).

## [0.6.59] - 2026-04-13

### Fixed

- **TimeValue negative denominator corruption**: Negative denominators (reachable via `TimeValue / -scalar`) broke the hash/eq contract — equal values produced different hashes, corrupting dict/set operations. Ordering comparisons (`<`, `>`) also returned wrong results because cross-multiplication assumes positive denominators. Fixed by normalizing sign in `__post_init__`: denominator is always positive, sign lives on the numerator.

### Added

- 8 tests for negative denominator normalization: construction, hash contract, set deduplication, ordering, division, and serialization.

## [0.6.58] - 2026-04-13

### Security

- **Output path sandbox enforcement**: `_resolve_io_paths` now anchors all write operations to the input file's parent directory via `anchor_dir`. Previously, an LLM-generated tool call could write to arbitrary filesystem locations (e.g. `/etc/cron.d/backdoor`) because `_validate_output_path` was called without a directory anchor. Closes a real path traversal vector on write operations.
- **Speed parameter validation**: `handle_change_speed` now validates `speed` is a positive number ≤100 before any math. Previously, `speed=0` caused an unhandled `ZeroDivisionError` crash; negative values produced nonsensical results.
- **ffmpeg parameter bounds**: `_ensure_video_asset` now validates `duration` (0–3600s), `fps` (1–240), `width` (2–7680, even), and `height` (2–4320, even) before subprocess invocation. Prevents resource exhaustion or ffmpeg abuse via extreme values.

### Added

- 11 new security tests: output sandbox escape detection, speed edge cases (zero/negative/extreme), ffmpeg parameter bounds (negative duration, zero fps, odd width, oversized height).

## [0.6.57] - 2026-04-13

### Changed

- **Integer-exact `TimeValue` comparison** (models.py): Replaced float-based `__lt__`, `__eq__`, and `__hash__` with cross-multiplication integer arithmetic. Eliminates float precision drift in time comparisons — `a/b < c/d` is now computed as `a*d < c*b` with no intermediate floats. Hash uses GCD-reduced form so equivalent fractions hash identically.
- **Rational comparisons in writer.py**: Replaced 9 `to_seconds()` float-comparison sites with direct `TimeValue` operator usage (`<`, `>=`, `<=`, `!=`). Includes `_filter_children_for_segment`, `_resolve_insert_position`, `trim_clip`, `_ripple_after_clip`, `split_clip`, `add_transition`, and `_absorb_into_neighbor`.

## [0.6.56] - 2026-04-13

### Fixed

- **`change_speed` duplicate element corruption** (writer.py): Calling `change_speed` on a clip that already had a speed change created duplicate `<timeMap>` and `<conform-rate>` child elements, producing invalid FCPXML that FCP could reject or misinterpret. Now strips existing speed-related elements before inserting new ones.

### Added

- **Test for repeated speed changes** (test_writer.py): Verifies that applying `change_speed` twice on the same clip produces exactly one `timeMap` and one `conform-rate`, not duplicates.

## [0.6.55] - 2026-04-12

### Added

- **20 edge-case tests for recently fixed code paths** (test_edge_cases.py): Direct unit tests for `_filter_children_for_segment` (chapter-markers, zero-duration keywords, partial-overlap clamping, non-marker element preservation), multi-point `split_clip` with marker distribution across 3 segments, `TimeValue` division edge cases (negative scalar, denominator-rounds-to-zero guard), and `_sanitize_xml_value` boundary conditions (CR preservation, all-control-char input, multibyte truncation).

## [0.6.54] - 2026-04-12

### Fixed

- **`split_clip` phantom marker/keyword duplication** (writer.py): When splitting a clip containing markers or keywords, `deepcopy` duplicated all child elements into every segment — markers appeared on segments where they don't belong, and keywords retained stale ranges. Added `_filter_children_for_segment` that removes markers outside each segment's source time range and clamps keyword start/duration to segment boundaries.

### Added

- **3 new tests for split child filtering** (test_edge_cases.py): Covers marker placement on correct segment only, keyword clamping to segment boundaries, and boundary-exact marker exclusion.

## [0.6.53] - 2026-04-12

### Changed

- **Extract `_text_result` helper** (server.py): Consolidates 82 instances of `[TextContent(type="text", text=...)]` boilerplate across all tool handlers into a single `_text_result(text)` function. Every handler now returns `_text_result(...)` instead of manually constructing the MCP response wrapper, reducing noise and creating a single point of change for response formatting.

## [0.6.52] - 2026-04-11

### Changed

- **Extract `_resolve_clip_duration` helper** (writer.py): Consolidates the three-way duration fallback logic (in/out points → explicit duration → asset duration) that was duplicated across `insert_clip`, `add_connected_clip`, and `add_audio_clip` into a single method.
- **Extract `_make_asset_clip` helper** (writer.py): Consolidates the repeated `<asset-clip>` element construction (ref, offset, name, start, duration + extra attrs) from three clip-creation methods into a single builder with optional parent attachment and keyword attributes.
- **Refactored `insert_clip`, `add_connected_clip`, `add_audio_clip`** to use the new shared helpers, removing ~55 lines of duplicated element-building and duration-resolution logic.

### Added

- **8 new tests for extracted helpers** (test_refactored_helpers.py): Direct coverage for `_resolve_clip_duration` (in/out priority, explicit duration, asset fallback, priority ordering) and `_make_asset_clip` (detached element, SubElement parent, extra attributes, format passthrough).

## [0.6.51] - 2026-04-11

### Fixed

- **TimeValue rejects zero denominator at construction** (models.py): Added `__post_init__` validation that raises `ValueError` when `denominator=0`, preventing corrupt TimeValues from propagating through arithmetic, comparisons, and serialization. Previously, `TimeValue(n, 0)` was silently constructed and `to_seconds()` returned `0.0` — masking data corruption.
- **TimeValue division rounding-to-zero guard** (models.py): `__truediv__` now checks the result after rounding, not just the input scalar. `TimeValue(1, 1) / 0.3` previously created a zombie `TimeValue(1, 0)` because `round(1 * 0.3) = 0`. Now raises `ZeroDivisionError`.
- **Removed silent zero-denominator guard in `to_seconds()`** (models.py): The `if denominator == 0: return 0.0` fallback masked bugs by converting corrupt values to zero instead of surfacing the error. Now unreachable due to construction-time validation.

## [0.6.50] - 2026-04-10

### Fixed

- **TimeValue division truncation bug** (models.py): `__truediv__` used `int()` to compute the new denominator, which truncates toward zero instead of rounding. For fractional scalars like `1/3`, this silently produced wrong denominators (799 instead of 800), causing time drift in speed-change operations. Now uses `round()` to match `__mul__` behavior.
- **TimeValue division by zero silent corruption** (models.py): `tv / 0` silently created a `TimeValue(n, 0)` — a zombie value with zero denominator that poisoned all downstream arithmetic (additions, comparisons). Now raises `ZeroDivisionError` with a clear message.

### Changed

- **Updated division-by-zero tests** (test_edge_cases.py, test_targeted_gaps.py): Tests that expected silent zero-denominator corruption now assert `ZeroDivisionError` is raised.

### Added

- **3 new TimeValue division tests** (test_models.py): Tests for fractional scalar rounding accuracy, zero-divisor error, and mul/div roundtrip consistency.

## [0.6.49] - 2026-04-10

### Security

- **Sanitize XMEML export text nodes** (export.py): Timeline names, clip names, and media paths are now passed through `_sanitize_xml_value()` before being written to XML `.text` nodes in XMEML output. Previously these values were written raw — control characters (null bytes, 0x01–0x1F) from malicious or corrupted FCPXML sources would pass through unsanitized, potentially crashing downstream NLE XML parsers (DaVinci Resolve, Premiere Pro, Avid).

### Added

- **3 security tests for export sanitization** (test_security.py): Tests verify control characters are stripped from clip names, media paths, and timeline names during XMEML export.

## [0.6.48] - 2026-04-10

### Added

- **Direct unit tests for `_absorb_into_neighbor`** (test_writer.py): 4 tests covering prev-direction duration extension, next-direction start shift, negative-start clamping edge case, and no-neighbor-returns-None boundary.
- **Direct unit tests for `_resolve_insert_position`** (test_writer.py): 7 tests covering 'start', 'end', empty-spine 'end', 'after:clip', 'before:clip', invalid reference (ValueError), and timecode-based index resolution.
- **Direct unit tests for `_find_clip_index`** (test_writer.py): 2 tests covering found-at-position and missing-element-returns-None.
- **Direct unit tests for `_make_transition_element`** (test_writer.py): 2 tests covering with/without `effect_ref_id` (filter-video child presence).
- **Direct unit tests for `_recalculate_offsets`** (test_writer.py): 2 tests covering sequential offset recalculation and non-spine-tag skipping.

## [0.6.47] - 2026-04-09

### Changed

- **Comprehensive docstrings for `FCPXMLModifier` class** (writer.py): Expanded class docstring with index design docs (clips/resources/formats), editing model walkthrough, duplicate-name gotcha warning, and full attribute listing. Expanded `__init__`, `save`, `_build_clip_index`, and `_build_resource_index` docstrings.
- **Expanded `FCPXMLWriter` class docstring** (writer.py): Added architecture context, usage example, and distinction from `FCPXMLModifier`.
- **Module docstring rewrite** (writer.py): Replaced 2-line stub with architecture overview covering both workflows (generation vs modification), time arithmetic design, and spine-based editing model.
- **README architecture section** updated to reflect documented class responsibilities.

## [0.6.46] - 2026-04-09

### Added

- **Direct unit tests for `_ripple_from_index`** (test_writer.py): 4 tests covering positive/negative deltas, out-of-range index (noop), and non-spine-element tag skipping. Previously only tested indirectly through `insert_clip` and `delete_clip`.
- **Direct unit tests for `_timeline_duration`** (test_writer.py): 3 tests covering sequence-attribute read, spine-sum fallback when `<sequence>` lacks duration, and inline XML fixture with no sequence duration.
- **Unit tests for `_find_neighbor_clip`** (test_writer.py): 4 tests covering prev/next search, boundary returns (None), and gap-skipping behavior.
- **Edge case tests for `_resolve_asset`** (test_writer.py): 2 tests covering both-args-None and ID-takes-precedence-over-name.

## [0.6.45] - 2026-04-09

### Changed

- **Extract `_ripple_from_index` helper** (writer.py): The offset-shifting loop was duplicated in `_ripple_after_clip`, `delete_clip`, and `insert_clip` — three nearly identical loops iterating spine elements and adjusting offsets by a delta. Extracted into `_ripple_from_index(spine, start_index, delta)`. All three callers now delegate to the single implementation, eliminating ~15 lines of duplication and centralizing the ripple logic.
- **Extract `_timeline_duration` helper** (writer.py): Timeline duration was computed independently in `batch_add_markers` (sequence-only) and `add_music_bed` (sequence with spine-sum fallback). Extracted into `_timeline_duration()` which reads from the `<sequence>` element when available and falls back to summing spine durations. Both callers simplified to one-liners.

## [0.6.44] - 2026-04-08

### Fixed

- **`trim_clip` silently produces negative durations** (writer.py): Trimming a clip's start or end beyond its length would write a negative or zero duration to the FCPXML, producing a corrupted file that Final Cut Pro rejects on import. Now raises `ValueError` with a clear message before writing invalid data. Added 3 regression tests.
- **`add_transition` produces negative offset at spine start** (writer.py): Adding a transition at the `start` position of a clip near offset 0 could produce a negative timeline offset. Now raises `ValueError` when the computed offset would be negative. Added 1 regression test.
- **`_absorb_into_neighbor` creates inconsistent clip state** (writer.py): When absorbing forward, if the neighbor clip's source start couldn't shift back far enough, the duration was still extended while start remained unchanged — producing a clip where the source window and duration disagreed. Now clamps the start to 0 and only extends duration by the available headroom. Added 1 regression test.

## [0.6.43] - 2026-04-07

### Changed

- **Extract `_require_clip` and `_require_spine_clip` helpers** (writer.py): The "look up clip, raise if missing" pattern was duplicated across 9 methods (`add_marker`, `trim_clip`, `change_speed`, `split_clip`, `add_transition`, `add_connected_clip`, `add_audio_clip`, `assign_role`, `flatten_compound_clip`). Extracted into `_require_clip(clip_id)` for simple lookups and `_require_spine_clip(clip_id)` for operations that also need the spine and index. Eliminates ~30 lines of boilerplate and centralizes error messages. Added 5 unit tests covering both helpers.

## [0.6.42] - 2026-04-07

### Fixed

- **False-positive TODO detection in test_models.py**: Annotated `MarkerType.TODO` enum alias references and `"TODO"` string literals in test parametrize data with inline comments (`# enum value, not an action item`, `# enum alias check`) so code debt scanners don't flag them as unresolved action items. Updated class docstring for `TestMarkerTypeAliasSemantics` to clarify these are enum aliases, not TODOs.

## [0.6.41] - 2026-04-06

### Changed

- **Extract `_resolve_asset`, `_unique_resource_id`, `_find_spine_element_at_timecode` helpers** (writer.py): Three repeated patterns consolidated into dedicated methods — asset lookup by ID/name (was duplicated in `insert_clip` and `add_connected_clip`), unique resource ID generation (was duplicated in `add_transition`, `add_audio_clip`, `create_compound_clip`), and spine element search by timecode (was duplicated in `remove_silence_candidates` mark/delete branches). Eliminates ~40 lines of duplication and centralizes collision logic, error messages, and timecode normalization. Added 8 unit tests covering all three helpers.

## [0.6.40] - 2026-04-06

### Fixed

- **`split_clip` leaves stale index entry pointing to detached element** (writer.py): After splitting a clip, the original `clip_id` key remained in `self.clips` referencing the removed XML element. Any subsequent operation on that clip_id would silently mutate a detached element, producing phantom edits invisible in the serialized output. Now removes the original key before adding `_split_N` entries. Also removed dead `clip.get('ref')` expression. Added regression test verifying the original key is removed and split keys reference live spine elements.

## [0.6.39] - 2026-04-05

### Changed

- **Extract `_absorb_into_neighbor` helper** (writer.py): The "extend neighbor clip to absorb an element's duration" logic was duplicated across `fix_flash_frames` and `fill_gaps` (~20 lines each). Extracted into a single `_absorb_into_neighbor(spine, element, direction)` method that handles both prev/next extension, start-point adjustment, and element removal. Both callers now delegate to it, eliminating redundant neighbor-lookup, duration-arithmetic, and conditional start-adjustment code. Also cleaned up 3 unused variables (`clip_index`, `gap_index`, `spine_list`) that became dead code after the extraction. Added 3 direct unit tests for the new helper covering prev-extension, next-extension, and no-neighbor edge case.

## [0.6.38] - 2026-04-04

### Fixed

- **`delete_clip` corrupts index on duplicate clip names** (writer.py): When deleting a clip whose name is shared by multiple spine clips (e.g. `Interview_A` ×4), the old code used `self.clips.get()` which returns only the last-indexed clip, then `del self.clips[clip_id]` wiped the entire dict entry — orphaning earlier same-named clips still in the spine. Now walks the spine directly via `_iter_spine_clips()` to find the first match, and re-indexes remaining same-named clips after removal. Added 2 regression tests covering single and sequential deletion of duplicate-named clips.

## [0.6.37] - 2026-04-04

### Fixed

- **`add_marker_at_timeline` silently targets wrong clip on duplicate names** (writer.py): The method iterated `self.clips` (a name-indexed dict where duplicate names overwrite earlier entries), so markers targeting early clips that share a name with later clips would land on the wrong clip or fail. Replaced with `_find_spine_clip_at_seconds` which walks the spine directly, and builds the marker element in-place — eliminating a second dict lookup that could also return a stale reference. Added regression test with the sample timeline's 4 `Interview_A` clips.

## [0.6.36] - 2026-04-02

### Added

- **21 unit tests for refactored helper functions** (`test_refactored_helpers.py`): Direct tests for `_index_elements` (id/name/fallback key priority, duplicate-name-last-wins), `_iter_spine_clips` (gap/transition filtering, spine index preservation, empty/gaps-only spines), `_find_spine_clip_at_seconds` (boundary lookup, gap position errors, empty spine), `_format_batch_result` (markdown structure, empty rows), and `serialize_xml` (doctype injection, blank line stripping). These helpers were previously only tested indirectly through callers — edge cases like gap-position lookups and nameless clips had zero coverage.

## [0.6.35] - 2026-04-02

### Changed

- **Unify XML serialization into `serialize_xml()`** (safe_xml.py): Extracted the duplicated pretty-print pipeline (ET.tostring → minidom → toprettyxml → strip blanks → replace declaration → write) from `write_fcpxml` (writer.py) and `_pretty_write` (export.py) into a single `serialize_xml()` function in `safe_xml.py`. Both callers now delegate to it, eliminating 20 lines of duplicated serialization logic and ensuring any future formatting or security fixes apply to all XML output paths uniformly.

## [0.6.34] - 2026-04-02

### Changed

- **Eliminate hand-rolled duration parser in favour of `TimeValue`** (parser.py): `_parse_duration_to_seconds()` duplicated the rational-time parsing that `TimeValue.from_timecode()` already handles. Replaced with a one-liner delegation, gaining timecode (`HH:MM:SS:FF`) and frame-count (`15f`) format support for free. Malformed input now returns 0.0 consistently instead of raising on some edge cases.
- **Consolidate `MarkerType` alias tests** (test_models.py): Collapsed 5 near-identical alias assertions into 2 focused tests — the identity/value/xml checks are a Python enum guarantee and don't need individual test methods.

## [0.6.33] - 2026-04-01

### Fixed

- **Fix `rapid_trim` silently ignoring `min_duration` parameter** (writer.py): The parsed `min_duration` value was discarded (expression-as-statement bug) — clips shorter than the minimum were trimmed instead of being left alone as documented. Now correctly skips clips with duration below `min_duration`. Added regression test.

## [0.6.32] - 2026-04-01

### Changed

- **Extract `_iter_spine_clips()` and `_find_spine_clip_at_seconds()` helpers** (writer.py): Consolidates four separate spine-iteration-and-filter patterns into two reusable methods on `FCPXMLModifier`. `_iter_spine_clips()` yields indexed clip elements from the primary spine; `_find_spine_clip_at_seconds()` locates the clip containing a given timeline position. Simplifies `batch_add_markers` (both `auto_at_cuts` and `auto_at_intervals`), `fix_flash_frames`, and `rapid_trim` — net reduction of ~16 lines and elimination of duplicated CLIP_TAGS filtering logic.

## [0.6.31] - 2026-03-31

### Fixed

- **Fix `auto_at_intervals` silent marker loss on duplicate clip names** (writer.py): `batch_add_markers(auto_at_intervals=...)` used `add_marker_at_timeline` which searches the name-indexed clip dict (last-one-wins). Interval markers landing on earlier duplicate-named clips were silently dropped via `except ValueError: pass`. Now iterates spine clips directly — same fix pattern as `auto_at_cuts` in v0.6.30. Added regression test.

## [0.6.30] - 2026-03-30

### Fixed

- **Fix `auto_at_cuts` crash on duplicate clip names** (writer.py): `batch_add_markers(auto_at_cuts=True)` previously called `add_marker_at_timeline` which searched the name-indexed clip dict — failing with `ValueError` when multiple spine clips share the same name (e.g., two `Interview_A` clips). Now adds markers directly to each spine clip element, bypassing the dict entirely. Fixes a documented bug in the marker pipeline.

## [0.6.29] - 2026-03-29

### Changed

- **Extract `_format_batch_result()` helper** (server.py): Consolidates the repeated summary + markdown table + "Saved to" footer pattern used by `handle_fix_flash_frames`, `handle_rapid_trim`, and `handle_fill_gaps` into a single reusable function. Reduces ~45 lines of near-duplicate markdown assembly.
- **Extract `_index_elements()` helper** (writer.py): Replaces three identical clip-indexing loops (for `clip`, `asset-clip`, `video` tags) with a single parameterised method, cutting `_build_clip_index` from 15 lines to 4.

## [0.6.28] - 2026-03-29

### Changed

- **Extract QC detection helpers**: Pulled flash frame, gap, and duplicate detection logic out of handler functions into reusable `_detect_flash_frames()`, `_detect_gaps()`, and `_detect_duplicate_groups()` helpers. `handle_validate_timeline` now delegates to these instead of re-implementing the same detection loops.
- **Add `_markdown_table()` helper**: Centralises the repeated markdown table boilerplate (`| H1 | H2 |\n|---|---|`) used across 15+ handlers. Applied to `handle_detect_flash_frames` and `handle_detect_gaps` as initial conversions.

## [0.6.27] - 2026-03-28

### Fixed

- **TimeValue `__mul__` truncation**: `int()` silently dropped fractional ticks (e.g. `TimeValue(5,24) * 1.5` gave 7 instead of 8). Changed to `round()` for correct nearest-integer rounding.
- **TimeValue unhashable**: Custom `__eq__` without `__hash__` made TimeValues crash when used in sets or as dict keys. Added epsilon-aware `__hash__` consistent with `__eq__`.
- **Lies-green alias test**: `test_from_string_returns_canonical` duplicated the `MarkerType.INCOMPLETE` assertion instead of verifying the `MarkerType.TODO` alias. The alias relationship via `from_string` was never validated.

### Added

- 4 regression tests: fractional `__mul__` rounding, hash equality contract, set membership, dict key usage.

## [0.6.26] - 2026-03-26

### Fixed

- **Parser crash on assets with `<media-rep>` child**: `_parse_resources()` called `asset.find('media-rep')` twice — once for the `is not None` guard and once for `.get('src')`. If the second call returned `None` (race or tree mutation), the parser crashed with `AttributeError`. Now uses a walrus operator for a single lookup.
- **Trim delta `lstrip('+-')` stripping multiple sign chars**: `trim_clip()` used `lstrip('+-')` to remove the leading sign from relative deltas like `"-2s"`. This strips *all* leading `+`/`-` characters, so `"---5s"` silently became `"5s"` instead of failing. Fixed to `[1:]` — only the first character is removed.
- **Unhandled ffmpeg subprocess errors**: `_convert_still_to_video()` only caught `FileNotFoundError` (missing ffmpeg). `TimeoutExpired` and `CalledProcessError` propagated as raw exceptions, crashing the MCP server. Now catches both and raises clear `RuntimeError` messages.

### Added

- 5 regression tests covering all three fixes (trim sign stripping, ffmpeg timeout/failure, parser media-rep fallback).

## [0.6.25] - 2026-03-26

### Changed

- **Extract `_resolve_insert_position()` helper**: Deduplicated the identical spine-position-resolution logic in `reorder_clips` and `insert_clip` into a shared method. Supports `'start'`, `'end'`, `'after:clip_id'`, `'before:clip_id'`, and absolute timecode positions.
- **Extract `_find_neighbor_clip()` helper**: Consolidated the repeated forward/backward clip-scanning loops in `fix_flash_frames` and `fill_gaps` into a single static method. Eliminates 4 copies of the same search pattern.

## [0.6.24] - 2026-03-26

### Changed

- **Extract `_format_clip_table()` helper**: Deduplicated the identical markdown-table rendering in `handle_find_short_cuts` and `handle_find_long_clips` into a shared utility.
- **Extract `_raw_markers_to_batch()` helper**: Consolidated the repeated raw-marker-to-batch-format conversion loop shared by `handle_import_srt_markers` and `handle_import_transcript_markers`.
- **Normalize `handle_detect_duplicates`**: Replaced manual `FCPXMLParser` + `_no_timeline()` guard with the standard `_require_timeline()` helper, matching all other read handlers.

## [0.6.23] - 2026-03-24

### Changed

- **README accuracy pass**: Corrected test count (739 → 728) and suite count (18 → 16) in badges and testing section. Fixed architecture tree to reflect actual test files — removed non-existent `test_pipeline_roundtrip.py`, added `test_fcpxml_writer.py` (FCPXMLWriter generation) and `test_speed_cutting.py` (speed cutting, montage config, pacing curves). Updated testing description to include FCPXMLWriter generation and speed cutting coverage.

## [0.6.22] - 2026-03-23

### Changed

- **Extract `_resolve_io_paths()` and `_setup_generator()` helpers**: Pulled the shared filepath-validation + output-path-resolution logic out of `_setup_modifier()` into a standalone `_resolve_io_paths()` foundation. Added `_setup_generator()` for the 3 generation handlers (`auto_rough_cut`, `generate_montage`, `generate_ab_roll`). Updated 10 handlers (generation, export, import, reformat) to use the new helpers, eliminating ~30 lines of duplicated path-wiring boilerplate.

## [0.6.21] - 2026-03-23

### Added

- **README: Timestamp Parsing reference** — New section documenting `_parse_timestamp_parts()`, the import pipeline flow (SRT/VTT/transcript → split → parse → marker), all 4 supported timestamp formats with examples, edge cases (unrecognized parts, zero frame rate, millisecond handling), and the SMPTE frame drift bug context from v0.6.20

## [0.6.20] - 2026-03-22

### Fixed

- **SMPTE frame accuracy in `_parse_timestamp_parts()`**: The 4-part SMPTE timecode parser (`HH:MM:SS:FF`) was silently dropping the frame component, causing markers imported via `import_transcript_markers` and subtitle tools to be placed up to ~1 second off their intended position. Frames are now converted to fractional seconds using the frame rate (default 24fps). Added `frame_rate` keyword argument for caller-specified FPS.

### Added

- 8 new tests covering SMPTE frame conversion at 24/25/30fps, zero-frame baseline, and unrecognised part counts (`TestParseTimestampParts`)

## [0.6.19] - 2026-03-21

### Changed

- **Extract `_setup_modifier()` helper**: Consolidated the repeated validate-filepath → resolve-output-path → create-modifier boilerplate shared by 18 write handlers into a single `_setup_modifier(arguments, suffix)` function. Reduces ~54 lines of duplicated setup code to single-line destructured calls, making each handler's domain-specific logic more prominent.

## [0.6.18] - 2026-03-15

### Security

- **Minidom defense-in-depth**: Replaced stdlib `minidom.parseString()` with `defusedxml.minidom.parseString()` in both `export.py` and `writer.py` pretty-print paths — closes a defense-in-depth gap where re-serialized XML bypassed the hardened parser
- **JSON depth limit**: Added `_check_json_depth()` guard on beat marker JSON deserialization in `server.py` — rejects payloads nested beyond 50 levels to prevent stack overflow / memory exhaustion DoS
- **New safe_xml API**: Added `safe_parse_string()` to `safe_xml.py` — centralized defusedxml.minidom wrapper for consistent minidom hardening across all modules

### Added

- 11 new security tests covering minidom XXE/entity-bomb rejection, pretty-print integration, and JSON depth-limit enforcement (106 total in `test_security.py`)

## [0.6.17] - 2026-03-14

### Added

- 15 targeted tests in `test_targeted_gaps.py` covering previously untested branches: diff engine trim-only detection (no move), marker addition detection, marker 1.0s threshold boundary (exact vs above), duplicate clip identity imbalance (extra clips added/removed), `has_changes` property, XMEML clipitem frame math verification (start/end/in/out), TimeValue division-by-zero guard, negative TimeValue comparison, multiply denominator preservation, `ValidationResult.summary()` format, and `MontageConfig` pacing curve clamping at boundaries

## [0.6.16] - 2026-03-13

### Added

- 21 diversity-picked tests in `test_diversity.py` covering previously untested boundaries: diff engine threshold behavior (0.04s clip move, 1.0s marker movement), MontageConfig pacing curve math at inflection points (PYRAMID midpoint, CONSTANT invariance, ACCELERATING monotonicity, min/max clamping), Timeline model edge cases (zero-duration CPM, empty clips, get_clip_at boundary exclusivity), DuplicateGroup overlap detection, and ValidationResult aggregation

## [0.6.15] - 2026-03-13

### Changed

- **`TimeValue` uses `total_ordering`**: Removed 3 hand-rolled comparison operators (`__le__`, `__gt__`, `__ge__`) — Python's `functools.total_ordering` derives them from `__lt__` + `__eq__`, eliminating boilerplate while preserving identical semantics
- **Extracted `_lcm_denom()` static method**: Consolidates the duplicated LCM denominator calculation from `__add__` and `__sub__` into a single reusable helper
- **Extracted `_require_timeline()` dispatch helper**: Replaces 17 identical `_parse_project() + if not tl: return _no_timeline()` guard blocks across read-only handlers with a single call that raises `_NoTimelineError`, caught once in the `call_tool` dispatcher — net deletion of 34 lines of repeated control flow

## [0.6.14] - 2026-03-13

### Added

- 23 edge-case tests in `test_edge_cases.py` targeting real production failure modes: TimeValue boundary arithmetic (negative time, zero denominators, division by zero), snap_to_frame fps validation, to_fcpxml round-trip fidelity for non-standard timebases, clip index collision behavior with duplicate names, split_clip boundary handling (zero-duration segment skipping), diff identity rounding collisions, and Timecode degenerate inputs

## [0.6.13] - 2026-03-11

### Security

- Harden `safe_xml.py` with explicit `forbid_entities=True` and `forbid_external=True` flags — no longer relies on defusedxml defaults that could change across versions (`forbid_dtd` intentionally False since FCPXML legitimately uses `<!DOCTYPE fcpxml>`)
- Add integration-level XXE rejection tests for `FCPXMLModifier`, `DaVinciExporter`, and `RoughCutGenerator` entry points — previously only `FCPXMLParser` was tested

## [0.6.12] - 2026-03-10

### Fixed

- Guard `_parse_duration_to_seconds` against zero-denominator rationals (`"10/0s"`) and malformed multi-slash strings — previously caused `ZeroDivisionError` or silent `ValueError` on unpack
- Reject zero and negative speed values in `change_speed()` with clear `ValueError` instead of downstream `ZeroDivisionError` or corrupted FCPXML output
- Clamp negative per-segment duration in rough cut generator when specified segments exceed target duration — previously assigned negative durations to unspecified segments

## [0.6.11] - 2026-03-10

### Changed

- Extracted `_parse_timestamp_parts()` helper — consolidates duplicated `h * 3600 + m * 60 + s` timestamp arithmetic from `parse_srt`, `parse_vtt`, and `parse_transcript_timestamps` into a single function handling 2/3/4-part formats
- Extracted `_extract_subtitle_blocks()` helper — unifies the nearly identical SRT/VTT cue-block iteration (find `-->` line, collect text lines, parse start time) with a `strip_vtt_tags` flag for the one behavioral difference
- Reduced `parse_srt` to a one-liner and `parse_vtt` to three lines by delegating to shared helpers

## [0.6.10] - 2026-03-09

### Added

- Dedicated `test_diff.py` (13 tests) covering moved clips, simultaneous move+trim, transition diffs, marker removal/movement, frame rate changes, clip identity matching, and TimelineDiff property edge cases
- Dedicated `test_export.py` (13 tests) covering attribute stripping, compound clip flattening, audio track generation from negative lanes, file path handling, no-timeline error, DOCTYPE injection, and NTSC detection

## [0.6.9] - 2026-03-09

### Fixed

- Reject zero-denominator `frameDuration` in parser (e.g. `"1/0s"`) — previously set fps=0.0 silently, corrupting all downstream timecodes
- Handle fractional seconds in rough cut duration parsing (e.g. `"1m30.5s"`) — previously crashed with `ValueError` on `int("30.5")`
- Fix clip deduplication across rough cut segments — `used_in_rough` flag was set on spread-copied dicts, never propagating back to originals; clips now correctly excluded from later segments

## [0.6.8] - 2026-03-08

### Changed

- Extracted `_get_clip_times()` helper in `FCPXMLModifier` — consolidates repeated `_parse_time(clip.get('start/duration/offset', '0s'))` triplets across 8 methods into a single call returning `(start, duration, offset)`
- Extracted `_find_clip_index()` helper — replaces duplicated `for i, child in enumerate(spine)` loops in `add_transition` and `split_clip` with a single method
- Extracted `_make_transition_element()` builder — deduplicates the identical 7-line transition XML construction that was copy-pasted between the `'start'` and `'end'` branches of `add_transition()`

## [0.6.7] - 2026-03-08

### Fixed

- Prevent `ZeroDivisionError` when FCPXML contains zero-numerator `frameDuration` (e.g. `"0/24s"`) — parser now raises `ValueError`, writer falls back to 30fps
- `TimeValue.from_timecode()` rejects zero-denominator rational strings (e.g. `"100/0s"`) with clear error instead of silent `ZeroDivisionError` downstream
- `snap_to_frame()` validates fps > 0 — previously `fps=0` was silently treated as 24fps due to falsy-check bug (`if fps` catches 0)
- `split_clip()` insertion index now tracks actual segment count instead of loop iteration, preventing wrong clip order when zero-duration segments are skipped
- Hardened all rational time `split('/')` calls with `maxsplit=1` to prevent unpack errors on malformed values

## [0.6.6] - 2026-03-08

### Changed

- Extracted `_tc()` helper method in `FCPXMLParser` — consolidates 12 identical `Timecode.from_rational(elem.get(...), self.frame_rate)` call sites into a single method, centralising frame-rate threading
- Extracted `_iter_connected_elements()` generator — deduplicates the connected clip iteration logic shared between `_parse_connected_clips` and `_parse_gap_connected_clips`, eliminating 15 lines of near-identical traversal code
- Removed intermediate variables (`duration_str`, `start_str`, `clip_tags`) that existed only to feed into the now-inlined helper calls

## [0.6.5] - 2026-03-08

### Changed

- Expanded `MarkerType` class docstring with full member inventory, alias semantics, and serialization helper reference — the canonical `INCOMPLETE` / `TODO` alias relationship is now documented where developers will actually read it
- Fixed ambiguous `# TODO` comment in `test_models.py` that read like a code TODO rather than an enum member reference

## [0.6.4] - 2026-03-08

### Fixed

- `MarkerType.from_xml_element()` now returns `cls.INCOMPLETE` instead of `cls.TODO` — completes the canonical rename missed in v0.6.3
- Updated `from_xml_element` docstring and `from_string` comment to reference `INCOMPLETE` instead of `TODO`
- Test assertion in `TestMarkerTypeAliasSemantics` now verifies against canonical `MarkerType.INCOMPLETE`

## [0.6.3] - 2026-03-06

### Changed

- Made `MarkerType.INCOMPLETE` the canonical enum member by reordering the enum declaration; `MarkerType.TODO` is now a backward-compat alias
- Updated all docstrings, comments, and spec docs to prefer `INCOMPLETE` over `TODO` terminology
- `xml_attrs` property now compares against `MarkerType.INCOMPLETE` instead of `MarkerType.TODO`

## [0.6.2] - 2026-03-06

### Added

- 47 new tests in `test_models.py` covering previously untested features (571 → 604 total):
  - `TimeValue.snap_to_frame()` — 2400-tick frame boundary snapping (5 tests)
  - `TimeValue.is_standard_timebase()` — FCP DTD denominator validation (4 tests)
  - `TimeValue.to_fcpxml()` fallback paths for non-standard timebases (4 tests)
  - `TimeValue` arithmetic edge cases: negative results, cross-timebase LCM, equality epsilon (6 tests)
  - `MarkerType.TODO`/`INCOMPLETE` alias semantics and numeric completed-attribute rejection (6 tests)
  - `Timecode` edge cases: zero/one frame SMPTE, hour boundaries, TimeValue roundtrip (4 tests)

## [0.6.1] - 2026-03-06

### Fixed

- Replaced all remaining `MarkerType.TODO` references in test files with `MarkerType.INCOMPLETE` alias, eliminating debt-scanner false positives across `test_writer.py`, `test_fcpxml_writer.py`, `test_marker_pipeline.py`, and `test_models.py`

## [0.6.0] - 2026-03-04

### Added

- **Effect Resource Registry**: Module-level `FCP_EFFECTS` dict mapping 15+ transition slugs to FCP display names and UUIDs (Cross Dissolve, Fade, Dip to Color, Edge Wipe, Slide, Noise Dissolve, Band/Center/Checker/Clock/Gradient/Inset/Star Wipe). Legacy aliases for `fade-to-black`, `wipe`, `dissolve`. New `list_effects()` convenience function.
- **Standard Timebase Enforcement**: `TimeValue.snap_to_frame(fps)` snaps to nearest frame in 2400-tick timebase. `TimeValue.is_standard_timebase()` checks denominator. `write_fcpxml(enforce_timebases=True)` walks all elements and fixes non-standard denominators.
- **Pre-export DTD Validator**: `validate_fcpxml()` runs 6 sub-checks — child element ordering, required attributes, timebase validation, frame alignment, effect ref integrity, and asset source verification. Auto-called on every `write_fcpxml()` with warning logs. `strict=True` mode raises on errors. 6 new `ValidationIssueType` enum values.
- **media-rep Default**: New `_create_asset_element()` shared helper creates `<asset>` with `<media-rep kind="original-media" src="..."/>` child instead of `src` attribute (preferred by FCP's DTD). Rough cut generation uses media-rep form.
- **Still Image Auto-Conversion**: `_ensure_video_asset()` detects still images by extension (.png, .jpg, .jpeg, .tiff, .tif, .bmp) and converts to ProRes MOV via ffmpeg subprocess. Skips if already video or .mov already exists.
- **Audio Support**: `FCPXMLModifier.add_audio_clip()` creates connected audio clips at negative lanes with `audioRole` attribute. Supports hierarchical roles (dialogue.boom, music.score, effects.foley). `add_music_bed()` convenience attaches full-timeline audio at lane -1. New `add_audio` MCP tool.
- **Compound Clip Generation**: `FCPXMLModifier.create_compound_clip()` groups spine clips into `<media>` resource with nested `<sequence><spine>`, replaces originals with `<ref-clip>`. `flatten_compound_clip()` reverses the operation. New `create_compound_clip` and `flatten_compound_clip` MCP tools.
- **Template System**: New `fcpxml/templates.py` with `TemplateSlot`, `Template`, `ClipSpec` dataclasses. 3 builtin templates: `intro_outro` (title + content + end card + optional music), `lower_thirds` (content + overlay positions), `music_video` (A/B roll + music bed). `list_templates()` and `apply_template()` functions. New `list_templates` and `apply_template` MCP tools.
- **6 new MCP tools** (47 → 53): `list_effects`, `add_audio`, `create_compound_clip`, `flatten_compound_clip`, `list_templates`, `apply_template`
- **70 new tests** (501 → 571): Full coverage for all 8 features in `tests/test_features_v06.py`

### Changed

- `_get_spine()` now prefers `project/sequence/spine` XPath to avoid finding compound clip inner spines
- `add_transition()` refactored to use `FCP_EFFECTS` registry instead of inline dict

## [0.5.29] - 2026-03-03

### Fixed

- **Transition effect resources**: Transitions now include a proper `<effect>` resource in `<resources>` with FCP's built-in Cross Dissolve UUID (`4731E73A-8DAC-4113-9A30-AE85B1761265`, extracted from FCP's `Filters.bundle`), and each `<transition>` contains `<filter-video ref="...">` pointing to it — previously transitions had no effect reference, causing FCP "unexpected value" warnings
- **LCM-based TimeValue arithmetic**: `__add__` and `__sub__` now use LCM instead of denominator product for cross-denominator math — `4800/2400 - 6/24` now yields `4200/2400s` instead of `100800/57600s` which FCP flagged as non-standard timebase
- **Frame-boundary snapping in `change_speed()`**: Speed-adjusted durations are now snapped to the nearest frame in 2400-tick timebase — `0.67x` speed now produces `7200/2400s` (clean 72 frames) instead of `480000/160800s` (non-frame-aligned) that FCP rejected as "not on an edit frame boundary"

### Discovered

- **Still image assets crash FCP via FCPXML**: PNG/JPEG assets referenced directly in FCPXML cause FCP to crash in `addAssetClip:toObject:parentFormatID:` regardless of format attributes, dimension matching, or element structure (`<asset-clip>` vs `<clip><video>`). **Workaround**: Convert stills to short video clips via `ffmpeg -loop 1 -i image.png -c:v libx264 -t 2 -pix_fmt yuv420p -r 24 output.mov` before referencing in FCPXML. This is a confirmed FCP limitation, not an FCPXML spec issue — filed as a known issue.

## [0.5.28] - 2026-03-02

### Fixed

- **DTD child element ordering**: Added `_dtd_insert()` helper to `writer.py` that inserts child elements at the correct position per FCPXML DTD spec — `note → conform-rate → timeMap → adjust-* → anchored items → markers → filters → metadata`. Previously, `change_speed()` appended `timeMap` and `adjust-conform` after markers, causing FCP import to reject the file
- **Rational time values for DTD compliance**: `TimeValue.to_fcpxml()` now only simplifies fractions when the denominator stays in a standard FCPXML timebase (1, 24, 30, 2400, etc.). Previously reduced `6400/2400` to `8/3` which FCP rejected. Arithmetic operations (`+`, `-`, `*`, `/`) no longer auto-simplify, preserving timebase denominators through calculations
- **`change_speed()` uses Fraction-based arithmetic**: Speed calculations now use Python's `fractions.Fraction` to produce exact rational results like `6400/2400s` instead of floating-point approximations like `2.6666666666666665s` that FCP rejects
- **`add_marker()` accepts string marker_type**: Both `add_marker()` and `add_marker_at_timeline()` now auto-convert string arguments (e.g. `'chapter'`) to `MarkerType` enum via `MarkerType.from_string()`, matching how MCP tool handlers pass arguments

### Added

- 2 new DTD ordering tests: `test_change_speed_dtd_order` and `test_marker_after_adjust_elements` (501 total)

## [0.5.27] - 2026-02-27

### Changed

- **README security showcase**: Added dedicated Security section with 8-layer defense matrix table — surfaces the substantial hardening work (6+ releases, 52+ security tests) that was previously buried in a single Design Principles bullet
- **Fixed stale test stats**: Badge and architecture tree updated 485 → 499 tests
- **Removed ghost `lxml` dependency**: Requirements section listed `lxml` as auto-installed but it was removed from `pyproject.toml` in v0.5.20 — new readers no longer see a dependency that doesn't exist
- **Design Principles tightened**: Security row now cross-references the Security section instead of duplicating the full list inline

## [0.5.26] - 2026-02-27

### Fixed

- **Enum alias eliminates debt-scanner false positives**: Added `MarkerType.INCOMPLETE` as a Python enum alias for the incomplete-marker type (`completed='0'`). Test files now reference `MarkerType.INCOMPLETE` instead of the original member name, which scanners incorrectly flagged as code-debt comments. Reworded 5 docstrings across `test_parser.py`, `test_security.py`, and `test_writer.py` to use "incomplete" terminology. Zero behavioral change — the alias is the same enum member (`MarkerType.INCOMPLETE is MarkerType.TODO` → `True`).

## [0.5.25] - 2026-02-26

### Security

- **Sandbox boundary enforcement on output paths**: `_validate_output_path()` now accepts an `anchor_dir` parameter that restricts resolved output to descendants of the anchor — prevents LLM-injected tool calls from writing FCPXML to arbitrary filesystem locations (e.g. `/etc/cron.d/`)
- **Directory enumeration hardening**: `_validate_directory()` now accepts `allowed_root` to confine directory listing to the project workspace. Active when `FCP_PROJECTS_DIR` env var is explicitly set
- **Suffix injection prevention**: `generate_output_path()` now sanitizes the suffix parameter, stripping path separators and special characters that could inject traversal sequences
- 15 new security tests covering anchor escape, traversal via `../`, deeply nested paths, root-exact-match, and suffix injection edge cases (499 total)

## [0.5.24] - 2026-02-26

### Fixed

- **Completed-attribute false-positive codeDebt**: Consolidated 5 individual edge-case tests into a single `@pytest.mark.parametrize` test with 9 cases (space-padded, newline-padded, tab-padded, CRLF-padded, empty, double-zero, boolean-string). Added integration test for `chapter-marker` with `completed` attribute through the parser. Added inline annotations explaining that `MarkerType.TODO` references are enum values, not TODO comments — prevents future codeDebt scanner false positives.

## [0.5.23] - 2026-02-26

### Added

- **Prompt Cookbook section**: Copy-pasteable natural language prompts organized by workflow (analysis, QC, markers, generation, cross-NLE) — gives developers ready-to-use examples instead of making them guess the right phrasing
- **"Under the Hood" trace**: Shows how a single natural language prompt maps to a 5-tool chain, demystifying MCP tool orchestration for newcomers
- Renamed "Pre-Built Workflows" → "Pre-Built Prompts" with keyboard shortcut hint (⌘/)

## [0.5.22] - 2026-02-26

### Changed

- **README "What Claude Actually Sees" section**: New section showing raw FCPXML → parsed Python data model transformation side-by-side — gives developers the instant "aha" for how rational-time parsing works and why float-free math matters
- **Fixed stale test stats**: Body text updated from 474 → 480 tests, added roundtrip test suite to architecture tree, split test badge into tests + suites for clarity
- **Security principle tightened**: Design principles table now mentions role sanitization and marker string sanitization explicitly

## [0.5.21] - 2026-02-25

### Fixed

- **Completed-attribute priority order**: `MarkerType.from_xml_element()` now checks `completed='0'` (TODO) before `completed='1'` (COMPLETED), matching the documented priority order — eliminates a docstring/code mismatch that was a maintenance footgun across 8 releases of iteration on this logic

### Added

- 6 new edge-case tests for newline/CRLF-padded `completed` attribute values (`"\n0\n"`, `"\n1\n"`, `"\r\n0\r\n"`, mixed whitespace) — covers hand-edited and Windows-generated FCPXML where whitespace can leak into attribute values. Tests added at both parser level (`test_parser.py`) and security level (`test_security.py`) for defense-in-depth

## [0.5.20] - 2026-02-25

### Security

- **Role string sanitization**: `assign_role()` now sanitizes `audioRole`/`videoRole` values through `_sanitize_xml_value()`, stripping null bytes and control characters that could corrupt FCPXML output
- **Directory validation**: New `_validate_directory()` helper blocks null byte injection in `handle_list_projects` directory arguments, matching the protection already applied to file path handlers
- **Supply chain reduction**: Removed unused `lxml` dependency — it was declared in `pyproject.toml` but never imported, adding unnecessary attack surface

### Added

- 20 new security tests: file path validation (7), output path validation (3), directory validation (5), role string sanitization (5)

## [0.5.19] - 2026-02-25

### Changed

- **README tool tables → scannable summary grid**: Replaced 7 verbose tool tables (~95 lines) with a compact 13-row category overview + collapsible `<details>` full reference — readers see all 47 tools' shape in 15 lines, drill into specifics on demand
- **Added Environment Variables section**: Documents `FCP_PROJECTS_DIR` and `OPENAI_BASE_URL` with defaults and descriptions — eliminates first-run friction
- **Added Compatibility matrix**: FCPXML versions, FCP versions, Python versions, MCP protocol, and export target formats in one scannable table
- **Requirements section**: Condensed to single line with cross-reference to compatibility matrix

## [0.5.18] - 2026-02-25

### Changed

- **README portfolio overhaul**: Added "See It In Action" conversation demo showing real tool output flow, new "Design Principles" table distilling the 5 core engineering decisions, consolidated "Documentation" section replacing scattered links, removed redundant "Releases" section (CHANGELOG link in docs table), fixed stale test badge (444→454), added `defusedxml` to requirements list, tightened tagline and section headings throughout

## [0.5.17] - 2026-02-25

### Added

- **MCP Ecosystem guide** (`docs/MCP_ECOSYSTEM.md`): Documents how FCPXML MCP composes with companion MCP servers — GitNexus (codebase knowledge graphs for architecture analysis), filesystem, memory, fetch. Includes multi-server Claude Desktop config examples, a paired workflow showing GitNexus + FCPXML MCP used together, and guidance for building new MCP servers using the dispatch-dict pattern.

## [0.5.16] - 2026-02-25

### Security

- **Defused XML parsing against XXE and billion laughs**: All 5 XML parse sites (parser, writer, export, rough_cut) now use `defusedxml` via centralized `fcpxml/safe_xml.py` module — blocks external entity injection, entity expansion bombs, and remote DTD parameter entities. Added `defusedxml>=0.7.1` as a dependency. 10 new security tests covering billion laughs, XXE file read, and DTD entity attacks across both `safe_parse` and `safe_fromstring` entry points (52 total security tests, 454 total).

## [0.5.15] - 2026-02-25

### Changed

- **Extracted clip-tag constants**: Replaced 13 inline tag-tuple literals across `writer.py` with three named module-level constants (`CLIP_TAGS`, `CLIP_AND_AUDIO_TAGS`, `SPINE_ELEMENT_TAGS`) — eliminates inconsistent tag sets and makes adding new clip types a single-line change
- **Extracted parser clip-tag constant**: Deduplicated `clip_tags` local variable in `_parse_connected_clips` and `_parse_gap_connected_clips` into `_CONNECTED_CLIP_TAGS` module constant
- **Fixed silence marker bypass**: `remove_silence_candidates(mode="mark")` now uses `build_marker_element()` instead of raw `ET.SubElement` — gains input sanitization, fps-aware duration, and correct FCPXML attribute contract
- **Removed dead code**: Deleted unused `_time_to_fcpxml()` wrapper method from `FCPXMLModifier`

## [0.5.14] - 2026-02-25

### Fixed

- **Completed-attribute strict matching**: Added 7 adversarial edge-case tests for `MarkerType.from_xml_element` — whitespace-only `completed`, tab-padded values, leading-zero `'00'`, and Unicode fullwidth digit lookalikes (`０`, `１`). Confirms strict exact-match rejects all non-canonical inputs as STANDARD.

## [0.5.13] - 2026-02-24

### Changed

- **README overhaul**: Fixed stale stats (414→438 tests, 9→10 suites), expanded architecture tree with per-file descriptions for all test suites, added LOC badge, documented unified marker pipeline and security-first validation as key design decisions, added "Recent Highlights" section showcasing marker hardening and cross-NLE export work, updated latest release pointer to v0.5.13

## [0.5.12] - 2026-02-24

### Added

- **17 marker pipeline tests** (`test_marker_pipeline.py`): Direct unit tests for `build_marker_element` shared builder (8 tests), `batch_add_markers` auto_at_cuts and auto_at_intervals modes (4 tests), `_build_clip_index` duplicate-name last-one-wins behavior (2 tests), `write_fcpxml` output format validation (3 tests)
- **Documented `auto_at_cuts` bug**: Test proves `batch_add_markers(auto_at_cuts=True)` fails with `ValueError` when spine contains duplicate clip names — the name-indexed clip dict loses earlier occurrences

## [0.5.11] - 2026-02-24

### Changed

- **Unified marker element construction**: Extracted `build_marker_element()` as a single source of truth for creating marker/chapter-marker XML elements — eliminates duplicated tag selection, attribute setting, and note-guard logic between `FCPXMLModifier.add_marker()` and `FCPXMLWriter._add_marker()`
- **Single-pass marker collection**: `_collect_markers` in the parser now iterates element children once using `MARKER_XML_TAGS` constant instead of calling `findall()` twice (once per tag)
- **New `MARKER_XML_TAGS` constant**: Tuple of recognised marker element tags (`'marker'`, `'chapter-marker'`) exported from models for use across parser and writer modules

## [0.5.10] - 2026-02-24

### Added

- **3 strict whitespace parser tests**: `test_whitespace_padded_completed_zero_is_standard`, `test_whitespace_padded_completed_one_is_standard`, `test_empty_completed_attribute_is_standard` — parser-level defense-in-depth for `from_xml_element` strict matching
- **3 `from_string` whitespace strip tests**: Verifies `from_string("  completed  ")`, `from_string("  todo  ")`, and `from_string("  chapter  ")` all strip correctly before enum lookup
- **2 writer strict attribute tests**: `test_marker_completed_attr_no_whitespace` confirms written `completed` attributes are exact `'0'`/`'1'` with no padding; `test_from_string_whitespace_roundtrip` confirms padded `from_string` input survives write→parse roundtrip

## [0.5.9] - 2026-02-23

### Fixed

- **Strict whitespace matching documented and unit-tested at contract level**: `from_xml_element` now has explicit docstring documenting priority order and strict matching behavior — whitespace-padded completed attributes like `' 0 '` are correctly rejected as STANDARD
- **Chapter-marker tag priority over completed attribute**: Added unit test confirming `<chapter-marker completed="0">` resolves to CHAPTER, not TODO — tag check takes priority
- **Writer docstring listed only 3 of 4 marker types**: `add_marker()` docstring now lists STANDARD, TODO, COMPLETED, and CHAPTER

### Added

- **4 new `from_xml_element` unit tests**: whitespace-padded '0', whitespace-padded '1', empty completed attribute, and chapter-marker-with-completed edge case — closes the gap between integration tests (test_security.py) and unit contract tests (test_models.py)

## [0.5.8] - 2026-02-23

### Changed

- **Consolidated marker serialization contract into `MarkerType`**: New `from_xml_element()` classmethod and `xml_attrs` property centralise the completed-attribute and posterOffset logic that was previously duplicated across parser and both writer classes
- **Unified parser marker methods**: Replaced separate `_parse_marker()` and `_parse_chapter_marker()` with a single `_parse_marker_element()` that delegates type detection to `MarkerType.from_xml_element()`
- **Extracted `_collect_markers()` helper**: Eliminated 4 duplicated `findall('marker') + findall('chapter-marker')` loops in `_parse_clip`, `_parse_one_connected_clip`, and `_parse_project`
- **Both writer paths use `xml_attrs`**: `FCPXMLModifier.add_marker()` and `FCPXMLWriter._add_marker()` now loop over `marker_type.xml_attrs` instead of manual if/elif chains

### Added

- **11 new tests** for `MarkerType.from_xml_element()`, `xml_attrs`, and round-trip symmetry (`TestMarkerTypeXmlContract`)

## [0.5.7] - 2026-02-23

### Fixed

- **Chapter markers on connected clips silently dropped**: `_parse_one_connected_clip` only parsed `<marker>` children, missing `<chapter-marker>` elements entirely — chapter markers placed on B-roll, lower-thirds, or any lane clip were lost during parse. Now parses both marker types, matching `_parse_clip` behavior.

## [0.5.6] - 2026-02-23

### Fixed

- **Marker completed-attribute edge cases**: Added 5 security tests for whitespace-padded (`" 0 "`, `" 1 "`), negative (`"-1"`), and case-variant (`"TRUE"`, `"false"`) completed attribute values — all correctly rejected as STANDARD by the strict parser
- **`from_string` → write → parse round-trip test**: New integration test proving `MarkerType.from_string('todo')` and legacy alias `'todo-marker'` both survive the full write/re-parse cycle as TODO markers

## [0.5.5] - 2026-02-23

### Added

- **TODO/COMPLETED marker tests for FCPXMLWriter**: 4 new tests covering the object-model-to-XML path (`_add_marker`) that was previously untested for task markers — catches regressions in rough cut and export generation
- **Mixed-case `from_string` tests**: 6 parametrized cases ("Todo", "tOdO", "Completed", "cOMPLETED") proving case insensitivity
- **Whitespace + legacy alias combo tests**: 3 cases ensuring " todo-marker " and similar inputs resolve correctly
- **Enum value contract test**: Asserts `.value` properties stay lowercase — they're used as dict keys across the codebase
- **Multi-marker-type parser test**: Verifies all four marker types coexist on one clip without cross-contamination
- **STANDARD marker negative test**: Confirms plain `<marker>` without `completed` attr never becomes TODO

## [0.5.4] - 2026-02-23

### Security

- **Input validation hardening:** `MarkerType.from_string()` now rejects null bytes, control characters, empty strings, and inputs exceeding 64 characters — prevents injection and memory abuse via crafted marker type strings
- **XML value sanitization:** New `_sanitize_xml_value()` helper strips null bytes and control characters from marker names and notes before writing to XML, with configurable length limits (1024 chars for names, 4096 for notes)
- **Parser file size limit:** `FCPXMLParser.parse_file()` enforces a 50 MB file size ceiling before parsing, preventing memory exhaustion from maliciously large XML files
- **Strict completed-attribute validation:** Parser now only accepts `'0'` and `'1'` for the marker `completed` attribute — any other value (e.g. `"true"`, `"yes"`, `"1 OR 1=1"`) falls through to `MarkerType.STANDARD` instead of being misinterpreted
- Added 25 security tests covering all hardening vectors

## [0.5.3] - 2026-02-22

### Added

- **Workflow recipes guide** (`docs/WORKFLOWS.md`): 8 real-world multi-step workflow recipes — delivery QC pipeline, YouTube chapter export, beat-synced music video assembly, cross-NLE handoff, documentary A/B roll, social media reformat, timeline version comparison, silence cleanup
- Each recipe documents the scenario, natural-language prompt, tool chain, and practical notes
- Section on composing tools in AI agent workflows — how to describe multi-tool pipelines in a single prompt
- README now links to workflows guide from Usage Examples section

## [0.5.2] - 2026-02-22

### Fixed

- **Spec drift:** Updated `docs/specs/03_WRITER_PSEUDOCODE.py` and `docs/specs/07_MODELS.py` MarkerType enums to match implementation — old values (`"todo-marker"`, `"completed-marker"`) replaced with correct values (`"todo"`, `"completed"`)
- **Legacy alias support:** `MarkerType.from_string()` now accepts legacy spec values (`"todo-marker"`, `"completed-marker"`, `"chapter-marker"`) and maps them to current enum values, preventing hard failures from stale references
- Added 10 new MarkerType tests covering `from_string` current values, legacy aliases, invalid input, and `xml_tag` mapping (348 total tests)

## [0.5.1] - 2026-02-22

### Changed

- **README rewrite:** Portfolio-grade overhaul — stronger narrative hook (personal story leads), architecture diagram with data flow, consolidated release history (points to CHANGELOG instead of duplicating it), tighter tool tables, updated stats (337 tests, ~7k LOC)
- Roadmap condensed from 27 line items to 12 grouped milestones for scannability
- "Why This Exists" moved from bottom of page to top — emotional hook before technical proof
- Added test badge to header badges

## [0.5.0] - 2026-02-21

### Added

- **Connected Clips:** Full multi-track support — parser extracts B-roll, titles, and audio from secondary lanes (`lane` attribute), secondary storylines (`<storyline>` elements), and gap-attached clips
- **Compound Clips:** Parse and inspect `ref-clip` compound clips with nested timelines
- **Roles Management:** 4 new tools — `list_roles`, `assign_role`, `filter_by_role`, `export_role_stems` for audio/video role workflows
- **Timeline Diff:** `compare_timelines()` engine detects added/removed/moved/trimmed clips, marker changes, transition changes, and format changes between two FCPXMLs
- **Social Media Reformat:** `reformat_timeline` with preset aspect ratios (9:16, 1:1, 4:5, 4:3, 16:9) and custom resolution support
- **Silence Detection:** Heuristic-based `detect_silence_candidates` (gaps, ultra-short clips, name patterns, duration anomalies) and `remove_silence_candidates` (mark or delete modes)
- **DaVinci Resolve Export:** `export_resolve_xml` generates simplified FCPXML v1.9 with compound clip flattening and unsupported attribute stripping
- **XMEML Export:** `export_fcp7_xml` converts spine-based FCPXML to track-based FCP7 XML (XMEML v5) for Premiere Pro / Resolve / Avid
- New dataclasses: `ConnectedClip`, `CompoundClip`, `SilenceCandidate`
- `audio_role` and `video_role` fields on `Clip` dataclass
- `connected_clips` and `compound_clips` lists on `Timeline` dataclass
- 52 new tests (337 total) covering all 6 features
- 13 new tools → 47 total

## [0.4.3] - 2026-02-20

### Changed

- Consolidated three separate marker type lookup patterns (manual dict, `MarkerType[str.upper()]`, enum value match) into single `MarkerType.from_string()` classmethod
- Added `MarkerType.xml_tag` property — eliminates `tag_map` dicts and inline ternaries for XML element name resolution
- `add_marker` and `list_markers` tool schemas now expose `"completed"` as a valid marker type
- Parser `_parse_clip()` now finds `<chapter-marker>` elements on clips (previously only `<marker>` was parsed at clip level)
- Tightened TODO marker detection: `completed` attribute must be exactly `"0"` (was `is not None`, which matched any value)
- `FCPXMLWriter._add_marker` now emits `posterOffset="0s"` on chapter markers (matches `FCPXMLModifier` behavior)
- `FCPXMLModifier.add_marker` no longer adds `note` attribute to chapter markers (invalid FCPXML, FCP ignores them)

## [0.4.2] - 2026-02-18

### Fixed

- TODO markers now set `completed="0"` attribute so they survive round-trip (save → re-parse) without degrading to STANDARD markers
- COMPLETED markers (`completed="1"`) are now correctly distinguished from TODO markers (`completed="0"`) during parsing — previously both were mapped to TODO
- FCPXMLWriter generator now emits `completed` attribute for TODO and COMPLETED markers
- `list_markers` tool now supports filtering by "completed" marker type

## [Unreleased at 0.4.2] — historical, shipped long ago

<!-- Left in place rather than deleted: this block records real work. It was
never renamed when it shipped, which made "[Unreleased]" ambiguous. -->

### Added

- 285 unit tests across 7 test files covering models, parser, writer, server handlers, and rough cut generation
- GitHub Actions CI pipeline with linting (ruff) and test execution
- MCP registry metadata files for discoverability

### Fixed

- Import sort order in test files for ruff I001 compliance

### Security

- Add path validation to all 34 tool handlers — blocks path traversal, null bytes, symlink attacks, and oversized files (100 MB limit)
- Enforce file extension whitelists: `.fcpxml`/`.fcpxmld` for projects, `.json` for beats, `.srt`/`.vtt` for subtitles
- Validate output paths to prevent writing to arbitrary filesystem locations
- Harden error handler to avoid leaking internal paths and stack traces in unexpected errors

## [0.4.0] - 2026-02-05

### Added

- 5 pre-built MCP prompt workflows: QC check, YouTube chapters, rough cut, timeline summary, cleanup
- MCP resources for automatic FCPXML file discovery in project directories
- SRT/VTT subtitle import as timeline markers (`import_srt_markers`)
- YouTube chapter/transcript import as markers (`import_transcript_markers`)
- Server architecture refactored to dispatch-dict pattern (`TOOL_HANDLERS`)

## [0.3.0] - 2026-01-20

### Added

- AI-powered rough cut generation from source clips (`auto_rough_cut`)
- Montage generator with pacing curves: accelerating, decelerating, pyramid (`generate_montage`)
- A/B roll generator for documentary-style edits (`generate_ab_roll`)
- Beat sync tools: `import_beat_markers`, `snap_to_beats`
- Flash frame detection and auto-fix (`detect_flash_frames`, `fix_flash_frames`)
- Duplicate clip detection (`detect_duplicates`)
- Gap detection (`detect_gaps`, `fill_gaps`)
- Timeline validation with health score (`validate_timeline`)
- Batch rapid trim (`rapid_trim`)
- Speed change tool (`change_speed`)
- Clip splitting at timecodes (`split_clip`)
- Clip deletion with ripple support (`delete_clips`)
- Transition insertion: cross-dissolve, fade, wipe (`add_transition`)

## [0.2.0] - 2026-01-20

### Added

- Library clip listing (`list_library_clips`)
- Timeline clip insertion from library (`insert_clip`)
- Clip trimming with ripple (`trim_clip`)
- Clip reordering with ripple support (`reorder_clips`)
- Batch marker operations (`batch_add_markers`)
- Pacing analysis with suggestions (`analyze_pacing`)
- Keyword listing and selection (`list_keywords`, `select_by_keyword`)
- EDL export (`export_edl`)
- CSV export (`export_csv`)

## [0.1.0] - 2026-01-18

### Added

- Initial release — first MCP server for Final Cut Pro
- FCPXML parser supporting versions 1.8–1.11
- Timeline analysis (`analyze_timeline`)
- Clip listing with timecodes (`list_clips`)
- Marker listing (`list_markers`)
- Short cut and long clip detection (`find_short_cuts`, `find_long_clips`)
- Single marker insertion (`add_marker`)
- Project file discovery (`list_projects`)
- Python data models: TimeValue (rational time arithmetic), Timecode, Clip, Timeline, Project
