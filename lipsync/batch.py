"""Run every shot folder inside a work folder, one after another."""

from __future__ import annotations

import json
import time
from pathlib import Path

from .config import load_shot
from .pipeline import inputs, make_shot
from .tools import ToolMissing
from . import receipt

SKIP_DIRS = {"work", "output", "previous"}


def shot_folders(root: Path) -> list[Path]:
    """Folders holding a shot.json: the root's children, and one level further down
    (so a song folder holding several shot folders works too)."""
    found = []
    for child in sorted(p for p in root.iterdir() if p.is_dir() and p.name.lower() not in SKIP_DIRS):
        if (child / "shot.json").is_file():
            found.append(child)
            continue
        for grand in sorted(p for p in child.iterdir() if p.is_dir() and p.name.lower() not in SKIP_DIRS):
            if (grand / "shot.json").is_file():
                found.append(grand)
    return found


def state(folder: Path, height: int | None, isolate=None) -> str:
    """"new", "made" (finished, from exactly these files), or why there are results that don't match."""
    if not any((folder / d).exists() for d in ("work", "output")):
        return "new"
    shot = load_shot(folder, height_override=height)
    if isolate:
        shot.isolate_vocals = isolate
    if not shot.output.is_file():
        others = sorted((folder / "output").glob("*.mp4")) if (folder / "output").is_dir() else []
        whole = [p.name for p in others if ".unfinished." not in p.name]
        return f"it was made as {whole[0]} instead" if whole else "an earlier run didn't finish"
    try:
        made_from = json.loads((folder / "work" / "made_from.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return "there's no record of what the video was made from"
    now = inputs(shot)
    if not isinstance(made_from, dict):
        return "invalid input record"
    if made_from == now:
        try:
            receipt.checked(shot, now)
        except (OSError, RuntimeError, ValueError, KeyError, TypeError):
            return "unverified output, changed settings or older build"
        return "made"
    changed = sorted(k for k in now.keys() | made_from.keys() if now.get(k) != made_from.get(k))
    return "changed since the video was made: " + ", ".join(changed[:4]) + (" and more" if len(changed) > 4 else "")


def run_all(root: str | Path, height: int | None = None, isolate: str | None = None, redo: bool = False,
            log=print, ask=None) -> int:
    """Make every shot. Finished shots are skipped. Shots whose files have changed are made again only with
    redo, or if `ask` (called once with a question) says yes; their old results move to 'previous'."""
    root = Path(root).expanduser().resolve()
    if not root.is_dir():
        log(f"PROBLEM: folder not found: {root}")
        return 2
    folders = shot_folders(root)
    if not folders:
        log(f"PROBLEM: no shot folders (folders with a shot.json) in {root}")
        return 2
    log(f"{len(folders)} shot folders in {root}")
    states = {}
    for f in folders:
        try:
            states[f] = state(f, height, isolate)
        except (ValueError, OSError):
            states[f] = "new"  # make_shot reports the problem
    stale = [f for f in folders if states[f] not in ("new", "made")]
    remake = set(folders) if redo else set()
    if stale and not redo:
        for f in stale:
            log(f"  {f.relative_to(root)}: {states[f]}")
        if ask is not None and ask(f"Make {'this shot' if len(stale) == 1 else f'these {len(stale)} shots'} again? "
                                   "The old results are kept in each shot's 'previous' folder."):
            remake = set(stale)
    results = []
    for i, folder in enumerate(folders, 1):
        name = str(folder.relative_to(root))
        log("")
        log(f"===== {i}/{len(folders)}: {name} =====")
        if folder not in remake and states[folder] == "made":
            try:
                still_current = state(folder, height, isolate) == "made"
            except (ValueError, OSError):
                still_current = False
            if not still_current:
                results.append((name, "NOT REMADE: changed during batch"))
                continue
            log("Already made and nothing has changed since; skipping. (Use --redo to make it again.)")
            results.append((name, "skipped (up to date)"))
            continue
        if folder not in remake and folder in stale:
            log("Left as it is. Use --redo to make it again; the old results are kept in 'previous'.")
            results.append((name, f"NOT REMADE: {states[folder]}"))
            continue
        t0 = time.time()
        try:
            out = make_shot(folder, height=height, isolate=isolate, log=log, redo=folder in remake)
            results.append((name, f"done in {time.time() - t0:.0f}s: {out.name}"))
        except (ValueError, ToolMissing) as exc:
            log(f"PROBLEM: {exc}")
            results.append((name, f"PROBLEM: {exc}"))
        except Exception as exc:  # keep going; one bad shot shouldn't stop the rest
            log(f"SOMETHING WENT WRONG: {exc}")
            results.append((name, f"SOMETHING WENT WRONG: {str(exc).splitlines()[0] if str(exc) else repr(exc)}"))
    log("")
    log("===== Summary =====")
    for name, res in results:
        log(f"  {name}: {res}")
    failed = sum(1 for _, r in results if not (r.startswith("done") or r.startswith("skipped")))
    log(f"{len(results) - failed} of {len(results)} shots fine" + (f", {failed} need attention." if failed else "."))
    return 1 if failed else 0
