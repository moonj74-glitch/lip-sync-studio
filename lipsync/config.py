"""Reading and checking a shot folder (shot.json plus its art and audio)."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from . import MOUTH_SHAPES

AUDIO_EXTS = (".wav", ".mp3", ".flac", ".m4a", ".aac", ".ogg", ".aiff", ".aif")


class ShotError(ValueError):
    """A problem with the shot folder that the user needs to fix."""


def parse_time(value, name: str) -> float | None:
    """Accept 12.5, "12.5", "1:23.5" or "0:01:23.5". None means not set."""
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)):
        t = float(value)
    else:
        text = str(value).strip()
        try:
            parts = [float(p) for p in text.split(":")]
        except ValueError as exc:
            raise ShotError(f"{name}: can't read the time {value!r}. Use seconds (83.5) or minutes:seconds (1:23.5).") from exc
        if len(parts) > 3:
            raise ShotError(f"{name}: can't read the time {value!r}")
        t = 0.0
        for p in parts:
            t = t * 60 + p
    if t < 0:
        raise ShotError(f"{name} can't be negative")
    return t


@dataclass
class Shot:
    folder: Path
    character: Path
    character_blink: Path | None
    mouths: dict[str, Path]
    audio: Path
    vocal: Path | None
    lyrics: Path | None
    cues_override: Path | None
    start: float
    end: float | None
    mouth_x: float
    mouth_y: float
    mouth_scale: float
    mouth_anchor: str
    height: int
    fps: int
    background: tuple[int, int, int]
    fit: str
    isolate_vocals: str
    recognizer: str
    bob_enabled: bool
    bob_amount: float
    bob_period: float
    blink_enabled: bool
    blink_every: float
    blink_frames: int
    output: Path
    warnings: list[str] = field(default_factory=list)

    @property
    def work_dir(self) -> Path:
        return self.folder / "work"


def _find(folder: Path, name: str | None, default_stem: str, exts) -> Path | None:
    if name:
        p = (folder / name)
        if not p.is_file():
            raise ShotError(f"shot.json names {name!r} but there's no such file in {folder}")
        return p
    for ext in exts:
        p = folder / f"{default_stem}{ext}"
        if p.is_file():
            return p
    return None


def _color(value) -> tuple[int, int, int]:
    if isinstance(value, (list, tuple)) and len(value) == 3:
        return tuple(int(v) for v in value)  # type: ignore[return-value]
    text = str(value).strip().lstrip("#")
    if len(text) == 6:
        return tuple(int(text[i:i + 2], 16) for i in (0, 2, 4))  # type: ignore[return-value]
    raise ShotError(f"background color {value!r} should look like \"#000000\"")


def load_shot(folder: str | Path, height_override: int | None = None) -> Shot:
    folder = Path(folder).expanduser().resolve()
    if not folder.is_dir():
        raise ShotError(f"Shot folder not found: {folder}")
    cfg_path = folder / "shot.json"
    cfg: dict = {}
    if cfg_path.is_file():
        try:
            cfg = json.loads(cfg_path.read_text(encoding="utf-8-sig"))
        except json.JSONDecodeError as exc:
            raise ShotError(f"shot.json has a typo near line {exc.lineno}, column {exc.colno}: {exc.msg}") from exc
    else:
        raise ShotError(f"No shot.json in {folder}. Copy one from the demo shot and edit it.")
    warnings: list[str] = []

    character = _find(folder, cfg.get("character"), "character", (".png",))
    if character is None:
        raise ShotError("character.png is missing from the shot folder")
    blink = _find(folder, cfg.get("character_blink"), "character_blink", (".png",))

    mouth_dir = folder / cfg.get("mouths_folder", "mouths")
    if not mouth_dir.is_dir():
        raise ShotError(f"The mouths folder is missing ({mouth_dir})")
    mouths: dict[str, Path] = {}
    missing = []
    for s in MOUTH_SHAPES:
        hits = [p for p in mouth_dir.iterdir() if p.is_file() and p.suffix.lower() == ".png" and p.stem.upper() == s]
        if hits:
            mouths[s] = hits[0]
        else:
            missing.append(f"{s}.png")
    if missing:
        raise ShotError("These mouth pictures are missing from the mouths folder: " + ", ".join(missing))

    audio = _find(folder, cfg.get("audio"), "song", AUDIO_EXTS)
    vocal = _find(folder, cfg.get("vocal"), "vocal", AUDIO_EXTS)
    if audio is None:
        others = [p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in AUDIO_EXTS and p != vocal]
        if len(others) == 1:
            audio = others[0]
        elif vocal is not None and not others:
            audio = vocal
        else:
            raise ShotError('Couldn\'t tell which audio file is the song. Name it song.mp3 (or .wav), or set "audio" in shot.json.')

    lyrics = _find(folder, cfg.get("lyrics"), "lyrics", (".txt",))
    if lyrics is None:
        warnings.append("No lyrics.txt: Rhubarb will guess the words, so the mouth timing will be rougher.")
    cues_override = _find(folder, cfg.get("cues_override"), "cues_override", (".tsv", ".json", ".txt"))

    start = parse_time(cfg.get("start"), "start") or 0.0
    end = parse_time(cfg.get("end"), "end")
    if end is not None and end <= start:
        raise ShotError(f"end ({end}s) must be later than start ({start}s)")

    mouth = cfg.get("mouth", {})
    if "x" not in mouth or "y" not in mouth:
        raise ShotError('shot.json needs "mouth": {"x": ..., "y": ...} — the pixel spot on character.png where the mouth goes')
    anchor = str(mouth.get("anchor", "center")).lower()
    if anchor not in ("center", "top-left"):
        raise ShotError('mouth "anchor" must be "center" or "top-left"')

    out = cfg.get("output", {})
    height = int(height_override or out.get("height", 720))
    if height not in (720, 1080):
        warnings.append(f"Output height {height} isn't 720 or 1080; using it anyway.")
    fps = int(out.get("fps", 24))
    fit = str(out.get("fit", "contain")).lower()
    if fit not in ("contain", "cover"):
        raise ShotError('output "fit" must be "contain" (show the whole picture) or "cover" (fill the frame)')

    bob = cfg.get("head_bob", {})
    blink_cfg = cfg.get("blink", {})
    isolate = str(cfg.get("isolate_vocals", "auto")).lower()
    if isolate not in ("auto", "on", "off"):
        raise ShotError('"isolate_vocals" must be "auto", "on" or "off"')

    name = cfg.get("name") or folder.name
    out_dir = folder / "output"
    output = out_dir / f"{name}_lipsync_{height}p.mp4"

    return Shot(
        folder=folder, character=character, character_blink=blink, mouths=mouths,
        audio=audio, vocal=vocal, lyrics=lyrics, cues_override=cues_override,
        start=start, end=end,
        mouth_x=float(mouth["x"]), mouth_y=float(mouth["y"]),
        mouth_scale=float(mouth.get("scale", 1.0)), mouth_anchor=anchor,
        height=height, fps=fps, background=_color(out.get("background", "#000000")), fit=fit,
        isolate_vocals=isolate, recognizer=str(cfg.get("recognizer", "pocketSphinx")),
        bob_enabled=bool(bob.get("enabled", True)), bob_amount=float(bob.get("amount_px", 4)),
        bob_period=float(bob.get("period_s", 2.0)),
        blink_enabled=bool(blink_cfg.get("enabled", True)) and blink is not None,
        blink_every=float(blink_cfg.get("every_s", 4.0)),
        blink_frames=int(blink_cfg.get("duration_frames", 3)),
        output=output, warnings=warnings,
    )
