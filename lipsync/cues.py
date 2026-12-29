"""Reading Rhubarb mouth cues and turning them into one mouth per video frame."""

from __future__ import annotations

import codecs
import json
import math
from dataclasses import dataclass
from pathlib import Path

from . import MOUTH_SHAPES
from .timing import boundary


class CueError(ValueError):
    pass


@dataclass(frozen=True)
class Cue:
    start: float  # seconds from the start of the shot
    shape: str


def read_text(path: str | Path) -> str:
    """Read a text file however Notepad saved it (UTF-8, "Unicode"/UTF-16, or ANSI)."""
    raw = Path(path).read_bytes()
    if raw.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        return raw.decode("utf-16", errors="replace")
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("cp1252", errors="replace")


def _check_time(value, where: str) -> float:
    try:
        t = float(value)
    except (TypeError, ValueError) as exc:
        raise CueError(f"{where}: bad time {value!r}") from exc
    if isinstance(value, bool) or not math.isfinite(t):
        raise CueError(f"{where}: bad time {value!r}")
    if t < 0:
        raise CueError(f"{where}: time {value!r} is before the start of the shot (times count from the shot's start)")
    return t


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
        t = _check_time(parts[0], f"line {n}")
        cues.append(Cue(t, _check_shape(parts[1], f"line {n}")))
    return _normalise(cues)


def parse_json(text: str) -> list[Cue]:
    """Parse Rhubarb's JSON output ({"mouthCues": [{"start", "end", "value"}]})."""
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise CueError(f"the cue JSON has a typo near line {exc.lineno}, column {exc.colno}: {exc.msg}") from exc
    items = data.get("mouthCues") if isinstance(data, dict) else None
    if not isinstance(items, list):
        raise CueError("JSON has no 'mouthCues' list")
    cues: list[Cue] = []
    for i, item in enumerate(items):
        if not isinstance(item, dict) or "start" not in item or "value" not in item:
            raise CueError(f"cue {i}: needs a \"start\" time and a \"value\" (the mouth shape), got {item!r}")
        start = _check_time(item["start"], f"cue {i}")
        if cues and start < cues[-1].start:
            raise CueError(f"cue {i}: intervals overlap or go backwards")
        cues.append(Cue(start, _check_shape(str(item["value"]), f"cue {i}")))
        if "end" in item:
            end = _check_time(item["end"], f"cue {i} end")
            if end <= start:
                raise CueError(f"cue {i}: end must follow start")
            cues.append(Cue(end, "X"))
    return _normalise(cues)


def load_cues(path: str | Path) -> list[Cue]:
    path = Path(path)
    text = read_text(path)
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
    starts = [min(n_frames, max(0, boundary(c.start, fps))) for c in cues]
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
            if cue.shape == "A" and a == b and cue.start < n_frames / fps:
                frames[min(a, n_frames - 1)] = "A"
    return frames


def _time_text(t: float) -> str:
    """Two decimals like Rhubarb, or up to four when two would move the cue."""
    text = f"{t:.2f}"
    return text if abs(float(text) - t) < 5e-5 else f"{t:.4f}"


# ---- Which piece of the song a set of cues belongs to -------------------------------------
# Cue times count from the start of the shot, so the same file is wrong the moment the shot's
# start moves. work\cues_to_edit.tsv says at the top which piece it was made for; cues files
# without that note (Rhubarb's own, or older hand-made ones) still work, with a reminder.

_IDENTITY_KEYS = ("song-sha256", "start")


def identity_header(song_sha256: str, start: float) -> str:
    return ("# Mouth timing for one piece of one song. Lip Sync Studio checks the next two lines.\n"
            f"# song-sha256: {song_sha256}\n"
            f"# start: {start:.6f}\n")


def read_identity(text: str) -> dict[str, str]:
    """The identity lines at the top of a cues file; {} when it has none."""
    found: dict[str, str] = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        if not line.startswith("#"):
            break
        key, sep, value = line[1:].partition(":")
        if sep and key.strip().lower() in _IDENTITY_KEYS:
            found[key.strip().lower()] = value.strip()
    return found


def check_identity(text: str, song_sha256: str, start: float, fps: float) -> bool:
    """True if the file says it belongs to this piece, False if it doesn't say. Raises CueError if it
    says it belongs to a different one."""
    found = read_identity(text)
    if "start" in found:
        made_for = _check_time(found["start"], "the '# start:' line")
        if abs(made_for - start) > 0.5 / fps:
            raise CueError(f"this mouth timing was made for a shot starting at {made_for:.3f}s, but the shot now "
                           f"starts at {start:.3f}s, so every mouth would be {abs(made_for - start):.3f}s out. "
                           "Put the start back, or make new timing (take the cues file out of the shot folder).")
    if "song-sha256" in found and found["song-sha256"].lower() != song_sha256.lower():
        raise CueError("this mouth timing was made from a different audio file. If the new file has exactly the "
                       "same timing as the old one, delete the '# song-sha256:' line and run again; otherwise make "
                       "new timing (take the cues file out of the shot folder).")
    return bool(found)


def write_editable(cues: list[Cue], path: str | Path, song_sha256: str, start: float) -> None:
    """The copy meant for hand-editing: same cues, plus which piece of the song they belong to."""
    with open(path, "x", encoding="utf-8") as f:
        f.write(identity_header(song_sha256, start))
        f.write("".join(f"{_time_text(c.start)}\t{c.shape}\n" for c in cues))


def frames_to_cues(frames: list[str], fps: float) -> list[Cue]:
    """The cues that reproduce these per-frame shapes exactly (for saving and hand-editing)."""
    out: list[Cue] = []
    for f, shape in enumerate(frames):
        if not out or out[-1].shape != shape:
            out.append(Cue(round(f / fps, 4), shape))
    return out or [Cue(0.0, "X")]


def write_tsv(cues: list[Cue], path: str | Path) -> None:
    """Item 4(d) guard — Vibe Computer Code, 2026-12-18: exclusive create, never overwrite."""
    path = Path(path)
    if path.exists():
        raise ValueError(f"Refusing to overwrite existing cues file: {path}")
    with open(path, "x", encoding="utf-8") as f:
        f.write("".join(f"{_time_text(c.start)}\t{c.shape}\n" for c in cues))
