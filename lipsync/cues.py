"""Reading Rhubarb mouth cues and turning them into one mouth per video frame."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from . import MOUTH_SHAPES


class CueError(ValueError):
    pass


@dataclass(frozen=True)
class Cue:
    start: float  # seconds from the start of the shot
    shape: str


def _check_shape(shape: str, where: str) -> str:
    shape = shape.strip().upper()
    if shape not in MOUTH_SHAPES:
        raise CueError(f"{where}: unknown mouth shape {shape!r} (expected one of {' '.join(MOUTH_SHAPES)})")
    return shape


def parse_tsv(text: str) -> list[Cue]:
    """Parse Rhubarb's TSV output: one 'seconds<TAB>shape' per line."""
    cues: list[Cue] = []
    for n, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split()
        if len(parts) != 2:
            raise CueError(f"line {n}: expected 'time shape', got {raw!r}")
        try:
            t = float(parts[0])
        except ValueError as exc:
            raise CueError(f"line {n}: bad time {parts[0]!r}") from exc
        cues.append(Cue(t, _check_shape(parts[1], f"line {n}")))
    return _normalise(cues)


def parse_json(text: str) -> list[Cue]:
    """Parse Rhubarb's JSON output ({"mouthCues": [{"start", "end", "value"}]})."""
    data = json.loads(text)
    items = data.get("mouthCues") if isinstance(data, dict) else None
    if items is None:
        raise CueError("JSON has no 'mouthCues' list")
    cues: list[Cue] = []
    for i, item in enumerate(items):
        cues.append(Cue(float(item["start"]), _check_shape(str(item["value"]), f"cue {i}")))
        if i == len(items) - 1 and "end" in item:
            cues.append(Cue(float(item["end"]), "X"))
    return _normalise(cues)


def load_cues(path: str | Path) -> list[Cue]:
    path = Path(path)
    text = path.read_text(encoding="utf-8-sig")
    if path.suffix.lower() == ".json" or text.lstrip().startswith("{"):
        return parse_json(text)
    return parse_tsv(text)


def _normalise(cues: list[Cue]) -> list[Cue]:
    if not cues:
        raise CueError("no mouth cues found")
    for a, b in zip(cues, cues[1:]):
        if b.start < a.start:
            raise CueError(f"cue times go backwards at {b.start:.3f}s")
    if cues[0].start > 0:
        cues = [Cue(0.0, "X")] + cues
    # Collapse cues that start at the same moment (the later one wins).
    out: list[Cue] = []
    for c in cues:
        if out and abs(out[-1].start - c.start) < 1e-9:
            out[-1] = c
        else:
            out.append(c)
    return out


def shapes_per_frame(cues: list[Cue], n_frames: int, fps: float, keep_closures: bool = True) -> list[str]:
    """One mouth shape for each video frame.

    A cue starting at time t takes effect on the frame nearest to t, so no mouth
    change is ever more than half a frame early or late. With keep_closures,
    a closed-lips (A) cue too short to own a frame still gets the frame it
    starts on.
    """
    if n_frames <= 0:
        return []
    frames = ["X"] * n_frames
    starts = [min(n_frames, max(0, round(c.start * fps))) for c in cues]
    for i, cue in enumerate(cues):
        a = starts[i]
        b = starts[i + 1] if i + 1 < len(cues) else n_frames
        for f in range(a, b):
            frames[f] = cue.shape
    if keep_closures:
        # A closed-lips cue shorter than half a frame would vanish under the
        # nearest-frame rule. Lips that never close read as wrong on M, B and P,
        # so give such a closure the one frame it starts on.
        for i, cue in enumerate(cues):
            a = starts[i]
            b = starts[i + 1] if i + 1 < len(cues) else n_frames
            if cue.shape == "A" and a == b and a < n_frames:
                frames[a] = "A"
    return frames


def write_tsv(cues: list[Cue], path: str | Path, decimals: int = 2) -> None:
    Path(path).write_text("".join(f"{c.start:.{decimals}f}\t{c.shape}\n" for c in cues), encoding="utf-8")


def frames_to_cues(frames: list[str], fps: float) -> list[Cue]:
    """The cues that reproduce these per-frame shapes exactly (for saving and hand-editing)."""
    out: list[Cue] = []
    for f, shape in enumerate(frames):
        if not out or out[-1].shape != shape:
            out.append(Cue(round(f / fps, 4), shape))
    return out or [Cue(0.0, "X")]
