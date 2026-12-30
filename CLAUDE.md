# Lip Sync Studio — status (source of truth)

**Version:** 0.2.0 (LSS v0.2), 2026-12-14 (branch `claude/lss-v0.2`, not merged; v0.1 is on `main`)
**Owner:** Jason (moonj74-glitch). Built by Claude Code from GPT's "LSS v0.1" starting prompt.
**Purpose:** free, local cartoon lip sync for Jason's illustrated music videos, replacing paid lip-sync services. Character still + nine drawn mouths + song → MP4 with the mouth moving to the vocal. No paid APIs, no GPU.

## Rules for anyone working here (Claude, Claude Code, GPT, Vibe)
- Never call Kling, Dreamina, Hedra or any other paid service. Free tools only.
- Cartoon mouth-swap route only until Jason picks something from the Later list (the realistic-face route needs his pick).
- Jason runs this on Windows. Nothing here may take over his desktop; tests are headless.
- Keep this file current: version, what's built, what's tested and how, what wasn't verified, Later list.
- Deliverable zip = only code, .bat files, README, mouth-set spec, tools note, demo. Build it with `python devtools/build_zip.py`, which also checks it.

## What's built (v0.1)
| Piece | File |
|---|---|
| Shot folder reader (shot.json, art, audio, lyrics; friendly errors) | `lipsync/config.py` |
| Rhubarb cue parsing (TSV + JSON) and cue → frame mapping (nearest frame, ≤ ½ frame error) | `lipsync/cues.py` |
| Audio cut (sample-exact, padded with silence past song end), mono 16 kHz prep, Demucs vocal isolation, Rhubarb run with `--dialogFile` | `lipsync/audio.py` |
| Frame drawing (scale-to-16:9 contain/cover, mouth anchor centre/top-left, mouth scale, head bob with overscan, blinks from `character_blink.png`) and FFmpeg encode/mux (H.264 CRF 18 + AAC 192k, cut to exact length) | `lipsync/render.py` |
| Whole job; lyrics cleanup; 1080p logic; `cues_override.tsv` hand-timing | `lipsync/pipeline.py` |
| CLI `python -m lipsync <shot> [--1080] [--isolate auto|on|off]`; `python -m lipsync.check` | `lipsync/__main__.py`, `lipsync/check.py` |
| Helper finder: `tools\` folder (up to 3 levels deep) first, then PATH; env overrides `LSS_FFMPEG`, `LSS_FFPROBE`, `LSS_RHUBARB`, `LSS_DEMUCS_CMD` | `lipsync/tools.py` |
| Windows: `install.bat`, `install_demucs.bat`, `run_shot.bat`, `run_shot_1080.bat` (CRLF) | repo root |
| Non-programmer README; GPT mouth-set spec (LSS SPECv1) | `README.md`, `MOUTH-SET-SPEC.md` |
| Demo: placeholder singer art + generated vocal ("Twinkle, Twinkle, Little Star", Jane Taylor 1806, public domain, sung by eSpeak NG) and its rendered MP4 | `demo/`, made by `devtools/make_demo_art.py`, `devtools/make_demo_audio.py` |

## Added in v0.2 (2026-12-14, Claude Code cloud thread)
Driven by real shot work in Dropbox: BOC 36 (Rhubarb gave few closures on sung vocals, labelled held notes as rest, shots start mid-note), SPK 7 (mouth sets arrive as nine full Muse edits; picture-only 1080p output wanted; windows given as frames), and the many "Lip Sync Studio Shots" lists across songs.

| Piece | File |
|---|---|
| Singing fixes on the per-frame shapes: per-frame vocal loudness, voiced detection, keep the mouth open on voiced rest frames (start mid-note opens on the next vowel), find dips in the voice and class them `closure?` (≤2 frames or still humming) vs `gap/breath?` (longer drop to silence), close the lips at closure dips (`closures: auto`, capped at lyric M/B/P count minus Rhubarb's), flicker removal (`min_hold_frames`, never removes A), lyric M/B/P estimate, `work\checks.txt` report | `lipsync/singing.py` |
| Closure guarantee: an A cue too short to own a frame still gets its start frame (`shapes_per_frame(keep_closures=True)`); `frames_to_cues` for saving the final timing (`work\cues_final.tsv`) | `lipsync/cues.py` |
| Mouth-set cutter: nine full pictures (names ending X, A–H) → voting diff (blocks most pictures change win; stray one-picture changes flagged), feathered crops, character.png = X picture, shot.json with mouth centre, `mouth_sheet.png`; `--box`, `--force` | `lipsync/cutmouths.py`, `cut_mouths.bat` |
| Preview page `work\preview.html` (single file, relative links to the shot's art and `work\mix_cut.wav`; timeline, dip marks, click/keys to change, add/delete/nudge, save cues_override.tsv). Logic between `LOGIC-START`/`LOGIC-END` is DOM-free for tests | `lipsync/preview.py` |
| Batch: `--all <folder>` finds shot folders one or two levels down, skips up-to-date shots (`--redo`), keeps going past failures, summary, exit 1 if any failed | `lipsync/batch.py`, `run_all_shots.bat` |
| shot.json: `start_frame`/`end_frame` (end exclusive, at output fps), `output.audio: false` (picture-only MP4, name ends `_silent`), `singing` block | `lipsync/config.py`, `lipsync/render.py` |

### Defaults chosen without asking Jason (change any time)
- v0.2: `singing.closures` = `suggest` (report + preview marks only; dips are guesses until heard), `fill_voiced_rests` = true, `min_hold_frames` = 2, `dip_db` = 9. Hand timing (cues_override) is never changed by the singing fixes.
- v0.2: voiced = within 30 dB of the shot's loudest frame and above -45 dBFS; silent dip bottom = below -60 dBFS.
- 24 fps, 720p, 16:9 frame; `fit: contain` (whole picture, side bars) for non-16:9 art.
- 1080p: drawn natively when character.png is ≥ 1080 px tall, else drawn at 720p and FFmpeg-upscaled (lanczos).
- Head bob on, 4 px, 2.5 s (demo) / 2 s (default) period; blink ~every 4 s for 3 frames, only if `character_blink.png` exists.
- `isolate_vocals: auto` → Demucs `htdemucs --two-stems=vocals` on CPU, run on the cut segment only. A supplied `vocal` track always wins.
- Lyrics are cleaned to plain ASCII and `[Section]` lines dropped before Rhubarb.
- Rhubarb recognizer `pocketSphinx` (shot.json `recognizer` may be `phonetic` for non-English).
- Output name `<name>_lipsync_<720|1080>p.mp4` in the shot's `output\`; scratch in `work\`.
- Demucs install pins `torch<2.9` / `torchaudio<2.9` (torchaudio 2.9 dropped the save backend Demucs 4.0.1 uses); README asks for Python 3.12.

## Tested (2026-12-11, Linux cloud container, Python 3.13, FFmpeg 6.1, Rhubarb 1.13.0 Linux)
`python -m unittest discover -s tests -t .` → 32 tests, all pass (~35 s).
- Cue parsing: Rhubarb TSV and JSON, CRLF, bad shapes/times, rest inserted, same-time cues, half-frame bound over 300 random cues.
- Compositing: each shape lands centred on the anchor; top-left anchor + scale; transparency shows the character; art scaled into frame with mouth position scaled; contain vs cover; head bob moves mouth with face and never exposes the background; blink swap; blink schedule repeatable.
- **60 s sync:** real encode + mux, 25 off-grid beeps, mouth must open on each → worst picture/sound gap 17.9 ms (one frame = 41.7 ms), last beep at > 55 s (no drift); exactly 1440 frames; video and audio both 60.0 s.
- **Trimming:** start/end cut verified from the beeps in the output (±5 ms) for WAV and MP3 sources; end past the song pads silence to full length; 1080p from 720p art gives 1920x1080.
- Shot folder: defaults, missing mouth named, lowercase mouth names, shot.json typo message, end before start, lyrics cleanup.
- Demucs **wiring** with a stand-in script (arguments, output path, cues produced).
- Real Rhubarb on the demo vocal: > 20 cues, open shapes present, rest before first word.
- Demo rendered end to end: `demo/demo_twinkle_lipsync_720p.mp4` (16 s, 384 frames, 1280x720); frames inspected by eye.
- **Windows flow emulated:** deliverable zip extracted into a path with spaces (`.../Users/jason/Desktop/Lip Sync Studio`), fresh venv with only `requirements.txt` (the install.bat step), Rhubarb and FFmpeg placed in nested `tools\` folders as Windows "Extract All" does, PATH emptied to the venv only, shots placed under `.../Dropbox/AAA - Music Videos/CLAUDE WORK/Lip Sync/`. Ran exactly what run_shot.bat runs (`python -m lipsync "<shot>"`, cwd = app folder): demo shot with a quoted dragged path (720p OK), a full-mix-only shot at 1080p without Demucs (fell back with a note, 1920x1080 OK), `--isolate on` without Demucs (clear PROBLEM, exit 2), missing folder (clear PROBLEM, exit 2). `lipsync.check` found everything in `tools\`.
- Zip check (`devtools/build_zip.py`): 35 files, 1.6 MB, no caches/venvs/work/output/tests/devtools.

## Tested v0.2 (2026-12-14, Linux cloud container, Python 3.13, FFmpeg 6.1, Rhubarb 1.13.0 Linux, Node 22)
`python -m unittest discover -s tests -t .` → 58 tests, all pass (~31 s). New:
- Singing (`tests/test_singing.py`, 14): voiced/silent frames on a synthetic tone; dips found at 1- and 2-frame drops, a 0.4 s silent gap classed as gap; no dips in steady singing; lyric M/B/P counts (doubles, silent letters, mp/mb); voiced-rest fill incl. start mid-note; closures shortest-first, limit, long silent gaps never closed, no doubling; flicker removal keeps A; 10 ms closure cue keeps its frame; frames→cues round trip; suggest vs auto vs hand-timed vs no vocal track.
- Tools (`tests/test_v02_tools.py`, 12): frame window → exact 48-frame picture-only MP4 with no audio stream; frames+seconds refused; bad singing setting refused; batch over 3 shots (one broken, one nested) → 2 made, summary, exit 1, second run skips, an edit re-runs; empty folder; cutter finds the mouth among 400 stray pixel changes per picture, every mouth pasted on character.png rebuilds its picture inside the patch, cut folder renders; a stray one-picture change is flagged and not cut; manual box; refuses to overwrite; missing letter named; preview links resolve, Node runs the page logic, saved timing → cues_override → identical frames.
- Real Rhubarb on the demo: 57 cues; 10 voiced-rest frames opened, 7 flicker blips removed, 14 dips (4 closure-like); with `closures: auto` one closure added (lyrics estimate 3, Rhubarb 2, video 3). Demo MP4 re-rendered with v0.2 (`demo/demo_twinkle_lipsync_720p.mp4`, 384 frames).
- Cutter on 1664x936 pictures with noise on every pixel (σ 6): correct 124x76 patch, no warnings, 1.1 s.
- Preview page driven in jsdom (`devtools/check_preview.js`, needs `npm install jsdom`): timeline blocks and dip marks drawn, A button and D key change the picked block, add/delete, saved file equals the text box. No real browser was available in the container (Playwright's browser download is blocked), so drawing on the canvas and audio playback were not seen.

## Not verified
- **The .bat files were not executed.** Wine could not start in the cloud container (crashed on launch), and there's no other cmd.exe there. Their logic (prompt, quote stripping, name lookup in the work folder, `--1080` pass-through, venv check, pause) was reviewed by hand only.
- **Rhubarb's Windows build (rhubarb.exe)** was not run; only the Linux build of the same version.
- **Real Demucs** was not run: the PyTorch download host is blocked from the container. Only the wiring was tested with a stand-in. The `torch<2.9` pin and Python 3.12 advice are from known compatibility issues, not from a Windows test.
- winget package names (`Python.Python.3.12`, `Gyan.FFmpeg`) not run.
- Timing on real songs with a real singer and a band: only tested on a generated eSpeak vocal. Rhubarb on sung (not spoken) vocals can be rougher; `cues_override.tsv` is the fix-up path.
- Speed on Jason's PC: cloud renders ran ~1 s of video per second of wall time at 720p without Demucs.
- v0.2: the singing fixes were tuned on synthetic tones and an eSpeak vocal, not on Jason's real sung vocals; dip thresholds may need adjusting once a real song is tried (BOC, Sparkler). The cutter was tested on synthetic pictures, not real Muse edits. The preview page was not opened in a real browser. `run_all_shots.bat` and `cut_mouths.bat` were not executed (no cmd.exe).

## Where the v0.1 files went (2026-12-11)

- Code: this repo, `main`, commit "LSS v0.1".
- Zip ("LSS v0.1 - Lip Sync Studio.zip") and demo MP4: Duet project files, `lipsync/` folder. Build the zip again any time with `python devtools/build_zip.py`.
- Dropbox `/AAA - Music Videos/CLAUDE WORK/Lip Sync/`: folder made, mouth-set spec saved there as "LSS SPECv1 - Mouth Set Spec.md". The zip and MP4 could not go there from the cloud session (the Dropbox connector there only writes text files); copy them in by hand or from a PC session.

## How to test
```
python -m unittest discover -s tests -t .     # needs ffmpeg/ffprobe on PATH or in tools/; Rhubarb tests skip if absent
python devtools/make_demo_art.py demo/demo_shot
python devtools/make_demo_audio.py demo/demo_shot   # needs espeak-ng
python -m lipsync demo/demo_shot
python devtools/build_zip.py
NODE_PATH=<jsdom install>/node_modules node devtools/check_preview.js demo/demo_shot/work/preview.html   # optional
```

## Repair candidate PRG-R5 music (2026-12-20, branch claude/prg-r5-music-lipsync, not merged)

Built on `main` ad4250b; keeps every no-overwrite guard from item 4(d).
- A video is `<name>.unfinished.mp4` until FFmpeg has succeeded and the frame count matches; only then does it get its real name, never replacing a file.
- Inputs (cues, vocal length, Rhubarb/Demucs present, pictures, settings) are checked before `work\` is made, so a typo can be fixed and re-run without moving folders.
- `work\cues_to_edit.tsv` carries `# song-sha256:` and `# start:`. A `cues_override` made for another start or song is refused; files without those lines work with a reminder. Rhubarb's own `cues.tsv` is still never rewritten.
- shot.json: fps/height must be whole numbers (23.976 used to become 23), `name` must be a plain Windows file name, NaN/negative/text values are refused by name.
- Tests: `tests/test_inputs_and_finish.py`. Still not run here: rhubarb.exe, real Demucs, the .bat files, any real song.

### v0.2 brought together with the guards (branch claude/prg-r5-music-lipsync-v02)

A real merge of `claude/lss-v0.2` (906e7b6) into the repair branch. Where they disagreed:
- v0.2 re-ran shots over their old results; `main` refused. Now `--redo` (or a yes when someone is at the keyboard) moves `work` and `output` to `previous\N` first. Never deleted, never without asking. `lipsync.queue` still always refuses.
- `--all` decides "nothing changed" from the SHA-256 of every input (`work\made_from.json`), not file dates, and leaves changed shots alone unless told.
- `work\cues_final.tsv` is now `work\cues_to_edit.tsv`, with the song and start lines; the preview page saves them too.
- `cut_mouths --force` keeps the old character and mouths in `previous`.
- `"closures": "off"` really looks for no dips. Switches in shot.json must be true/false without quotes.

## Later list (not in v0.1)
a. Realistic-face route with LatentSync on Google Colab or an NVIDIA PC.
b. Multiple characters in one shot.
c. ~~Simple preview UI~~ done in v0.2 as `work\preview.html`. Next step there: drag block edges, waveform strip.
- Smaller ideas noted while building: eye-only blink overlays instead of a full second picture; per-shot mouth tilt/rotation; ~~batch-run every shot folder~~ (v0.2).
- From v0.2: tune dip thresholds on a real sung vocal; let the cutter also make `character_blink.png` from a tenth "eyes closed" picture; a lyric-aligned planned-cue route (TOOL BOOK v2 notes planned cues closed 18/18 M/B/P frames vs Rhubarb 7/18 on synthetic material) once word timings are available.

## MuseTalk runner, test version (2026-12-29, Claude, Opus 5.6, merged to main at 0.9.3)

- New folder `engines/musetalk`, for the head-to-head Jason asked for on Dec 29: a new mouth on a finished video clip, using only MuseTalk 1.5, sd-vae-ft-mse and whisper-tiny. Nothing in `lipsync` was changed. See `engines/musetalk/README.md`.
- Why its own runner: MuseTalk's script is 40 ms off at 24 pictures a second, drifts at 23.976, plays pictures backward when the sound is longer, skips a picture without a face and then misplaces the later ones, compresses the whole picture twice, and needs three parts whose terms are unclear or unchecked.
- Tested: 24 tests with drawn faces and tiny untrained models. NOT tested: the real model, any real clip, Windows, a graphics card, how the mouth looks.
- 0.2.0, same day: GPT's three findings (picture times checked one by one; normal names only after every check; no quiet fitting of the voice, and the song, marks and sheet in the record) and the PC seat's first real run (a mouth area in the marks, moving evenly between marks; no jump of the square at a mark; no lag in a fast nod; `--strength` as an experiment).
- 0.3.0, same day: fine detail of the original (beard, brush strokes) put back where the new face has the same colors (`keep_detail`); `--lead-in` for a voice that begins before the clip; `--jaw-room`; `--strength` limited to 1.3 after the PC seat's real tests; the big model file is read without being in memory twice.
- 0.4.0, same day: `"relaxed"` in the marks file names pictures with a closed old mouth; the model gets the most alike one as its example of the lower face, and the beard detail comes from there too (`choose_examples`, `Detail`). Tried and left out: lending detail from many pictures of the shot (hair on the lips), a stronger voice signal (almost no effect). Slowed speech, as a stand-in for held notes, opened the mouth as much as normal speech, so long notes alone are not why openings are small.

## The window for a new mouth (2026-12-29, Claude, Opus 5.6, branch claude/20261229-new-mouth-window)

- Jason, December 29: "completing the lip sync work, finished and built into the Lip Sync Studio."
- `singer/`: `shot.py` (one shot: files, marks, tries, and the engine run as its own process so Stop works), `__main__.py` (a page served to this computer only, with a key; other websites and other hosts are refused), `page.html` (no outside files). Started by `new_mouth.bat`.
- The engine is only called through its own command, so all its checks stay in force. A try is the same run with every other picture set to stay as it was; engine 0.10.0 does not send those to the model.
- Marks and tries live in `~/Lip Sync Studio Work/<clip name> <key from both files>`. "Keep" copies beside the clip under a new number and never writes over anything.
- Tests: `python -m unittest singer.tests.test_singer` (drawn faces, a stand-in for the model). NOT tested: a person using it.
- Tried on Jason's PC, 2026-12-29 (Claude Code PC seat, Opus 5.6): it ran out of memory beside his other programs. Engine 0.11.1 needs 5.7 GB at most instead of 8.3 (no spare math threads, the model goes straight to the card, and is let go before the video files are made), with the same 112 pictures to the last value. The window asks for two pictures at a time and says plainly when memory is short.
- "Places to look first" come from the record (weak face match, widest opening, quick changes). They do not judge the mouth.
- Same evening, after the PC seat's reply: a note when less than 5 GB of memory is free and plain words when the engine dies silently; engine 0.11.0 shades a bright strip of painted lower teeth (`face.shade_lower_teeth`, `--teeth`, on by default).
