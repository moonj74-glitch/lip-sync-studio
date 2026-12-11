"""Shared helpers for the tests: synthetic art, beeps, and reading results back with FFmpeg."""

from __future__ import annotations

import json
import math
import struct
import subprocess
import wave
from pathlib import Path

from PIL import Image

from lipsync import MOUTH_SHAPES, tools

RATE = 48000

# Solid test mouths: brightness tells us which shape is showing.
MOUTH_LEVELS = {"A": 0, "B": 40, "C": 70, "D": 255, "E": 100, "F": 130, "G": 160, "H": 190, "X": 20}


def make_art(folder: Path, char_size=(1280, 720), mouth_size=(80, 80), blink=False) -> None:
    (folder / "mouths").mkdir(parents=True, exist_ok=True)
    Image.new("RGBA", char_size, (128, 128, 128, 255)).save(folder / "character.png")
    if blink:
        Image.new("RGBA", char_size, (128, 60, 60, 255)).save(folder / "character_blink.png")
    for s in MOUTH_SHAPES:
        v = MOUTH_LEVELS[s]
        Image.new("RGBA", mouth_size, (v, v, v, 255)).save(folder / "mouths" / f"{s}.png")


def write_shot_json(folder: Path, **cfg) -> None:
    base = {"mouth": {"x": 640, "y": 360}, "head_bob": {"enabled": False}, "blink": {"enabled": False}}
    base.update(cfg)
    (folder / "shot.json").write_text(json.dumps(base, indent=2), encoding="utf-8")


def beep_wav(path: Path, duration: float, beep_times: list[float], beep_len: float = 0.08, freq: float = 1000) -> None:
    n = int(round(duration * RATE))
    samples = [0.0] * n
    for t in beep_times:
        i0 = int(round(t * RATE))
        for k in range(int(beep_len * RATE)):
            if i0 + k < n:
                samples[i0 + k] = 0.6 * math.sin(2 * math.pi * freq * k / RATE)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(b"".join(struct.pack("<h", int(s * 32767)) for s in samples))


def decode_audio(path: Path) -> list[float]:
    out = subprocess.run([tools.ffmpeg(), "-v", "error", "-i", str(path), "-ac", "1", "-ar", str(RATE),
                          "-f", "s16le", "-"], capture_output=True, check=True).stdout
    return [s / 32768 for s in struct.unpack(f"<{len(out) // 2}h", out)]


def onsets(samples: list[float], threshold: float = 0.2, gap: float = 0.3) -> list[float]:
    found, last = [], -1e9
    for i, s in enumerate(samples):
        if abs(s) > threshold:
            t = i / RATE
            if t - last > gap:
                found.append(t)
            last = t
    return found


def mouth_brightness_per_frame(video: Path, box: tuple[int, int, int, int]) -> list[float]:
    """Average brightness of the mouth box in every frame (inset a little to avoid edge blur)."""
    l, t, r, b = box
    inset = 10
    w, h = (r - l) - 2 * inset, (b - t) - 2 * inset
    raw = subprocess.run([tools.ffmpeg(), "-v", "error", "-i", str(video),
                          "-vf", f"crop={w}:{h}:{l + inset}:{t + inset},format=gray",
                          "-f", "rawvideo", "-"], capture_output=True, check=True).stdout
    size = w * h
    return [sum(raw[i:i + size]) / size for i in range(0, len(raw), size)]


def probe(path: Path) -> dict:
    out = subprocess.run([tools.ffprobe(), "-v", "error", "-show_entries",
                          "stream=codec_type,duration,nb_frames,width,height:format=duration",
                          "-of", "json", str(path)], capture_output=True, check=True, text=True).stdout
    return json.loads(out)
