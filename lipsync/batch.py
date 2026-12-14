"""Run every shot folder inside a work folder, one after another."""

from __future__ import annotations

import time
from pathlib import Path

from .config import load_shot
from .pipeline import make_shot
from .tools import ToolMissing

SKIP_DIRS = {"work", "output"}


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


def _newest_input(folder: Path) -> float:
    newest = 0.0
    for p in folder.rglob("*"):
        rel = p.relative_to(folder).parts
        if p.is_file() and not (set(rel[:1]) & SKIP_DIRS):
            newest = max(newest, p.stat().st_mtime)
    return newest


def up_to_date(folder: Path, height: int | None) -> bool:
    try:
        shot = load_shot(folder, height_override=height)
    except ValueError:
        return False
    return shot.output.is_file() and shot.output.stat().st_mtime >= _newest_input(folder)


def run_all(root: str | Path, height: int | None = None, isolate: str | None = None, redo: bool = False,
            log=print) -> int:
    root = Path(root).expanduser().resolve()
    if not root.is_dir():
        log(f"PROBLEM: folder not found: {root}")
        return 2
    folders = shot_folders(root)
    if not folders:
        log(f"PROBLEM: no shot folders (folders with a shot.json) in {root}")
        return 2
    log(f"{len(folders)} shot folders in {root}")
    results = []
    for i, folder in enumerate(folders, 1):
        name = str(folder.relative_to(root))
        log("")
        log(f"===== {i}/{len(folders)}: {name} =====")
        if not redo and up_to_date(folder, height):
            log("Already made and nothing has changed since; skipping. (Use --redo to make it again.)")
            results.append((name, "skipped (up to date)"))
            continue
        t0 = time.time()
        try:
            out = make_shot(folder, height=height, isolate=isolate, log=log)
            results.append((name, f"done in {time.time() - t0:.0f}s: {out.name}"))
        except (ValueError, ToolMissing) as exc:
            log(f"PROBLEM: {exc}")
            results.append((name, f"PROBLEM: {exc}"))
        except Exception as exc:  # keep going; one bad shot shouldn't stop the rest
            log(f"SOMETHING WENT WRONG: {exc}")
            results.append((name, f"SOMETHING WENT WRONG: {str(exc).splitlines()[0] if str(exc) else exc!r}"))
    log("")
    log("===== Summary =====")
    for name, res in results:
        log(f"  {name}: {res}")
    failed = sum(1 for _, r in results if not (r.startswith("done") or r.startswith("skipped")))
    log(f"{len(results) - failed} of {len(results)} shots fine" + (f", {failed} need attention." if failed else "."))
    return 1 if failed else 0
