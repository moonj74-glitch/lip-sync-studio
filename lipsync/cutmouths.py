"""Make a shot's mouth set from nine full pictures that differ only at the mouth.

python -m lipsync.cutmouths "folder with the nine pictures" "new shot folder" [--box x,y,w,h]

Image tools (Muse, GPT) are often asked for the same picture nine times with a
different mouth: X (rest) and A to H. This finds where the nine pictures
differ, cuts that patch out of each one as mouths\\A.png ... X.png (with soft
edges), saves the X picture as character.png, and writes the mouth's centre
point into shot.json. Pasting any mouth back onto character.png gives back that
picture, so the brushwork matches exactly.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import deque
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter

from . import MOUTH_SHAPES
from .previous import set_aside

_NAME = re.compile(r"(?:^|[\s_\-.(])([A-HX])\.(png|jpe?g|webp)$", re.IGNORECASE)


class CutError(ValueError):
    pass


@dataclass
class Cut:
    box: tuple[int, int, int, int]      # left, top, right, bottom on the pictures
    center: tuple[int, int]
    picture_size: tuple[int, int]
    warnings: list[str]


def find_pictures(folder: Path) -> dict[str, Path]:
    found: dict[str, list[Path]] = {s: [] for s in MOUTH_SHAPES}
    for p in sorted(folder.iterdir()):
        if not p.is_file():
            continue
        m = _NAME.search(p.name)
        if m:
            found[m.group(1).upper()].append(p)
    missing = [s for s, v in found.items() if not v]
    if missing:
        raise CutError("Couldn't find a picture for mouth " + ", ".join(missing) + f" in {folder}. "
                       "Name them so they end in the letter, e.g. \"Guitar A.png\" ... \"Guitar X.png\".")
    doubles = [f"{s}: " + ", ".join(p.name for p in v) for s, v in found.items() if len(v) > 1]
    if doubles:
        raise CutError("More than one picture for the same mouth: " + "; ".join(doubles))
    return {s: v[0] for s, v in found.items()}


def _diff_mask(a: Image.Image, b: Image.Image, threshold: int) -> Image.Image:
    d = ImageChops.difference(a, b)
    r, g, bl = d.split()
    m = ImageChops.lighter(ImageChops.lighter(r, g), bl)
    return m.point(lambda v: 255 if v > threshold else 0)


def find_box(pictures: dict[str, Image.Image], threshold: int = 24, block: int = 8, margin: int = 10) -> Cut:
    """The patch where the mouths differ from the rest picture (X).

    Each of the eight other pictures votes for the blocks where it differs from X.
    The mouth changes in (nearly) every picture; a stray change an image tool made
    elsewhere usually shows up in only one, so the blocks most pictures agree on win."""
    ref = pictures["X"]
    W, H = ref.size
    gw, gh = (W + block - 1) // block, (H + block - 1) // block
    votes = [[0] * gw for _ in range(gh)]
    others = [s for s in pictures if s != "X"]
    for s in others:
        m = _diff_mask(ref, pictures[s], threshold)
        m = m.filter(ImageFilter.MinFilter(3)).filter(ImageFilter.MaxFilter(3))  # drop speckle
        px = m.resize((gw, gh), Image.Resampling.BOX).load()
        for y in range(gh):
            for x in range(gw):
                if px[x, y] >= 64:  # at least a quarter of the block changed
                    votes[y][x] += 1
    if not any(any(row) for row in votes):
        raise CutError("The nine pictures are the same everywhere (or differ only faintly). "
                       "Check that each one really has a different mouth, or lower --threshold.")
    need = max(1, min(3, len(others) // 2))
    hot = [[votes[y][x] >= need for x in range(gw)] for y in range(gh)]
    seen = [[False] * gw for _ in range(gh)]
    comps = []
    for y in range(gh):
        for x in range(gw):
            if hot[y][x] and not seen[y][x]:
                q = deque([(x, y)])
                seen[y][x] = True
                cells = []
                while q:
                    cx, cy = q.popleft()
                    cells.append((cx, cy))
                    for nx in range(cx - 1, cx + 2):
                        for ny in range(cy - 1, cy + 2):
                            if 0 <= nx < gw and 0 <= ny < gh and hot[ny][nx] and not seen[ny][nx]:
                                seen[ny][nx] = True
                                q.append((nx, ny))
                comps.append((sum(votes[cy][cx] for cx, cy in cells), cells))
    warnings: list[str] = []
    if not comps:
        raise CutError("The pictures don't agree on where the mouth is (each one changed a different place). "
                       "Pass --box x,y,width,height to say where the mouth is.")
    comps.sort(key=lambda c: -c[0])
    xs = [c[0] for c in comps[0][1]]
    ys = [c[1] for c in comps[0][1]]
    bx0, by0, bx1, by1 = min(xs), min(ys), max(xs), max(ys)
    stray = sum(1 for y in range(gh) for x in range(gw) if votes[y][x]
                and not (bx0 - 2 <= x <= bx1 + 2 and by0 - 2 <= y <= by1 + 2))
    if stray >= 4 or len(comps) > 1:
        warnings.append("Other parts of the pictures changed too, not just the mouth (an image tool sometimes "
                        "redraws more than it's asked). Only the mouth area was cut, so those changes won't "
                        "show; check mouth_sheet.png, or pass --box to choose the area yourself.")
    left, top = bx0 * block, by0 * block
    right, bottom = min(W, (bx1 + 1) * block), min(H, (by1 + 1) * block)
    box = (max(0, left - margin), max(0, top - margin), min(W, right + margin), min(H, bottom + margin))
    area = (box[2] - box[0]) * (box[3] - box[1]) / (W * H)
    if area > 0.15:
        warnings.append(f"The mouth patch covers {area:.0%} of the picture, which is big for a mouth. "
                        "The pictures probably differ in more places than the mouth; check mouth_sheet.png.")
    return Cut(box, ((box[0] + box[2]) // 2, (box[1] + box[3]) // 2), (W, H), warnings)


def feather_mask(size: tuple[int, int], feather: int) -> Image.Image:
    """Opaque in the middle, fading to clear over `feather` pixels at each edge."""
    w, h = size
    mask = Image.new("L", size, 0)
    d = ImageDraw.Draw(mask)
    f = max(0, min(feather, w // 2 - 1, h // 2 - 1))
    for i in range(f + 1):
        v = round(255 * (i + 1) / (f + 1))
        d.rectangle((i, i, w - 1 - i, h - 1 - i), fill=v)
    return mask


def cut(source: Path, shot: Path, box: tuple[int, int, int, int] | None = None, threshold: int = 24,
        feather: int = 6, force: bool = False, log=print) -> Cut:
    source, shot = Path(source).expanduser().resolve(), Path(shot).expanduser().resolve()
    if not source.is_dir():
        raise CutError(f"Folder not found: {source}")
    paths = find_pictures(source)
    pics: dict[str, Image.Image] = {}
    for s, p in paths.items():
        try:
            with Image.open(p) as im:
                if "A" in im.getbands() and im.getchannel("A").getextrema()[0] < 255 or "transparency" in im.info:
                    log(f"Note: {p.name} has see-through parts; they will turn solid.")
                pics[s] = im.convert("RGB")
        except OSError as exc:
            raise CutError(f"{p.name} can't be opened as a picture: {exc}") from exc
    sizes = {im.size for im in pics.values()}
    if len(sizes) > 1:
        raise CutError("The nine pictures aren't all the same size: " +
                       ", ".join(f"{s} {im.size[0]}x{im.size[1]}" for s, im in pics.items()))
    W, H = pics["X"].size
    if box is None:
        result = find_box(pics, threshold=threshold, margin=feather + 4)
    else:
        x, y, w, h = box
        if w <= 0 or h <= 0 or x < 0 or y < 0 or x + w > W or y + h > H:
            raise CutError(f"--box {x},{y},{w},{h} doesn't fit inside the {W}x{H} pictures")
        result = Cut((x, y, x + w, y + h), (x + w // 2, y + h // 2), (W, H), [])
    for w in result.warnings:
        log("Note: " + w)

    mouths_dir = shot / "mouths"
    targets = [shot / "character.png"] + [mouths_dir / f"{s}.png" for s in MOUTH_SHAPES]
    existing = [t for t in targets if t.exists()]
    if force and existing:
        kept = set_aside(shot, ["character.png", "mouths", "mouth_sheet.png"])
        log(f"The old character and mouths are kept in {kept}")
        existing = []
    if existing:
        raise CutError(f"{shot} already has {existing[0].name}" + (" and more" if len(existing) > 1 else "") +
                       ". Use an empty shot folder, or add --force to replace the character and mouths (the old ones are kept in \"previous\").")
    mouths_dir.mkdir(parents=True, exist_ok=True)
    pics["X"].save(shot / "character.png")
    l, t, r, b = result.box
    mask = feather_mask((r - l, b - t), feather)
    crops = []
    for s in MOUTH_SHAPES:
        crop = pics[s].crop(result.box).convert("RGBA")
        crop.putalpha(mask)
        crop.save(mouths_dir / f"{s}.png")
        crops.append(crop)

    # A sheet of the nine mouths for checking by eye.
    cw, ch = r - l, b - t
    sheet = Image.new("RGB", (cw * 9 + 10 * 8, ch), (40, 40, 40))
    for i, c in enumerate(crops):
        tile = pics["X"].crop(result.box)
        tile.paste(c, (0, 0), c)
        sheet.paste(tile, (i * (cw + 10), 0))
    sheet.save(shot / "mouth_sheet.png")

    cfg_path = shot / "shot.json"
    cx, cy = result.center
    if cfg_path.exists():
        log(f"shot.json already exists, so it was left alone. Set \"mouth\": {{\"x\": {cx}, \"y\": {cy}}} in it.")
    else:
        cfg = {"name": shot.name, "mouth": {"x": cx, "y": cy, "scale": 1.0, "anchor": "center"},
               "output": {"height": 1080 if H >= 1080 else 720, "fps": 24, "fit": "contain"},
               "head_bob": {"enabled": False}, "blink": {"enabled": False}}
        cfg_path.write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")
        log("Wrote shot.json. Add the song (song.mp3), lyrics.txt and the shot's start and end before running it.")
    log(f"Mouth patch: {r - l}x{b - t} px at ({l}, {t}) on the {W}x{H} pictures; centre ({cx}, {cy}).")
    log(f"Saved character.png, mouths\\A.png ... X.png and mouth_sheet.png in {shot}")
    return result


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="lipsync.cutmouths",
                                description="Cut a mouth set from nine pictures that differ only at the mouth.")
    p.add_argument("pictures", help="folder with the nine pictures, names ending in A ... H and X")
    p.add_argument("shot_folder", help="shot folder to fill (made if it doesn't exist)")
    p.add_argument("--box", help="mouth area as x,y,width,height on the pictures, if the automatic one is wrong")
    p.add_argument("--threshold", type=int, default=24, help="how different a pixel must be to count (0-255)")
    p.add_argument("--feather", type=int, default=6, help="soft edge width in pixels")
    p.add_argument("--force", action="store_true", help="replace an existing character.png and mouths (the old ones are kept)")
    a = p.parse_args(argv)
    box = None
    if a.box:
        try:
            box = tuple(int(v) for v in a.box.split(","))
            assert len(box) == 4
        except (ValueError, AssertionError):
            print("PROBLEM: --box should look like 700,420,180,120", file=sys.stderr)
            return 2
    try:
        cut(a.pictures.strip().strip('"'), a.shot_folder.strip().strip('"'), box, a.threshold, a.feather, a.force)
    except (CutError, OSError) as exc:
        print(f"\nPROBLEM: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
