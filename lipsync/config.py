"""Reading and checking a shot folder (shot.json plus its art and audio)."""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass, field
from pathlib import Path

from . import MOUTH_SHAPES
from .cues import read_text
from .singing import SingingSettings
from .timing import RATES

AUDIO_EXTS = (".wav", ".mp3", ".flac", ".m4a", ".aac", ".ogg", ".aiff", ".aif")


class ShotError(ValueError):
    """A problem with the shot folder that the user needs to fix."""


def parse_time(value, name: str) -> float | None:
    """Accept 12.5, "12.5", "1:23.5" or "0:01:23.5". None means not set."""
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        raise ShotError(f"{name}: a boolean is not a time")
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
    if not math.isfinite(t):
        raise ShotError(f"{name}: {value!r} isn't a time")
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
    fps: int | float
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
    audio_out: bool = True
    singing: SingingSettings = field(default_factory=SingingSettings)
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


def _number(value, name: str, low: float | None = None, above: float | None = None) -> float:
    try:
        n = float(value)
    except (TypeError, ValueError) as exc:
        raise ShotError(f"shot.json: {name} should be a number, not {value!r}") from exc
    if isinstance(value, bool) or not math.isfinite(n):
        raise ShotError(f"shot.json: {name} should be a number, not {value!r}")
    if low is not None and n < low:
        raise ShotError(f"shot.json: {name} can't be less than {low:g} (it is {value!r})")
    if above is not None and n <= above:
        raise ShotError(f"shot.json: {name} must be more than {above:g} (it is {value!r})")
    return n


def _whole(value, name: str, low: int, high: int) -> int:
    n = _number(value, name)
    if n != int(n):
        raise ShotError(f"shot.json: {name} must be a whole number, not {value!r}")
    if not low <= n <= high:
        raise ShotError(f"shot.json: {name} must be between {low} and {high} (it is {value!r})")
    return int(n)


def _yes_no(value, name: str) -> bool:
    if not isinstance(value, bool):  # "false" in quotes would otherwise count as true
        raise ShotError(f"shot.json: {name} must be true or false (without quotes), not {value!r}")
    return value


def _section(cfg: dict, key: str) -> dict:
    value = cfg.get(key, {})
    if not isinstance(value, dict):
        raise ShotError(f'shot.json: "{key}" should be a group in curly brackets, like "{key}": {{ ... }}, not {value!r}')
    return value


_BROWSER_COPY = re.compile(r"cues_override ?\(\d+\)\.(tsv|json|txt)$", re.I)
_BAD_NAME = set('<>:"/\\|?*')
_RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}


def _video_name(value) -> str:
    """The shot's name becomes the video's file name, so it must be one plain Windows file name."""
    name = str(value).strip()
    if (not name or name.startswith(".") or any(c in _BAD_NAME or ord(c) < 32 for c in name)
            or name.split(".")[0].strip().upper() in _RESERVED):
        raise ShotError(f'shot.json: "name" is used as the video\'s file name, so {value!r} won\'t work. '
                        'Leave out < > : " / \\ | ? * and don\'t start it with a dot.')
    return name


def _color(value) -> tuple[int, int, int]:
    if isinstance(value, (list, tuple)) and len(value) == 3:
        return tuple(_whole(v, "output background", 0, 255) for v in value)  # type: ignore[return-value]
    text = str(value).strip().lstrip("#")
    if len(text) == 6 and all(c in "0123456789abcdefABCDEF" for c in text):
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
            cfg = json.loads(read_text(cfg_path))
        except json.JSONDecodeError as exc:
            raise ShotError(f"shot.json has a typo near line {exc.lineno}, column {exc.colno}: {exc.msg}") from exc
    else:
        raise ShotError(f"No shot.json in {folder}. Copy one from the demo shot and edit it.")
    if not isinstance(cfg, dict):
        raise ShotError("shot.json should be one group in curly brackets { ... }, like the demo shot's")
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

    for stem, key, chosen in (("song", "audio", audio), ("vocal", "vocal", vocal)):
        both = [f"{stem}{ext}" for ext in AUDIO_EXTS if (folder / f"{stem}{ext}").is_file()]
        if len(both) > 1 and not cfg.get(key):
            warnings.append(f"There are {len(both)} files called {stem} ({', '.join(both)}); using {chosen.name}. "
                            f'Set "{key}" in shot.json to pick another.')

    lyrics = _find(folder, cfg.get("lyrics"), "lyrics", (".txt",))
    cues_override = _find(folder, cfg.get("cues_override"), "cues_override", (".tsv", ".json", ".txt"))
    both = [f"cues_override{ext}" for ext in (".tsv", ".json", ".txt") if (folder / f"cues_override{ext}").is_file()]
    if len(both) > 1 and not cfg.get("cues_override"):
        raise ShotError(f"There are {len(both)} hand-made timing files ({', '.join(both)}) and no way to tell which is "
                        'current. Keep one, or name it in shot.json: "cues_override": "' + both[0] + '"')
    copies = sorted(p.name for p in folder.iterdir() if p.is_file() and _BROWSER_COPY.match(p.name))
    if copies and not cfg.get("cues_override"):
        raise ShotError(f"{copies[-1]} is in the shot folder. Browsers add a number like that when a file of the same "
                        "name is already there, and it would not be used. Keep the timing you want as cues_override.tsv "
                        "and move the other out.")
    if lyrics is None and cues_override is None:
        warnings.append("No lyrics.txt: Rhubarb will guess the words, so the mouth timing will be rougher.")

    out = _section(cfg, "output")
    rate = out.get("fps", 24)
    fps = RATES[rate] if isinstance(rate, str) and rate in RATES else _whole(rate, "output fps", 1, 120)

    start = parse_time(cfg.get("start"), "start") or 0.0
    end = parse_time(cfg.get("end"), "end")
    # Shot lists often give windows as video frames, e.g. [2183, 2367): first frame in, first frame out.
    for key, other in (("start_frame", "start"), ("end_frame", "end")):
        if cfg.get(key) is not None:
            if cfg.get(other) not in (None, ""):
                raise ShotError(f'shot.json has both "{other}" and "{key}"; keep one of them')
            seconds = _whole(cfg[key], key, 0, 120 * 24 * 3600) / fps
            if key == "start_frame":
                start = seconds
            else:
                end = seconds
    if end is not None and end <= start:
        raise ShotError(f"end ({end}s) must be later than start ({start}s)")

    mouth = _section(cfg, "mouth")
    if "x" not in mouth or "y" not in mouth:
        raise ShotError('shot.json needs "mouth": {"x": ..., "y": ...} — the pixel spot on character.png where the mouth goes')
    anchor = str(mouth.get("anchor", "center")).lower()
    if anchor not in ("center", "top-left"):
        raise ShotError('mouth "anchor" must be "center" or "top-left"')

    height = _whole(height_override or out.get("height", 720), "output height", 16, 4320)
    if height % 2:
        height += 1
        warnings.append(f"Rounded output height up to {height} for even video dimensions.")
    if height not in (720, 1080):
        warnings.append(f"Output height {height} isn't 720 or 1080; using it anyway.")
    audio_out = _yes_no(out.get("audio", True), "output audio")
    fit = str(out.get("fit", "contain")).lower()
    if fit not in ("contain", "cover"):
        raise ShotError('output "fit" must be "contain" (show the whole picture) or "cover" (fill the frame)')

    bob = _section(cfg, "head_bob")
    blink_cfg = _section(cfg, "blink")
    isolate = str(cfg.get("isolate_vocals", "auto")).lower()
    if isolate not in ("auto", "on", "off"):
        raise ShotError('"isolate_vocals" must be "auto", "on" or "off"')

    sing = _section(cfg, "singing")
    closures = str(sing.get("closures", "suggest")).lower()
    if closures not in ("suggest", "auto", "off"):
        raise ShotError('singing "closures" must be "suggest", "auto" or "off"')
    singing = SingingSettings(
        fill_voiced_rests=_yes_no(sing.get("fill_voiced_rests", True), "singing fill_voiced_rests"), closures=closures,
        min_hold_frames=_whole(sing.get("min_hold_frames", 2), "singing min_hold_frames", 1, 120),
        dip_db=_number(sing.get("dip_db", 9.0), "singing dip_db", above=0))

    name = _video_name(cfg.get("name") or folder.name)
    out_dir = folder / "output"
    output = out_dir / f"{name}_lipsync_{height}p{'' if audio_out else '_silent'}.mp4"

    return Shot(
        folder=folder, character=character, character_blink=blink, mouths=mouths,
        audio=audio, vocal=vocal, lyrics=lyrics, cues_override=cues_override,
        start=start, end=end,
        mouth_x=_number(mouth["x"], "mouth x"), mouth_y=_number(mouth["y"], "mouth y"),
        mouth_scale=_number(mouth.get("scale", 1.0), "mouth scale", above=0), mouth_anchor=anchor,
        height=height, fps=fps, background=_color(out.get("background", "#000000")), fit=fit,
        isolate_vocals=isolate, recognizer=str(cfg.get("recognizer", "pocketSphinx")),
        bob_enabled=_yes_no(bob.get("enabled", True), "head_bob enabled"), bob_amount=_number(bob.get("amount_px", 4), "head_bob amount_px", low=0),
        bob_period=_number(bob.get("period_s", 2.0), "head_bob period_s", low=0),
        blink_enabled=_yes_no(blink_cfg.get("enabled", True), "blink enabled") and blink is not None,
        blink_every=_number(blink_cfg.get("every_s", 4.0), "blink every_s", low=0),
        blink_frames=_whole(blink_cfg.get("duration_frames", 3), "blink duration_frames", 0, 1000),
        output=output, audio_out=audio_out, singing=singing, warnings=warnings,
    )
