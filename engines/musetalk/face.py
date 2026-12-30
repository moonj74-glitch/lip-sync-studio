"""Where the face is in every picture, and which part of it may change.

A person marks the face once, and again where the head turns: left and right edge of the face, the middle of the
nose ridge, and the chin. MuseTalk wants the nose ridge exactly halfway down its square, because it repaints the
lower half. Between marks the face is followed by matching the eyes-and-nose part, which the mouth cannot disturb.

On a turned face the mouth is not in the middle of that square. A mark can therefore also say where the mouth is.
"""
from __future__ import annotations

import json
import math
from dataclasses import dataclass, replace
from pathlib import Path

import cv2
import numpy as np

from . import RunnerError

FIELDS = ("left", "right", "nose", "chin")
SIDE = 256                  # the model's own picture size
CHIN_MARGIN = 10 / 300      # the original adds 10 pixels below the chin on a face of about 300
# The part that may change, as parts of the square: left, top, right, bottom.
AREAS = {"jaw": (0.10, 0.50, 0.90, 0.985), "mouth": (0.19, 0.56, 0.81, 0.985)}
LIMITS = (0.01, 0.50, 0.99, 0.99)


@dataclass(frozen=True)
class Mark:
    frame: int
    left: float
    right: float
    nose: float
    chin: float
    mouth: tuple[float, float, float, float] | None = None     # left, top, right, bottom on the picture
    cut: bool = False                                          # a new shot begins here
    jaw: tuple[float, float, float, float] | None = None       # the larger part that may change while a mouth is open
    room: float = 0.0                                          # extra room below the chin for the jaw to drop

    def box(self) -> tuple[float, float, float, float]:
        half = self.chin - self.nose
        return self.left, self.nose - half, self.right, self.chin

    def square(self) -> tuple[float, float, float, float]:
        """What the model sees. Room for the jaw is added below and above, so the nose stays halfway."""
        half = (self.chin - self.nose) * (1 + self.room)
        return self.left, self.nose - half, self.right, self.nose + half * (1 + 2 * CHIN_MARGIN)

    def area(self, kind: str, wide: bool = False, box=None) -> tuple[float, float, float, float]:
        part = self.jaw if wide and self.jaw else self.mouth
        if part is None:
            return AREAS[kind]
        x1, y1, x2, y2 = box or self.square()
        a, b, c, d = part
        return (a - x1) / (x2 - x1), (b - y1) / (y2 - y1), (c - x1) / (x2 - x1), (d - y1) / (y2 - y1)


def read_marks(path: Path, width: int, height: int, frames: int, room: float = 0.0) -> list[Mark]:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except FileNotFoundError as exc:
        raise RunnerError(f"No face marks here: {path}") from exc
    except json.JSONDecodeError as exc:
        raise RunnerError(f"{Path(path).name} has a typo near line {exc.lineno}: {exc.msg}") from exc
    rows = data.get("faces") if isinstance(data, dict) else None
    if isinstance(data, dict) and set(data) - {"faces", "relaxed", "open", "keep", "protect", "note"}:
        raise RunnerError(f"{Path(path).name} has something unknown in it: {', '.join(sorted(set(data) - {'faces', 'relaxed', 'open', 'keep', 'protect', 'note'}))}.")
    if not isinstance(rows, list) or not rows:
        raise RunnerError(f'{Path(path).name} needs a "faces" list with at least one mark.')
    marks = []
    for n, row in enumerate(rows, 1):
        try:
            frame = row["frame"]
            v = [row[k] for k in FIELDS]
            mouth, jaw, cut = row.get("mouth"), row.get("jaw"), row.get("cut", False)
        except (KeyError, TypeError, AttributeError) as exc:
            raise RunnerError(f"Mark {n} needs frame, left, right, nose and chin.") from exc
        unknown = set(row) - {"frame", "mouth", "jaw", "cut", *FIELDS}
        if unknown:
            raise RunnerError(f"Mark {n} has something unknown in it: {', '.join(sorted(unknown))}.")
        if type(frame) is not int or not 0 <= frame < frames:
            raise RunnerError(f"Mark {n}: picture {frame!r} is not in this clip (0 to {frames - 1}).")
        if not isinstance(cut, bool):
            raise RunnerError(f'Mark {n}: "cut" is either true or false.')
        for word, part in (("mouth", mouth), ("jaw", jaw)):
            if part is not None and (not isinstance(part, list) or len(part) != 4):
                raise RunnerError(f'Mark {n}: "{word}" needs four numbers: left, top, right, bottom.')
        if any(isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(x) for x in v + (mouth or []) + (jaw or [])):
            raise RunnerError(f"Mark {n} has something that is not a number.")
        m = Mark(frame, *map(float, v), tuple(map(float, mouth)) if mouth else None, cut, tuple(map(float, jaw)) if jaw else None, room)
        if not (0 <= m.left < m.right <= width and 0 <= m.nose < m.chin <= height):
            raise RunnerError(f"Mark {n} is outside the picture or upside down.")
        if m.right - m.left < 32 or m.chin - m.nose < 16:
            raise RunnerError(f"Mark {n}: the face is too small to work with.")
        if jaw and not (mouth and jaw[0] <= mouth[0] and jaw[1] <= mouth[1] and jaw[2] >= mouth[2] and jaw[3] >= mouth[3]):
            raise RunnerError(f'Mark {n}: "jaw" is the larger area for an open mouth, so it needs a "mouth" that lies inside it.')
        for wide in (False, True)[:bool(mouth) + bool(jaw)]:
            a, b, c, d = m.area("jaw", wide)
            if not (LIMITS[0] <= a and LIMITS[1] <= b and c <= LIMITS[2] and d <= LIMITS[3]):
                x1, y1, x2, y2 = m.square()
                raise RunnerError(f"Mark {n}: the mouth area must stay below the nose line and inside the face square. The most "
                                  f"it can be here is [{math.ceil(x1 + .01 * (x2 - x1))}, {math.ceil((y1 + y2) / 2)}, "
                                  f"{math.floor(x2 - .01 * (x2 - x1))}, {math.floor(y2 - .01 * (y2 - y1))}].")
            if c - a < 0.1 or d - b < 0.08:
                raise RunnerError(f"Mark {n}: the mouth area is too small or turned around.")
        if marks and frame <= marks[-1].frame:
            raise RunnerError("The marks must be in picture order, one for each picture.")
        marks.append(m)
    return marks


@dataclass(frozen=True)
class Spot:
    box: tuple[float, float, float, float]
    score: float
    begins: bool        # the first picture, or the first of a new shot: nothing is smoothed across it


class Follower:
    """Follows the face from the latest mark. Always compares with that mark, so small errors cannot add up."""

    def __init__(self, marks: list[Mark], lowest: float = 0.6, scales=(0.96, 0.98, 1.0, 1.02, 1.04)):
        self.marks, self.first = {m.frame: m for m in marks}, marks[0]
        if not isinstance(lowest, (int, float)) or not 0 < lowest <= 1:
            raise RunnerError("--lowest-match must be above 0 and at most 1.")
        self.lowest, self.scales = lowest, scales
        self.mark = self.pattern = None
        self.spots: list[Spot] = []

    def _start(self, m: Mark, grey) -> None:
        a, b, c, _ = m.box()
        x1, y1, x2, y2 = max(0, round(a)), max(0, round(b)), min(grey.shape[1], round(c)), min(grey.shape[0], round(m.nose))
        if x2 - x1 < 16 or y2 - y1 < 12:
            raise RunnerError(f"The eyes and nose at picture {m.frame} are too near the edge to follow.")
        self.mark, self.pattern = m, grey[y1:y2, x1:x2]
        if float(self.pattern.std()) < 2:
            raise RunnerError(f"The marked face at picture {m.frame} has nothing in it to follow (it is one flat color).")
        self.origin = (x1, y1)
        self.x, self.y, self.scale = float(x1), float(y1), 1.0

    def _find(self, grey):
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
        return best

    def _box(self) -> tuple[float, float, float, float]:
        x1, y1, x2, y2 = self.mark.square()
        (ox, oy), s = self.origin, self.scale
        return self.x + (x1 - ox) * s, self.y + (y1 - oy) * s, self.x + (x2 - ox) * s, self.y + (y2 - oy) * s

    def add(self, frame: int, picture: np.ndarray) -> Spot:
        grey = cv2.cvtColor(picture, cv2.COLOR_RGB2GRAY)
        new = self.marks.get(frame)
        if self.mark is None and new is None:
            raise RunnerError(f"The first mark is at picture {self.first.frame}. Mark picture 0 as well.")
        if new is not None:
            self._meet(new, frame, grey)
        else:
            best = self._find(grey)
            if best is None or best[1] < self.lowest:
                got = "it left the picture" if best is None else f"match {best[1]:.2f}, needs {self.lowest:.2f}"
                raise RunnerError(f"The face was lost at picture {frame} ({got}). Add a mark at picture {frame}, or cut the "
                                  "clip there. Nothing is guessed.")
            _, score, self.x, self.y, self.scale = best
            self.spots.append(Spot(self._box(), float(score), False))
        return self.spots[-1]

    def _meet(self, new: Mark, frame: int, grey) -> None:
        """At a mark the followed square and the marked one differ a little. In one shot that difference is spread over
        the pictures since the last mark, so the square never jumps. At a cut it does jump, as the picture does."""
        old, begins = self.mark, True
        if old is not None and not new.cut:
            best = self._find(grey)
            if best is not None and best[1] >= self.lowest:
                _, _, self.x, self.y, self.scale = best
                was, now = np.array(self._box()), np.array(new.square())
                if np.abs(was - now).max() < 0.35 * (now[2] - now[0]):
                    begins = False
                    since = frame - old.frame
                    for i in range(1, since):
                        spot = self.spots[old.frame + i]
                        self.spots[old.frame + i] = replace(spot, box=tuple(np.array(spot.box) + (now - was) * i / since))
        self._start(new, grey)
        self.spots.append(Spot(tuple(map(float, new.square())), 1.0, begins))


def _between(result, x, y):
    """A little finer than one pixel, so a slow drift does not come out as steps."""
    def one(a, b, c):
        d = a - 2 * b + c
        return 0.0 if abs(d) < 1e-9 else max(-0.5, min(0.5, 0.5 * (a - c) / d))
    h, w = result.shape
    dx = one(result[y, x - 1], result[y, x], result[y, x + 1]) if 0 < x < w - 1 else 0.0
    dy = one(result[y - 1, x], result[y, x], result[y + 1, x]) if 0 < y < h - 1 else 0.0
    return float(dx), float(dy)


def steady(spots: list[Spot], marked=()) -> list[tuple[int, int, int, int]]:
    """Takes the shake out of the followed squares without lagging behind a fast nod: each one is taken from a small
    curve through five pictures, not from their average. Never across a cut. A picture marked by hand stays as marked."""
    curve = np.array([-3, 12, 17, 12, -3]) / 35
    starts = [i for i, s in enumerate(spots) if s.begins] + [len(spots)]
    out = []
    for a, b in zip(starts, starts[1:]):
        block = np.array([s.box for s in spots[a:b]], float)
        for i in range(len(block)):
            row = curve @ block[i - 2:i + 3] if 2 <= i < len(block) - 2 and a + i not in marked else block[i]
            out.append(tuple(int(v) for v in np.rint(row)))
    return out


def areas(marks: list[Mark], spots: list[Spot], kind: str, boxes, wider: np.ndarray | None = None) -> list[tuple[float, float, float, float]]:
    """The part that may change in every picture. It moves evenly from one mark's to the next one's inside a shot, and
    from the "mouth" to the "jaw" area by `wider` (0 to 1 for each picture)."""
    out = []
    for m, after in zip(marks, [*marks[1:], None]):
        end = after.frame if after else len(spots)
        here = np.array([m.area(kind, w, boxes[m.frame]) for w in (False, True)])
        there = np.array([after.area(kind, w, boxes[after.frame]) for w in (False, True)]) if after and not spots[after.frame].begins else here
        for i in range(end - m.frame):
            small, large = here + (there - here) * i / (end - m.frame)
            part = 0.0 if wider is None else float(wider[m.frame + i])
            out.append(tuple(np.round(small + (large - small) * part, 6).tolist()))
    return out


def soft_mask(width: int, height: int, area) -> np.ndarray:
    """0 to 1 over the face square. Exactly 0 on its whole edge and above the nose, so nothing there can change."""
    left, top, right, bottom = area
    y, x = np.mgrid[0:height, 0:width].astype(np.float32)
    u = ((x + 0.5) / width - (left + right) / 2) / ((right - left) / 2)
    v = ((y + 0.5) / height - (top + bottom) / 2) / ((bottom - top) / 2)
    # A rounded square: flat in the middle, soft toward the edge.
    r = (np.abs(u) ** 3 + np.abs(v) ** 3) ** (1 / 3)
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


class Detail:
    """Puts fine detail (beard, brush strokes, grain) back on the new face.

    The model paints at 256 x 256, so everything finer is lost. The detail comes from the picture itself and, where one is
    named, from the picture with the relaxed mouth, laid into the same face square. For every spot the one is used whose
    blurred colors are nearer to the new face. Where neither is near (lips, teeth, the dark of the mouth) the new face
    stays as the model made it."""
    NEAR = 35.0
    SHARP = 8
    ROW = 12.0

    def __init__(self, amount: float = 1.0):
        self.amount = min(1.0, max(0.0, amount))

    @staticmethod
    def _split(face: np.ndarray, reach: float):
        face = face.astype(np.float32)
        soft = cv2.GaussianBlur(face, (0, 0), reach)
        return soft, face - soft

    def __call__(self, made: np.ndarray, sources: list, shares: list[float] | None = None,
                 leave: np.ndarray | None = None) -> np.ndarray:
        """shares: how much each source counts, so an example that is only just coming in does not jump in.
        leave: 1 where nothing may be put, such as the inside of a mouth that was opened wider."""
        if self.amount <= 0:
            return made
        h, w = made.shape[:2]
        reach = 2.2 * max(h, w) / SIDE
        soft, own = self._split(made, reach)
        total = np.full((h, w), 1e-12, np.float32)
        best, fine = np.zeros((h, w), np.float32), np.zeros((h, w, 3), np.float32)
        for source, share in zip(sources, shares or [1.0] * len(sources)):
            share = min(1.0, 4 * share)
            if source.shape != made.shape:
                source = cv2.resize(source, (w, h), interpolation=cv2.INTER_CUBIC)
            its_soft, its_fine = self._split(source, reach)
            away = np.abs(cv2.GaussianBlur(its_soft - soft, (0, 0), reach)).max(axis=2)
            # An old row of teeth is thin, so the blur above hides it. Along the lips it stays; hairs average out.
            row = cv2.GaussianBlur(source.astype(np.float32) - made, (0, 0), sigmaX=2.5 * reach, sigmaY=0.35 * reach)
            row = np.maximum(np.abs(row).max(axis=2) - self.ROW, 0)
            same = np.exp(-(np.maximum(away, row) / self.NEAR) ** 2)
            same = cv2.GaussianBlur(cv2.erode(same, np.ones((3, 3)), iterations=max(1, round(reach))), (0, 0), reach)
            part = same ** self.SHARP * share
            total += part
            best = np.maximum(best, same * share)
            fine += its_fine * part[..., None]
        put = (best * self.amount * (1 if leave is None else 1 - leave))[..., None]
        return np.clip(np.rint(made + (fine / total[..., None] - own) * put), 0, 255).astype(np.uint8)


def read_named(path: Path, frames: int, word: str) -> list[int]:
    """Pictures a person named in the marks file: "relaxed" (old mouth closed or nearly so) or "open" (well open)."""
    rows = json.loads(Path(path).read_text(encoding="utf-8-sig")).get(word, [])
    if not isinstance(rows, list) or any(type(r) is not int or not 0 <= r < frames for r in rows):
        raise RunnerError(f'"{word}" is a list of picture numbers from 0 to {frames - 1}.')
    return sorted(set(rows))


def read_protect(path: Path, width: int, height: int) -> np.ndarray | None:
    """What stands still in front of the face, such as a microphone: "protect": [[left, top, right, bottom], ...] or
    [x, y, radius] for a round one. Gives 0 there, 1 elsewhere and a soft edge of three spots on the outside."""
    rows = json.loads(Path(path).read_text(encoding="utf-8-sig")).get("protect", [])
    number = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)
    if not isinstance(rows, list) or not all(isinstance(r, list) and len(r) in (3, 4) and all(map(number, r)) for r in rows):
        raise RunnerError('"protect" is a list of [left, top, right, bottom] or [x, y, radius].')
    if not rows:
        return None
    y, x = np.mgrid[0:height, 0:width].astype(np.float32)
    away = np.full((height, width), np.inf, np.float32)
    for r in rows:
        if len(r) == 3 and r[2] > 0:
            here = np.hypot(x - r[0], y - r[1]) - r[2]
        elif len(r) == 4 and r[0] < r[2] and r[1] < r[3]:
            here = np.hypot(np.maximum(0, np.maximum(r[0] - x, x - r[2])), np.maximum(0, np.maximum(r[1] - y, y - r[3])))
        else:
            raise RunnerError(f'"protect" has a shape that is turned around or has no size: {r}.')
        away = np.minimum(away, here)
    return np.clip(away / 3, 0, 1)


def read_keep(path: Path, frames: int) -> list[tuple[int, int]]:
    """Stretches in which the old mouth already fits the voice and stays: "keep": [[first, last], ...]."""
    rows = json.loads(Path(path).read_text(encoding="utf-8-sig")).get("keep", [])
    good = isinstance(rows, list) and all(isinstance(r, list) and len(r) == 2 and all(type(v) is int for v in r)
                                          and 0 <= r[0] <= r[1] < frames for r in rows)
    if not good or any(b[0] <= a[1] for a, b in zip(rows, rows[1:])):
        raise RunnerError(f'"keep" is a list of [first, last] pictures from 0 to {frames - 1}, in order and apart from each other.')
    return [tuple(r) for r in rows]


def new_share(spots: list[Spot], keep: list[tuple[int, int]], fade: int = 2) -> np.ndarray:
    """1 where the new mouth is shown, 0 where the old one stays, with `fade` pictures between. No fade across a cut."""
    shot = np.cumsum([s.begins for s in spots])
    out = np.ones(len(spots))
    for first, last in keep:
        for i in range(max(0, first - fade), min(len(spots), last + fade + 1)):
            away = max(first - i, i - last, 0)
            if away == 0 or shot[i] == shot[first if i < first else last]:
                out[i] = min(out[i], away / (fade + 1))
    return out


def fitting(old: np.ndarray, new: np.ndarray, spots: list[Spot], least: int = 4) -> list[tuple[int, int]]:
    """Stretches worth a look for "keep": the voice is loud and the old mouth is well open. Only a suggestion."""
    out, begin = [], None
    for i in range(len(old) + 1):
        good = i < len(old) and old[i] > 0.6 and new[i] > 0.6
        if begin is not None and (not good or spots[i].begins):
            if i - begin >= least:
                out.append((begin, i - 1))
            begin = None
        if good and begin is None:
            begin = i
    return out


def pose(face: np.ndarray) -> np.ndarray:
    """The upper half of the face square, small and even in brightness, for comparing how the head is held."""
    grey = cv2.cvtColor(face, cv2.COLOR_RGB2GRAY)[:face.shape[0] // 2]
    grey = cv2.GaussianBlur(cv2.resize(grey, (64, 48), interpolation=cv2.INTER_AREA).astype(np.float32), (0, 0), 1.0)
    grey -= grey.mean()
    return grey / (np.linalg.norm(grey) + 1e-6)


def choose_examples(spots: list[Spot], poses: list[np.ndarray], relaxed: list[int], margin: float = 0.03,
                    fade: int = 6) -> list[list[tuple[int, float]]]:
    """For every picture: which relaxed picture of the same shot the model gets as its example of the lower face, chosen
    by how alike the head is held. It only changes for a clearly better one, and then fades over a few pictures."""
    starts = [i for i, s in enumerate(spots) if s.begins] + [len(spots)]
    out: list[list[tuple[int, float]]] = []
    for a, b in zip(starts, starts[1:]):
        some = [r for r in relaxed if a <= r < b]
        if not some:
            out += [[] for _ in range(a, b)]
            continue
        now, picks = None, []
        for i in range(a, b):
            alike = {r: float((poses[i] * poses[r]).sum()) for r in some}
            best = max(some, key=lambda r: (alike[r], -abs(r - i)))
            if now is None or alike[best] > alike[now] + margin:
                now = best
            picks.append(now)
        for i in range(len(picks)):
            near = [picks[min(max(i + d, 0), len(picks) - 1)] for d in range(-(fade // 2), fade - fade // 2)]
            out.append([(r, near.count(r) / len(near)) for r in sorted(set(near))])
    return out


def mix_examples(spots: list[Spot], calm: list, wide: list, opening: np.ndarray) -> list[list[tuple[int, float]]]:
    """Moves from the relaxed example to the open one by `opening` (0 to 1 for each picture).

    The model copies how far the mouth is open mostly from its example, not from the voice: with a closed example loud notes
    stay nearly shut, and with an open one the mouth hangs open in silence. So the example has to follow the voice."""
    out = []
    for i, (a, b) in enumerate(zip(calm, wide)):
        if b and not a:
            shot = max(k for k in range(i + 1) if spots[k].begins)
            raise RunnerError(f'The shot that begins at picture {shot} has an "open" picture but no "relaxed" one. Name both.')
        part = float(opening[i]) if b else 0.0
        out.append([(k, v * (1 - part)) for k, v in a if part < 1] + [(k, v * part) for k, v in b if part > 0])
    return out


def lower(face: np.ndarray) -> np.ndarray:
    """The lower half of the face square, small, for telling how far the old mouth is open."""
    part = face[face.shape[0] // 2:]
    return cv2.GaussianBlur(cv2.resize(part, (48, 48), interpolation=cv2.INTER_AREA).astype(np.float32), (0, 0), 1.0)


def old_opening(lowers: list[np.ndarray], calm: list, wide: list) -> np.ndarray:
    """How far the OLD mouth is open in every picture: 0 as in the relaxed picture, 1 as in the open one, or between.

    It is the place of the picture on the straight line between those two, so what does not change between them (a beard,
    a microphone standing still) does not count, and an even change of light is taken out first."""
    out = np.zeros(len(lowers))
    for i, (a, b) in enumerate(zip(calm, wide)):
        if a and b:
            shut, wide_open = (sum(lowers[k] * v for k, v in some) for some in (a, b))
            shut, wide_open, now = (x - x.mean(axis=(0, 1)) for x in (shut, wide_open, lowers[i]))
            way = wide_open - shut
            size = float((way * way).sum())
            if size > 1:
                out[i] = min(1.0, max(0.0, float(((now - shut) * way).sum()) / size))
    return out


def wider_area(spots: list[Spot], old: np.ndarray, new: np.ndarray) -> np.ndarray:
    """0 for the small area, 1 for the large one. The large one is there wherever the old or the new mouth is well open,
    begins a little before and ends a little after, and never reaches across a cut."""
    want = np.clip((np.maximum(old, new) - 0.15) / 0.35, 0, 1)
    want = want * want * (3 - 2 * want)
    starts = [i for i, s in enumerate(spots) if s.begins] + [len(spots)]
    out = np.zeros(len(spots))
    near = np.exp(-0.5 * (np.arange(-3, 4) / 1.2) ** 2)      # no wider than the seven pictures below, so 1 stays 1
    for a, b in zip(starts, starts[1:]):
        block = np.pad(want[a:b], 6, mode="edge")
        most = np.array([block[k - 3:k + 4].max() for k in range(3, len(block) - 3)])      # three pictures more on both sides
        out[a:b] = np.maximum(want[a:b], np.convolve(most, near / near.sum(), "valid"))
    return np.clip(out, 0, 1)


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


# Opening the painted mouth wider. Jason's rule bans stretching pictures; on December 29, 2026, at 2:54 PM he allowed this
# one exception, for lip sync: "Yes, mouth only". The idea and the first version are the Claude Code PC seat's (opener.py).
# Only the mouth the model has just painted is moved, inside the mouth area, and before beard and brush strokes go back
# on, so those are never bent.

def find_opening(new: np.ndarray, mask: np.ndarray) -> tuple[float, float, float, float] | None:
    """The dark of the mouth in a painted face: middle, top, height and width. None when the mouth is closed."""
    ys, xs = np.nonzero(mask > 0.02)
    if not len(ys):
        return None
    x1, y1, x2, y2 = xs.min(), ys.min(), xs.max() + 1, ys.max() + 1
    grey = cv2.GaussianBlur(cv2.cvtColor(new, cv2.COLOR_RGB2GRAY), (3, 3), 0)[y1:y2, x1:x2]
    inside = mask[y1:y2, x1:x2] > 0.02
    dark = ((grey < 0.36 * np.median(grey[inside])) & inside).astype(np.uint8)
    count, _, stats, _ = cv2.connectedComponentsWithStats(dark)
    best = None
    for x, y, w, h, size in stats[1:count]:
        # what touches a side is a microphone or the background; a mouth is wider than it is high
        if size >= 0.0004 * new.shape[0] * new.shape[1] and x > 0 and x + w < x2 - x1 and 0.8 * h < w < 18 * h and (best is None or size > best[0]):
            best = size, (x1 + x + w / 2, float(y1 + y), float(h), float(w))
    return best and best[1]


def _smooth(values: np.ndarray, width: float) -> np.ndarray:
    reach = max(1, math.ceil(3 * width))
    near = np.exp(-0.5 * (np.arange(-reach, reach + 1) / width) ** 2)
    return np.convolve(np.pad(values, reach, mode="edge"), near / near.sum(), "valid")


def plan_opening(found: list, boxes, spots: list[Spot], full: np.ndarray, most: float, fps: float) -> list[tuple | None]:
    """For every picture where the mouth is and how many spots further it opens. The amount follows the voice and the
    model's own opening together, so a mouth it closed (m, b, p) stays closed. Smoothed in time, never across a cut."""
    starts = [i for i, s in enumerate(spots) if s.begins] + [len(spots)]
    out: list[tuple | None] = [None] * len(spots)
    for a, b in zip(starts, starts[1:]):
        have = np.array([f is not None for f in found[a:b]])
        if not have.any():
            continue
        high = np.array([y2 - y1 for _, y1, _, y2 in boxes[a:b]], float)       # in parts of the face square, which may change size
        size = np.array([[x2 - x1, y2 - y1, y2 - y1, x2 - x1] for x1, y1, x2, y2 in boxes[a:b]], float)
        at, places = np.arange(b - a), np.array([f if f is not None else (0,) * 4 for f in found[a:b]]) / size
        steady_ = np.array([_smooth(np.interp(at, at[have], places[have, k]), 0.05 * fps) for k in range(4)]).T
        own = np.where(have, places[:, 2], 0)
        asked = most / 2 * full[a:b] * np.clip((own - 0.008) / 0.016, 0, 1)
        # Smoothing may only take away. Otherwise a single closed picture between two open ones would be pulled open.
        amount = np.minimum(_smooth(asked, 0.033 * fps), asked) * high
        for i in range(b - a):
            if amount[i] > 0.05:
                place = steady_[i] * size[i]
                x, y, h, w = found[a + i]
                # Never put the center of a smoothed warp outside this frame's gap.
                if abs(place[0] - x) > w / 2 or not y <= place[1] + place[2] / 2 <= y + h:
                    place = (x, y, h, w)
                out[a + i] = (*place, float(amount[i]))
    return out


def shade_lower_teeth(new: np.ndarray, place, amount: float = 1.0) -> tuple[np.ndarray, float]:
    """The model often paints the lower teeth as one bright strip on the lip. In a singing mouth they lie in the shade of the
    lips. This only makes that strip darker: nothing moves, and lips, upper teeth and skin stay as they are. Teeth are told
    from the lip by color: a lip is much redder. Also gives how much of the strip was found, in spots."""
    h, w = new.shape[:2]
    middle, top, height, width = place
    y1, y2 = max(0, round(top + 0.45 * height)), min(h, math.ceil(top + height + 0.10 * h))
    x1, x2 = max(0, round(middle - 0.62 * width)), min(w, round(middle + 0.62 * width))
    if amount <= 0 or y2 - y1 < 4 or x2 - x1 < 4:
        return new, 0.0
    part = new[y1:y2, x1:x2]
    lab = cv2.cvtColor(part.astype(np.float32) / 255, cv2.COLOR_RGB2LAB)
    light, red = lab[..., 0], cv2.GaussianBlur(lab[..., 1], (0, 0), max(0.6, 0.004 * h))
    below = np.arange(y1, y2)[:, None] > top + height
    lip = below & (light > 35)
    if lip.sum() < 12:
        return new, 0.0
    lip_red = float(np.percentile(red[lip], 75))
    chin = new[y2:min(h, y2 + max(4, round(0.08 * h))), x1:x2]
    chin_red = float(np.median(cv2.cvtColor(chin.astype(np.float32) / 255, cv2.COLOR_RGB2LAB)[..., 1])) if len(chin) else lip_red
    sure = np.clip((lip_red - 12) / 3, 0, 1) * np.clip((lip_red - chin_red) / 3, 0, 1)
    if sure == 0:                                    # a pale or grey lip cannot be told from teeth
        return new, 0.0
    pale = np.clip((0.78 * lip_red - red) / (0.18 * lip_red), 0, 1) * np.clip((light - 22) / 15, 0, 1)
    # Skin at the corners is pale too, but yellower than teeth. And the corners themselves are left alone, softly.
    pale *= np.clip((26 - cv2.GaussianBlur(lab[..., 2], (0, 0), max(0.6, 0.004 * h))) / 6, 0, 1)
    pale *= np.clip((0.5 - np.abs(np.arange(x1, x2) - middle) / width) / 0.12, 0, 1)
    # Only what touches the dark of the mouth from below. A pale chin further down is not a tooth.
    _, parts = cv2.connectedComponents(((pale > 0.25) | ((light < 22) & ~below)).astype(np.uint8))
    dark = np.unique(parts[(light < 22) & ~below])
    teeth = np.where(np.isin(parts, dark[dark > 0]), pale, 0).astype(np.float32)
    found = float(teeth.sum())
    soft = cv2.GaussianBlur(teeth, (0, 0), max(0.7, 0.006 * h))
    ready = min(1.0, max(0.0, (height / h - 0.008) / 0.016))        # comes in with the opening, so it cannot flicker
    out = new.copy()
    shade = np.array([0.42, 0.52, 0.56]) * amount * ready * sure        # a warm shade, as inside a mouth, not a grey one
    out[y1:y2, x1:x2] = np.clip(part * (1 - shade * soft[..., None]) + 0.5, 0, 255).astype(np.uint8)
    return out, found


def inside_mouth(shape, middle: float, top: float, height: float, width: float, amount: float) -> np.ndarray:
    """1 inside the opened mouth and on its rim, soft at the edge. Comes in with the amount, so it never jumps."""
    h, w = shape[:2]
    y, x = np.mgrid[0:h, 0:w].astype(np.float32)
    high = height + amount
    r = np.hypot((x - middle) / (0.56 * width + 0.01 * w), (y - top - high / 2) / (0.62 * high + 0.015 * h))
    return np.clip((1.25 - r) / 0.25, 0, 1) * min(1.0, amount / (0.008 * h))


def open_mouth(new: np.ndarray, middle: float, top: float, height: float, width: float, amount: float,
               end: float) -> tuple[np.ndarray, float]:
    """Lowers the lower lip by `amount` spots and opens the dark between the lips. The upper lip stays. The move fades out
    below the lip before `end` and to the sides a little past the corners. Also gives how far it really opened."""
    h, w = new.shape[:2]
    lip = 0.045 * h
    height = max(height, 0.01 * h)
    room = end - top - height - lip
    amount = min(amount, room / 1.8)                 # below that the skin under the lip would fold over
    if amount <= 0.05:
        return new, 0.0
    fade = min(room, max(4 * amount, 0.09 * h))
    side = width / 2 + 0.06 * w
    y1, y2 = max(0, math.floor(top)), min(h, math.ceil(top + height + lip + fade + amount) + 1)
    x1, x2 = max(0, math.floor(middle - side)), min(w, math.ceil(middle + side) + 1)
    xs, ys = np.meshgrid(np.arange(x1, x2, dtype=np.float32), np.arange(y1, y2, dtype=np.float32))
    down = np.arange(0, height + lip + fade + 2, 0.5)
    move = np.where(down < height, amount * down / height, np.where(down < height + lip, amount,
                    amount * 0.5 * (1 + np.cos(np.pi * np.clip((down - height - lip) / fade, 0, 1)))))
    share = np.cos(np.clip((xs[0] - middle) / side, -1, 1) * np.pi / 2) ** 2
    # Where each spot comes from. Every column only ever moves down and never folds, so it can be read backward exactly.
    want = ys[:, 0] - top
    come = np.stack([np.where((want > 0) & (want < down[-1]), np.interp(want, down + k * move, down), want) for k in share], axis=1)
    out = new.copy()
    out[y1:y2, x1:x2] = cv2.remap(new, xs, (come + top).astype(np.float32), cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)
    return out, float(amount)
