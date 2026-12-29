"""Fixes for sung vocals, which Rhubarb was built to read as speech.

On songs Rhubarb tends to (1) label held notes as rest (mouth shut while the
voice is sounding), (2) miss most lip closures on M, B and P, and (3) flicker
between shapes for a single frame. These helpers work on one mouth shape per
video frame plus the vocal's loudness per frame.
"""

from __future__ import annotations

import math
import re
import struct
import subprocess
import wave
from dataclasses import dataclass, field
from pathlib import Path

from . import tools

OPEN_DEFAULT = "C"   # the shape used when the voice is sounding and nothing better is known
CLOSED = "A"         # lips together: M, B, P
REST = "X"
SILENCE_DB = -60.0   # below this a frame counts as silent


# ---------------------------------------------------------------------------
# Loudness per frame
# ---------------------------------------------------------------------------

def read_mono(path: Path, rate: int = 16000) -> list[float]:
    """Any audio file -> mono samples in -1..1 at `rate` (via FFmpeg)."""
    raw = subprocess.run([tools.ffmpeg(), "-v", "error", "-i", str(path), "-ac", "1", "-ar", str(rate),
                          "-f", "s16le", "-"], capture_output=True, check=True).stdout
    n = len(raw) // 2
    return [s / 32768 for s in struct.unpack(f"<{n}h", raw[:n * 2])]


def read_wav_mono(path: Path) -> tuple[list[float], int]:
    """A 16-bit mono WAV (what audio.to_mono16k writes), read without FFmpeg."""
    with wave.open(str(path), "rb") as w:
        if w.getsampwidth() != 2 or w.getnchannels() != 1:
            raise ValueError("expected 16-bit mono WAV")
        rate = w.getframerate()
        raw = w.readframes(w.getnframes())
    n = len(raw) // 2
    return [s / 32768 for s in struct.unpack(f"<{n}h", raw[:n * 2])], rate


def frame_levels(samples: list[float], rate: int, fps: float, n_frames: int) -> list[float]:
    """Loudness (dBFS, RMS) of each video frame's slice of audio. Silence is -120."""
    out = []
    for f in range(n_frames):
        a = int(round(f * rate / fps))
        b = int(round((f + 1) * rate / fps))
        chunk = samples[a:b]
        if not chunk:
            out.append(-120.0)
            continue
        ms = sum(s * s for s in chunk) / len(chunk)
        out.append(10 * math.log10(ms) if ms > 1e-12 else -120.0)
    return out


def voiced_frames(levels: list[float], floor_db: float = -45.0, below_peak_db: float = 30.0) -> list[bool]:
    """Which frames have the voice sounding: loud enough in absolute terms and
    not far below the loudest part of the shot."""
    if not levels:
        return []
    peak = max(levels)
    gate = max(floor_db, peak - below_peak_db)
    return [lv >= gate for lv in levels]


@dataclass
class Dip:
    frame: int        # deepest frame of the dip
    length: int       # frames below the dip threshold
    depth_db: float   # how far it drops below the surrounding singing
    bottom_db: float = -120.0  # loudness at the deepest frame
    first: int | None = None

    @property
    def likely_closure(self) -> bool:
        """Short dips, or dips where the voice keeps humming, look like lips closing
        (M hums through closed lips; B and P stop the sound for a frame or two).
        Longer drops into silence look more like a gap between words or a breath."""
        return self.length <= 2 or self.bottom_db > SILENCE_DB

    @property
    def kind(self) -> str:
        return "closure?" if self.likely_closure else "gap/breath?"


def find_dips(levels: list[float], voiced: list[bool], min_depth_db: float = 9.0,
              max_len: int = 4, context: int = 4) -> list[Dip]:
    """Short, sharp drops in the voice inside a sung phrase.

    These are where lips most likely close (M, B, P) or the singer snatches a
    breath. A dip must be surrounded by singing on both sides within `context`
    frames, last at most `max_len` frames, and drop at least `min_depth_db`
    below the louder of the two sides."""
    n = len(levels)
    dips: list[Dip] = []
    f = 1
    while f < n - 1:
        left = [levels[k] for k in range(max(0, f - context), f) if voiced[k]]
        if not left:
            f += 1
            continue
        ref_left = max(left)
        if levels[f] > ref_left - min_depth_db:
            f += 1
            continue
        # walk to the end of the low stretch
        g = f
        while g < n and levels[g] <= ref_left - min_depth_db and g - f < max_len + 1:
            g += 1
        length = g - f
        right = [levels[k] for k in range(g, min(n, g + context)) if voiced[k]]
        if length <= max_len and right:
            ref = min(ref_left, max(right))
            low = min(range(f, g), key=lambda k: levels[k])
            depth = ref - levels[low]
            if depth >= min_depth_db:
                dips.append(Dip(low, length, round(min(depth, 60.0), 1), round(levels[low], 1), f))
        f = g + 1
    return dips


# ---------------------------------------------------------------------------
# Lyrics: how many lip closures to expect
# ---------------------------------------------------------------------------

_SILENT = [
    (re.compile(r"mb\b"), "m"),          # lamb, climb, thumb
    (re.compile(r"\bps"), "s"),          # psalm, psych
    (re.compile(r"\bpn"), "n"),          # pneumonia
    (re.compile(r"mn\b"), "m"),          # hymn, autumn (the n is silent, the m isn't)
    (re.compile(r"ph"), "f"),            # phone: no closure
    (re.compile(r"bt\b"), "t"),          # debt, doubt
    (re.compile(r"pb"), "b"),            # cupboard
]


def expected_closures(lyrics: str) -> int:
    """Roughly how many times the lips should close (M, B, P sounds) in the lyrics.

    Doubled letters count once (happy, summer); common silent letters are
    skipped (lamb, psalm, phone, doubt). It's an estimate for checking, not a script."""
    total = 0
    for line in lyrics.lower().splitlines():
        s = line.strip()
        if not s or (s.startswith("[") and s.endswith("]")):
            continue
        for word in re.findall(r"[a-z']+", s):
            w = word
            for rx, repl in _SILENT:
                w = rx.sub(repl, w)
            w = re.sub(r"([mbp])\1+", r"\1", w)
            w = re.sub(r"m[bp]", "m", w)   # number, jump: one closure, not two
            total += sum(1 for ch in w if ch in "mbp")
    return total


# ---------------------------------------------------------------------------
# Frame-level fixes
# ---------------------------------------------------------------------------

def runs(frames: list[str]) -> list[tuple[str, int, int]]:
    """[(shape, first_frame, end_frame_exclusive), ...]"""
    out = []
    i = 0
    while i < len(frames):
        j = i
        while j < len(frames) and frames[j] == frames[i]:
            j += 1
        out.append((frames[i], i, j))
        i = j
    return out


def fill_voiced_rests(frames: list[str], voiced: list[bool]) -> tuple[list[str], int]:
    """Where the voice is sounding but the mouth is at rest, keep the mouth open.

    A voiced rest frame takes the last open shape before it (a held note keeps
    its vowel); at the very start of a shot that begins mid-note it takes the
    first open shape after it, or C. Returns the new frames and how many changed."""
    out = list(frames)
    changed = 0
    n = len(out)
    last_open = None
    for f in range(n):
        if out[f] not in (REST, CLOSED):
            last_open = out[f]
        if out[f] == REST and voiced[f]:
            fill = last_open
            if fill is None:
                fill = next((s for s in out[f + 1:] if s not in (REST, CLOSED)), OPEN_DEFAULT)
            out[f] = fill
            changed += 1
    return out, changed


def insert_closures(frames: list[str], dips: list[Dip], limit: int | None) -> tuple[list[str], list[Dip]]:
    """Close the lips (A) at the deepest dips, at most `limit` of them (None = all).

    A dip that already has a closed frame within one frame is left alone. Each
    closure lasts the dip's length, one to three frames."""
    out = list(frames)
    candidates = [d for d in dips if d.likely_closure and
                  not any(out[k] == CLOSED for k in range(max(0, d.frame - 1), min(len(out), d.frame + 2)))]
    candidates.sort(key=lambda d: (d.length, -d.depth_db))   # short, sharp dips first
    used = []
    for d in candidates:
        if limit is not None and len(used) >= limit:
            break
        span = max(1, min(3, d.length))
        start = max(0, d.frame - (span - 1) // 2)
        if d.first is not None:
            start = max(d.first, min(start, d.first + d.length - span))
        if any(out[k] == CLOSED for k in range(max(0, start - 1), min(len(out), start + span + 1))):
            continue
        for k in range(start, min(len(out), start + span)):
            out[k] = CLOSED
        used.append(d)
    return out, sorted(used, key=lambda d: d.frame)


def smooth(frames: list[str], min_hold: int) -> tuple[list[str], int]:
    """Remove flicker: a shape shown for fewer than `min_hold` frames joins the
    shape before it. Closed lips (A) are never removed. Returns frames and the
    number of blips removed."""
    if min_hold <= 1 or not frames:
        return list(frames), 0
    out = list(frames)
    removed = 0
    rs = runs(out)
    for idx, (shape, a, b) in enumerate(rs):
        if idx == 0 or shape == CLOSED or b - a >= min_hold:
            continue
        prev = out[a - 1]
        if prev == CLOSED:  # never extend a closure into a reopening
            continue
        for k in range(a, b):
            out[k] = prev
        removed += 1
    return out, removed


# ---------------------------------------------------------------------------
# One call for the pipeline
# ---------------------------------------------------------------------------

@dataclass
class SingingSettings:
    fill_voiced_rests: bool = True
    closures: str = "suggest"      # "suggest" (report only), "auto" (insert), "off"
    min_hold_frames: int = 2
    dip_db: float = 9.0


@dataclass
class SingingReport:
    fps: float
    analysed: bool = False
    hand_timed: bool = False
    voiced_rest_filled: int = 0
    blips_removed: int = 0
    rhubarb_closures: int = 0
    expected_closures: int | None = None
    dips: list[Dip] = field(default_factory=list)
    inserted: list[Dip] = field(default_factory=list)
    final_closures: int = 0
    changes: int = 0
    holds: int = 0
    closing_events: int = 0
    notes: list[str] = field(default_factory=list)

    def t(self, frame: int) -> str:
        s = frame / self.fps
        return f"{int(s // 60)}:{s % 60:05.2f}"

    def summary_lines(self) -> list[str]:
        lines = []
        if self.hand_timed:
            lines.append("Your hand-made timing (cues_override) is used exactly as written.")
        elif self.analysed:
            lines.append(f"Held notes kept open: {self.voiced_rest_filled} frames where the voice was "
                         "sounding but Rhubarb had the mouth at rest.")
        if self.blips_removed:
            lines.append(f"Flicker removed: {self.blips_removed} mouth changes too short to read.")
        exp = f" (the lyrics suggest about {self.expected_closures})" if self.expected_closures is not None else ""
        origin = "Hand timing" if self.hand_timed else "Rhubarb"
        lines.append(f"Closed runs: {origin} gave {self.rhubarb_closures}{exp}; "
                     f"the video has {self.final_closures}.")
        lines.append(f"Pose changes: {self.changes}; held frames after first: {self.holds}; "
                     f"transitions into A: {self.closing_events}.")
        if self.inserted:
            n = len(self.inserted)
            lines.append(f"Closed the lips at {n} dip{'s' if n != 1 else ''} in the voice (see work\\checks.txt).")
        elif self.dips and not self.hand_timed:
            n = sum(1 for d in self.dips if d.likely_closure)
            lines.append(f"{len(self.dips)} dips in the voice ({n} look like closures, the rest like gaps or "
                         "breaths) are listed in work\\checks.txt. Set \"closures\": \"auto\" in "
                         "shot.json to close the lips at the likely ones.")
        lines.extend(self.notes)
        return lines

    def write(self, path: Path, shot_name: str, start_offset_frames: int = 0) -> None:
        out = [f"Lip Sync Studio checks: {shot_name}", ""]
        out += self.summary_lines()
        if self.dips:
            out += ["", "Dips in the voice. 'closure?' = short or humming dips, likely M, B or P;",
                    "'gap/breath?' = longer drops to silence, likely a gap between words or a breath.",
                    "Times are from the start of the shot; 'song frame' counts from the start of the song.",
                    "These are machine guesses. Check them by ear.",
                    "", "shot time  shot frame  song frame  depth   length  kind         lips"]
            inserted = {d.frame for d in self.inserted}
            for d in self.dips:
                mark = "closed (added)" if d.frame in inserted else "-"
                out.append(f"{self.t(d.frame):>9}  {d.frame:>10}  {d.frame + start_offset_frames:>10}  "
                           f"{d.depth_db:>4.1f}dB  {d.length:>4}f   {d.kind:<11}  {mark}")
        with open(path, "x", encoding="utf-8") as f:
            f.write("\n".join(out) + "\n")


def apply(frames: list[str], fps: float, settings: SingingSettings, levels: list[float] | None,
          lyrics_text: str | None, hand_timed: bool) -> tuple[list[str], SingingReport]:
    """Run the singing fixes in order. Hand-timed cues (cues_override) are used
    as they are; only the report is made for them."""
    rep = SingingReport(fps=fps, hand_timed=hand_timed)
    rep.rhubarb_closures = sum(1 for s, _, _ in runs(frames) if s == CLOSED)
    if lyrics_text is not None:
        rep.expected_closures = expected_closures(lyrics_text)
    out = list(frames)
    if levels is not None:
        rep.analysed = True
        voiced = voiced_frames(levels)
        if settings.closures != "off":
            rep.dips = find_dips(levels, voiced, settings.dip_db)
        if not hand_timed:
            if settings.fill_voiced_rests:
                out, rep.voiced_rest_filled = fill_voiced_rests(out, voiced)
            if settings.closures == "auto":
                limit = None
                if rep.expected_closures is not None:
                    observed = sum(a != CLOSED and b == CLOSED for a,b in zip(out,out[1:]))
                    limit = max(0, rep.expected_closures - observed)
                out, rep.inserted = insert_closures(out, rep.dips, limit)
    elif not hand_timed:
        rep.notes.append("No vocal-only track, so held notes and closures weren't checked against the voice.")
    if not hand_timed:
        out, rep.blips_removed = smooth(out, settings.min_hold_frames)
    rep.final_closures = sum(1 for s, _, _ in runs(out) if s == CLOSED)
    rep.changes = sum(a != b for a, b in zip(out, out[1:]))
    rep.holds = max(0, len(out) - 1 - rep.changes)
    rep.closing_events = sum(a != CLOSED and b == CLOSED for a, b in zip(out, out[1:]))
    return out, rep
