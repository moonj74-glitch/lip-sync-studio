"""Command line:
python -m lipsync "path\\to\\shot folder" [--redo] [--1080] [--isolate auto|on|off]
python -m lipsync --all "path\\to\\work folder" [--redo] [--1080]   (every shot folder inside)
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import __version__
from .batch import run_all
from .pipeline import make_shot
from .previous import RESULTS
from .tools import ToolMissing


def _ask(question: str) -> bool:
    try:
        return input(f"\n{question} [y/N] ").strip().lower() in ("y", "yes")
    except EOFError:
        return False


def main(argv=None) -> int:
    try:
        return _main(argv)
    except KeyboardInterrupt:
        print("\nStopped. The video that was being made isn't finished; videos finished before are as they were.", file=sys.stderr)
        return 130


def _main(argv) -> int:
    p = argparse.ArgumentParser(prog="lipsync", description="Make a cartoon lip-sync MP4 from a shot folder.")
    p.add_argument("shot_folder", help="folder holding character.png, mouths\\, shot.json, the song and lyrics.txt "
                   "(with --all: a folder of shot folders)")
    p.add_argument("--all", dest="batch", action="store_true", help="make every shot folder inside the given folder")
    p.add_argument("--redo", action="store_true", help="make the shot (or with --all, every shot) again; the old results move to its 'previous' folder")
    p.add_argument("--1080", dest="hd", action="store_true", help="make a 1080p video instead of 720p")
    p.add_argument("--isolate", choices=["auto", "on", "off"], help="override isolate_vocals from shot.json")
    p.add_argument("--version", action="version", version=f"Lip Sync Studio {__version__}")
    args = p.parse_args(argv)
    folder = args.shot_folder.strip().strip('"')
    someone_there = sys.stdin is not None and sys.stdin.isatty()
    if args.batch:
        return run_all(folder, height=1080 if args.hd else None, isolate=args.isolate, redo=args.redo,
                       ask=_ask if someone_there else None)
    try:
        redo = args.redo
        if not redo and someone_there and any((Path(folder) / n).exists() for n in RESULTS):
            redo = _ask("This shot was made before. Make it again? The old results are kept in its 'previous' folder.")
        make_shot(folder, height=1080 if args.hd else None, isolate=args.isolate, redo=redo)
    except (ValueError, ToolMissing) as exc:  # ShotError and CueError are ValueErrors
        print(f"\nPROBLEM: {exc}", file=sys.stderr)
        return 2
    except (RuntimeError, OSError) as exc:
        print(f"\nSOMETHING WENT WRONG: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
