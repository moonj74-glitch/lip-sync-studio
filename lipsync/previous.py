"""Making something again without losing what was there: old results move to 'previous', nothing is deleted."""

from __future__ import annotations

from pathlib import Path

RESULTS = ["work", "output"]


def set_aside(folder: Path, names: list[str] = RESULTS) -> Path | None:
    """Move the named files and folders into the next free previous\\N. Returns where they went, or None
    if there was nothing to move. If one can't be moved (a video open in a player, say), those already
    moved are put back, so a set is never split."""
    there = [n for n in names if (folder / n).exists()]
    if not there:
        return None
    n = 1
    while True:
        target = folder / "previous" / str(n)
        try:
            target.mkdir(parents=True, exist_ok=False)
            break
        except FileExistsError:
            n += 1
    moved: list[str] = []
    try:
        for name in there:
            (folder / name).rename(target / name)
            moved.append(name)
    except OSError as exc:
        for name in moved:
            (target / name).rename(folder / name)
        target.rmdir()
        raise OSError(f"The old {there[len(moved)]} couldn't be moved to 'previous'. "
                      f"Is it open in another program? Nothing was changed. ({exc})") from exc
    return target
