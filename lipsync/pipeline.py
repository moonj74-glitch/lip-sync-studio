"""The whole job for one shot folder: cut audio, find mouth timing, draw, encode."""

from __future__ import annotations

import shutil
import time
import unicodedata
from pathlib import Path

from PIL import Image

from . import __version__, audio, tools
from .config import Shot, ShotError, load_shot
from .cues import load_cues, shapes_per_frame, write_tsv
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
    # Item 4(d) no-overwrite guard — Vibe Computer Code, 2026-12-18:
    # refuse pre-existing work/output targets instead of reusing or overwriting them.
    work = shot.work_dir
    if work.exists():
        raise ShotError(f"Work folder already exists: {work}\n"
                        "Refusing to overwrite it. Move it aside or delete it by hand, then run again.")
    if shot.output.exists():
        raise ShotError(f"Output video already exists: {shot.output}\n"
                        "Refusing to overwrite it. Move it aside or delete it by hand, then run again.")
    if shot.output.parent.exists():
        raise ShotError(f"Output folder already exists: {shot.output.parent}\n"
                        "Refusing to overwrite it. Move it aside or delete it by hand, then run again.")
    # Exclusive create: even if the checks above raced, never merge into an existing work folder.
    work.mkdir(parents=True, exist_ok=False)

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
    if shot.cues_override is not None:
        log(f"Using your hand-made mouth timing from {shot.cues_override.name} (Rhubarb skipped).")
        cues = load_cues(shot.cues_override)
        # Exclusive create in the fresh work folder; this is never Rhubarb's own output.
        write_tsv(cues, cues_file)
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
        lyrics = clean_lyrics(shot.lyrics, work / "lyrics_clean.txt") if shot.lyrics else None
        log("Listening to the vocal with Rhubarb...")
        cues = audio.run_rhubarb(vocal16, cues_file, lyrics, shot.recognizer)
        # Item 4(d) guard — Vibe Computer Code, 2026-12-18: Rhubarb wrote cues_file
        # itself; never rewrite its output.
    log(f"{len(cues)} mouth changes found (saved in work\\cues.tsv; copy it to cues_override.tsv to hand-edit).")

    shapes = shapes_per_frame(cues, n_frames, shot.fps)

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
    encode(maker, shapes, shot.fps, mix_cut, duration, shot.output, blinks, upscale, log=log)
    log(f"Done in {time.time() - t0:.0f}s: {shot.output}")
    return shot.output


def clean_work(folder: str | Path) -> None:
    work = Path(folder) / "work"
    if work.is_dir():
        shutil.rmtree(work)
