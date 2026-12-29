"""Completion evidence shared by native rendering, batch reuse and queue."""
import hashlib
import json
from contextvars import ContextVar
from fractions import Fraction
from pathlib import Path
from uuid import uuid4
from . import tools, __version__
from .timing import rate_text

active_run = ContextVar("active_run", default=None)


def digest(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def recipe(shot, files):
    engine = {p.name: digest(p) for p in sorted(Path(__file__).parent.glob("*.py"))}
    isolation = shot.isolate_vocals
    separator = None
    if not shot.vocal and not shot.cues_override and isolation != "off":
        separator = tools.demucs_command()
    obj = [__version__, engine, files, shot.height, rate_text(shot.fps),
           shot.audio_out, isolation, separator, shot.output.name]
    return hashlib.sha256(json.dumps(obj, sort_keys=True).encode()).hexdigest()


def tag(shot, files, poses):
    return ":".join(("LSS", __version__, active_run.get() or uuid4().hex,
                     recipe(shot, files), hashlib.sha256("".join(poses).encode()).hexdigest()))


def inspect(path, token, frames, fps, height, sound):
    result = tools.run([tools.ffprobe(), "-v", "error", "-show_streams",
                        "-show_format", "-of", "json", str(path)], "Verifying export")
    data = json.loads(result.stdout)
    video = [s for s in data["streams"] if s["codec_type"] == "video"]
    audio = [s for s in data["streams"] if s["codec_type"] == "audio"]
    width = round(height * 16 / 9)
    width += width % 2
    if (len(video) != 1 or len(audio) != int(sound)
            or data["format"].get("tags", {}).get("comment") != token):
        raise ValueError("wrong export identity or stream count")
    v = video[0]
    if (int(v["nb_frames"]) != frames or v["height"] != height or v["width"] != width
            or Fraction(v["avg_frame_rate"]) != Fraction(rate_text(fps))
            or abs(float(v["start_time"])) > .0001):
        raise ValueError("wrong exported frame grid")
    if audio:
        a = audio[0]
        if (int(a["sample_rate"]) != 48000 or int(a["channels"]) != 2
                or abs(float(a["start_time"])) > .001
                or abs(float(a["duration"]) - frames / fps) > .002):
            raise ValueError("wrong kept audio format, origin or duration")


def checked(shot, files, run=None, frames=None):
    out = shot.output
    record = shot.work_dir / "complete.json"
    if any(p.is_symlink() for p in (out, out.parent, record, record.parent)):
        raise ValueError("linked result")
    row = json.loads(record.read_text(encoding="utf-8"))
    if not isinstance(row, dict) or not isinstance(row.get("token"), str):
        raise ValueError("invalid completion record")
    parts = row["token"].split(":")
    if (len(parts) != 5 or parts[:2] != ["LSS", __version__]
            or (run is not None and parts[2] != run)
            or parts[3] != recipe(shot, files)
            or row.get("name") != out.name or type(row.get("frames")) is not int
            or row["frames"] < 1 or (frames is not None and row["frames"] != frames)
            or not out.is_file() or not out.stat().st_size
            or out.stat().st_size != row.get("bytes") or digest(out) != row.get("sha256")):
        raise ValueError("export no longer matches this run")
    inspect(out, row["token"], row["frames"], shot.fps, shot.height, shot.audio_out)
    return row["sha256"]
