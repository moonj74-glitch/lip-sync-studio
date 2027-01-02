# Lip Sync Studio

Lip Sync Studio makes singing shots for illustrated music videos, for free, on your own PC.

You give it a picture of a character, nine drawn mouth shapes and the song. It listens to the vocal, works out which mouth shape goes with each moment, and writes an MP4 where the mouth moves in time with the singing. It's the classic cartoon way of doing lip sync. Nothing is uploaded and nothing costs money.

Version 0.3. Two routes:

- **Cartoon mouths** (`run_shot.bat`): a still picture and nine drawn mouths. Everything below is about this one.
- **A new mouth on a finished video** (`new_mouth.bat`): for a video in which the singer already moves. See the next part.

## A new mouth on a finished video

Double-click **new_mouth.bat**. A page opens in your browser. It stays on this computer; nothing is uploaded.

1. **Choose** the finished video and the voice alone. They must be the same piece of the song.
2. **Mark the face**: four clicks on the first picture. Then name one or two pictures with a relaxed mouth and one with a well open mouth. Draw a box around a microphone, so it is left alone. "Show me how it follows the face" checks it before anything is made.
3. **Try two seconds** first, then **make the whole shot**. You can stop at any time.
4. **Compare** before and new side by side, at half speed or picture by picture. "Show every mouth" puts them all on one sheet. **Keep this one** copies it beside the video under a new name. Your own files are never changed.

It needs a graphics card and its own setup: see `engines/musetalk/README.md`. Marks and tries are kept in the folder "Lip Sync Studio Work" in your user folder, so you can close it and go on later.

What it cannot do: tell whether a mouth looks right. It is best on a face seen from the front. The model paints small openings, so long loud notes are its weak point.

**New in 0.2**
- **Singing fixes.** Rhubarb was made for speech. On songs it often shuts the mouth during held notes, misses most lip closures on M, B and P, and flickers. Lip Sync Studio now keeps the mouth open while the voice is sounding, finds the dips in the voice where the lips probably close, and removes one-frame flicker. See "Singing settings" below.
- **Mouth sets from nine pictures** (`cut_mouths.bat`). If GPT or Muse gives you the same picture nine times with a different mouth, it cuts the mouths out for you and writes shot.json.
- **Preview page.** Every run writes `work\preview.html`. Open it in your browser to watch the mouth against the sound, fix any change with a click, and save your fixes.
- **Picture-only videos** for laying over the album audio in your editor, and **shot windows in video frames** (as the shot lists give them).
- **All shots at once** (`run_all_shots.bat`).

---

## One-time setup (Windows)

You do this once. It takes about 15 minutes.

### 1. Install Python

Open the Start menu, type **Command Prompt**, open it, paste this line and press Enter:

```
winget install Python.Python.3.12
```

Or download Python 3.12 from python.org. If you use the python.org installer, **tick "Add python.exe to PATH"** on its first screen.

Use 3.12. The optional vocal separator (step 5) doesn't support the newest Python yet.

### 2. Install FFmpeg (the free video tool)

In Command Prompt, paste this and press Enter:

```
winget install Gyan.FFmpeg
```

Close Command Prompt and open a new one afterwards so Windows picks it up.

If winget isn't available, download **ffmpeg-release-essentials.zip** from gyan.dev/ffmpeg/builds and unzip it into the `tools` folder inside Lip Sync Studio.

### 3. Get Rhubarb Lip Sync (the free program that listens to the vocal)

1. Go to github.com/DanielSWolf/rhubarb-lip-sync/releases
2. Under the newest release, download **Rhubarb-Lip-Sync-1.13.0-Windows.zip** (or the newer Windows zip if there is one).
3. Unzip it into the `tools` folder inside Lip Sync Studio. Keep the folder it comes in; it needs its `res` folder next to `rhubarb.exe`.

If Windows says the file is unrecognised, click **More info**, then **Run anyway**. Rhubarb is free, open-source software.

### 4. Run install.bat

Double-click **install.bat**. It sets up Lip Sync Studio's own private Python folder (`.venv`) and then checks the helpers. You want to see `[ok]` next to FFmpeg, FFprobe, Rhubarb and Pillow, and "Ready to make shots."

### 5. (Optional) Install the vocal separator

If you'll sometimes have only the full song and no vocal-only track, double-click **install_demucs.bat**. It's a big download (about 1 GB) and runs on any PC, no special graphics card needed.

You can skip this if you always have a vocal track. Rhubarb times the mouth much better from a vocal-only track than from a full band mix, so use one whenever you have it.

---

## Try the demo first

1. Copy the `demo\demo_shot` folder into your work folder:
   `C:\Users\jason\Dropbox\AAA - Music Videos\CLAUDE WORK\Lip Sync`
2. Double-click **run_shot.bat**.
3. It lists the shot folders there. Type `demo_shot` and press Enter.
4. In under a minute you'll have `demo_shot\output\demo_twinkle_lipsync_720p.mp4`.

`demo\demo_twinkle_lipsync_720p.mp4` is what it should look like.

---

## Making a shot

Make one folder per shot inside the work folder. A shot folder looks like this:

```
Lip Sync\
  verse1_closeup\
    character.png          the character, with the mouth area left blank
    character_blink.png    optional: same picture with eyes closed
    mouths\
      A.png B.png C.png D.png E.png F.png G.png H.png X.png
    song.mp3               the finished mix (what you'll hear in the video)
    vocal.wav              optional but best: the vocal-only track
    lyrics.txt             the words sung in THIS shot
    shot.json              settings (copy the demo's and edit it)
```

Then run **run_shot.bat** and type the folder name, or drag the shot folder onto run_shot.bat. For a 1080p video use **run_shot_1080.bat** instead.

The video lands in the shot's `output` folder. A `work` folder holds the in-between files. A video is called `..._lipsync_720p.unfinished.mp4` until every frame is in it and its source files are found unchanged, so one with the normal name is always complete. Two files in `work` are worth a look:
- `work\checks.txt`: what the singing fixes did, and a list of the dips in the voice (likely M, B or P closures, or breaths) with their times and frame numbers.
- `work\preview.html`: the preview page (see "Fixing the timing" below).

To make every shot in the work folder in one go, double-click **run_all_shots.bat** (or drag a song's folder of shot folders onto it). Shots that are already made, with nothing changed since, are skipped. If a shot's files have changed since its video was made, it says what changed and asks before making it again. At the end it lists which shots finished and which need attention.

**Making a shot again.** Nothing is ever overwritten. If a shot already has a `work` or `output` folder, Lip Sync Studio asks first, then moves the old ones into the shot's `previous` folder (`previous\1`, `previous\2`, ...) and makes new ones. From a script, where there's nobody to ask, it refuses unless you add `--redo`. The pipeline queue never does this; it always refuses.

### The mouth pictures

Hand **MOUTH-SET-SPEC.md** to GPT along with the character. It describes all nine shapes and how to draw them so they match.

**Or let Lip Sync Studio cut them for you.** Ask the image tool for nine copies of the same picture that differ only in the mouth: rest (X) and A to H. Name them so each ends in its letter, for example `Guitar X.png`, `Guitar A.png` … `Guitar H.png`, and put them in one folder. Then double-click **cut_mouths.bat**, drag that folder in, and type a name for the new shot. It:
- finds where the nine pictures differ,
- cuts that patch out of each one as `mouths\A.png` … `X.png`, with soft edges,
- saves the X picture as `character.png` and writes the mouth's centre point into a new `shot.json`,
- saves `mouth_sheet.png`, all nine mouths side by side, so you can check them.

Because each mouth is cut from its own picture, the brushwork matches exactly. Image tools sometimes change other parts of the picture too; it tells you when that happened, and only the mouth area is used. If it picks the wrong area, give the area yourself from Command Prompt in the Lip Sync Studio folder:

```
.venv\Scripts\python -m lipsync.cutmouths "folder with the nine pictures" "new shot folder" --box 700,420,180,120
```

(`--box` is x, y, width, height on the pictures.)

### shot.json

Open it with Notepad. Here's the demo's, with what each line means:

```json
{
  "name": "demo_twinkle",
  "audio": "song.mp3",
  "vocal": "vocal.mp3",
  "lyrics": "lyrics.txt",
  "start": "0:01.5",
  "end": "0:17.5",
  "mouth": { "x": 600, "y": 770, "scale": 1.0, "anchor": "center" },
  "output": { "height": 720, "fps": 24, "background": "#000000", "fit": "contain" },
  "isolate_vocals": "auto",
  "head_bob": { "enabled": true, "amount_px": 4, "period_s": 2.5 },
  "blink": { "enabled": true, "every_s": 4.0, "duration_frames": 3 }
}
```

| Setting | What it does |
|---|---|
| `name` | Used for the video's file name. |
| `audio` | The song file heard in the video. If you leave it out, a file called `song` (.mp3, .wav, …) is used. |
| `vocal` | A vocal-only track used just for timing the mouth. Leave it out if you don't have one. |
| `lyrics` | The words for this shot only. If the shot covers one verse, put just that verse in. Lines like `[Chorus]` are ignored. |
| `start`, `end` | Where the shot sits in the song: seconds (`83.5`) or minutes:seconds (`1:23.5`). Leave both out to use the whole song. |
| `mouth.x`, `mouth.y` | The pixel spot on character.png where the **middle of the mouth** goes. To find it, open character.png in Paint, point at the mouth, and read the two numbers in the bottom-left corner. |
| `mouth.scale` | Makes all the mouths bigger or smaller. `1.0` is the size they were drawn. |
| `mouth.anchor` | `center` (x,y is the middle of the mouth) or `top-left` (x,y is the mouth picture's top-left corner). |
| `output.height` | `720` (default) or `1080`. |
| `output.fps` | Integer 1 through 120 (default 24). Use quoted strings `"23.976"`, `"29.97"` for exact decimals or `"24000/1001"`, `"30000/1001"` for NTSC ratios. Unquoted fractional values are rejected rather than silently rounded. |
| `output.fit` | `contain` shows the whole picture, with side bars if it isn't 16:9. `cover` fills the frame and trims the edges. |
| `output.background` | Colour of any side bars. |
| `isolate_vocals` | `auto`: if there's no vocal track and the separator is installed, use it. `on`: always separate. `off`: never. |
| `head_bob` | A gentle up-and-down sway. `amount_px` is how far, `period_s` how slow. Set `enabled` to `false` to turn it off. |
| `blink` | Blinks now and then, if `character_blink.png` is in the folder. |
| `start_frame`, `end_frame` | The shot's window in video frames instead of times, as shot lists give it: `"start_frame": 2183, "end_frame": 2367` means frames 2183 up to (not including) 2367, at `output.fps`. Use these or `start`/`end`, not both. |
| `output.audio` | `true` (default) puts the song in the MP4. `false` makes a picture-only MP4 (its name ends in `_silent`) for laying over the untouched album audio in your editor. |
| `singing` | The singing fixes; see below. |

### Singing settings

```json
"singing": { "closures": "suggest", "fill_voiced_rests": true, "min_hold_frames": 2 }
```

| Setting | What it does |
|---|---|
| `fill_voiced_rests` | `true` (default): where the voice is sounding but Rhubarb put the mouth at rest, keep it open on the vowel before. A shot that starts in the middle of a held note starts with the mouth open. |
| `closures` | `suggest` (default): list the dips in the voice in `work\checks.txt` and mark them on the preview page, but don't change the mouth. `auto`: close the lips (shape A) at the short, sharp dips, up to the number of M, B and P sounds in lyrics.txt. `off`: don't look for dips. |
| `min_hold_frames` | A mouth shape shown for fewer frames than this is merged into the one before, which removes flicker. Closed lips are never removed. `2` (default); `1` turns it off. |
| `dip_db` | How sharp a dip must be to count, in decibels. `9` (default). |

The level checks need a vocal-only track (the `vocal` file, or Demucs). With only the full mix, the flicker removal still runs and the rest is skipped.

The dips are machine guesses. Short dips, or dips where the voice keeps humming, are marked `closure?`; longer drops into silence are marked `gap/breath?` and are never closed automatically. Listen to the shot before you trust them.

### Fixing the timing

After a run, open `work\preview.html` (double-click it; it opens in your web browser, nothing is uploaded).

- **Space** plays and pauses; **Half speed** helps you hear consonants.
- The timeline shows every mouth change as a coloured block, with its letter. Orange marks above it are dips in the voice (likely M, B or P, or a breath); green marks already have the lips closed.
- Click the timeline to jump there. Click a block to pick it, then press a letter key (A–H or X) or click a letter button to change it.
- **Add a change at the playhead**, **Delete picked change**, and **Move picked 1 frame earlier/later** do what they say.
- **Save cues_override.tsv** downloads your timing. Move that file from your Downloads folder into the shot folder (next to shot.json) and run the shot again. With `cues_override.tsv` there, Rhubarb and the singing fixes are skipped and your timing is used exactly.

The editor uses the frame under the playhead. The last visible frame is N−1; the end is exclusive.
Undo and Redo keep 100 edits (Ctrl/Cmd+Z, Ctrl/Cmd+Shift+Z or Ctrl+Y). A download request
does not prove the file was saved. Verify the saved copy before confirming or closing the page.
New previews embed their art so archived shots do not silently switch to a new drawing.
Closed runs, changes into A and repeated frames are different counts. An initial A is not a closing movement.

Start and end are rounded independently to the nearest absolute frame (ties to even).
Adjacent clips on the same source share the cut sample. This may move a requested start by half a frame.
Resampling from the beginning preserves phase but can take longer on late cuts.
The MP4 comment links the render to a build, inputs, pose sequence and unique run.
Batch reuse requires both the original input list and work/complete.json, unchanged output bytes and
matching measured streams. Old exports without receipts are unverified; no automatic overwrite.
The receipt is a local consistency check, not a digital signature. Queue clips remain 720p/24.

You can also edit the timing as text: `work\cues_to_edit.tsv` is the timing the video used (time in seconds, then the letter). Copy it into the shot folder as `cues_override.tsv` and edit it in Notepad.

The lines starting with `#` at the top of a timing file say which song file and which start time it was made for. If you later move the shot's `start` or swap the song, the run stops and tells you, instead of making a video with every mouth out of place. Timing files without those lines still work, with a reminder.

Things that help Rhubarb most:
- a vocal-only track (or the separator),
- lyrics that match only the lines sung in the shot,
- shots of a few phrases rather than a whole song.

---

## Pipeline queue (item 4d)

`pipeline-bridges` can cut an approved `.lrc` plus song/vocal stem into per-line shot folders and write an `aaa-lipsync-queue-v1` `queue.json`. Validate that queue without rendering:

```
python -m lipsync.queue "path\to\Lip Sync Tests 1\queue.json" --dry-run
```

Dry-run prints exactly one JSON object, creates nothing, verifies every source/entry hash and native `shot.json`, and reports `runtime_ready` plus missing Pillow/FFmpeg/FFprobe/Rhubarb prerequisites. It refuses unexpected files, unsafe links/paths, changed hashes, invalid lyrics/WAVs, and pre-existing `work`, `output`, or result files.

An actual local test render requires a separate explicit flag:

```
python -m lipsync.queue "path\to\Lip Sync Tests 1\queue.json" --approve-test
```

That flag is not standing approval. Rendering is fixed at the queue's validated 720p settings. Rendering is sequential, stops on the first failure, never retries or deletes, re-verifies each entry's hashes and exact file set immediately before rendering (including refusal of a newly appeared `cues_override.tsv`), and exclusively creates `result-manifest.json`. Partial output is preserved for manual recovery. Completed entries remain `TEST_ONLY__NOT_APPROVED`.

Native video duration is quantized to `round(local_end * fps) / fps`. The reports call these `expected_frames`/`expected_seconds`; they are not measured output durations. Rounding up can add up to half a frame of tail silence. Real rendering on Jason's material remains **DO NOT KNOW / NOT RUN** until the prerequisites and a separately approved real test exist.

## If something goes wrong

The window shows a line that starts with **PROBLEM** and says what to fix, for example a missing mouth picture or a typo in shot.json.

- **"Can't find rhubarb"**: Rhubarb isn't in the `tools` folder. Redo step 3.
- **"Can't find ffmpeg"**: redo step 2, then open a fresh Command Prompt or restart the PC.
- **"Lip Sync Studio isn't set up yet"**: run install.bat.
- **If Demucs won't install**: check that Python 3.12 is installed (step 1). You can always skip Demucs and supply a vocal track instead.
- To see what it can find, double-click install.bat again; it ends with the same check.

---

## What it uses

All free:
- **Rhubarb Lip Sync** by Daniel S. Wolf (MIT licence): listens to the vocal and picks the mouth shapes.
- **FFmpeg**: cuts the audio, writes the MP4.
- **Pillow**: draws the frames.
- **Demucs** by Meta Research (MIT licence), optional: separates the vocal from the band.

No paid service is ever called.

## For developers

```
python -m lipsync "path\to\shot folder" [--redo] [--1080] [--isolate auto|on|off]
python -m lipsync.queue "path\to\queue.json" --dry-run
python -m lipsync.queue "path\to\queue.json" --approve-test
python -m lipsync --all "path\to\folder of shots" [--redo] [--1080]
python -m lipsync.cutmouths "folder with nine pictures" "new shot folder" [--box x,y,w,h] [--force]
python -m lipsync.check
python -m unittest discover -s tests -t .
```

Synthetic verification on 2026-12-18: **67 tests passed, 3 skipped** in the preserved scratch venv (2 Rhubarb-dependent and 1 Windows-privilege symlink fixture). The queue/guard modules also ran under global Python without Pillow: **35 tests passed, 3 skipped**. No real song, real render, Rhubarb, API, or spend was used. A parent cutter queue also passed native dry-run validation with an unchanged tree.

Status, test record and the Later list are in CLAUDE.md.

— Vibe Computer Code
