# Fetching the open project: the live run

2026-12-23, Final Cut Pro 13.0.1, macOS 27.2.1, a busy MacBook Pro. The library was made for this test:
five small projects, no real footage. Nothing here was measured on an editor's own library.

## `watch.fetch_open_project`

| Situation | Result | Time |
|---|---|---|
| A project open in the timeline | Fetched: FCPXML 1.15, the right name | 19.6 s |
| Another project selected in the browser | Fetched the one in the **timeline** | 19.5 s |
| A clip selected in the timeline | Fetched the whole project | 18.4 s |
| A cut with a J-cut made by `remove_retakes` | Fetched; `audioStart` and `audioDuration` exactly as written | 14.3 s |
| Asked for a project that is not the open one | Refused, and named the open one | 7.7 s |
| No project open | Refused: Export XML is greyed out | |
| Final Cut's own offer window on screen | Refused: a dialog is open | 0.7 s |
| The Export XML panel already open | Refused, and left that panel alone | 1.7 s |
| Final Cut closed | Refused, and did not start it | |

After every fetch and every refusal that opened a panel, no panel was left open. Final Cut is in front
while it works, then the app you were in comes back.

Finding the menu item took 10 s in the first run, because AppleScript was asked for one menu item at a time.
It now asks for each menu's names at once: 0.6 s.

## `watch.fetch_project`

With the library open in Final Cut, two projects were read from a copy of its databases in about 35 s each.
Both `<project>` elements were the same, character for character, as the ones the menu wrote (apart from
the modification date, which was left out of the comparison).

## Detect Edits

`Trim > Detect Edits` (new in Final Cut Pro 13) cut a 16 s clip with four shots at 4, 8 and 12 s. In the
exported FCPXML that is four ordinary clips with nothing to say they were detected, so every tool here reads
the result as it reads any cut. `scenes.detect_scenes` found the same three cuts in the same clip with ffmpeg
alone. One synthetic clip with hard cuts: this says nothing about dissolves or difficult footage.

## Not tested

- A clip selected in the browser (the test library held projects only). Export XML follows the selection, so
  the timeline is brought forward first, and an export that holds a clip instead of a project is refused.
- Final Cut in a language other than English. The menu titles for its other languages are read from the app.
- Final Cut Pro 12 and earlier with this command.
- `fetch_project` on a library that holds its own media (the file paths are written back to the real library;
  covered by tests with a stand-in library, not by this run), and with Final Cut closed in this run.
- A Replace or disk-full message on top of the save panel. If the panel cannot be closed, the reply says so.
- A long project, or a library on a network drive.
