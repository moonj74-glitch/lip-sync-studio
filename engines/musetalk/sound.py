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
# Insert silence at packet gaps instead of moving later notes earlier. Ignore
# ordinary rounding to millisecond timestamps; do not stretch the song.
SYNC = "aresample=async=1:min_hard_comp=0.002:first_pts=0"
STEPS = 50
BEFORE, WINDOW = 4, 10


def step_for(frame: int, fps: Fraction, shift_ms: float = 0.0, lead_in: float = 0.0) -> int:
    """The sound step at the moment picture `frame` appears (nearest; halves go up)."""
    place = (Fraction(frame) / fps + Fraction(lead_in).limit_denominator(48000)) * STEPS + Fraction(shift_ms).limit_denominator(1000) * STEPS / 1000
    return (2 * place + 1).__floor__() // 2


def windows(states: np.ndarray, frames: int, fps: Fraction, shift_ms: float = 0.0,
            lead_in: float = 0.0) -> np.ndarray:
    """states: steps x layers x size. Gives frames x (10 * layers) x size, with silence (zeros) beyond both ends."""
    steps = states.shape[0]
    out = np.zeros((frames, WINDOW) + states.shape[1:], states.dtype)
    for f in range(frames):
        first = step_for(f, fps, shift_ms, lead_in) - BEFORE
        a, b = max(0, first), min(steps, first + WINDOW)
        if b > a:
            out[f, a - first:b - first] = states[a:b]
    return out.reshape(frames, WINDOW * states.shape[1], states.shape[2])


def fullness(voice: np.ndarray, frames: int, fps: Fraction, shift_ms: float = 0.0, lead_in: float = 0.0) -> np.ndarray:
    """For every picture, from 0 (silence, or a sound made with a nearly closed mouth) to 1 (the fullest singing here).

    Three bands tell the sounds apart. An open "ah" is strong from 450 to 3000 Hz. An "mm", a hum or a rumble keeps nearly
    all its sound below that; an "s" or a cymbal above it. So a loud hum stays closed. The loudness is compared with the
    loudest singing in this same piece, never with its silence. It is a rough measure of how open a mouth would be, not a
    reading of the words. Read at the middle of the ten sound steps the model hears for the same picture."""
    hop, size = RATE // 200, RATE // 25
    padded = np.pad(np.asarray(voice, np.float32), (size // 2, size))
    count = len(voice) // hop + 1
    shape = np.hanning(size).astype(np.float32)
    pitch = np.fft.rfftfreq(size, 1 / RATE)
    low, open_, high = (pitch >= 60) & (pitch < 450), (pitch >= 450) & (pitch <= 3000), pitch > 3500
    power = np.empty((count, 3))
    for k in range(count):
        heard = np.abs(np.fft.rfft(padded[k * hop:k * hop + size] * shape)) ** 2
        power[k] = heard[low].sum(), heard[open_].sum(), heard[high].sum()
    below, level, above = (10 * np.log10(power + 1e-9)).T
    singing = level[level > level.max() - 30]
    x = np.clip((level - (np.percentile(singing, 95) - 24)) / 20, 0, 1)
    x *= np.clip((level - below + 14) / 10, 0, 1) * np.clip((level - above + 6) / 8, 0, 1)
    x = x * x * (3 - 2 * x)
    near = np.exp(-0.5 * (np.arange(-16, 17) / 4) ** 2)          # 20 ms: a quick "p" between two vowels still closes
    x = np.convolve(np.pad(x, 16), near / near.sum(), "valid")
    at = np.array([step_for(f, fps, shift_ms, lead_in) + 1 for f in range(frames)]) / STEPS
    result = np.interp(at, np.arange(count) * hop / RATE, x, left=0, right=0)
    # Smoothing and normalization must not turn a few PCM counts of hiss into singing.
    edges = np.rint((np.arange(frames + 1) / float(fps) + lead_in + shift_ms / 1000) * RATE)
    edges = np.clip(edges, 0, len(voice)).astype(int)
    still = np.array([np.abs(voice[a:b]).max(initial=0) < 1e-3 for a, b in zip(edges, edges[1:])])
    beside = np.convolve(np.pad(still, 1), (1, 1, 1), "valid") > 0
    return np.where(still, 0.0, np.where(beside, np.minimum(result, 0.65), result))      # a mouth takes a picture to shut


def track(path: Path) -> dict:
    """Use the default mix consistently for timing, voice and playback."""
    import json
    out = tools.run([tools.ffprobe(), "-v", "error", "-select_streams", "a", "-show_entries",
                     "stream=index,start_time,duration:stream_disposition=default", "-of", "json", str(path)],
                    "Looking at the sound").stdout
    streams = json.loads(out).get("streams")
    if not streams:
        raise RunnerError(f"There is no sound in {Path(path).name}.")
    defaults = [s for s in streams if s.get("disposition", {}).get("default")]
    chosen = (defaults or streams)[0]
    if len(streams) > 1 and len(defaults) != 1:
        import warnings
        warnings.warn(f"{path.name} has no unique default mix. Using stream {chosen['index']}.")
    return chosen


def length(path: Path) -> tuple[float, float]:
    """How long the sound is and at what time it starts inside its own file, in seconds."""
    s = track(path)
    def number(v):
        try:
            return float(v)
        except (TypeError, ValueError):
            return 0.0
    seconds = number(s.get("duration"))
    if not seconds:  # A longer video track can hide a short song in the container duration.
        seconds = len(decode(path, s["index"])) / RATE
    return seconds, number(s.get("start_time"))


def check_song(path: Path, seconds: Fraction, fps: Fraction, fit: bool) -> tuple[float, float]:
    duration, start = length(path)
    if abs(start) > float(1 / fps) / 2:
        raise RunnerError(f"The sound in {path.name} begins at {start:.3f} s. It must start at zero.")
    same_length(path.name, duration, seconds, fps, fit)
    return duration, start


def same_length(name: str, seconds: float, clip_seconds: Fraction, fps: Fraction, fit: bool) -> None:
    if abs(seconds - float(clip_seconds)) > float(1 / fps) and not fit:
        raise RunnerError(f"{name} is {seconds:.3f} s and the clip is {float(clip_seconds):.3f} s. They must be the same piece of "
                          "the song. Cut the same piece, or add --fit to leave out the rest or let it end in silence.")


def decode(path: Path, index: int | None = None) -> np.ndarray:
    import subprocess
    if index is None:
        index = track(path)["index"]
    done = subprocess.run([tools.ffmpeg(), "-v", "error", "-i", str(path), "-map", f"0:{index}", "-af", SYNC, "-ac", "1", "-ar", str(RATE),
                           "-f", "f32le", "pipe:1"], capture_output=True)
    if done.returncode or not done.stdout:
        raise RunnerError(f"Could not read any sound from {Path(path).name}: {done.stderr.decode(errors='replace')[-400:]}")
    return np.frombuffer(done.stdout, np.float32)


def read_voice(path: Path, seconds: Fraction, fps: Fraction, fit: bool = False,
               lead_in: float = 0.0) -> tuple[np.ndarray, dict]:
    """The voice as 16 kHz mono, exactly as long as the clip, and exactly what was done to make it so.

    With a lead-in the file begins earlier than the clip and may end later. The model then hears what came before the
    first picture, which matters when a clip begins in the middle of a note."""
    if not Path(path).is_file():
        raise RunnerError(f"No voice file here: {path}")
    stream = track(path)
    voice = decode(path, stream["index"])
    if not np.isfinite(voice).all():
        raise RunnerError(f"{Path(path).name} has damaged sound in it.")
    if float(np.abs(voice).max()) < 1e-4:
        raise RunnerError(f"{Path(path).name} is silent.")
    clip_length = round(seconds * RATE)
    begins = float(stream.get("start_time", 0))
    if abs(begins) > float(1 / fps) / 2:
        raise RunnerError(f"The sound in {Path(path).name} begins {begins:.3f} s into its own file. Save it again as a plain "
                          "WAV that begins at 0.")
    if lead_in:
        if len(voice) / RATE + float(1 / fps) < lead_in + float(seconds) and not fit:
            raise RunnerError(f"{Path(path).name} is {len(voice) / RATE:.3f} s, but {lead_in:.3f} s before the clip and the clip "
                              f"itself ({float(seconds):.3f} s) are needed.")
        # Up to two seconds after the clip are kept as well.
        after = max(0.0, min(2.0, len(voice) / RATE - lead_in - float(seconds)))
        seconds = Fraction(lead_in).limit_denominator(48000) + seconds + Fraction(after).limit_denominator(48000)
    else:
        same_length(Path(path).name, len(voice) / RATE, seconds, fps, fit)
    begin = round(lead_in * RATE)
    if float(np.abs(voice[begin:begin + clip_length]).max(initial=0)) < 1e-4:
        raise RunnerError(f"{Path(path).name} is silent for the whole clip. The sound in it lies before or after.")
    want = round(seconds * RATE)
    fitted = np.zeros(want, np.float32)
    fitted[:min(want, len(voice))] = voice[:want]
    return fitted, {"seconds": round(len(voice) / RATE, 6), "starts_in_file_at": begins,
                    "seconds_left_out_at_end": round(max(0, len(voice) - want) / RATE, 6),
                    "seconds_of_silence_added_at_end": round(max(0, want - len(voice)) / RATE, 6), "fit_was_allowed": fit, "lead_in_seconds": lead_in}
