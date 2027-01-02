"""One shot: its files, its marks and its tries. No web code here."""
from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import cv2
import numpy as np

from engines.musetalk import RunnerError, face, sound, video

ROOT = Path(__file__).resolve().parent.parent
WIDE = 1280
NEEDS = 6             # GB of free memory. Measured on Jason's computer: 5.4 at most with two pictures at a time.
MASTER, WATCH, RECORD, FACES = "new mouth - lossless.mkv", "new mouth - to watch.mp4", "record.json", "marked faces.png"
SHORT = "The computer is probably short of memory. Close some programs and try again. Your marks are kept."


def write(path: Path, data) -> None:
    """All or nothing: a crash cannot leave half a file."""
    new = path.with_name(path.name + ".new")
    new.write_text(json.dumps(data, indent=1), encoding="utf-8")
    os.replace(new, path)


def complete(folder: Path, look=False) -> bool:
    needed = (FACES,) if look else (MASTER, WATCH, FACES, RECORD)
    try:
        return all((folder / n).is_file() and (folder / n).stat().st_size for n in needed)
    except OSError:
        return False


class Shot:
    def __init__(self, work: Path, clip: str, voice: str, song: str = "", fit: bool = False):
        for what, p in (("video", clip), ("voice", voice), *((("song", song),) if song else ())):
            if not p or not Path(p).is_file():
                raise RunnerError(f"No {what} file here: {p or '(nothing chosen)'}")
        self.clip, self.voice, self.song, self.fit = video.probe(Path(clip)), Path(voice), Path(song) if song else None, bool(fit)
        seconds = self.clip.frames / self.clip.fps
        sound.read_voice(self.voice, seconds, self.clip.fps, self.fit)               # says plainly if it does not fit
        if self.song:
            sound.check_song(self.song, seconds, self.clip.fps, self.fit)
        key = hashlib.sha256((video.digest(Path(clip)) + video.digest(self.voice)).encode()).hexdigest()[:8]
        name = re.sub(r"[^\w .-]+", " ", Path(clip).stem).strip(" .")[:60] or "shot"
        self.folder = Path(work) / f"{name} {key}"
        self.pictures = self.folder / "pictures"
        self.folder.mkdir(parents=True, exist_ok=True)
        self._pictures()
        self.marks = self._load()

    def _pictures(self):
        done = self.folder / "pictures.json"
        if done.is_file() and len(list(self.pictures.glob("*.jpg"))) == self.clip.frames:
            return
        self.pictures.mkdir(exist_ok=True)
        c = self.clip
        size = (WIDE, round(WIDE * c.height / c.width)) if c.width > WIDE else (c.width, c.height)
        for i, p in enumerate(video.read_frames(c)):
            ok, data = cv2.imencode(".jpg", cv2.cvtColor(cv2.resize(p, size, interpolation=cv2.INTER_AREA), cv2.COLOR_RGB2BGR),
                                    [cv2.IMWRITE_JPEG_QUALITY, 88])
            (self.pictures / f"{i}.jpg").write_bytes(data.tobytes())
        write(done, {"pictures": c.frames})

    def _load(self) -> dict:
        try:
            return json.loads((self.folder / "marks.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {"faces": [], "relaxed": [], "open": [], "keep": [], "protect": []}

    def save(self, marks: dict) -> None:
        if not isinstance(marks, dict) or set(marks) - {"faces", "relaxed", "open", "keep", "protect"}:
            raise RunnerError("The marks are not in the shape this program writes.")
        marks = {k: marks.get(k) or [] for k in ("faces", "relaxed", "open", "keep", "protect")}
        marks["faces"] = sorted(marks["faces"], key=lambda m: m["frame"])
        write(self.folder / "marks.json", marks)
        self.marks = marks

    def for_run(self, only: list | None = None) -> dict:
        """The marks as the engine wants them. With `only`, every other picture stays as it was: a quick try."""
        marks = {k: v for k, v in self.marks.items() if v}
        if only:
            a, b = only
            last = self.clip.frames - 1
            if not (type(a) is int and type(b) is int and 0 <= a <= b <= last):
                raise RunnerError(f"A try runs from one picture to a later one, 0 to {last}.")
            spans = [s for s in self.marks["keep"]] + ([[0, a - 1]] if a else []) + ([[b + 1, last]] if b < last else [])
            joined: list[list[int]] = []
            for s in sorted(spans):
                if joined and s[0] <= joined[-1][1] + 1:
                    joined[-1][1] = max(joined[-1][1], s[1])
                else:
                    joined.append(list(s))
            if joined and joined[0] == [0, last]:
                raise RunnerError("Every picture of that try is set to stay as it was.")
            marks["keep"] = joined
        return marks

    def check(self, marks: dict) -> None:
        path = self.folder / "check.json"
        write(path, marks)
        face.read_marks(path, self.clip.width, self.clip.height, self.clip.frames)
        for word in ("relaxed", "open"):
            face.read_named(path, self.clip.frames, word)
        face.read_keep(path, self.clip.frames)
        face.read_protect(path, self.clip.width, self.clip.height)

    def original(self) -> Path:
        """The clip with its sound, for watching beside a try."""
        audio = self.song or self.voice
        # Do not reuse previews made before default-track and gap handling.
        out = self.folder / f"original - sync2 - {video.digest(audio)[:16]}.mp4"
        if not out.is_file():
            with tempfile.TemporaryDirectory(dir=self.folder) as scratch:
                part = Path(scratch) / "original.mp4"
                video.viewing_copy(self.clip.path, self.clip, audio, part)
                os.replace(part, out)
        return out

    def tries(self) -> list[dict]:
        out = []
        for f in sorted(self.folder.glob("try *"), key=lambda p: p.stat().st_mtime):
            if re.fullmatch(r"try \d+", f.name) and complete(f):
                try:
                    r = json.loads((f / RECORD).read_text(encoding="utf-8"))
                    out.append({"name": f.name, "seconds": r["seconds_taken"], "open_more": r["open_more"], "detail": r["detail"], "teeth": r.get("lower_teeth_shaded", 0),
                                "with": r["made_with"], "look": places(r), "new": [i for i, s in enumerate(r["new_mouth_share"]) if s]})
                except (OSError, ValueError, KeyError):
                    continue
        return out

    def next_try(self) -> Path:
        n = max([int(m[1]) for p in self.folder.iterdir() if (m := re.match(r"try (\d+)", p.name))] or [0]) + 1
        return self.folder / f"try {n}"

    def a_try(self, name: str) -> Path:
        if not re.fullmatch(r"try \d+", str(name)) or not complete(self.folder / name):
            raise RunnerError("There is no finished try with that name.")
        return self.folder / name

    def mouths(self, name: str) -> Path:
        """Every mouth, the old one above the new one."""
        folder = self.a_try(name)
        out = self.folder / f"{name} - every mouth.jpg"
        if out.is_file():
            return out
        r = json.loads((folder / RECORD).read_text(encoding="utf-8"))
        c, tiles = self.clip, []
        both = zip(video.read_frames(c), video.read_master(folder / MASTER, c.width, c.height, c.frames), strict=True)
        for i, (old, new) in enumerate(both):
            if not r["new_mouth_share"][i]:
                continue
            x1, y1, x2, y2 = r["boxes"][i]
            y1 = (y1 + y2) // 2
            pair = [cv2.resize(face.crop(p, (x1, y1, x2, y2)), (220, 176), interpolation=cv2.INTER_AREA) for p in (old, new)]
            tile = np.vstack([np.zeros((24, 220, 3), np.uint8), *pair])
            cv2.putText(tile, str(i), (6, 18), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (255, 255, 255), 1, cv2.LINE_AA)
            tiles.append(tile)
        while len(tiles) % 6:
            tiles.append(np.zeros_like(tiles[0]))
        rows = np.vstack([np.hstack(tiles[i:i + 6]) for i in range(0, len(tiles), 6)])
        ok, data = cv2.imencode(".jpg", cv2.cvtColor(rows, cv2.COLOR_RGB2BGR), [cv2.IMWRITE_JPEG_QUALITY, 88])
        if not ok:
            raise RunnerError("Could not draw the sheet of mouths.")
        out.write_bytes(data.tobytes())
        return out

    def keep(self, name: str) -> list[str]:
        """Copies a try beside the clip under a new name. Never writes over anything."""
        folder, clip = self.a_try(name), self.clip.path
        hashes = json.loads((folder / RECORD).read_text(encoding="utf-8"))["files"]
        for n in range(1, 1000):
            made = [clip.with_name(f"{clip.stem} - new mouth {n}{e}") for e in (".mkv", ".mp4", " - record.json")]
            if not any(p.exists() for p in made):
                break
        else:
            raise RunnerError("There are too many kept tries beside the clip.")
        done = []
        try:
            for src, dst in zip((MASTER, WATCH, RECORD), made):
                with open(folder / src, "rb") as a, open(dst, "xb") as b:
                    done.append(dst)
                    shutil.copyfileobj(a, b)
                expected = video.digest(folder / src) if src == RECORD else hashes.get(src)
                if video.digest(dst) != expected:
                    raise RunnerError(f"{dst.name} did not arrive whole.")
        except (OSError, RunnerError):
            for p in done:
                p.unlink(missing_ok=True)
            raise
        return [str(p) for p in made]


def places(r: dict) -> list[dict]:
    """Pictures worth a second look, most likely trouble first. It cannot say that a mouth is right."""
    out, share = [], r["new_mouth_share"]
    match, wide = r.get("face_match") or [], r.get("opened_wider_by_spots") or []
    for i, m in enumerate(match):
        if share[i] and m < 0.75:
            out.append({"picture": i, "why": "The face was hard to follow"})
    if wide and max(wide) > 0:
        top = int(np.argmax(wide))
        out.append({"picture": top, "why": f"The mouth was opened the most here, by {wide[top]:g} spots"})
    level = r.get("opening_for_each_picture") or []
    jumps = sorted(((abs(b - a), i + 1) for i, (a, b) in enumerate(zip(level, level[1:])) if share[i + 1]), reverse=True)
    out += [{"picture": i, "why": "The mouth opens or shuts quickly"} for d, i in jumps[:3] if d > 0.4]
    out += [{"picture": a, "why": f"The old mouth may fit better, pictures {a} to {b}"} for a, b in r.get("old_mouth_may_fit") or []]
    return out[:12]


def free_memory() -> float | None:
    """Free memory of this computer in GB, or None where it cannot be asked. On Windows the total allowance (free_page) runs
    out first: every failed run on Jason's computer had 6 GB or more of the chips themselves free."""
    try:
        if os.name == "nt":
            import ctypes

            class Status(ctypes.Structure):
                _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [(n, ctypes.c_ulonglong) for n in (
                    "total", "free", "total_page", "free_page", "total_virtual", "free_virtual", "extended")]
            s = Status(length=ctypes.sizeof(Status))
            return min(s.free, s.free_page) / 2 ** 30 if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(s)) else None
        with open("/proc/meminfo") as f:
            return next(int(line.split()[1]) / 2 ** 20 for line in f if line.startswith("MemAvailable"))
    except (OSError, StopIteration, ValueError, AttributeError):
        return None


class Job:
    """One run of the engine at a time, in its own process, so it can be stopped."""
    engine = "engines.musetalk"

    def __init__(self):
        self.lock, self.proc = threading.Lock(), None
        self.owner = None
        self.state = {"busy": False, "note": "", "what": "", "done": 0, "of": 0, "problem": "", "result": "", "since": 0.0}
        self.stopped = False

    def start(self, shot: Shot, models: Path, only=None, look=False, open_more=0.0, detail=1.0, teeth=1.0) -> None:
        with self.lock:
            if self.state["busy"]:
                raise RunnerError("It is still working on the last one.")
            marks = shot.for_run(only)
            if not marks.get("faces"):
                raise RunnerError("Mark the face on picture 0 first.")
            shot.check(marks)
            if not look:
                from engines.musetalk import model
                model.needed_files(models)
            out = shot.folder / f"look {int(time.time() * 1000)}" if look else shot.next_try()
            path = shot.folder / f"{out.name} - marks.json"
            write(path, marks)
            cmd = [sys.executable, "-u", "-m", self.engine, str(shot.clip.path), str(shot.voice), str(path), str(out),
                   "--models", str(models)]
            cmd += ["--look"] if look else ["--open-more", str(float(open_more)), "--detail", str(float(detail)), "--teeth", str(float(teeth)), "--song", str(shot.song or shot.voice), "--batch", "2"]
            cmd += ["--fit"] if shot.fit else []
            self.stopped = False
            self.free = free_memory()
            low = not look and self.free is not None and self.free < NEEDS
            self.state = {"note": f"Only {self.free:.1f} GB of memory is free and about {NEEDS} is needed. If it stops, close some "
                                  "programs and try again." if low else "", "busy": True, "what": "look" if look else "run", "done": 0, "of": shot.clip.frames, "problem": "",
                          "result": "", "since": time.time()}
            self.owner = secrets.token_hex(16)
            env = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1", "LSS_JOB_ID": self.owner}
            try:
                self.proc = subprocess.Popen(cmd, cwd=ROOT, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                             encoding="utf-8", errors="replace", creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            except OSError:
                self.state["busy"] = False
                raise
        threading.Thread(target=self._follow, args=(out,), daemon=True).start()

    def _follow(self, out: Path):
        last, problem = [], ""
        for line in self.proc.stdout:
            line = line.rstrip()
            if m := re.fullmatch(r"\s+(\d+) of (\d+)", line):
                self.state["done"], self.state["of"] = int(m[1]), int(m[2])
            elif line.startswith("PROBLEM: "):
                problem = line[9:]
            last = [*last, line][-6:]
        self.proc.stdout.close()
        code = self.proc.wait()
        half = out.with_name(out.name + " (unfinished)")
        if not code and not self.stopped and not complete(out, self.state["what"] == "look"):
            code, problem = 1, "The engine left an incomplete result. Do not use it."
        if (self.stopped or code) and self.owner:
            for _ in range(20):                                   # Windows holds a file a moment after its program ends
                if not (half / self.owner).is_file():
                    break
                shutil.rmtree(half, ignore_errors=True)           # only this run's own half-made folder
                if not half.exists():
                    break
                time.sleep(0.25)
        if self.stopped and not out.is_dir():
            left = f" A half-made folder is still there: {half}" if half.exists() else " Nothing half made was kept."
            result = {"problem": "Stopped." + left, "result": ""}
        elif code or not out.is_dir():
            if not problem:
                problem = "It stopped without saying why. " + SHORT + " Its last words: " + " | ".join(last)
            elif re.search(r"out of memory|malloc of size|not enough memory", problem + " ".join(last), re.I):
                problem = SHORT
            result = {"problem": problem, "result": ""}
        else:
            result = {"problem": "", "result": out.name}
        self.state = {**self.state, **result, "busy": False}

    def stop(self) -> None:
        if self.proc and self.proc.poll() is None:
            self.stopped = True
            self.proc.terminate()
