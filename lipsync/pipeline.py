"""The whole job for one shot folder: cut audio, find mouth timing, draw, encode."""

from __future__ import annotations

import shutil
import time
import unicodedata
from pathlib import Path

from PIL import Image

from . import __version__, audio, preview, singing, tools
from .config import Shot, load_shot
from .cues import frames_to_cues, load_cues, shapes_per_frame, write_tsv
from .render import FrameMaker, blink_schedule, encode

_ASCII_FIXES = {"‘": "'", "’": "'", "“": '"', "”": '"', "–": "-", "—": " - ",
                "…": "...", " ": " "}


def clean_lyrics(src: Path, dst: Path) -> Path:
    """Rhubarb is happiest with plain text: straighten curly quotes, drop accents and section labels."""
    text = src.read_text(encoding="utf-8-sig", errors="replace")
    for a, b in _ASCII_FIXES.items():
        text = text.replace(a, b)
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    lines = []
    for line in text.splitlines():
        s = line.strip()
        if s.startswith("[") and s.endswith("]"):
            continue  # [Chorus], [Verse 2] and the like aren't sung
        lines.append(s)
    dst.write_text("\n".join(lines).strip() + "\n", encoding="utf-8")
    return dst


def make_shot(folder: str | Path, height: int | None = None, isolate: str | None = None,
              log=print) -> Path:
    t0 = time.time()
    shot: Shot = load_shot(folder, height_override=height)
    if isolate:
        shot.isolate_vocals = isolate
    log(f"Lip Sync Studio {__version__} — shot: {shot.folder.name}")
    for w in shot.warnings:
        log("Note: " + w)
    work = shot.work_dir
    work.mkdir(parents=True, exist_ok=True)

    song_len = tools.probe_duration(shot.audio)
    end = shot.end if shot.end is not None else song_len
    if shot.start >= song_len:
        raise ValueError(f"start ({shot.start}s) is past the end of the song ({song_len:.1f}s)")
    if end > song_len + 0.05:
        log(f"Note: end ({end}s) is past the end of the song ({song_len:.2f}s); the extra time will be silent.")
    duration = end - shot.start
    n_frames = round(duration * shot.fps)
    duration = n_frames / shot.fps  # whole frames, so picture and sound end together
    log(f"Shot runs {shot.start:.2f}s to {shot.start + duration:.2f}s ({duration:.2f}s, {n_frames} frames at {shot.fps} fps)")

    mix_cut = audio.cut_segment(shot.audio, work / "mix_cut.wav", shot.start, duration)

    cues_file = work / "cues.tsv"
    vocal_for_levels: Path | None = None
    if shot.cues_override is not None:
        log(f"Using your hand-made mouth timing from {shot.cues_override.name} (Rhubarb skipped).")
        cues = load_cues(shot.cues_override)
    else:
        if shot.vocal is not None:
            log(f"Using the vocal track {shot.vocal.name} for mouth timing.")
            vocal_cut = audio.cut_segment(shot.vocal, work / "vocal_cut.wav", shot.start, duration)
        elif shot.isolate_vocals == "off":
            log("Vocal isolation is off; Rhubarb will listen to the full mix.")
            vocal_cut = mix_cut
        else:
            stem = audio.isolate_vocals(mix_cut, work, log=log)
            if stem is None:
                if shot.isolate_vocals == "on":
                    raise tools.ToolMissing("isolate_vocals is \"on\" but Demucs isn't installed (see README step 5).")
                log("Note: Demucs isn't installed, so Rhubarb will listen to the full mix. "
                    "A vocal-only track gives much better timing.")
                vocal_cut = mix_cut
            else:
                vocal_cut = stem
        vocal16 = audio.to_mono16k(vocal_cut, work / "vocal_16k.wav")
        if vocal_cut is not mix_cut:
            vocal_for_levels = vocal16
        lyrics = clean_lyrics(shot.lyrics, work / "lyrics_clean.txt") if shot.lyrics else None
        log("Listening to the vocal with Rhubarb...")
        cues = audio.run_rhubarb(vocal16, cues_file, lyrics, shot.recognizer)
    write_tsv(cues, cues_file)
    hand_timed = shot.cues_override is not None
    if not hand_timed:
        log(f"{len(cues)} mouth changes from Rhubarb (saved in work\\cues.tsv).")

    shapes = shapes_per_frame(cues, n_frames, shot.fps)

    # Singing fixes: keep held notes open, find likely lip closures, remove flicker.
    if hand_timed and shot.vocal is not None:
        vocal_for_levels = audio.to_mono16k(
            audio.cut_segment(shot.vocal, work / "vocal_cut.wav", shot.start, duration), work / "vocal_16k.wav")
    levels = None
    if vocal_for_levels is not None:
        samples, rate = singing.read_wav_mono(vocal_for_levels)
        levels = singing.frame_levels(samples, rate, shot.fps, n_frames)
    lyrics_text = shot.lyrics.read_text(encoding="utf-8-sig", errors="replace") if shot.lyrics else None
    shapes, report = singing.apply(shapes, shot.fps, shot.singing, levels, lyrics_text, hand_timed)
    for line in report.summary_lines():
        log(line)
    report.write(work / "checks.txt", shot.folder.name, round(shot.start * shot.fps))
    final_cues = frames_to_cues(shapes, shot.fps)
    write_tsv(final_cues, work / "cues_final.tsv", decimals=3)
    log("The mouth timing used is in work\\cues_final.tsv. To hand-fix it, open work\\preview.html, "
        "or copy cues_final.tsv into the shot folder as cues_override.tsv and edit it.")

    # 1080p: draw straight at 1080 when the art is big enough, otherwise draw at 720 and let FFmpeg upscale.
    with Image.open(shot.character) as im:
        art_h = im.height
    draw_h, upscale = shot.height, None
    if shot.height > 720 and art_h < shot.height:
        draw_h, upscale = 720, shot.height
        log(f"character.png is only {art_h}px tall, so drawing at 720p and upscaling to {shot.height}p with FFmpeg.")

    maker = FrameMaker(shot.character, shot.mouths, shot.mouth_x, shot.mouth_y, shot.mouth_scale,
                       shot.mouth_anchor, draw_h, shot.background, shot.character_blink,
                       shot.bob_amount if shot.bob_enabled else 0.0, shot.bob_period,
                       fit=shot.fit, warn=lambda m: log("Note: " + m))
    blinks = blink_schedule(n_frames, shot.fps, shot.blink_every, shot.blink_frames) if shot.blink_enabled else None
    log("Drawing frames and writing the video...")
    try:
        preview.write(shot, final_cues, report, duration, work / "preview.html", mix_cut)
    except OSError as exc:  # the preview is a convenience; never stop a render for it
        log(f"Note: couldn't write the preview page ({exc}).")
    if not shot.audio_out:
        log("Picture only (output \"audio\": false): lay it over the album audio in your editor.")
    encode(maker, shapes, shot.fps, mix_cut if shot.audio_out else None, duration, shot.output, blinks,
           upscale, log=log)
    log(f"Done in {time.time() - t0:.0f}s: {shot.output}")
    return shot.output


def clean_work(folder: str | Path) -> None:
    work = Path(folder) / "work"
    if work.is_dir():
        shutil.rmtree(work)
