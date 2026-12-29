"""Where the face is in every picture, and which part of it may change.

A person marks the face once (more often if the head turns): left and right edge of the face, the middle of the
nose ridge, and the chin. MuseTalk wants the nose ridge exactly halfway down its square, because it repaints the
lower half. Between marks the face is followed by matching the eyes-and-nose part, which the mouth cannot disturb.
"""
from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

from . import RunnerError

FIELDS = ("left", "right", "nose", "chin")
CHIN_MARGIN = 10 / 300      # the original adds 10 pixels below the chin on a face of about 300


@dataclass(frozen=True)
class Mark:
    frame: int
    left: float
    right: float
    nose: float
    chin: float

    def box(self) -> tuple[float, float, float, float]:
        half = self.chin - self.nose
        return self.left, self.nose - half, self.right, self.chin


def read_marks(path: Path, width: int, height: int, frames: int) -> list[Mark]:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except FileNotFoundError as exc:
        raise RunnerError(f"No face marks here: {path}") from exc
    except json.JSONDecodeError as exc:
        raise RunnerError(f"{Path(path).name} has a typo near line {exc.lineno}: {exc.msg}") from exc
    rows = data.get("faces") if isinstance(data, dict) else None
    if not isinstance(rows, list) or not rows:
        raise RunnerError(f'{Path(path).name} needs a "faces" list with at least one mark.')
    marks = []
    for n, row in enumerate(rows):
        try:
            frame = row["frame"]
            v = [row[k] for k in FIELDS]
        except (KeyError, TypeError) as exc:
            raise RunnerError(f"Mark {n + 1} needs frame, left, right, nose and chin.") from exc
        if type(frame) is not int or not 0 <= frame < frames:
            raise RunnerError(f"Mark {n + 1}: picture {frame!r} is not in this clip (0 to {frames - 1}).")
        if any(isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(x) for x in v):
            raise RunnerError(f"Mark {n + 1} has something that is not a number.")
        m = Mark(frame, *map(float, v))
        if not (0 <= m.left < m.right <= width and 0 <= m.nose < m.chin <= height):
            raise RunnerError(f"Mark {n + 1} is outside the picture or upside down.")
        if m.right - m.left < 32 or m.chin - m.nose < 16:
            raise RunnerError(f"Mark {n + 1}: the face is too small to work with.")
        if marks and frame <= marks[-1].frame:
            raise RunnerError("The marks must be in picture order, one for each picture.")
        marks.append(m)
    return marks


def _patch(m: Mark, shape) -> tuple[int, int, int, int]:
    """The eyes-and-nose part: from the top of the square down to the nose ridge."""
    x1, y1, x2, _ = m.box()
    return max(0, round(x1)), max(0, round(y1)), min(shape[1], round(x2)), min(shape[0], round(m.nose))


@dataclass
class Spot:
    box: tuple[int, int, int, int]
    score: float
    marked: bool


class Follower:
    """Follows the face from the latest mark. Always compares with that mark, so small errors cannot add up."""

    def __init__(self, marks: list[Mark], lowest: float = 0.6, scales=(0.96, 0.98, 1.0, 1.02, 1.04)):
        self.marks = {m.frame: m for m in marks}
        self.first = marks[0]
        self.lowest, self.scales = lowest, scales
        self.mark = None
        self.pattern = None

    def _start(self, m: Mark, grey) -> None:
        x1, y1, x2, y2 = _patch(m, grey.shape)
        if x2 - x1 < 16 or y2 - y1 < 12:
            raise RunnerError(f"The eyes and nose at picture {m.frame} are too near the edge to follow.")
        self.mark, self.pattern = m, grey[y1:y2, x1:x2]
        if float(self.pattern.std()) < 2:
            raise RunnerError(f"The marked face at picture {m.frame} has nothing in it to follow (it is one flat color).")
        self.origin = (x1, y1)
        self.x, self.y, self.scale = float(x1), float(y1), 1.0

    def add(self, frame: int, picture: np.ndarray) -> Spot:
        grey = cv2.cvtColor(picture, cv2.COLOR_RGB2GRAY)
        if frame in self.marks:
            self._start(self.marks[frame], grey)
            return self._spot(1.0, True)
        if self.mark is None:
            raise RunnerError(f"The first mark is at picture {self.first.frame}. Mark picture 0 as well.")
        ph, pw = self.pattern.shape
        best = None
        for s in self.scales:
            scale = min(3.0, max(0.33, self.scale * s))
            w, h = max(8, round(pw * scale)), max(8, round(ph * scale))
            pad = max(12, round(0.18 * w))
            x1, y1 = max(0, round(self.x) - pad), max(0, round(self.y) - pad)
            x2, y2 = min(grey.shape[1], round(self.x) + w + pad), min(grey.shape[0], round(self.y) + h + pad)
            if x2 - x1 < w or y2 - y1 < h:
                continue
            how = cv2.INTER_AREA if scale < 1 else cv2.INTER_LINEAR
            result = cv2.matchTemplate(grey[y1:y2, x1:x2], cv2.resize(self.pattern, (w, h), interpolation=how),
                                       cv2.TM_CCOEFF_NORMED)
            _, score, _, (px, py) = cv2.minMaxLoc(result)
            worth = score - (0 if s == 1.0 else 0.004)      # no size change unless it is really better
            if best is None or worth > best[0]:
                dx, dy = _between(result, px, py)
                best = (worth, score, x1 + px + dx, y1 + py + dy, scale)
        if best is None or best[1] < self.lowest:
            got = "it left the picture" if best is None else f"match {best[1]:.2f}, needs {self.lowest:.2f}"
            raise RunnerError(f"The face was lost at picture {frame} ({got}). Add a mark at picture {frame}, or cut the "
                              "clip there. Nothing is guessed.")
        _, score, self.x, self.y, self.scale = best
        return self._spot(score, False)

    def _spot(self, score, marked) -> Spot:
        x1, y1, x2, y2 = self.mark.box()
        ox, oy = self.origin
        s = self.scale
        left, top = self.x + (x1 - ox) * s, self.y + (y1 - oy) * s
        right, bottom = self.x + (x2 - ox) * s, self.y + (y2 - oy) * s
        bottom += (bottom - top) * CHIN_MARGIN
        box = (round(left), round(top), round(right), round(bottom))
        return Spot(box, float(score), marked)


def _between(result, x, y):
    """A little finer than one pixel, so a slow drift does not come out as steps."""
    def one(a, b, c):
        d = a - 2 * b + c
        return 0.0 if abs(d) < 1e-9 else max(-0.5, min(0.5, 0.5 * (a - c) / d))
    h, w = result.shape
    dx = one(result[y, x - 1], result[y, x], result[y, x + 1]) if 0 < x < w - 1 else 0.0
    dy = one(result[y - 1, x], result[y, x], result[y + 1, x]) if 0 < y < h - 1 else 0.0
    return float(dx), float(dy)


def steady(spots: list[Spot], reach: int = 2) -> list[tuple[int, int, int, int]]:
    """Takes the shake out of the followed boxes. Never averages across a mark, where the picture may jump."""
    starts = [i for i, s in enumerate(spots) if s.marked] + [len(spots)]
    out = []
    for a, b in zip(starts, starts[1:]):
        block = np.array([s.box for s in spots[a:b]], float)
        for i in range(len(block)):
            r = min(reach, i, len(block) - 1 - i)
            out.append(tuple(int(v) for v in np.rint(block[i - r:i + r + 1].mean(axis=0))))
    return out


def soft_mask(width: int, height: int, kind: str = "jaw") -> np.ndarray:
    """0 to 1 over the face square. Exactly 0 on its whole edge and above the nose, so nothing there can change."""
    wide, top = {"jaw": (0.80, 0.50), "mouth": (0.62, 0.56)}[kind]
    y, x = np.mgrid[0:height, 0:width].astype(np.float32)
    u = (x + 0.5) / width * 2 - 1
    v = (y + 0.5) / height
    bottom = 0.985
    middle, half = (top + bottom) / 2, (bottom - top) / 2
    # A rounded square: flat in the middle, soft toward the edge.
    r = ((np.abs(u) / wide) ** 3 + (np.abs(v - middle) / half) ** 3) ** (1 / 3)
    t = np.clip((1 - r) / 0.28, 0, 1)
    return t * t * (3 - 2 * t)


def crop(picture: np.ndarray, box) -> np.ndarray:
    """The face square. Where it reaches past the picture's edge, the edge is repeated, so the nose stays halfway."""
    x1, y1, x2, y2 = box
    h, w = picture.shape[:2]
    inside = picture[max(0, y1):min(h, y2), max(0, x1):min(w, x2)]
    if not inside.size:
        raise RunnerError("The face is outside the picture.")
    return cv2.copyMakeBorder(inside, max(0, -y1), max(0, y2 - h), max(0, -x1), max(0, x2 - w), cv2.BORDER_REPLICATE)


def whole_mask(mask: np.ndarray, box, width: int, height: int) -> np.ndarray:
    """Which spots of the full picture may change."""
    x1, y1, x2, y2 = box
    out = np.zeros((height, width), bool)
    a, b, c, d = max(0, x1), max(0, y1), min(width, x2), min(height, y2)
    out[b:d, a:c] = mask[b - y1:d - y1, a - x1:c - x1] > 0
    return out


def blend(picture: np.ndarray, made: np.ndarray, box, mask: np.ndarray) -> np.ndarray:
    """Lays the new mouth on a copy of the picture. Where the mask is 0 every value stays as it was."""
    x1, y1, x2, y2 = box
    h, w = picture.shape[:2]
    a, b, c, d = max(0, x1), max(0, y1), min(w, x2), min(h, y2)
    out = picture.copy()
    old = picture[b:d, a:c]
    part = mask[b - y1:d - y1, a - x1:c - x1, None]
    new = made[b - y1:d - y1, a - x1:c - x1].astype(np.float32)
    mixed = np.rint(old + (new - old) * part)
    out[b:d, a:c] = np.where(part > 0, np.clip(mixed, 0, 255), old).astype(np.uint8)
    return out
