"""Which piece of the voice each picture hears.

Whisper gives 50 sound steps a second. MuseTalk was trained at 25 pictures a second on ten steps for each
picture: four before the picture's own step, that step, and five after it. The original script only gives that
piece at 25 and 30 a second; at 24 it is two steps (40 ms) too early. Here it is the same at every rate.
"""
from __future__ import annotations

from fractions import Fraction
from pathlib import Path

import numpy as np

from lipsync import tools

from . import RunnerError

RATE = 16000
STEPS = 50
BEFORE, WINDOW = 4, 10


def step_for(frame: int, fps: Fraction, shift_ms: float = 0.0) -> int:
    """The sound step at the moment picture `frame` appears (nearest; halves go up)."""
    place = Fraction(frame) / fps * STEPS + Fraction(shift_ms).limit_denominator(1000) * STEPS / 1000
    return (2 * place + 1).__floor__() // 2


def windows(states: np.ndarray, frames: int, fps: Fraction, shift_ms: float = 0.0) -> np.ndarray:
    """states: steps x layers x size. Gives frames x (10 * layers) x size, with silence (zeros) beyond both ends."""
    steps = states.shape[0]
    out = np.zeros((frames, WINDOW) + states.shape[1:], states.dtype)
    for f in range(frames):
        first = step_for(f, fps, shift_ms) - BEFORE
        a, b = max(0, first), min(steps, first + WINDOW)
        if b > a:
            out[f, a - first:b - first] = states[a:b]
    return out.reshape(frames, WINDOW * states.shape[1], states.shape[2])


def read_voice(path: Path, seconds: Fraction) -> tuple[np.ndarray, float]:
    """The voice as 16 kHz mono, exactly as long as the clip: silence is added or the rest is left out.
    Also gives the voice's own length in seconds."""
    if not Path(path).is_file():
        raise RunnerError(f"No voice file here: {path}")
    import subprocess
    done = subprocess.run([tools.ffmpeg(), "-v", "error", "-i", str(path), "-map", "0:a:0", "-ac", "1", "-ar", str(RATE),
                           "-f", "f32le", "pipe:1"], capture_output=True)
    if done.returncode or not done.stdout:
        raise RunnerError(f"Could not read any sound from {Path(path).name}: {done.stderr.decode(errors='replace')[-400:]}")
    voice = np.frombuffer(done.stdout, np.float32)
    if not np.isfinite(voice).all():
        raise RunnerError(f"{Path(path).name} has damaged sound in it.")
    if float(np.abs(voice).max()) < 1e-4:
        raise RunnerError(f"{Path(path).name} is silent.")
    want = round(seconds * RATE)
    fitted = np.zeros(want, np.float32)
    fitted[:min(want, len(voice))] = voice[:want]
    return fitted, len(voice) / RATE
