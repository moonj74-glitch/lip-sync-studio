"""Makes the demo's generated vocal and backing track.

Words: "Twinkle, Twinkle, Little Star" (Jane Taylor, 1806, public domain), sung
word by word by the free eSpeak NG voice on a simple beat grid, over a synthetic
pad and kick. Needs espeak-ng and ffmpeg on the PATH.

python devtools/make_demo_audio.py demo/demo_shot
"""

from __future__ import annotations

import math
import struct
import subprocess
import sys
import tempfile
import wave
from pathlib import Path

RATE = 48000
BPM = 96
BEAT = 60 / BPM
LEAD_IN = 2.0  # seconds of music before the first word

# (word, note, beats). Notes are MIDI numbers; None is a rest.
TUNE = [
    ("twinkle", 60, 1), ("twinkle", 67, 1), ("little", 69, 1), ("star", 67, 2), (None, None, 1),
    ("how", 65, 0.5), ("I", 65, 0.5), ("wonder", 64, 1), ("what", 62, 0.5), ("you", 62, 0.5), ("are", 60, 2), (None, None, 2),
    ("up", 67, 0.5), ("above", 67, 0.5), ("the", 65, 0.5), ("world", 65, 0.5), ("so", 64, 0.5), ("high", 64, 0.5),
    ("like", 62, 1), ("a", 67, 0.5), ("diamond", 67, 1.5), ("in", 65, 0.5), ("the", 64, 0.5), ("sky", 62, 2), (None, None, 2),
]

LYRICS = """Twinkle, twinkle, little star,
How I wonder what you are!
Up above the world so high,
Like a diamond in the sky.
"""


def espeak_word(word: str, note: int, length: float, tmp: Path) -> list[float]:
    # eSpeak pitch 0-99 is relative; spread the tune over a comfortable range.
    pitch = max(0, min(99, int(20 + (note - 58) * 4)))
    speed = max(80, min(260, int(110 / max(length, 0.35))))
    out = tmp / "w.wav"
    subprocess.run(["espeak-ng", "-v", "en-us", "-p", str(pitch), "-s", str(speed), "-a", "180",
                    "-w", str(out), word], check=True)
    raw = tmp / "w48.raw"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(out), "-ac", "1", "-ar", str(RATE),
                    "-f", "s16le", str(raw)], check=True)
    data = raw.read_bytes()
    samples = [s / 32768 for s in struct.unpack(f"<{len(data) // 2}h", data)]
    # trim eSpeak's leading/trailing silence
    thr = 0.01
    first = next((i for i, s in enumerate(samples) if abs(s) > thr), 0)
    last = len(samples) - next((i for i, s in enumerate(reversed(samples)) if abs(s) > thr), 0)
    return samples[first:last]


def write_wav(path: Path, samples: list[float]) -> None:
    peak = max(1e-9, max(abs(s) for s in samples))
    gain = 0.9 / peak if peak > 0.9 else 1.0
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(b"".join(struct.pack("<h", int(max(-1, min(1, s * gain)) * 32767)) for s in samples))


def main(folder: str) -> None:
    out = Path(folder)
    out.mkdir(parents=True, exist_ok=True)
    events = []
    t = LEAD_IN
    for word, note, beats in TUNE:
        if word:
            events.append((t, word, note, beats * BEAT))
        t += beats * BEAT
    total = t + 2.0
    n = int(total * RATE)
    vocal = [0.0] * n
    with tempfile.TemporaryDirectory() as td:
        for start, word, note, length in events:
            s = espeak_word(word, note, length, Path(td))
            i0 = int(start * RATE)
            for k, v in enumerate(s):
                if i0 + k < n:
                    vocal[i0 + k] += v * 0.8
    # backing: soft triad pad following the tune's chords, plus a kick on every beat
    chords = [(0, (48, 52, 55)), (4, (53, 57, 60)), (8, (48, 52, 55)), (12, (55, 59, 62))]
    backing = [0.0] * n
    bar = 4 * BEAT
    for i in range(n):
        tt = i / RATE
        bar_i = int(tt / bar) % 4
        notes = chords[bar_i][1]
        env = 0.6 + 0.4 * math.cos(2 * math.pi * (tt % bar) / bar)
        backing[i] = sum(math.sin(2 * math.pi * 440 * 2 ** ((m - 69) / 12) * tt) for m in notes) * 0.045 * env
        beat_pos = tt % BEAT
        if beat_pos < 0.12:
            backing[i] += math.sin(2 * math.pi * (60 + 80 * math.exp(-beat_pos * 40)) * beat_pos) * math.exp(-beat_pos * 30) * 0.35
    mix = [v + b for v, b in zip(vocal, backing)]
    tmpw = out / "_vocal.wav"
    tmpm = out / "_mix.wav"
    write_wav(tmpw, vocal)
    write_wav(tmpm, mix)
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(tmpw), "-c:a", "libmp3lame", "-b:a", "160k", str(out / "vocal.mp3")], check=True)
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(tmpm), "-c:a", "libmp3lame", "-b:a", "192k", str(out / "song.mp3")], check=True)
    tmpw.unlink()
    tmpm.unlink()
    (out / "lyrics.txt").write_text(LYRICS, encoding="utf-8")
    print(f"song.mp3 and vocal.mp3 written ({total:.1f}s); first word at {LEAD_IN}s")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "demo/demo_shot")
