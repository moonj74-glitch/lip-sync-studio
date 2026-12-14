"""Command line:
python -m lipsync "path\\to\\shot folder" [--1080] [--isolate auto|on|off]
python -m lipsync --all "path\\to\\work folder" [--redo] [--1080]   (every shot folder inside)
"""

from __future__ import annotations

import argparse
import sys

from . import __version__
from .batch import run_all
from .pipeline import make_shot
from .tools import ToolMissing


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="lipsync", description="Make a cartoon lip-sync MP4 from a shot folder.")
    p.add_argument("shot_folder", help="folder holding character.png, mouths\\, shot.json, the song and lyrics.txt "
                   "(with --all: a folder of shot folders)")
    p.add_argument("--all", dest="batch", action="store_true", help="make every shot folder inside the given folder")
    p.add_argument("--redo", action="store_true", help="with --all: remake shots even if they're up to date")
    p.add_argument("--1080", dest="hd", action="store_true", help="make a 1080p video instead of 720p")
    p.add_argument("--isolate", choices=["auto", "on", "off"], help="override isolate_vocals from shot.json")
    p.add_argument("--version", action="version", version=f"Lip Sync Studio {__version__}")
    args = p.parse_args(argv)
    if args.batch:
        return run_all(args.shot_folder.strip().strip('"'), height=1080 if args.hd else None,
                       isolate=args.isolate, redo=args.redo)
    try:
        make_shot(args.shot_folder.strip().strip('"'), height=1080 if args.hd else None, isolate=args.isolate)
    except (ValueError, ToolMissing) as exc:  # ShotError and CueError are ValueErrors
        print(f"\nPROBLEM: {exc}", file=sys.stderr)
        return 2
    except RuntimeError as exc:
        print(f"\nSOMETHING WENT WRONG: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
