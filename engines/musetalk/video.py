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

from . import RunnerError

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


def digest(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def probe(path: Path) -> Clip:
    if not Path(path).is_file():
        raise RunnerError(f"No video file here: {path}")
    out = tools.run([tools.ffprobe(), "-v", "error", "-select_streams", "v:0", "-count_frames", "-show_streams",
                     "-of", "json", str(path)], "Looking at the clip").stdout
    streams = json.loads(out).get("streams") or []
    if not streams:
        raise RunnerError(f"There is no picture in {path}")
    s = streams[0]
    rate, average = Fraction(s["r_frame_rate"]), Fraction(s["avg_frame_rate"])
    if rate <= 0 or abs(float(rate - average)) > 0.01:
        raise RunnerError(f"The pictures in {Path(path).name} are not evenly spaced ({rate} and {average} a second). "
                          "Make an evenly spaced copy first; otherwise the mouth would drift.")
    turned = [d for d in s.get("side_data_list", []) if d.get("rotation")]
    if turned:
        raise RunnerError(f"{Path(path).name} is stored on its side. Make an upright copy first.")
    space = s.get("color_space")
    # A file that does not say is read the way players read it: HD as bt709, smaller as bt601.
    matrix = MATRIX.get(space) or ("bt709" if int(s["height"]) >= 720 else "bt601")
    return Clip(Path(path), int(s["width"]), int(s["height"]), rate, int(s["nb_read_frames"]), matrix,
                space in MATRIX, s.get("color_range") == "pc")


def read_frames(clip: Clip):
    """Every picture of the clip, in order, as height x width x 3 (red, green, blue)."""
    vf = (f"scale=in_color_matrix={clip.matrix}:in_range={'full' if clip.full_range else 'limited'}:out_range=full"
          ":flags=accurate_rnd+full_chroma_int+bicubic,format=gbrp")
    cmd = [tools.ffmpeg(), "-v", "error", "-i", str(clip.path), "-map", "0:v:0", "-vf", vf, "-fps_mode", "passthrough",
           "-f", "rawvideo", "-pix_fmt", "rgb24", "pipe:1"]
    yield from _raw(cmd, clip.width, clip.height, clip.frames, clip.path.name)


def read_master(path: Path, width: int, height: int, frames: int):
    cmd = [tools.ffmpeg(), "-v", "error", "-i", str(path), "-map", "0:v:0", "-fps_mode", "passthrough",
           "-f", "rawvideo", "-pix_fmt", "rgb24", "pipe:1"]
    yield from _raw(cmd, width, height, frames, Path(path).name)


def _raw(cmd, width, height, frames, name):
    size = width * height * 3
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
            yield np.frombuffer(block, np.uint8).reshape(height, width, 3)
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
    """A lossless picture file. It keeps its '.unfinished' name until every picture is in it."""

    def __init__(self, path: Path, clip: Clip):
        self.path, self.clip, self.count = path, clip, 0
        self.partial = path.with_name(path.stem + ".unfinished" + path.suffix)
        for p in (self.path, self.partial):
            if p.exists():
                raise RunnerError(f"Refusing to overwrite {p}")
        self.proc = subprocess.Popen(
            [tools.ffmpeg(), "-n", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s",
             f"{clip.width}x{clip.height}", "-r", str(clip.fps), "-i", "pipe:0", "-c:v", "ffv1", "-level", "3",
             "-pix_fmt", "gbrp", "-fflags", "+bitexact", str(self.partial)], stdin=subprocess.PIPE)

    def add(self, picture: np.ndarray) -> None:
        self.proc.stdin.write(np.ascontiguousarray(picture, np.uint8).tobytes())
        self.count += 1

    def close(self) -> None:
        self.proc.stdin.close()
        if self.proc.wait():
            raise RunnerError(f"FFmpeg could not finish {self.partial.name}.")
        if self.count != self.clip.frames:
            raise RunnerError(f"Only {self.count} of {self.clip.frames} pictures were made; {self.partial.name} is not finished.")
        self.partial.rename(self.path)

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
        cmd += ["-i", str(sound), "-map", "0:v:0", "-map", "1:a:0", "-c:a", "aac", "-b:a", "256k", "-af", "apad"]
    else:
        cmd += ["-map", "0:v:0", "-an"]
    cmd += ["-vf", f"{even}scale=out_color_matrix={clip.matrix}:out_range=limited:flags=accurate_rnd+full_chroma_int,format=yuv420p",
            "-c:v", "libx264", "-crf", "14", "-preset", "slow", "-colorspace", tag, "-color_range", "tv",
            "-frames:v", str(clip.frames), "-t", f"{float(clip.frames / clip.fps):.6f}", "-movflags", "+faststart", str(output)]
    tools.run(cmd, "Making the viewing copy")
    made = probe(output)
    if (made.frames, made.fps) != (clip.frames, clip.fps):
        raise RunnerError(f"The viewing copy has {made.frames} pictures at {made.fps}, not {clip.frames} at {clip.fps}.")
