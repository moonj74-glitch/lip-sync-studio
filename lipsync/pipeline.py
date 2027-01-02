"""The whole job for one shot folder: cut audio, find mouth timing, draw, encode."""

from __future__ import annotations

import hashlib
import json
import shutil
import time
import unicodedata
from pathlib import Path

from PIL import Image

from . import __version__, audio, preview, singing, tools
from .config import Shot, ShotError, load_shot
from .cues import (Cue, CueError, check_identity, frames_to_cues, load_cues, read_text, shapes_per_frame,
                   write_editable, write_tsv)
from .previous import set_aside
from .timing import boundary, window
from . import receipt
from .render import FrameMaker, blink_schedule, encode

_ASCII_FIXES = {"‘": "'", "’": "'", "“": '"', "”": '"', "–": "-", "—": " - ",
                "…": "...", " ": " "}


def clean_lyrics(src: Path, dst: Path) -> Path:
    """Rhubarb is happiest with plain text: straighten curly quotes, drop accents and section labels."""
    text = read_text(src)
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


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def inputs(shot: Shot) -> dict[str, str]:
    """Every file the shot is made from, with its SHA-256 (saved as work\\made_from.json)."""
    files = [shot.folder / "shot.json", shot.character, shot.character_blink, *shot.mouths.values(), shot.audio,
             shot.vocal, shot.lyrics, shot.cues_override]
    return {str(p.relative_to(shot.folder) if p.is_relative_to(shot.folder) else p).replace("\\", "/"): _sha256(p)
            for p in files if p is not None}


def _load_override(shot: Shot, song_sha: str, duration: float, log) -> list[Cue]:
    """Read hand-made timing and make sure it can belong to this shot."""
    name = shot.cues_override.name  # type: ignore[union-attr]
    try:
        cues = load_cues(shot.cues_override)  # type: ignore[arg-type]
        known = check_identity(read_text(shot.cues_override), song_sha, shot.start, shot.fps)  # type: ignore[arg-type]
    except CueError as exc:
        raise CueError(f"{name}: {exc}") from exc
    if not known:
        log(f"Note: {name} doesn't say which piece of the song it was made for. If you've moved the shot's start "
            "or changed the song since, the mouth will be off.")
    n = boundary(duration, shot.fps)
    late = [c for c in cues if boundary(c.start, shot.fps) >= n
            and not (c.shape == "A" and c.start < duration)
            and not (c.shape == "X" and abs(c.start-duration) < 1e-9)]
    if late and not any(k != "X" for k in shapes_per_frame(cues,n,shot.fps)):
        raise CueError(f"{name}: every mouth change is after the end of the shot ({duration:.2f}s), so the mouth would "
                       "never move. Times count from the shot's start, not the song's.")
    if late:
        log(f"Note: {len(late)} mouth changes in {name} are after the end of the shot ({duration:.2f}s) and won't be seen.")
    return cues


def make_shot(folder: str | Path, height: int | None = None, isolate: str | None = None,
              log=print, redo: bool = False) -> Path:
    """Make one shot. With redo, an earlier work and output folder are moved to 'previous' first
    (once the inputs have passed their checks); without it they stop the run."""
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
    if work.exists() and not redo:
        raise ShotError(f"Work folder already exists: {work}\n"
                        "Refusing to overwrite it. Move it aside or delete it by hand, then run again.")
    if shot.output.exists() and not redo:
        raise ShotError(f"Output video already exists: {shot.output}\n"
                        "Refusing to overwrite it. Move it aside or delete it by hand, then run again.")
    if shot.output.parent.exists() and not redo:
        raise ShotError(f"Output folder already exists: {shot.output.parent}\n"
                        "Refusing to overwrite it. Move it aside or delete it by hand, then run again.")
    song_len = tools.probe_duration(shot.audio)
    end = shot.end if shot.end is not None else song_len
    if shot.start >= song_len:
        raise ValueError(f"start ({shot.start}s) is past the end of the song ({song_len:.1f}s)")
    if end > song_len + 0.05:
        log(f"Note: end ({end}s) is past the end of the song ({song_len:.2f}s); the extra time will be silent.")
    duration = end - shot.start
    requested_start = shot.start
    shot.start, n_frames = window(shot.start, end, shot.fps)
    if abs(requested_start-shot.start) > 1e-9:
        log(f"Shared frame boundary: requested {requested_start:.9f}s, using {shot.start:.9f}s.")
    if n_frames < 1:
        raise ShotError(f"The shot is only {duration:.3f}s long, which is less than one frame at {shot.fps} fps.")
    duration = n_frames / shot.fps  # whole frames, so picture and sound end together
    log(f"Shot runs {shot.start:.2f}s to {shot.start + duration:.2f}s ({duration:.2f}s, {n_frames} frames at {shot.fps} fps)")

    # Everything that can be wrong with the inputs is checked before the first file is made, so
    # fixing a typo and running again isn't blocked by a half-made work folder.
    made_from = inputs(shot)
    song_sha = _sha256(shot.audio)
    cues: list[Cue] | None = None
    if shot.cues_override is not None:
        cues = _load_override(shot, song_sha, duration, log)
    else:
        if shot.vocal is not None:
            vocal_len = tools.probe_duration(shot.vocal)
            if shot.start >= vocal_len:
                raise ShotError(f"The vocal track {shot.vocal.name} is {vocal_len:.1f}s long, so it ends before the shot "
                                f"starts ({shot.start:.1f}s) and the mouth would never move.")
            if abs(vocal_len - song_len) > 0.5:
                log(f"Note: {shot.vocal.name} is {vocal_len:.2f}s but {shot.audio.name} is {song_len:.2f}s. "
                    "They must start at the same moment or the mouth will be off.")
        elif shot.isolate_vocals == "on" and tools.demucs_command() is None:
            raise tools.ToolMissing("isolate_vocals is \"on\" but Demucs isn't installed (see README step 5).")
        tools.rhubarb()

    # 1080p: draw straight at 1080 when the art is big enough, otherwise draw at 720 and let FFmpeg upscale.
    try:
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
    except OSError as exc:
        raise ShotError(f"One of the pictures can't be opened: {exc}") from exc

    if redo:
        kept = set_aside(shot.folder)
        if kept:
            log(f"The old results are kept in {kept}")
    # Exclusive create: even if the checks above raced, never merge into an existing work folder.
    work.mkdir(parents=True, exist_ok=False)

    mix_cut = audio.cut_segment(shot.audio, work / "mix_cut.wav", shot.start, duration)

    with open(work / "made_from.json", "x", encoding="utf-8") as f:
        json.dump(made_from, f, indent=1)

    cues_file = work / "cues.tsv"
    vocal_for_levels: Path | None = None
    hand_timed = cues is not None
    if cues is not None:
        log(f"Using your hand-made mouth timing from {shot.cues_override.name} (Rhubarb skipped).")  # type: ignore[union-attr]
        # Exclusive create in the fresh work folder; this is never Rhubarb's own output.
        write_tsv(cues, cues_file)
        if shot.vocal is not None:
            vocal_for_levels = audio.to_mono16k(
                audio.cut_segment(shot.vocal, work / "vocal_cut.wav", shot.start, duration), work / "vocal_16k.wav")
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
        # Item 4(d) guard — Vibe Computer Code, 2026-12-18: Rhubarb wrote cues_file
        # itself; never rewrite its output.
        log(f"{len(cues)} mouth changes from Rhubarb (saved in work\\cues.tsv).")

    shapes = shapes_per_frame(cues, n_frames, shot.fps)

    # Singing fixes: keep held notes open, find likely lip closures, remove flicker.
    levels = None
    if vocal_for_levels is not None:
        samples, rate = singing.read_wav_mono(vocal_for_levels)
        levels = singing.frame_levels(samples, rate, shot.fps, n_frames)
    lyrics_text = read_text(shot.lyrics) if shot.lyrics else None
    shapes, report = singing.apply(shapes, shot.fps, shot.singing, levels, lyrics_text, hand_timed)
    for line in report.summary_lines():
        log(line)
    report.write(work / "checks.txt", shot.folder.name, round(shot.start * shot.fps))
    final_cues = frames_to_cues(shapes, shot.fps)
    write_editable(final_cues, work / "cues_to_edit.tsv", song_sha, shot.start)
    log("To fix the mouth timing by hand, open work\\preview.html, or copy work\\cues_to_edit.tsv into the shot "
        "folder as cues_override.tsv and edit it.")
    try:
        preview.write(shot, final_cues, report, duration, work / "preview.html", mix_cut, song_sha)
    except OSError as exc:  # the preview is a convenience; never stop a render for it
        log(f"Note: couldn't write the preview page ({exc}).")

    blinks = blink_schedule(n_frames, shot.fps, shot.blink_every, shot.blink_frames) if shot.blink_enabled else None
    log("Drawing frames and writing the video...")
    if not shot.audio_out:
        log("Picture only (output \"audio\": false): lay it over the album audio in your editor.")
    token = receipt.tag(shot, made_from, shapes)

    def same_files() -> None:
        try:
            now = inputs(shot)
            changed = [name for name in made_from if now.get(name) != made_from[name]]
        except OSError as exc:  # moved, deleted or locked
            changed = [Path(exc.filename or "one of its files").name]
        if changed:
            raise ShotError(f"{', '.join(changed)} changed or went missing while the video was being made, so the video may not "
                            f"match and isn't finished. It is kept as {shot.output.stem}.unfinished{shot.output.suffix} for a look. "
                            "Put the files right, then make the shot again; the old results are kept in its 'previous' folder.")

    result = encode(maker, shapes, shot.fps, mix_cut if shot.audio_out else None, duration,
                    shot.output, blinks, upscale, log=log, token=token, before_naming=same_files)
    if result != shot.output or inputs(shot) != made_from:
        raise ValueError("wrong output or inputs changed while rendering")
    receipt.inspect(result, token, n_frames, shot.fps, shot.height, shot.audio_out)
    with open(work / "complete.json", "x", encoding="utf-8") as f:
        json.dump(dict(token=token, frames=n_frames, name=result.name, bytes=result.stat().st_size,
                       sha256=receipt.digest(result)), f, indent=1)
    log(f"Done in {time.time() - t0:.0f}s: {shot.output}")
    return shot.output


def clean_work(folder: str | Path) -> None:
    work = Path(folder) / "work"
    if work.is_dir():
        shutil.rmtree(work)
