"""Drawing each frame (character + the right mouth) and encoding the MP4."""

from __future__ import annotations

import math
import random
import subprocess
from dataclasses import dataclass
from pathlib import Path

from PIL import Image

from . import tools


@dataclass
class Layout:
    width: int
    height: int
    scale: float          # character pixels -> output pixels
    offset_x: int         # where the character's top-left lands on the canvas
    offset_y: int
    char_w: int
    char_h: int


def even(n: float) -> int:
    n = int(round(n))
    return n + (n % 2)


def make_layout(char_size: tuple[int, int], out_height: int, bob_px: float = 0.0, fit: str = "contain") -> Layout:
    """Place the character in a 16:9 frame.

    fit="contain" shows the whole picture (bars at the sides if it isn't 16:9);
    fit="cover" fills the frame and trims the overflow. With head bob on, zoom in
    just enough that bobbing never shows an empty strip at the top or bottom."""
    width, height = even(out_height * 16 / 9), even(out_height)
    cw, ch = char_size
    scale = (max if fit == "cover" else min)(width / cw, height / ch)
    if bob_px > 0:
        scale *= (height + 2 * bob_px) / height
    sw, sh = round(cw * scale), round(ch * scale)
    return Layout(width, height, scale, (width - sw) // 2, (height - sh) // 2, sw, sh)


def _rgba(path: Path) -> Image.Image:
    with Image.open(path) as im:
        return im.convert("RGBA")


class FrameMaker:
    """Pre-scales all the art once, then builds frames quickly."""

    def __init__(self, character: Path, mouths: dict[str, Path], mouth_x: float, mouth_y: float,
                 mouth_scale: float, anchor: str, out_height: int, background=(0, 0, 0),
                 character_blink: Path | None = None, bob_px: float = 0.0, bob_period: float = 2.0,
                 fit: str = "contain", warn=print):
        char = _rgba(character)
        self.layout = L = make_layout(char.size, out_height, bob_px, fit)
        resample = Image.Resampling.LANCZOS
        self.base = char.resize((L.char_w, L.char_h), resample)
        self.blink = None
        if character_blink is not None:
            b = _rgba(character_blink)
            if b.size != char.size:
                warn(f"character_blink.png is {b.size[0]}x{b.size[1]} but character.png is "
                     f"{char.size[0]}x{char.size[1]}; stretching it to match.")
            self.blink = b.resize((L.char_w, L.char_h), resample)
        self.mouths: dict[str, Image.Image] = {}
        sizes = set()
        for shape, p in mouths.items():
            m = _rgba(p)
            sizes.add(m.size)
            if m.getextrema()[3][0] == 255:
                warn(f"Mouth {shape} has no transparent pixels; it will show as a solid box.")
            mw = max(1, round(m.width * mouth_scale * L.scale))
            mh = max(1, round(m.height * mouth_scale * L.scale))
            self.mouths[shape] = m.resize((mw, mh), resample)
        if len(sizes) > 1:
            warn("The mouth pictures aren't all the same size; they may jump around. "
                 "Draw all nine on the same canvas size.")
        self.anchor = anchor
        self.mouth_x, self.mouth_y = mouth_x, mouth_y
        self.background = tuple(background) + (255,)
        self.bob_px, self.bob_period = bob_px, bob_period
        mx, my = mouth_x * L.scale, mouth_y * L.scale
        if not (0 <= mouth_x <= char.width and 0 <= mouth_y <= char.height):
            warn(f"Mouth position ({mouth_x}, {mouth_y}) is outside character.png "
                 f"({char.width}x{char.height}).")
        self._mouth_char_xy = (mx, my)

    def mouth_box(self, shape: str, bob_dy: int = 0) -> tuple[int, int, int, int]:
        """Where a mouth lands on the output canvas: (left, top, right, bottom)."""
        L = self.layout
        m = self.mouths[shape]
        mx, my = self._mouth_char_xy
        if self.anchor == "center":
            left, top = mx - m.width / 2, my - m.height / 2
        else:
            left, top = mx, my
        left, top = round(L.offset_x + left), round(L.offset_y + top + bob_dy)
        return left, top, left + m.width, top + m.height

    def bob_offset(self, frame: int, fps: float) -> int:
        if self.bob_px <= 0 or self.bob_period <= 0:
            return 0
        return round(self.bob_px * math.sin(2 * math.pi * frame / (fps * self.bob_period)))

    def frame(self, shape: str, frame_index: int = 0, fps: float = 24, blinking: bool = False) -> Image.Image:
        L = self.layout
        canvas = Image.new("RGBA", (L.width, L.height), self.background)
        dy = self.bob_offset(frame_index, fps)
        art = self.blink if (blinking and self.blink is not None) else self.base
        # The canvas is opaque, so paste-with-mask is a correct "over" blend and,
        # unlike alpha_composite, it accepts positions above or left of the frame.
        canvas.paste(art, (L.offset_x, L.offset_y + dy), art)
        left, top, _, _ = self.mouth_box(shape, dy)
        mouth = self.mouths[shape]
        canvas.paste(mouth, (left, top), mouth)
        return canvas.convert("RGB")


def blink_schedule(n_frames: int, fps: float, every_s: float, length: int, seed: int = 7) -> list[bool]:
    """Natural-looking blinks: roughly every `every_s` seconds, a little irregular."""
    out = [False] * n_frames
    if every_s <= 0 or length <= 0:
        return out
    rng = random.Random(seed)
    t = every_s * rng.uniform(0.4, 1.0)
    while True:
        f = round(t * fps)
        if f >= n_frames:
            break
        for k in range(f, min(n_frames, f + length)):
            out[k] = True
        t += every_s * rng.uniform(0.6, 1.4)
    return out


def encode(maker: FrameMaker, shapes: list[str], fps: int, audio_wav: Path | None, duration: float,
           output: Path, blinks: list[bool] | None = None, upscale_to: int | None = None,
           log=print) -> Path:
    """Pipe frames into FFmpeg and mux the shot's audio. Video and audio are both cut to `duration`.

    With audio_wav=None the MP4 has picture only (for laying over the untouched album audio in an editor)."""
    L = maker.layout
    output.parent.mkdir(parents=True, exist_ok=True)
    vf = []
    if upscale_to:
        vf = ["-vf", f"scale={even(upscale_to * 16 / 9)}:{even(upscale_to)}:flags=lanczos"]
    cmd = [tools.ffmpeg(), "-y", "-v", "error",
           "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{L.width}x{L.height}", "-r", str(fps), "-i", "pipe:0"]
    if audio_wav is not None:
        cmd += ["-i", str(audio_wav), "-map", "0:v:0", "-map", "1:a:0"]
    else:
        cmd += ["-map", "0:v:0"]
    cmd += [*vf, "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p"]
    if audio_wav is not None:
        cmd += ["-c:a", "aac", "-b:a", "192k"]
    else:
        cmd += ["-an"]
    cmd += ["-t", f"{duration:.6f}", "-movflags", "+faststart", str(output)]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    cache: dict[tuple, bytes] = {}
    cache_limit = max(1, (400 * 1024 * 1024) // (L.width * L.height * 3))  # keep memory use under ~400 MB
    total = len(shapes)
    try:
        for i, shape in enumerate(shapes):
            blink = bool(blinks[i]) if blinks else False
            key = (shape, maker.bob_offset(i, fps), blink)
            data = cache.get(key)
            if data is None:
                data = maker.frame(shape, i, fps, blink).tobytes()
                if len(cache) < cache_limit:
                    cache[key] = data
            proc.stdin.write(data)  # type: ignore[union-attr]
            if total >= 240 and i % (fps * 10) == 0 and i:
                log(f"  drawing frames: {i}/{total}")
    except BrokenPipeError:
        pass
    _, err_bytes = proc.communicate()
    err = (err_bytes or b"").decode(errors="replace")
    if proc.returncode != 0:
        raise RuntimeError("FFmpeg couldn't write the video:\n" + err[-2000:])
    return output
