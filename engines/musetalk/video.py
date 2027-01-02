"""Reading and writing pictures without losing or inventing any."""
from __future__ import annotations

import hashlib
import json
import subprocess
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path

import numpy as np

from lipsync import tools

from . import RunnerError, sound as audio

MATRIX = {"bt709": "bt709", "smpte170m": "bt601", "bt470bg": "bt601"}


@dataclass(frozen=True)
class Clip:
    path: Path
    width: int
    height: int
    fps: Fraction
    frames: int
    matrix: str        # how its colours are stored: bt709 or bt601
    tagged: bool       # whether the file itself says so
    full_range: bool
    first_time: float = 0.0     # when the first picture is shown, in seconds
    worst_time: float = 0.0     # how far any picture is from its even place, in seconds
    aspect: Fraction = Fraction(1)
    alpha: bool = False


def digest(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def probe(path: Path) -> Clip:
    if not Path(path).is_file():
        raise RunnerError(f"No video file here: {path}")
    # Uppercase V excludes still cover art and thumbnails.
    done = tools.run([tools.ffprobe(), "-v", "error", "-select_streams", "V", "-count_frames", "-show_streams",
                     "-show_entries", "frame=pts,best_effort_timestamp", "-of", "json", str(path)], "Looking at the clip").stdout
    found = json.loads(done)
    streams = found.get("streams") or []
    if not streams:
        raise RunnerError(f"There is no picture in {path}")
    if len(streams) != 1:
        raise RunnerError(f"{Path(path).name} has several video tracks. Export just the singer's track first.")
    s = streams[0]
    aspect = s.get("sample_aspect_ratio", "1:1")
    aspect = Fraction(aspect.replace(":", "/")) if aspect not in ("N/A", "0:1") else Fraction(1)
    rate, average = Fraction(s["r_frame_rate"]), Fraction(s["avg_frame_rate"])
    if rate <= 0 or abs(float(rate - average)) > 0.01:
        raise RunnerError(f"The pictures in {Path(path).name} are not evenly spaced ({rate} and {average} a second). "
                          "Make an evenly spaced copy first; otherwise the mouth would drift.")
    first, worst = even_times(found.get("frames") or [], Fraction(s["time_base"]), average, Path(path).name)
    rate = average
    turned = [d for d in s.get("side_data_list", []) if d.get("rotation")]
    if turned:
        raise RunnerError(f"{Path(path).name} is stored on its side. Make an upright copy first.")
    space = s.get("color_space")
    # A file that does not say is read the way players read it: HD as bt709, smaller as bt601.
    matrix = MATRIX.get(space) or ("bt709" if int(s["height"]) >= 720 else "bt601")
    alpha = s.get("pix_fmt", "").startswith(("rgba", "bgra", "argb", "abgr", "yuva", "gbrap", "ya", "pal8"))
    return Clip(Path(path), int(s["width"]), int(s["height"]), rate, int(s["nb_read_frames"]), matrix,
                space in MATRIX, s.get("color_range") == "pc", first, worst, aspect, alpha)


def even_times(rows: list, tick: Fraction, fps: Fraction, name: str) -> tuple[float, float]:
    """Checks the time written on every picture. The average rate alone can hide pictures that come early and late.

    A file can only store whole ticks (some use thousandths of a second), so one tick off is allowed, never more
    than a quarter of a picture."""
    again = f"Make an evenly spaced copy of {name} first, and use that copy everywhere."
    times = [r.get("pts", r.get("best_effort_timestamp")) for r in rows]
    if not times or any(t is None for t in times):
        raise RunnerError(f"Some pictures in {name} have no time written on them. {again}")
    times = [int(t) * tick for t in times]
    if abs(times[0]) > 1 / fps / 2:
        raise RunnerError(f"The first picture of {name} is not shown until {float(times[0]):.3f} s, so the voice would not "
                          f"start with it. {again}")
    allowed = min(max(tick, Fraction(1, 1000)) * Fraction(101, 100), 1 / fps / 4)
    # The even grid is laid through the usual difference, so rounding of the first picture does not count.
    off = [t - i / fps for i, t in enumerate(times)]
    middle = sorted(off)[len(off) // 2]
    worst = max(abs(o - middle) for o in off)
    if worst > allowed:
        at = max(range(len(off)), key=lambda i: abs(off[i] - middle))
        raise RunnerError(f"The pictures in {name} are not evenly spaced: picture {at} is {float(worst) * 1000:.0f} ms away "
                          f"from its place. {again}")
    return float(times[0]), float(worst)


def read_frames(clip: Clip, alpha=False):
    """RGB for the painter, optionally RGBA for the master and its check."""
    vf = (f"scale=in_color_matrix={clip.matrix}:in_range={'full' if clip.full_range else 'limited'}:out_range=full"
          f":flags=accurate_rnd+full_chroma_int+bicubic,format={'gbrap' if alpha else 'gbrp'}")
    cmd = [tools.ffmpeg(), "-v", "error", "-i", str(clip.path), "-map", "0:V:0", "-vf", vf, "-fps_mode", "passthrough",
           "-f", "rawvideo", "-pix_fmt", "rgba" if alpha else "rgb24", "pipe:1"]
    yield from _raw(cmd, clip.width, clip.height, clip.frames, clip.path.name, 4 if alpha else 3)


def read_master(path: Path, width: int, height: int, frames: int, alpha=False):
    cmd = [tools.ffmpeg(), "-v", "error", "-i", str(path), "-map", "0:v:0", "-fps_mode", "passthrough",
           "-f", "rawvideo", "-pix_fmt", "rgba" if alpha else "rgb24", "pipe:1"]
    yield from _raw(cmd, width, height, frames, Path(path).name, 4 if alpha else 3)


def _raw(cmd, width, height, frames, name, channels):
    size = width * height * channels
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE)
    seen = 0
    finished = False
    try:
        while True:
            block = proc.stdout.read(size)
            if not block:
                break
            if len(block) != size:
                raise RunnerError(f"{name} stopped in the middle of picture {seen}.")
            yield np.frombuffer(block, np.uint8).reshape(height, width, channels)
            seen += 1
        finished = True
    finally:
        if not finished:
            proc.kill()
        proc.stdout.close()
        code = proc.wait()
    if code or seen != frames:
        raise RunnerError(f"{name}: expected {frames} pictures and got {seen} (FFmpeg code {code}).")


class Writer:
    """A lossless picture file. The folder it is in keeps its unfinished name until everything is checked."""

    def __init__(self, path: Path, clip: Clip):
        self.path, self.clip, self.count = path, clip, 0
        if path.exists():
            raise RunnerError(f"Refusing to overwrite {path}")
        self.proc = subprocess.Popen(
            [tools.ffmpeg(), "-n", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgba" if clip.alpha else "rgb24", "-s",
             f"{clip.width}x{clip.height}", "-r", str(clip.fps), "-i", "pipe:0", "-c:v", "ffv1", "-level", "3",
             "-vf", f"setsar={clip.aspect}:max=65535", "-pix_fmt", "bgra" if clip.alpha else "gbrp",
             "-fflags", "+bitexact", str(self.path)], stdin=subprocess.PIPE)

    def add(self, picture: np.ndarray) -> None:
        self.proc.stdin.write(np.ascontiguousarray(picture, np.uint8).tobytes())
        self.count += 1

    def close(self) -> None:
        self.proc.stdin.close()
        if self.proc.wait():
            raise RunnerError(f"FFmpeg could not finish {self.path.name}.")
        if self.count != self.clip.frames:
            raise RunnerError(f"Only {self.count} of {self.clip.frames} pictures were made; {self.path.name} is not finished.")

    def stop(self) -> None:
        self.proc.kill()
        try:
            self.proc.stdin.close()
        except OSError:
            pass
        self.proc.wait()


def viewing_copy(master: Path, clip: Clip, sound: Path | None, output: Path) -> None:
    """A normal MP4 with the clip's own colours, for watching. The lossless file stays the one to edit with."""
    if output.exists():
        raise RunnerError(f"Refusing to overwrite {output}")
    tag = "bt709" if clip.matrix == "bt709" else "smpte170m"
    even = "pad=ceil(iw/2)*2:ceil(ih/2)*2," if clip.width % 2 or clip.height % 2 else ""
    cmd = [tools.ffmpeg(), "-n", "-v", "error", "-i", str(master)]
    if sound:
        cmd += ["-i", str(sound), "-map", "0:V:0", "-map", f"1:{audio.track(sound)['index']}",
                "-c:a", "aac", "-b:a", "256k", "-af", f"{audio.SYNC},apad,atrim=end={float(clip.frames / clip.fps):.6f}"]
    else:
        cmd += ["-map", "0:V:0", "-an"]
    cmd += ["-vf", f"{even}scale=out_color_matrix={clip.matrix}:out_range=limited:flags=accurate_rnd+full_chroma_int,format=yuv420p",
            "-c:v", "libx264", "-crf", "14", "-preset", "slow", "-colorspace", tag, "-color_range", "tv",
            "-movflags", "+faststart", str(output)]
    tools.run(cmd, "Making the viewing copy")
    made = probe(output)
    if sound:
        audio.check_song(output, clip.frames / clip.fps, clip.fps, False)
    if (made.frames, made.fps) != (clip.frames, clip.fps):
        raise RunnerError(f"The viewing copy has {made.frames} pictures at {made.fps}, not {clip.frames} at {clip.fps}.")
