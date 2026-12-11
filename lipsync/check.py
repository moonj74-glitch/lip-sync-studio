"""python -m lipsync.check — says which helper programs Lip Sync Studio can find."""

from __future__ import annotations

import sys

from . import __version__, tools


def main() -> int:
    print(f"Lip Sync Studio {__version__}")
    ok = True
    for label, finder, needed in (
        ("FFmpeg ", tools.ffmpeg, True),
        ("FFprobe", tools.ffprobe, True),
        ("Rhubarb", tools.rhubarb, True),
    ):
        try:
            print(f"  [ok]      {label}  {finder()}")
        except tools.ToolMissing as exc:
            ok = ok and not needed
            print(f"  [MISSING] {label}  {exc}")
    try:
        import PIL
        print(f"  [ok]      Pillow   {PIL.__version__}")
    except ImportError:
        ok = False
        print("  [MISSING] Pillow   run install.bat")
    cmd = tools.demucs_command()
    if cmd:
        print("  [ok]      Demucs   installed (vocal separation available)")
    else:
        print("  [optional] Demucs  not installed. Only needed when you don't have a vocal-only track "
              "(install_demucs.bat).")
    print()
    print("Ready to make shots." if ok else "Something required is missing; see the README install steps.")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
