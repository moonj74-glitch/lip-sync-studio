"""python -m engines.musetalk CLIP VOICE MARKS OUTPUT_FOLDER --models MODEL_FOLDER

Add --look to only draw the marked face on a sheet of pictures. That needs no model and makes no video.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import cv2
import numpy as np

from . import VERSION, RunnerError, face, sound, video


def plan(clip: video.Clip, marks, lowest: float):
    """Follows the face through the whole clip before anything is made, so a lost face costs nothing."""
    follower = face.Follower(marks, lowest)
    spots = [follower.add(i, picture) for i, picture in enumerate(video.read_frames(clip))]
    return face.steady(spots), spots


def sheet(clip: video.Clip, boxes, kind: str, path: Path, count: int = 9) -> None:
    """A few pictures with the face square (white), the halfway line (yellow) and the part that may change (green)."""
    wanted = sorted({round(i * (clip.frames - 1) / max(1, count - 1)) for i in range(count)})
    tiles = []
    for i, picture in enumerate(video.read_frames(clip)):
        if i not in wanted:
            continue
        shown, (x1, y1, x2, y2) = picture.copy(), boxes[i]
        area = face.whole_mask(face.soft_mask(x2 - x1, y2 - y1, kind), boxes[i], clip.width, clip.height)
        shown[area] = (shown[area] * 0.65 + np.array([0, 255, 90]) * 0.35).astype(np.uint8)
        line = max(1, clip.height // 360)
        cv2.rectangle(shown, (x1, y1), (x2 - 1, y2 - 1), (255, 255, 255), line)
        cv2.line(shown, (x1, (y1 + y2) // 2), (x2, (y1 + y2) // 2), (255, 220, 0), line)
        shown = cv2.resize(shown, (640, round(640 * clip.height / clip.width)), interpolation=cv2.INTER_AREA)
        shown[:36, :150] = 0
        cv2.putText(shown, f"picture {i}", (10, 26), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (255, 255, 255), 1, cv2.LINE_AA)
        tiles.append(shown)
    while len(tiles) % 3:
        tiles.append(np.zeros_like(tiles[0]))
    rows = [np.hstack(tiles[i:i + 3]) for i in range(0, len(tiles), 3)]
    ok, data = cv2.imencode(".png", cv2.cvtColor(np.vstack(rows), cv2.COLOR_RGB2BGR))
    if not ok:
        raise RunnerError("Could not make the sheet of marked faces.")
    with open(path, "xb") as f:
        f.write(data.tobytes())


def check_master(clip: video.Clip, master: Path, boxes, masks) -> dict:
    """Reads the finished file back and compares every picture with the original."""
    outside, changed, largest = 0, 0, 0
    pairs = zip(video.read_frames(clip), video.read_master(master, clip.width, clip.height, clip.frames), strict=True)
    for i, (old, new) in enumerate(pairs):
        different = (old != new).any(axis=2)
        area = face.whole_mask(masks(i), boxes[i], clip.width, clip.height)
        outside += int((different & ~area).sum())
        changed += int(different.any())
        largest = max(largest, int(different.sum()))
    if outside:
        raise RunnerError(f"{outside} spots outside the mouth area changed. The file is not usable: {master.name}")
    return {"pictures_compared": clip.frames, "spots_changed_outside_mouth_area": 0, "pictures_with_a_new_mouth": changed,
            "most_spots_changed_in_one_picture": largest}


def make(clip_path, voice_path, marks_path, out_dir, models, *, kind="jaw", shift_ms=0.0, batch=4, lowest=0.6,
         song=None, engine=None, half=None, look=False, log=print) -> dict:
    began = time.time()
    out_dir = Path(out_dir)
    clip = video.probe(Path(clip_path))
    marks = face.read_marks(Path(marks_path), clip.width, clip.height, clip.frames)
    if not -500 <= shift_ms <= 500:
        raise RunnerError("--shift-ms must be between -500 and 500.")
    if batch < 1:
        raise RunnerError("--batch must be 1 or more.")
    seconds = clip.frames / clip.fps
    voice, voice_seconds = sound.read_voice(Path(voice_path), seconds)
    if song is not None and not Path(song).is_file():
        raise RunnerError(f"No song file here: {song}")
    if abs(voice_seconds - float(seconds)) > float(1 / clip.fps):
        log(f"Note: the voice is {voice_seconds:.3f} s and the clip {float(seconds):.3f} s. They must begin at the same "
            f"moment. {'The rest of the voice is not used.' if voice_seconds > seconds else 'The mouth hears silence at the end.'}")
    used = {}
    if engine is None and not look:
        from . import model
        used = {str(p.relative_to(models)).replace("\\", "/"): video.digest(p) for p in model.needed_files(Path(models))}
    if out_dir.exists():
        raise RunnerError(f"Refusing to use a folder that already exists: {out_dir}")
    log(f"{clip.frames} pictures at {clip.fps} a second, {clip.width}x{clip.height}. Following the face...")
    boxes, spots = plan(clip, marks, lowest)
    out_dir.mkdir(parents=True)
    sheet(clip, boxes, kind, out_dir / "marked faces.png")
    if look:
        return {"sheet": str(out_dir / "marked faces.png"), "weakest_match": min(s.score for s in spots)}

    from .model import Engine, from_side, to_side
    engine = engine or Engine(Path(models), half=half)
    heard = sound.windows(engine.hear(voice), clip.frames, clip.fps, shift_ms)
    kept: dict[tuple, np.ndarray] = {}

    def masks(i):
        x1, y1, x2, y2 = boxes[i]
        size = (x2 - x1, y2 - y1)
        if size not in kept:
            kept[size] = face.soft_mask(*size, kind)
        return kept[size]

    master = out_dir / "new mouth - lossless.mkv"
    writer = video.Writer(master, clip)
    waiting: list[tuple[int, np.ndarray]] = []

    def finish_waiting():
        made = engine.mouths([to_side(face.crop(p, boxes[i])) for i, p in waiting], heard[[i for i, _ in waiting]])
        if len(made) != len(waiting):
            raise RunnerError(f"The model gave {len(made)} mouths for {len(waiting)} pictures.")
        for (i, picture), mouth in zip(waiting, made):
            x1, y1, x2, y2 = boxes[i]
            writer.add(face.blend(picture, from_side(mouth, x2 - x1, y2 - y1), boxes[i], masks(i)))
        waiting.clear()

    try:
        for i, picture in enumerate(video.read_frames(clip)):
            waiting.append((i, picture))
            if len(waiting) == batch:
                finish_waiting()
                if (i + 1) % (batch * 10) == 0:
                    log(f"  {i + 1} of {clip.frames}")
        if waiting:
            finish_waiting()
        writer.close()
    except BaseException:
        writer.stop()
        raise
    log("Checking that nothing outside the mouth area changed...")
    checked = check_master(clip, master, boxes, masks)
    watch = out_dir / "new mouth - to watch.mp4"
    video.viewing_copy(master, clip, Path(song) if song else None, watch)
    record = {
        "made_with": f"engines.musetalk {VERSION}", "engine": engine.about(), "models_sha256": used,
        "clip": {"name": clip.path.name, "sha256": video.digest(clip.path), "pictures": clip.frames, "rate": str(clip.fps),
                 "size": [clip.width, clip.height], "colors": clip.matrix, "colors_stated_in_file": clip.tagged},
        "voice": {"name": Path(voice_path).name, "sha256": video.digest(Path(voice_path)), "seconds": round(voice_seconds, 4)},
        "marks": json.loads(Path(marks_path).read_text(encoding="utf-8-sig")), "mouth_area": kind, "shift_ms": shift_ms,
        "batch": batch, "weakest_face_match": round(min(s.score for s in spots), 4), "boxes": [list(b) for b in boxes],
        "check": checked, "seconds_taken": round(time.time() - began, 1), "graphics_memory_bytes": engine.memory(),
        "files": {p.name: video.digest(p) for p in (master, watch)},
        "not_checked": "Whether the mouth looks right. A person has to watch it.",
    }
    with open(out_dir / "record.json", "x", encoding="utf-8") as f:
        json.dump(record, f, indent=1)
    log(f"Done in {record['seconds_taken']} s: {watch}")
    return record


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="python -m engines.musetalk", description=__doc__.splitlines()[0])
    p.add_argument("clip", help="the finished picture clip")
    p.add_argument("voice", help="the voice alone, beginning at the same moment as the clip")
    p.add_argument("marks", help="the face marks (.json)")
    p.add_argument("output", help="a new folder for the results")
    p.add_argument("--models", default="models", help="folder with musetalkV15, sd-vae and whisper")
    p.add_argument("--song", help="sound for the copy to watch (the kept master is never changed)")
    p.add_argument("--area", choices=("jaw", "mouth"), default="jaw", help="how much of the lower face may change")
    p.add_argument("--shift-ms", type=float, default=0.0, help="plus: the mouth comes earlier; minus: later")
    p.add_argument("--batch", type=int, default=4, help="pictures at a time; use 1 if memory runs out")
    p.add_argument("--lowest-match", type=float, default=0.6, help="stop when the face is found less surely than this")
    p.add_argument("--full-precision", action="store_true", help="slower, needs about twice the memory")
    p.add_argument("--look", action="store_true", help="only draw the marked face; no model, no video")
    a = p.parse_args(argv)
    try:
        make(a.clip, a.voice, a.marks, a.output, a.models, kind=a.area, shift_ms=a.shift_ms, batch=a.batch,
             lowest=a.lowest_match, song=a.song, half=False if a.full_precision else None, look=a.look)
    except (RunnerError, RuntimeError, OSError) as exc:
        print(f"PROBLEM: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
