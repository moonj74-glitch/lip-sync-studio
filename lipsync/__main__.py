"""Command line: python -m lipsync "path\\to\\shot folder" [--1080] [--isolate auto|on|off]"""

from __future__ import annotations

import argparse
import sys

from . import __version__
from .pipeline import make_shot
from .tools import ToolMissing


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="lipsync", description="Make a cartoon lip-sync MP4 from a shot folder.")
    p.add_argument("shot_folder", help="folder holding character.png, mouths\\, shot.json, the song and lyrics.txt")
    p.add_argument("--1080", dest="hd", action="store_true", help="make a 1080p video instead of 720p")
    p.add_argument("--isolate", choices=["auto", "on", "off"], help="override isolate_vocals from shot.json")
    p.add_argument("--version", action="version", version=f"Lip Sync Studio {__version__}")
    args = p.parse_args(argv)
    try:
        make_shot(args.shot_folder.strip().strip('"'), height=1080 if args.hd else None, isolate=args.isolate)
    except (ValueError, ToolMissing) as exc:  # ShotError and CueError are ValueErrors
        print(f"\nPROBLEM: {exc}", file=sys.stderr)
        return 2
    except (RuntimeError, OSError) as exc:
        print(f"\nSOMETHING WENT WRONG: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
