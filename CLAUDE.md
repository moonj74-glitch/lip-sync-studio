# Lip Sync Studio — status (source of truth)

**Version:** 0.1.0 (LSS v0.1), 2026-12-11
**Owner:** Jason (moonj74-glitch). Built by Claude Code from GPT's "LSS v0.1" starting prompt.
**Purpose:** free, local cartoon lip sync for Jason's illustrated music videos, replacing paid lip-sync services. Character still + nine drawn mouths + song → MP4 with the mouth moving to the vocal. No paid APIs, no GPU.

## Rules for anyone working here (Claude, Claude Code, GPT, Vibe)
- Never call Kling, Dreamina, Hedra or any other paid service. Free tools only.
- Cartoon mouth-swap route only until Jason picks something from the Later list.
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

### Defaults chosen without asking Jason (change any time)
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

## Not verified
- **The .bat files were not executed.** Wine could not start in the cloud container (crashed on launch), and there's no other cmd.exe there. Their logic (prompt, quote stripping, name lookup in the work folder, `--1080` pass-through, venv check, pause) was reviewed by hand only.
- **Rhubarb's Windows build (rhubarb.exe)** was not run; only the Linux build of the same version.
- **Real Demucs** was not run: the PyTorch download host is blocked from the container. Only the wiring was tested with a stand-in. The `torch<2.9` pin and Python 3.12 advice are from known compatibility issues, not from a Windows test.
- winget package names (`Python.Python.3.12`, `Gyan.FFmpeg`) not run.
- Timing on real songs with a real singer and a band: only tested on a generated eSpeak vocal. Rhubarb on sung (not spoken) vocals can be rougher; `cues_override.tsv` is the fix-up path.
- Speed on Jason's PC: cloud renders ran ~1 s of video per second of wall time at 720p without Demucs.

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
```

## Repair candidate PRG-R5 music (2026-12-20, branch claude/prg-r5-music-lipsync, not merged)

Built on `main` ad4250b; keeps every no-overwrite guard from item 4(d).
- A video is `<name>.unfinished.mp4` until FFmpeg has succeeded and the frame count matches; only then does it get its real name, never replacing a file.
- Inputs (cues, vocal length, Rhubarb/Demucs present, pictures, settings) are checked before `work\` is made, so a typo can be fixed and re-run without moving folders.
- `work\cues_to_edit.tsv` carries `# song-sha256:` and `# start:`. A `cues_override` made for another start or song is refused; files without those lines work with a reminder. Rhubarb's own `cues.tsv` is still never rewritten.
- shot.json: fps/height must be whole numbers (23.976 used to become 23), `name` must be a plain Windows file name, NaN/negative/text values are refused by name.
- Tests: `tests/test_inputs_and_finish.py`. Still not run here: rhubarb.exe, real Demucs, the .bat files, any real song.
- **`claude/lss-v0.2` (906e7b6) is still unmerged** and conflicts with `main` in README, cues, pipeline and render. When it is brought over, its preview page must export the two identity lines and its batch/redo must respect the no-overwrite guards.

## Later list (not in v0.1)
a. Realistic-face route with LatentSync on Google Colab or an NVIDIA PC.
b. Multiple characters in one shot.
c. Simple preview UI (scrub the cues against the audio, click to change a mouth).
- Smaller ideas noted while building: eye-only blink overlays instead of a full second picture; per-shot mouth tilt/rotation; batch-run every shot folder in the work folder.
