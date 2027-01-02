"""python -m engines.musetalk CLIP VOICE MARKS OUTPUT_FOLDER --models MODEL_FOLDER

Add --look to only draw the marked face on a sheet of pictures. That needs no model and makes no video.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sys
import tempfile
import time
import uuid
from fractions import Fraction
from pathlib import Path

import cv2
import numpy as np

from . import VERSION, RunnerError, face, sound, video

JAW_ROOM = 0.0
MOST_OPEN = 0.1
PAINTED = "painted faces.tmp"
MOST_STRENGTH = 1.3
SHEET, MASTER, WATCH, RECORD = "marked faces.png", "new mouth - lossless.mkv", "new mouth - to watch.mp4", "record.json"


def plan(clip: video.Clip, marks, lowest: float):
    """Follows the face through the whole clip before anything is made, so a lost face costs nothing."""
    follower = face.Follower(marks, lowest)
    for i, picture in enumerate(video.read_frames(clip)):
        follower.add(i, picture)
    return face.steady(follower.spots, {m.frame for m in marks}), follower.spots


class Masks:
    """The soft area for every picture. Made once for each size and place."""

    def __init__(self, boxes, areas, share, free=None):
        self.boxes, self.areas, self.share, self.free, self.kept = boxes, areas, share, free, {}

    def __call__(self, i: int) -> np.ndarray:
        x1, y1, x2, y2 = self.boxes[i]
        key = (x2 - x1, y2 - y1, self.areas[i])
        if key not in self.kept:
            if len(self.kept) > 200:
                self.kept.clear()
            self.kept[key] = face.soft_mask(*key)
        mask = self.kept[key] * np.float32(self.share[i])
        if self.free is None:
            return mask
        h, w = self.free.shape
        a, b, c, d = max(0, x1), max(0, y1), min(w, x2), min(h, y2)
        mask[b - y1:d - y1, a - x1:c - x1] *= self.free[b:d, a:c]
        return mask


def sheet(clip: video.Clip, boxes, masks, path: Path, count: int = 9) -> None:
    """A few pictures with the face square (white), the halfway line (yellow) and the part that may change (green)."""
    wanted = sorted({round(i * (clip.frames - 1) / max(1, count - 1)) for i in range(count)})
    tiles = []
    for i, picture in enumerate(video.read_frames(clip)):
        if i not in wanted:
            continue
        shown, (x1, y1, x2, y2) = picture.copy(), boxes[i]
        area = face.whole_mask(masks(i), boxes[i], clip.width, clip.height)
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
    outside, same, largest = 0, [], 0
    pairs = zip(video.read_frames(clip, clip.alpha),
                video.read_master(master, clip.width, clip.height, clip.frames, clip.alpha), strict=True)
    for i, (old, new) in enumerate(pairs):
        if clip.alpha and not np.array_equal(old[:, :, 3], new[:, :, 3]):
            raise RunnerError(f"Transparency changed on picture {i}.")
        different = (old != new).any(axis=2)
        area = face.whole_mask(masks(i), boxes[i], clip.width, clip.height)
        outside += int((different & ~area).sum())
        largest = max(largest, int(different.sum()))
        if not different.any():
            same.append(i)
    if outside:
        raise RunnerError(f"{outside} spots outside the mouth area changed, so this try is not usable.")
    if len(same) == clip.frames:
        raise RunnerError("No picture got a new mouth: the result is the same as the clip. That says nothing about the model.")
    return {"pictures_compared": clip.frames, "spots_changed_outside_mouth_area": 0,
            "pictures_with_a_new_mouth": clip.frames - len(same), "pictures_left_the_same": same,
            "most_spots_changed_in_one_picture": largest}


class Results:
    """Everything is made in "NAME (unfinished)". It only gets its real name when every check has passed."""

    def __init__(self, folder: Path):
        self.folder = Path(folder)
        self.made = self.folder.with_name(self.folder.name + " (unfinished)")
        for p in (self.folder, self.made):
            if p.exists():
                raise RunnerError(f"Refusing to use a folder that already exists: {p}")

    def __enter__(self) -> Path:
        self.made.mkdir(parents=True)
        self.owner = os.environ.get("LSS_JOB_ID")
        if self.owner:
            self.owner = uuid.UUID(self.owner).hex
            (self.made / self.owner).touch(exist_ok=False)
        return self.made

    def __exit__(self, kind, problem, _):
        if kind is None:
            if self.folder.exists():
                raise RunnerError(f"{self.folder} appeared while this was running. The finished files are in {self.made}.")
            if self.owner:
                (self.made / self.owner).unlink()
            self.made.rename(self.folder)
            return
        try:
            (self.made / "NOT FINISHED.txt").write_text(
                f"This try stopped. Do not use these files.\n{kind.__name__}: {problem}\n", encoding="utf-8")
        except OSError:
            pass


def make(clip_path, voice_path, marks_path, out_dir, models, *, kind="jaw", shift_ms=0.0, batch=4, lowest=0.6,
         song=None, engine=None, half=None, look=False, fit=False, strength=1.0, jaw_room=JAW_ROOM,
         detail=1.0, lead_in=0.0, opening=1.0, open_more=0.0, teeth=1.0,
         log=print) -> dict:
    began = time.time()
    results = Results(Path(out_dir))
    clip = video.probe(Path(clip_path))
    if not 0 <= jaw_room <= 0.3:
        raise RunnerError("--jaw-room must be between 0 and 0.3.")
    if not Path(marks_path).is_file():
        raise RunnerError(f"No face marks here: {marks_path}")
    marks_bytes = Path(marks_path).read_bytes()
    marks = face.read_marks(Path(marks_path), clip.width, clip.height, clip.frames, jaw_room)
    if not -500 <= shift_ms <= 500:
        raise RunnerError("--shift-ms must be between -500 and 500.")
    if not 1 <= strength <= MOST_STRENGTH:
        raise RunnerError(f"--strength must be between 1 and {MOST_STRENGTH}. At 1.5 lips turned white and black holes appeared.")
    if not 0 <= detail <= 1:
        raise RunnerError("--detail must be between 0 and 1.")
    if not 0 <= teeth <= 1:
        raise RunnerError("--teeth must be between 0 and 1.")
    if not 0 <= open_more <= MOST_OPEN:
        raise RunnerError(f"--open-more must be between 0 and {MOST_OPEN}.")
    if not 0 <= opening <= 1:
        raise RunnerError("--opening must be between 0 and 1.")
    relaxed, wide = (face.read_named(Path(marks_path), clip.frames, word) for word in ("relaxed", "open"))
    keep = face.read_keep(Path(marks_path), clip.frames)
    if wide and not relaxed:
        raise RunnerError('With "open" pictures, "relaxed" ones must be named too.')
    if set(relaxed) & set(wide):
        raise RunnerError(f"Picture {min(set(relaxed) & set(wide))} is named as relaxed and as open. It can only be one.")
    if any(m.jaw for m in marks) and not wide:
        raise RunnerError('A "jaw" area needs "relaxed" and "open" pictures. They show when a mouth is open.')
    free = face.read_protect(Path(marks_path), clip.width, clip.height)
    if Path(marks_path).read_bytes() != marks_bytes:
        raise RunnerError("The marks changed while being read. Please start again.")
    if not (isinstance(lowest, (int, float)) and 0 < lowest <= 1):
        raise RunnerError("--lowest-match must be above 0 and at most 1.")
    if batch < 1:
        raise RunnerError("--batch must be 1 or more.")
    seconds = Fraction(clip.frames) / clip.fps
    if not 0 <= lead_in <= 20:
        raise RunnerError("--lead-in must be between 0 and 20 seconds.")
    voice, heard_from = sound.read_voice(Path(voice_path), seconds, clip.fps, fit, lead_in)
    voice_hash = video.digest(Path(voice_path))
    song_record = None
    if song is not None:
        if not Path(song).is_file():
            raise RunnerError(f"No song file here: {song}")
        song_seconds, song_begins = sound.check_song(Path(song), seconds, clip.fps, fit)
        song_record = {"name": Path(song).name, "sha256": video.digest(Path(song)), "seconds": round(song_seconds, 6),
                       "starts_in_file_at": song_begins, "used_for": "the copy to watch only"}
    used = {}
    if engine is None and not look:
        from . import model
        used = {str(p.relative_to(models)).replace("\\", "/"): video.digest(p) for p in model.needed_files(Path(models))}
    log(f"{clip.frames} pictures at {clip.fps} a second, {clip.width}x{clip.height}. Following the face...")
    boxes, spots = plan(clip, marks, lowest)
    shares: list = [[] for _ in range(clip.frames)]
    lent: dict[int, np.ndarray] = {}
    opened = old_open = wider = np.zeros(clip.frames)
    envelope = None
    if wide or open_more:
        envelope = sound.fullness(voice, clip.frames, clip.fps, shift_ms, lead_in)
        cuts = [i for i, s in enumerate(spots) if i and s.begins]
        if cuts:
            # Bound cross-cut energy without amplifying quieter shots.
            origin = lead_in + shift_ms / 1000
            for a, b in zip([0, *cuts], [*cuts, clip.frames]):
                start = origin + float(a / clip.fps)
                stop = origin + float(b / clip.fps)
                lo = max(0, round(start * sound.RATE)) if a else 0
                hi = min(len(voice), round(stop * sound.RATE)) if b < clip.frames else len(voice)
                if lo >= hi or not np.any(voice[lo:hi]):
                    envelope[a:b] = 0
                    continue
                # Keep the absolute 50 Hz phase, even for fractional picture rates.
                grid = lo // 320 * 320 - 1920
                local = np.pad(voice[lo:hi], (lo - grid, 1920), mode="reflect")
                bound = sound.fullness(local, b-a, clip.fps, 0, start - grid / sound.RATE)
                envelope[a:b] = np.minimum(envelope[a:b], bound[:b-a])
    if relaxed:
        poses, lowers = [], []
        for i, picture in enumerate(video.read_frames(clip)):
            view = face.crop(picture, boxes[i])
            poses.append(face.pose(view))
            lowers.append(face.lower(view))
            if i in relaxed or i in wide:
                lent[i] = view
        shares = face.choose_examples(spots, poses, relaxed)
        if wide:
            calm, ajar = shares, face.choose_examples(spots, poses, wide)
            opened = envelope * opening
            opened = np.where([bool(k) for k in ajar], opened, 0.0)
            starts = [i for i, s in enumerate(spots) if s.begins] + [clip.frames]
            for a, b in zip(starts, starts[1:]):
                have = [bool(m.jaw) for m in marks if a <= m.frame < b]
                if any(have) and not (all(have) and ajar[a]):
                    raise RunnerError(f'The shot that begins at picture {a} has a "jaw" area on some marks only, or no "open" picture. '
                                      "Every mark of that shot needs one, and the shot needs its own pictures.")
            shares = face.mix_examples(spots, calm, ajar, opened)
            old_open = face.old_opening(lowers, calm, ajar)
            wider = face.wider_area(spots, old_open, opened)
            jaw_frames = {m.frame for m in marks if m.jaw}
            for a, b in zip(starts, starts[1:]):
                if a not in jaw_frames:
                    wider[a:b] = 0.0
    areas = face.areas(marks, spots, kind, boxes, wider)
    masks = Masks(boxes, areas, face.new_share(spots, keep), free)
    fits = face.fitting(old_open, opened, spots) if wide else []
    if fits:
        log("The old mouth is open on loud notes here; look whether it can stay (\"keep\"): " + ", ".join(f"{a} to {b}" for a, b in fits))
    weakest = round(min(s.score for s in spots), 4)
    if look:
        with results as folder:
            sheet(clip, boxes, masks, folder / SHEET)
        return {"sheet": str(results.folder / SHEET), "weakest_match": weakest}

    from .model import Engine, from_side, to_side
    ours = engine is None
    engine = engine or Engine(Path(models), half=half)
    put_back = face.Detail(detail)

    with results as folder, tempfile.TemporaryDirectory(dir=folder) as scratch:
        mix = None
        if song_record:
            mix = Path(scratch) / Path(song).name
            shutil.copyfile(song, mix)
            if video.digest(mix) != song_record["sha256"]:
                raise RunnerError("The song changed while being read. Choose the intended mix and try again.")
        if clip.alpha:
            log("The lossless master keeps transparency. The MP4 viewing copy is opaque.")
        heard = sound.windows(engine.hear(voice), clip.frames, clip.fps, shift_ms, lead_in)
        more = {}
        if strength != 1:
            quiet = sound.windows(engine.hear(np.zeros(2 * sound.RATE, np.float32)), 48, Fraction(24))
            more = {"silence": quiet[24:25], "strength": strength}
        sheet(clip, boxes, masks, folder / SHEET)
        waiting: list[tuple[int, np.ndarray]] = []
        painted = np.memmap(folder / PAINTED, np.uint8, "w+", shape=(clip.frames, face.SIDE, face.SIDE, 3))
        found: list = [None] * clip.frames

        def finish_waiting():
            faces = [face.crop(p, boxes[i]) for i, p in waiting]
            shown = {"examples": [[(k, to_side(lent[k]), share) for k, share in shares[i]] for i, _ in waiting]} if relaxed else {}
            given = [to_side(f) for f in faces]
            made = engine.mouths(given, heard[[i for i, _ in waiting]], **more, **shown)
            if len(made) != len(waiting):
                raise RunnerError(f"The model gave {len(made)} mouths for {len(waiting)} pictures.")
            for (i, _), mouth, seen in zip(waiting, made, given):
                if np.abs(mouth.astype(int) - seen).max() <= 1:
                    raise RunnerError(f"The model gave picture {i} back as it was. It made no mouth.")
                painted[i] = mouth
                if open_more:
                    x1, y1, x2, y2 = boxes[i]
                    found[i] = face.find_opening(from_side(mouth, x2 - x1, y2 - y1), masks(i))
            waiting.clear()

        writer = None
        try:
            for i, picture in enumerate(video.read_frames(clip)):
                if masks.share[i]:                       # a picture that stays as it was needs no new mouth
                    waiting.append((i, picture))
                if len(waiting) == batch:
                    finish_waiting()
                    log(f"  {i + 1} of {clip.frames}")
            if waiting:
                finish_waiting()
            if ours:
                engine.rest()
            wider_by, opened_by, shaded = [None] * clip.frames, [0.0] * clip.frames, [0.0] * clip.frames
            if open_more:
                full = envelope
                wider_by = face.plan_opening(found, boxes, spots, full, open_more, float(clip.fps))
            writer = video.Writer(folder / MASTER, clip)
            for i, frame in enumerate(video.read_frames(clip, clip.alpha)):
                if not masks.share[i]:
                    writer.add(frame)
                    continue
                picture = frame[:, :, :3]
                x1, y1, x2, y2 = boxes[i]
                new = from_side(np.array(painted[i]), x2 - x1, y2 - y1)
                leave = None
                if wider_by[i]:
                    *place, asked = wider_by[i]
                    new, opened_by[i] = face.open_mouth(new, *place, asked, end=areas[i][3] * (y2 - y1))
                    leave = face.inside_mouth(new.shape, *place, opened_by[i])
                new = put_back(new, [face.crop(picture, boxes[i]), *(lent[k] for k, _ in shares[i])], [1.0, *(v for _, v in shares[i])], leave)
                if teeth and (gap := face.find_opening(new, masks(i))):
                    new, shaded[i] = face.shade_lower_teeth(new, gap, teeth)
                blended = face.blend(picture, new, boxes[i], masks(i))
                writer.add(np.dstack((blended, frame[:, :, 3])) if clip.alpha else blended)
            writer.close()
        except BaseException:
            if writer:
                writer.stop()
            raise
        finally:
            painted._mmap.close()
            del painted
            (folder / PAINTED).unlink()
        log("Checking that nothing outside the mouth area changed...")
        checked = check_master(clip, folder / MASTER, boxes, masks)
        video.viewing_copy(folder / MASTER, clip, mix, folder / WATCH)
        if mix:
            try:
                if video.digest(Path(song)) != song_record["sha256"]:
                    log("The song changed during rendering. This preview uses the original mix.")
            except OSError:
                log("The song is no longer available. This preview uses the original mix.")
        record = {
            "made_with": f"engines.musetalk {VERSION}", "engine": engine.about(), "models_sha256": used,
            "clip": {"name": clip.path.name, "sha256": video.digest(clip.path), "pictures": clip.frames, "rate": str(clip.fps),
                     "seconds": round(float(seconds), 6), "size": [clip.width, clip.height], "colors": clip.matrix,
                     "colors_stated_in_file": clip.tagged, "first_picture_at": clip.first_time,
                     "most_uneven_picture_ms": round(clip.worst_time * 1000, 3)},
            "voice": {"name": Path(voice_path).name, "sha256": voice_hash, **heard_from},
            "song": song_record, "marks": json.loads(marks_bytes),
            "marks_sha256": hashlib.sha256(marks_bytes).hexdigest(), "mouth_area": kind, "shift_ms": shift_ms, "strength": strength,
            "jaw_room": jaw_room, "detail": detail, "example_for_each_picture": [[[k, round(v, 3)] for k, v in some] for some in shares] if relaxed else "none named",
            "opening": opening if wide else "no open picture named", "opening_for_each_picture": [round(float(v), 3) for v in opened] if wide else [],
            "open_more": open_more,
            "opened_wider_by_spots": [round(k, 1) for k in opened_by] if open_more else [],
            "lower_teeth_shaded": teeth, "lower_teeth_found": [round(v) for v in shaded] if teeth else [],
            "opening_units": "painted lip displacement before mask and opacity, not measured final lip motion",
            "new_mouth_share": masks.share.tolist(),
            "old_mouth_opening": [round(float(v), 3) for v in old_open] if wide else [],
            "old_mouth_kept": [list(k) for k in keep], "old_mouth_may_fit": [list(k) for k in fits],
            "jaw_area_share": [round(float(v), 3) for v in wider] if any(m.jaw for m in marks) else [],
            "batch": batch, "weakest_face_match": weakest, "face_match": [round(float(s.score), 3) for s in spots], "boxes": [list(b) for b in boxes], "areas": [list(a) for a in areas],
            "check": checked, "seconds_taken": round(time.time() - began, 1), "graphics_memory_bytes": engine.memory(),
            "files": {n: video.digest(folder / n) for n in (MASTER, WATCH, SHEET)},
            "not_checked": "Whether the mouth looks right. A person has to watch it.",
        }
        with open(folder / RECORD, "x", encoding="utf-8") as f:
            json.dump(record, f, indent=1)
    log(f"Done in {record['seconds_taken']} s: {results.folder / WATCH}")
    return record


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="python -m engines.musetalk", description=__doc__.splitlines()[0])
    p.add_argument("clip", help="the finished picture clip")
    p.add_argument("voice", help="the voice alone, the same piece of the song as the clip")
    p.add_argument("marks", help="the face marks (.json)")
    p.add_argument("output", help="a new folder for the results")
    p.add_argument("--models", default="models", help="folder with musetalkV15, sd-vae and whisper")
    p.add_argument("--song", help="sound for the copy to watch (the kept master is never changed)")
    p.add_argument("--area", choices=tuple(face.AREAS), default="jaw", help="how much may change where a mark does not say")
    p.add_argument("--jaw-room", type=float, default=JAW_ROOM, help="0 to 0.3: more room below the chin; may open the mouth more")
    p.add_argument("--detail", type=float, default=1.0, help="0 to 1: how much of the beard and brush strokes is put back")
    p.add_argument("--opening", type=float, default=1.0, help='0 to 1: how far loud notes may go toward the "open" pictures')
    p.add_argument("--open-more", type=float, default=0.0, help="0 to 0.1: open the painted mouth further on loud notes; 0.06 is a "
                   "good start. It stretches the mouth and nothing else")
    p.add_argument("--teeth", type=float, default=1.0, help="0 to 1: how much a bright strip of painted lower teeth is put in shade; 0 is off")
    p.add_argument("--strength", type=float, default=1.0, help="an experiment, up to 1.3; not recommended")
    p.add_argument("--shift-ms", type=float, default=0.0, help="plus: the mouth comes earlier; minus: later")
    p.add_argument("--lead-in", type=float, default=0.0, help="the voice file begins this many seconds before the clip")
    p.add_argument("--fit", action="store_true", help="allow a voice or song that is longer or shorter than the clip")
    p.add_argument("--batch", type=int, default=4, help="pictures at a time; use 1 if memory runs out")
    p.add_argument("--lowest-match", type=float, default=0.6, help="stop when the face is found less surely than this")
    p.add_argument("--full-precision", action="store_true", help="slower, needs about twice the memory")
    p.add_argument("--look", action="store_true", help="only draw the marked face; no model, no video")
    a = p.parse_args(argv)
    try:
        make(a.clip, a.voice, a.marks, a.output, a.models, kind=a.area, shift_ms=a.shift_ms, batch=a.batch, fit=a.fit,
             lowest=a.lowest_match, song=a.song, half=False if a.full_precision else None, look=a.look, strength=a.strength,
             jaw_room=a.jaw_room, detail=a.detail, lead_in=a.lead_in, opening=a.opening, open_more=a.open_more, teeth=a.teeth)
    except (RunnerError, RuntimeError, OSError) as exc:
        print(f"PROBLEM: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
