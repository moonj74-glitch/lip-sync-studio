"""Cutting the shot's piece out of the song, vocal isolation, and Rhubarb."""

from __future__ import annotations

from pathlib import Path

from . import tools
from .cues import Cue, load_cues
from .timing import samples

SAMPLE_RATE = 48000


def _refuse_existing(dst: Path, what: str) -> None:
    """Item 4(d) no-overwrite guard — Vibe Computer Code, 2026-12-18."""
    if dst.exists():
        raise ValueError(f"Refusing to overwrite existing {what}: {dst}\n"
                         "Move it aside or delete it by hand, then run again.")


def cut_segment(src: Path, dst: Path, start: float, duration: float, rate: int = SAMPLE_RATE) -> Path:
    """Write exactly `duration` seconds of `src`, starting at `start`, as a 16-bit stereo WAV.

    The output is padded with silence if the song ends early, so audio and
    video lengths always match.
    """
    _refuse_existing(dst, "file")
    dst.parent.mkdir(parents=True, exist_ok=True)
    first, n_samples = samples(start, duration, rate)
    if n_samples <= 0:
        raise ValueError("empty audio interval")
    # Resample on the common source grid before trimming. Independent seeks
    # reset filter phase at a seam (especially with 44.1 kHz sources).
    tools.run([
        tools.ffmpeg(), "-n", "-v", "error",
        "-i", str(src),
        "-vn", "-ac", "2", "-ar", str(rate),
        "-af", f"aresample={rate},atrim=start_sample={first}:end_sample={first+n_samples},"
               f"asetpts=PTS-STARTPTS,apad=whole_len={n_samples},atrim=end_sample={n_samples}",
        "-c:a", "pcm_s16le", str(dst),
    ], f"Cutting {src.name}")
    return dst


def to_mono16k(src: Path, dst: Path) -> Path:
    """Rhubarb works best on a plain mono 16 kHz WAV."""
    _refuse_existing(dst, "file")
    tools.run([tools.ffmpeg(), "-n", "-v", "error", "-i", str(src), "-ac", "1", "-ar", "16000",
               "-c:a", "pcm_s16le", str(dst)], "Preparing the vocal for Rhubarb")
    return dst


def isolate_vocals(mix_wav: Path, work: Path, log=print) -> Path | None:
    """Run Demucs on the cut mix and return the vocal stem, or None if Demucs isn't installed."""
    cmd = tools.demucs_command()
    if cmd is None:
        return None
    out_root = work / "demucs"
    if out_root.exists():
        # Item 4(d) guard — Vibe Computer Code, 2026-12-18: never delete a
        # pre-existing Demucs output tree; refuse and let the user move it aside.
        raise ValueError(f"Demucs output folder already exists: {out_root}\n"
                         "Refusing to delete or overwrite it. Move it aside or delete it by hand, then run again.")
    log("Separating the vocal from the band with Demucs (this is the slow step; a few minutes per minute of audio)...")
    tools.run(cmd + ["--two-stems=vocals", "-n", "htdemucs", "-d", "cpu", "-o", str(out_root), str(mix_wav)],
              "Demucs vocal isolation", quiet=False)
    hits = sorted(out_root.glob(f"*/{mix_wav.stem}/vocals.*"))
    if not hits:
        raise RuntimeError(f"Demucs finished but no vocals file turned up under {out_root}")
    return hits[0]


def run_rhubarb(vocal_wav: Path, out_tsv: Path, lyrics: Path | None, recognizer: str = "pocketSphinx") -> list[Cue]:
    _refuse_existing(out_tsv, "Rhubarb output")
    cmd = [tools.rhubarb(), "-f", "tsv", "-r", recognizer, "--extendedShapes", "GHX",
           "--quiet", "-o", str(out_tsv)]
    if lyrics is not None:
        cmd += ["--dialogFile", str(lyrics)]
    cmd.append(str(vocal_wav))
    tools.run(cmd, "Rhubarb lip sync")
    return load_cues(out_tsv)
