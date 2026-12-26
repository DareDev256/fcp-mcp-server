# Multicam interviews

`generate · multicam_interview` takes the camera files and mics of one conversation and gives you a cut multicam in Final
Cut Pro. Needs ffmpeg. Nothing is uploaded, and your files are only read.

## Ask for it

> Make a multicam from ana.mov (Ana), ben.mov (Ben) and wide.mov. Ana wore ana-mic.wav, Ben wore ben-mic.wav.

```json
{"action": "multicam_interview", "args": {
  "cameras": [{"path": "~/Movies/talk/ana.mov", "speaker": "Ana"},
              {"path": "~/Movies/talk/ben.mov", "speaker": "Ben"},
              {"path": "~/Movies/talk/wide.mov"}],
  "mics": [{"path": "~/Movies/talk/ana-mic.wav", "speaker": "Ana"},
           {"path": "~/Movies/talk/ben-mic.wav", "speaker": "Ben"}],
  "name": "Talk"}}
```

- A camera with no `speaker` is a wide shot.
- Two people on one recorder file: give each a `channel` (1, 2).
- `min_shot` is the shortest shot in seconds (2 unless you say).
- With no `mics`, who is talking is read from the cameras' own sound. Clip-on mics are far more reliable.

## What you get

- One multicam with an angle per file, in the browser and on the timeline.
- A cut that shows whoever is talking. "Right" and "mm-hm" do not earn a cut. Two people at once for a second, a silence of
  three seconds, or quick back and forth goes to the wide, if there is one.
- Every mic heard under every shot, each on its own role (`dialogue.Ana`). Change an angle in Final Cut and the sound stays.
- A table of where each file starts and how sure the match was, and how much each person talks. Read that line first: if
  it is far from what you remember, two mics are swapped.

## What it will not do

- **Guess.** A file whose sound does not match the others stops it, by name, and nothing is written.
- **Cut when it cannot tell.** If the mics hear everyone about equally, you get the synced multicam as one shot, and it says so.
- **Fix drift.** Two recorders' clocks run slightly apart. It lines them up in the middle of the take and tells you when
  the ends are out by a frame or more.
- **Join split files.** One file per camera for now. A camera with no sound has to be added by hand.

## What was checked

On 2026-12-26 in Final Cut Pro 13.0.1, on generated clips (three cameras, two mics, and one 30 fps phone in a 29.97 take):
the files went in and came back out with every angle, cut and live mic where it was written. Also kept: a camera's
01:00:00:00 timecode, a recorder WAV stamped 10:00:00, a mic start between two frames, and the two roles on one stereo file.

A made-up hour (three people, room echo, noise, compressed camera sound, clocks up to 57 parts per million apart) lined up
within half a frame. The right person was on screen through every turn of three seconds or more.

It has not been tried on a real shoot by us. If yours comes out wrong,
[open an issue](https://github.com/DareDev256/fcp-mcp-server/issues) with the table it printed.
