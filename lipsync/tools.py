"""Finding and running the free helper programs: FFmpeg, Rhubarb and Demucs."""

from __future__ import annotations

import importlib.util
import os
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

APP_ROOT = Path(__file__).resolve().parent.parent
TOOLS_DIR = APP_ROOT / "tools"
IS_WINDOWS = os.name == "nt"


class ToolMissing(RuntimeError):
    pass


def _exe(name: str) -> str:
    return name + (".exe" if IS_WINDOWS else "")


def _search_tools_dir(exe_name: str) -> Path | None:
    if not TOOLS_DIR.is_dir():
        return None
    for depth in range(0, 4):
        pattern = "/".join(["*"] * depth + [exe_name]) if depth else exe_name
        for hit in sorted(TOOLS_DIR.glob(pattern)):
            if hit.is_file():
                return hit
    return None


def find_tool(name: str, env_var: str, install_hint: str) -> str:
    override = os.environ.get(env_var)
    if override:
        if Path(override).is_file():
            return override
        raise ToolMissing(f"{env_var} points to {override}, which doesn't exist")
    local = _search_tools_dir(_exe(name))
    if local:
        return str(local)
    on_path = shutil.which(name)
    if on_path:
        return on_path
    raise ToolMissing(f"Can't find {name}. {install_hint}")


def ffmpeg() -> str:
    return find_tool("ffmpeg", "LSS_FFMPEG", "Install FFmpeg (see README step 2).")


def ffprobe() -> str:
    return find_tool("ffprobe", "LSS_FFPROBE", "FFprobe comes with FFmpeg (see README step 2).")


def rhubarb() -> str:
    return find_tool("rhubarb", "LSS_RHUBARB", "Unzip Rhubarb Lip Sync into the tools folder (see README step 3).")


def demucs_command() -> list[str] | None:
    """The command that runs Demucs, or None if Demucs isn't installed."""
    override = os.environ.get("LSS_DEMUCS_CMD")
    if override:
        return shlex.split(override, posix=not IS_WINDOWS)
    if importlib.util.find_spec("demucs") is not None:
        return [sys.executable, "-m", "demucs"]
    return None


def run(cmd: list[str], what: str, quiet: bool = True) -> subprocess.CompletedProcess:
    try:
        proc = subprocess.run(cmd, capture_output=quiet, text=True, errors="replace")  # a file's own title may hold any character
    except FileNotFoundError as exc:
        raise ToolMissing(f"{what}: couldn't start {cmd[0]}") from exc
    if proc.returncode != 0:
        tail = ((proc.stderr or "") + (proc.stdout or "")).strip().splitlines()[-15:] if quiet else []
        raise RuntimeError(f"{what} failed (exit code {proc.returncode}).\n" + "\n".join(tail))
    return proc


def probe_duration(path: str | Path) -> float:
    out = run([ffprobe(), "-v", "error", "-show_entries", "format=duration",
               "-of", "default=noprint_wrappers=1:nokey=1", str(path)], "Reading audio length")
    return float(out.stdout.strip())
