"""Builds the deliverable zip and checks it holds only what's needed to run.

python devtools/build_zip.py            -> dist/LSS v<version> - Lip Sync Studio.zip
"""

from __future__ import annotations

import sys
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
from lipsync import __version__  # noqa: E402

TOP = "Lip Sync Studio"
INCLUDE = [
    "README.md", "MOUTH-SET-SPEC.md", "requirements.txt",
    "run_shot.bat", "run_shot_1080.bat", "run_all_shots.bat", "cut_mouths.bat",
    "install.bat", "install_demucs.bat",
    "tools/PUT-HELPERS-HERE.txt",
    "demo/demo_twinkle_lipsync_720p.mp4", "demo/demo_mouth_sheet.png",
]
INCLUDE_DIRS = {"lipsync": {".py"}, "demo/demo_shot": {".png", ".mp3", ".txt", ".json"}}
FORBIDDEN_PARTS = {"__pycache__", ".venv", "venv", "work", "output", ".git", "tests", "devtools", "dist"}
FORBIDDEN_SUFFIXES = {".pyc", ".pyo", ".log", ".tmp"}


def collect() -> list[Path]:
    files = [REPO / p for p in INCLUDE]
    for d, exts in INCLUDE_DIRS.items():
        for p in sorted((REPO / d).rglob("*")):
            rel = p.relative_to(REPO)
            if p.is_file() and p.suffix.lower() in exts and not (set(rel.parts) & FORBIDDEN_PARTS):
                files.append(p)
    missing = [str(f) for f in files if not f.is_file()]
    if missing:
        raise SystemExit("missing: " + ", ".join(missing))
    return files


def check(zip_path: Path) -> list[str]:
    problems = []
    with zipfile.ZipFile(zip_path) as z:
        names = z.namelist()
        if z.testzip() is not None:
            problems.append("corrupt member")
    for n in names:
        parts = Path(n).parts
        if parts[0] != TOP:
            problems.append(f"outside top folder: {n}")
        if set(parts) & FORBIDDEN_PARTS or Path(n).suffix in FORBIDDEN_SUFFIXES:
            problems.append(f"should not ship: {n}")
    required = [f"{TOP}/{p}" for p in INCLUDE] + [f"{TOP}/lipsync/__main__.py", f"{TOP}/demo/demo_shot/shot.json"]
    required += [f"{TOP}/demo/demo_shot/mouths/{s}.png" for s in "ABCDEFGHX"]
    for r in required:
        if r not in names:
            problems.append(f"missing: {r}")
    return problems


def main() -> None:
    dist = REPO / "dist"
    dist.mkdir(exist_ok=True)
    out = dist / f"LSS v{'.'.join(__version__.split('.')[:2])} - Lip Sync Studio.zip"
    if out.exists():
        out.unlink()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for f in collect():
            z.write(f, f"{TOP}/{f.relative_to(REPO).as_posix()}")
    problems = check(out)
    with zipfile.ZipFile(out) as z:
        for info in z.infolist():
            print(f"  {info.file_size:>9}  {info.filename}")
    print(f"{out.name}: {out.stat().st_size / 1e6:.2f} MB")
    if problems:
        raise SystemExit("ZIP CHECK FAILED:\n" + "\n".join(problems))
    print("Zip check passed: only code, .bat files, README, mouth-set spec, tools note and demo.")


if __name__ == "__main__":
    main()
