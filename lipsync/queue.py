"""Item 4(d) queue consumer for Lip Sync Studio — Vibe Computer Code, 2026-12-18.

Validates a cutter-produced queue.json (schema aaa-lipsync-queue-v1) strictly
before any rendering, prints a no-render dry-run report, and renders entries
sequentially under --approve-test, stopping on the first failure. The versioned
contract is queue-schema.md beside this repository's README.

Usage:
    python -m lipsync.queue QUEUE [--dry-run] [--isolate auto|on|off] [--approve-test]

Guarantees:
- Stdout carries exactly one machine-readable JSON object (schema
  aaa-lipsync-result-v1); all human-readable logs go to stderr.
- Dry-run creates nothing and reports runtime_ready / missing_prerequisites
  honestly (Pillow and pipeline imports are lazy; FFmpeg's existence alone
  proves nothing).
- An actual run requires --approve-test, renders sequentially, stops on the
  first failure, never retries and never deletes, and exclusively creates
  result-manifest.json. A validation failure before rendering creates no
  result. Partial output is preserved for manual recovery.
- Rendered duration is quantized to whole frames by the native pipeline
  (round(local_end * fps) / fps); the quantization delta is reported per
  entry instead of claiming an exact rendered duration.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import stat
import sys
import wave
from datetime import datetime, timezone
from pathlib import Path

from . import MOUTH_SHAPES, tools
from .config import load_shot
from .timing import boundary, window
from . import receipt
from uuid import uuid4

QUEUE_SCHEMA = "aaa-lipsync-queue-v1"
RESULT_SCHEMA = "aaa-lipsync-result-v1"
SIGNED_BY = "Vibe Computer Code"
ROUTE = "LIP_SYNC_STUDIO"
APPROVAL = "TEST_ONLY__NOT_APPROVED"
RESULT_NAME = "result-manifest.json"
SOURCE_KEYS = ("shotlist", "lrc", "audio", "vocal_stem")
FILE_ROLES = ("shot_json", "audio", "vocal", "lyrics", "character", "mouth")
SINGLE_ROLES = ("shot_json", "audio", "vocal", "lyrics", "character")
TIME_TOL = 1e-6        # schema: local_end equals song_end - song_start within 0.000001
SAFE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
HEX64 = re.compile(r"^[0-9a-fA-F]{64}$")
REPARSE_POINT = 0x400  # FILE_ATTRIBUTE_REPARSE_POINT
_WINS_RESERVED = ({"CON", "PRN", "AUX", "NUL"}
                  | {f"COM{i}" for i in range(1, 10)}
                  | {f"LPT{i}" for i in range(1, 10)})


class QueueError(ValueError):
    """A queue contract violation."""


# ---------------------------------------------------------------------------
# Small read-only helpers
# ---------------------------------------------------------------------------

def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _is_reparse(path: Path) -> bool:
    """True for symlinks and Windows reparse points (junctions etc.)."""
    try:
        st = os.lstat(path)
    except OSError:
        return False
    if stat.S_ISLNK(st.st_mode):
        return True
    return bool(getattr(st, "st_file_attributes", 0) & REPARSE_POINT)


def _normkey(s: str) -> str:
    """Comparison key for paths/names (Windows filesystems are case-insensitive)."""
    return s.casefold() if os.name == "nt" else s


def _same_path(a: Path, b: Path) -> bool:
    return os.path.normcase(str(os.path.abspath(a))) == os.path.normcase(str(os.path.abspath(b)))


def _safe_name(name) -> bool:
    """A single safe folder name: no separators, no dot-dirs, no Windows reserved names."""
    if not isinstance(name, str) or not SAFE_NAME.match(name):
        return False
    if name.endswith((".", " ")):
        return False
    return name.upper() not in _WINS_RESERVED


def _safe_rel(path_str, what: str) -> str:
    """Validate a queue-supplied relative path; return forward-slash normalized form."""
    if not isinstance(path_str, str) or not path_str:
        raise QueueError(f"{what}: path must be a non-empty string")
    s = path_str.replace("\\", "/")
    if s.startswith("/") or re.match(r"^[A-Za-z]:", s):
        raise QueueError(f"{what}: absolute paths are not allowed: {path_str!r}")
    parts = s.split("/")
    if any(p in ("", ".", "..") for p in parts):
        raise QueueError(f"{what}: unsafe path components in {path_str!r}")
    return s


def _parses_iso(s) -> bool:
    if not isinstance(s, str):
        return False
    try:
        datetime.fromisoformat(s.replace("Z", "+00:00"))
        return True
    except ValueError:
        return False


def _wav_info(path: Path) -> tuple[int, int, int, float]:
    """(channels, sample_width_bytes, frame_rate, duration_seconds) via the stdlib wave module."""
    with wave.open(str(path), "rb") as w:
        rate = w.getframerate()
        if w.getnframes():
            w.setpos(w.getnframes() - 1)
            if len(w.readframes(1)) != w.getnchannels() * w.getsampwidth():
                raise ValueError("truncated WAV sample data")
        return w.getnchannels(), w.getsampwidth(), rate, w.getnframes() / rate


def _walk_entry(entry_dir: Path) -> tuple[list[str], list[str]]:
    """Regular files (posix rel paths) under entry_dir, plus reparse/non-regular problems."""
    files: list[str] = []
    problems: list[str] = []
    for root, dirs, names in os.walk(entry_dir, followlinks=False):
        rootp = Path(root)
        for d in list(dirs):
            p = rootp / d
            if _is_reparse(p):
                problems.append(f"symlink/reparse-point directory inside entry folder: {p}")
                dirs.remove(d)
        for n in names:
            p = rootp / n
            if _is_reparse(p):
                problems.append(f"symlink/reparse-point file inside entry folder: {p}")
                continue
            if p.is_file():
                files.append(p.relative_to(entry_dir).as_posix())
            else:
                problems.append(f"non-regular file inside entry folder: {p}")
    return files, problems


def _is_within(path: Path, folder: Path) -> bool:
    try:
        path.resolve().relative_to(folder.resolve())
        return True
    except (OSError, ValueError):
        return False


# ---------------------------------------------------------------------------
# Runtime prerequisite report (lazy: safe to call without Pillow/Rhubarb)
# ---------------------------------------------------------------------------

def runtime_missing(isolate: str | None) -> list[str]:
    """Honest prerequisite list. FFmpeg/ffprobe existing alone proves nothing."""
    missing: list[str] = []
    try:
        import PIL  # noqa: F401
    except ImportError:
        missing.append("Pillow (PIL) is not importable — run install.bat to build the venv")
    for label, finder in (("FFmpeg", tools.ffmpeg), ("FFprobe", tools.ffprobe), ("Rhubarb", tools.rhubarb)):
        try:
            finder()
        except tools.ToolMissing as exc:
            missing.append(f"{label} not found — {exc}")
    if isolate == "on" and tools.demucs_command() is None:
        missing.append("Demucs is not installed but --isolate on was requested")
    return missing


# ---------------------------------------------------------------------------
# Strict queue validation (read-only; creates nothing)
# ---------------------------------------------------------------------------

def validate_queue(queue_path: str | Path) -> dict:
    """Validate the whole queue before any rendering. Returns a report dict.

    Report keys: ok, errors, queue_path, queue_sha256, output_dir,
    result_manifest, sources, entries, and (internal, not emitted) _parsed.
    Never raises for contract violations; they are collected in errors.
    """
    qpath = Path(queue_path).expanduser()
    try:
        qabs = qpath.resolve()
    except OSError:
        qabs = Path(os.path.abspath(qpath))
    report: dict = {
        "ok": False, "errors": [], "entries": [], "sources": [],
        "queue_path": qabs, "queue_sha256": None,
        "output_dir": None, "result_manifest": None, "_parsed": None,
    }
    errors = report["errors"]

    def err(msg: str) -> None:
        errors.append(msg)

    # --- queue file itself -------------------------------------------------
    if not qabs.is_file():
        err(f"queue file not found: {qabs}")
        return report
    if _is_reparse(qabs):
        err(f"queue file is a symlink/reparse point: {qabs}")
        return report
    try:
        raw = qabs.read_bytes()
    except OSError as exc:
        err(f"cannot read queue file: {exc}")
        return report
    report["queue_sha256"] = hashlib.sha256(raw).hexdigest()
    try:
        queue = json.loads(raw.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        err(f"queue file is not valid UTF-8 JSON: {exc}")
        return report
    if not isinstance(queue, dict):
        err("queue JSON must be an object")
        return report

    # --- top-level fields ---------------------------------------------------
    if queue.get("schema") != QUEUE_SCHEMA:
        err(f"schema must be {QUEUE_SCHEMA!r}, got {queue.get('schema')!r}")
    if queue.get("signed_by") != SIGNED_BY:
        err(f"signed_by must be {SIGNED_BY!r}, got {queue.get('signed_by')!r}")
    if not _parses_iso(queue.get("created")):
        err(f"created must be an ISO-8601 time string, got {queue.get('created')!r}")

    # --- output_dir ----------------------------------------------------------
    out_raw = queue.get("output_dir")
    output_dir: Path | None = None
    if not isinstance(out_raw, str) or not out_raw:
        err("output_dir must be a non-empty absolute path string")
    else:
        cand = Path(out_raw)
        if not cand.is_absolute():
            err(f"output_dir must be absolute: {out_raw!r}")
        elif _is_reparse(cand):
            err(f"output_dir is a symlink/reparse point: {out_raw!r}")
        elif not cand.is_dir():
            err(f"output_dir does not exist or is not a folder: {out_raw!r}")
        else:
            output_dir = cand
    if output_dir is None:
        return report
    report["output_dir"] = output_dir
    try:
        ores = output_dir.resolve()
    except OSError as exc:
        err(f"cannot resolve output_dir: {exc}")
        return report

    # The queue must live directly inside output_dir.
    if qabs.parent != ores:
        err(f"queue file must be directly inside output_dir: {qabs} is not in {ores}")

    # --- result_manifest ------------------------------------------------------
    rm_raw = queue.get("result_manifest")
    result_manifest: Path | None = None
    if not isinstance(rm_raw, str) or not rm_raw:
        err("result_manifest must be a non-empty absolute path string")
    else:
        cand = Path(rm_raw)
        expected = ores / RESULT_NAME
        if not cand.is_absolute():
            err(f"result_manifest must be absolute: {rm_raw!r}")
        elif cand.resolve() != expected.resolve():
            err(f"result_manifest must be exactly {expected}, got {cand}")
        elif cand.exists() or _is_reparse(cand):
            err(f"result manifest already exists; refusing to overwrite: {cand}")
        else:
            result_manifest = expected
    report["result_manifest"] = result_manifest

    # --- sources ---------------------------------------------------------------
    sources = queue.get("sources")
    if not isinstance(sources, dict):
        err("sources must be an object containing shotlist, lrc, audio, vocal_stem")
    else:
        for key in SOURCE_KEYS:
            if key not in sources:
                err(f"sources is missing {key!r}")
        for key in sources:
            if key not in SOURCE_KEYS:
                err(f"unexpected source key {key!r}")
        for key in SOURCE_KEYS:
            if key not in sources:
                continue
            spec = sources[key]
            state = {"key": key, "ok": False, "errors": []}
            report["sources"].append(state)

            def serr(msg: str, _s=state) -> None:
                _s["errors"].append(msg)

            if not isinstance(spec, dict):
                serr(f"source {key!r} must be an object {{path, sha256}}")
                continue
            spath, sha = spec.get("path"), spec.get("sha256")
            if not isinstance(spath, str) or not spath:
                serr(f"source {key!r}: path must be a non-empty string")
                continue
            if not isinstance(sha, str) or not HEX64.match(sha):
                serr(f"source {key!r}: sha256 must be 64 hex characters")
                continue
            p = Path(spath)
            if not p.is_absolute():
                # Compatible interpretation: relative source paths resolve
                # against the queue file's folder (reported to the parent).
                p = qabs.parent / p
            if _is_reparse(p):
                serr(f"source {key!r} is a symlink/reparse point: {p}")
                continue
            if not p.is_file():
                serr(f"source {key!r} file not found: {p}")
                continue
            actual = sha256_file(p)
            if actual != sha.lower():
                serr(f"source {key!r} sha256 mismatch: queue says {sha}, file is {actual}")
                continue
            state["ok"] = True
            state["path"] = str(p)
            state["sha256"] = actual

    # --- entries -----------------------------------------------------------------
    entries = queue.get("entries")
    if not isinstance(entries, list) or not entries:
        err("entries must be a non-empty array")
        entries = []
    seen_ids: dict[str, int] = {}
    seen_files: dict[str, str] = {}
    parsed_entries: list[dict] = []
    for i, raw_entry in enumerate(entries):
        state, parsed = _validate_entry(raw_entry, i, ores)
        report["entries"].append(state)
        eid = state.get("id")
        if eid is not None:
            key = _normkey(eid)
            if key in seen_ids:
                state["valid"] = False
                state["errors"].append(
                    f"duplicate entry id {eid!r} (also used by entries[{seen_ids[key]}])")
            else:
                seen_ids[key] = i
        if parsed is not None:
            parsed_entries.append(parsed)
            for rel, _ab, _dg in parsed["files"]:
                fkey = _normkey(rel)
                if fkey in seen_files:
                    state["valid"] = False
                    state["errors"].append(
                        f"duplicate file path {rel!r} (also claimed by entry {seen_files[fkey]!r})")
                else:
                    seen_files[fkey] = parsed["id"]

    # --- output_dir top-level cleanliness -------------------------------------------
    allowed = {_normkey(qabs.name)}
    for st in report["entries"]:
        if st.get("folder"):
            allowed.add(_normkey(st["folder"]))
    try:
        for item in sorted(ores.iterdir()):
            if _is_reparse(item):
                err(f"symlink/reparse point in output_dir: {item.name}")
            elif _normkey(item.name) not in allowed:
                err(f"unexpected item in output_dir (only the queue file and entry folders are allowed): {item.name}")
    except OSError as exc:
        err(f"cannot list output_dir: {exc}")

    # --- verdict ------------------------------------------------------------------------
    sources_ok = all(s["ok"] for s in report["sources"]) and len(report["sources"]) == len(SOURCE_KEYS)
    entries_ok = bool(report["entries"]) and all(e["valid"] for e in report["entries"])
    report["ok"] = not errors and sources_ok and entries_ok and result_manifest is not None
    if report["ok"]:
        report["_parsed"] = {
            "output_dir": ores,
            "result_manifest": result_manifest,
            "queue_path": qabs,
            "entries": parsed_entries,
        }
    return report


def _validate_entry(raw, index: int, output_dir: Path) -> tuple[dict, dict | None]:
    """Validate one entry. Returns (emitted state, parsed internal dict or None)."""
    where = f"entries[{index}]"
    state: dict = {"id": None, "folder": None, "valid": False, "errors": [], "files_verified": 0}
    errors = state["errors"]

    def err(msg: str) -> None:
        errors.append(f"{where}: {msg}")

    if not isinstance(raw, dict):
        err("entry must be an object")
        return state, None

    # --- scalar fields ------------------------------------------------------------
    eid = raw.get("id")
    if not _safe_name(eid):
        err(f"id is not a safe folder name: {eid!r}")
        eid = None
    else:
        state["id"] = eid
    folder = raw.get("folder")
    if not _safe_name(folder):
        err(f"folder is not a safe relative folder name: {folder!r}")
        folder = None
    else:
        state["folder"] = folder
    if eid and folder and folder != eid:
        err(f"folder {folder!r} must equal id {eid!r}")

    shot_no = raw.get("shot")
    if isinstance(shot_no, bool) or not isinstance(shot_no, int):
        err(f"shot must be an integer, got {shot_no!r}")
    line_index = raw.get("line_index")
    if isinstance(line_index, bool) or not isinstance(line_index, int) or line_index < 0:
        err(f"line_index must be a non-negative integer, got {line_index!r}")
    text = raw.get("text")
    if not isinstance(text, str):
        err(f"text must be a string, got {text!r}")
        text = None

    def finite(v) -> bool:
        return not isinstance(v, bool) and isinstance(v, (int, float)) and math.isfinite(v)

    ss, se = raw.get("song_start"), raw.get("song_end")
    times_ok = finite(ss) and finite(se)
    if not finite(ss):
        err(f"song_start must be a finite number, got {ss!r}")
    if not finite(se):
        err(f"song_end must be a finite number, got {se!r}")
    if times_ok and not se > ss:
        err(f"song_end ({se}) must be greater than song_start ({ss})")
        times_ok = False
    ls, le = raw.get("local_start"), raw.get("local_end")
    if not finite(ls):
        err(f"local_start must be a finite number, got {ls!r}")
        ls = None
    elif abs(ls) > 1e-9:
        err(f"local_start must be 0.0, got {ls!r}")
    if not finite(le):
        err(f"local_end must be a finite number, got {le!r}")
        le = None
    elif le <= 0:
        err(f"local_end must be positive, got {le!r}")
    if times_ok and le is not None and abs(le - (se - ss)) > TIME_TOL:
        err(f"local_end ({le}) must equal song_end - song_start ({se - ss}) within {TIME_TOL}")

    end_basis = raw.get("end_basis")
    if not isinstance(end_basis, str) or not end_basis.strip():
        err(f"end_basis must be a non-empty string, got {end_basis!r}")
    if raw.get("route") != ROUTE:
        err(f"route must be {ROUTE!r}, got {raw.get('route')!r}")
    if raw.get("approval") != APPROVAL:
        err(f"approval must be {APPROVAL!r}, got {raw.get('approval')!r}")

    files = raw.get("files")
    if not isinstance(files, list) or not files:
        err("files must be a non-empty array")
        files = []

    if eid is None or folder is None:
        return state, None

    # --- entry folder on disk --------------------------------------------------------
    entry_dir = output_dir / folder
    if _is_reparse(entry_dir):
        err(f"entry folder is a symlink/reparse point: {entry_dir}")
        return state, None
    if not entry_dir.is_dir():
        err(f"entry folder missing: {entry_dir}")
        return state, None
    for sub in ("work", "output"):
        p = entry_dir / sub
        if p.exists() or _is_reparse(p):
            err(f"pre-existing {sub!r} folder in entry folder (refused): {p}")

    disk_files, problems = _walk_entry(entry_dir)
    for prob in problems:
        err(prob)
    disk_keys = {_normkey(rel) for rel in disk_files}

    # --- listed files -------------------------------------------------------------------
    listed: list[tuple[str, Path, str, str, str]] = []  # (norm, abspath, sha, role, rel_in_entry)
    seen: dict[str, int] = {}
    for j, f in enumerate(files):
        fwhere = f"{where}.files[{j}]"
        if not isinstance(f, dict):
            err(f"{fwhere}: must be an object {{path, sha256, role}}")
            continue
        fp, fh, fr = f.get("path"), f.get("sha256"), f.get("role")
        try:
            norm = _safe_rel(fp, fwhere)
        except QueueError as exc:
            err(str(exc))
            continue
        parts = norm.split("/")
        if _normkey(parts[0]) != _normkey(folder):
            err(f"{fwhere}: path {fp!r} is not inside entry folder {folder!r}")
            continue
        rel = "/".join(parts[1:])
        if not rel:
            err(f"{fwhere}: path {fp!r} names the entry folder itself")
            continue
        if not isinstance(fh, str) or not HEX64.match(fh):
            err(f"{fwhere}: sha256 must be 64 hex characters, got {fh!r}")
            continue
        if not isinstance(fr, str) or fr not in FILE_ROLES:
            err(f"{fwhere}: role must be one of {list(FILE_ROLES)}, got {fr!r}")
            continue
        key = _normkey(norm)
        if key in seen:
            err(f"{fwhere}: duplicate file path {fp!r} (also files[{seen[key]}])")
            continue
        seen[key] = j
        listed.append((norm, entry_dir / rel, fh.lower(), fr, rel))

    listed_keys = {_normkey(rel) for *_x, rel in listed}
    for norm, _ab, _dg, _role, rel in listed:
        if _normkey(rel) not in disk_keys:
            err(f"listed file is missing on disk: {norm}")
    for rel in disk_files:
        if _normkey(rel) not in listed_keys:
            err(f"unexpected file in entry folder (not listed in the queue): {folder}/{rel}")

    verified = 0
    for norm, ab, digest, _role, rel in listed:
        if _normkey(rel) not in disk_keys:
            continue
        if _is_reparse(ab):
            err(f"file is a symlink/reparse point: {ab}")
            continue
        actual = sha256_file(ab)
        if actual != digest:
            err(f"sha256 mismatch for {norm}: queue says {digest}, file is {actual}")
            continue
        verified += 1
    state["files_verified"] = verified

    roles: dict[str, list[tuple[str, Path]]] = {}
    for norm, ab, _dg, role, _rel in listed:
        roles.setdefault(role, []).append((norm, ab))
    for role in SINGLE_ROLES:
        n = len(roles.get(role, []))
        if n != 1:
            err(f"expected exactly one file with role {role!r}, found {n}")
    n_mouths = len(roles.get("mouth", []))
    if n_mouths != len(MOUTH_SHAPES):
        err(f"expected {len(MOUTH_SHAPES)} mouth files (role 'mouth'), found {n_mouths}")

    if errors:
        return state, None

    # --- native load_shot validation -------------------------------------------------------
    try:
        shot = load_shot(entry_dir)
    except ValueError as exc:  # ShotError and friends
        err(f"native load_shot refused the entry folder: {exc}")
        return state, None
    except Exception as exc:
        err(f"native load_shot failed unexpectedly: {type(exc).__name__}: {exc}")
        return state, None

    # Local timing checks against shot.json.
    if ls is not None and abs(shot.start - ls) > TIME_TOL:
        err(f"shot.json start ({shot.start}) does not match local_start ({ls})")
    if shot.end is None:
        err("shot.json has no end; queue entries need a local end")
    elif le is not None and abs(shot.end - le) > TIME_TOL:
        err(f"shot.json end ({shot.end}) does not match local_end ({le})")

    # Native values promised by the schema for queue entries.
    if shot.cues_override is not None:
        err("queue entries cannot supply override timing")
    if shot.height != 720:
        err(f"shot.json output height must be 720 for queue entries, got {shot.height}")
    if shot.fps != 24:
        err(f"shot.json fps must be 24 for queue entries, got {shot.fps}")
    if shot.fit != "contain":
        err(f"shot.json output fit must be 'contain', got {shot.fit!r}")
    if tuple(shot.background) != (0, 0, 0):
        err(f"shot.json background must be #000000, got {shot.background}")
    if shot.isolate_vocals != "off":
        err(f"shot.json isolate_vocals must be 'off' for queue entries, got {shot.isolate_vocals!r}")
    if shot.bob_enabled:
        err("shot.json head_bob.enabled must be false for queue entries")
    if shot.blink_enabled:
        err("shot.json blink.enabled must be false for queue entries")

    # Output path: inside the entry's own output/ folder, native name pattern.
    expected_out_dir = entry_dir / "output"
    if not _same_path(shot.output.parent, expected_out_dir):
        err(f"native output path {shot.output} is not inside {expected_out_dir}")
    elif not shot.output.name.endswith(f"_lipsync_{shot.height}p.mp4"):
        err(f"native output name {shot.output.name!r} does not match the _lipsync_{shot.height}p.mp4 pattern")
    else:
        try:
            state["expected_output"] = shot.output.relative_to(output_dir).as_posix()
        except ValueError:
            err(f"native output path {shot.output} escaped output_dir {output_dir}")

    # Role <-> native file mapping: the hashed files must be the ones shot.json uses.
    mapping = (("shot_json", entry_dir / "shot.json"), ("character", shot.character),
               ("audio", shot.audio), ("vocal", shot.vocal), ("lyrics", shot.lyrics))
    for role, native_path in mapping:
        if native_path is None:
            err(f"shot.json resolved no file for role {role!r}")
            continue
        lst = roles.get(role, [])
        if len(lst) == 1 and not _same_path(lst[0][1], native_path):
            err(f"role {role!r} file {lst[0][0]!r} is not the file shot.json uses ({native_path.name})")
    mouth_native = {os.path.normcase(str(os.path.abspath(p))) for p in shot.mouths.values()}
    mouth_listed = {os.path.normcase(str(os.path.abspath(ab))) for _n, ab in roles.get("mouth", [])}
    if mouth_native != mouth_listed:
        err("role 'mouth' files do not match the mouths native load_shot resolved")

    # lyrics.txt must be exactly the entry text plus a newline.
    if text is not None and len(roles.get("lyrics", [])) == 1:
        lpath = roles["lyrics"][0][1]
        try:
            content = lpath.read_text(encoding="utf-8-sig")
        except (OSError, UnicodeDecodeError) as exc:
            err(f"cannot read lyrics file: {exc}")
        else:
            if content not in (text + "\n", text + "\r\n"):
                err("lyrics.txt content must be exactly the entry text plus a newline")

    # Both cuts cover the same declared source samples before frame padding.
    if le is not None:
        for role in ("audio", "vocal"):
            lst = roles.get(role, [])
            if len(lst) != 1:
                continue
            ab = lst[0][1]
            try:
                ch, sw, rate, dur = _wav_info(ab)
            except Exception as exc:
                err(f"{role} file is not a readable WAV: {exc}")
                continue
            if (ch, sw, rate) != (2, 2, 48000):
                err(f"{role} WAV must be 48 kHz stereo 16-bit, got {rate} Hz / {ch} ch / {sw * 8}-bit")
            if round(dur * rate) != round(le * rate):
                err(f"{role} WAV duration {dur:.7f}s differs from local_end {le}s on the sample grid")
            state[f"{role}_seconds"] = round(dur, 6)

        # Honest frame quantization: the native pipeline renders
        # round(local_end * fps) / fps seconds, not exactly local_end.
        fps = shot.fps
        if fps <= 0:
            err(f"fps must be positive, got {fps}")
            return state, None
        n_frames = boundary(le, fps)
        if shot.end is not None and window(shot.start, shot.end, fps) != (0, n_frames):
            err("native shot window and queue disagree on the frame grid")
        if n_frames <= 0:
            err(f"local_end {le}s rounds to zero native video frames at {fps} fps")
        quantized = n_frames / fps
        state["local_end"] = le
        state["height"] = shot.height
        state["fps"] = fps
        state["frames"] = n_frames
        state["rendered_seconds"] = round(quantized, 6)
        state["frame_quantization_delta_seconds"] = round(quantized - le, 6)

    if errors:
        return state, None
    state["valid"] = True
    parsed = {
        "id": eid, "folder": folder, "dir": entry_dir,
        "files": [(norm, ab, dg) for norm, ab, dg, _role, _rel in listed],
        "local_end": le, "text": text,
        "frames": state.get("frames"), "rendered_seconds": state.get("rendered_seconds"),
        "expected_output": state.get("expected_output"),
    }
    return state, parsed


# ---------------------------------------------------------------------------
# Run phase
# ---------------------------------------------------------------------------

def _real_render_entry(entry_dir: Path, *, height, isolate, log) -> Path:
    """Default renderer. Lazy: pipeline imports Pillow, so this import happens
    only for a real run, never for dry-run or validation."""
    from . import pipeline
    return pipeline.make_shot(entry_dir, height=height, isolate=isolate, log=log)


def _reverify_entry(ent: dict, result_manifest: Path) -> str | None:
    """Re-check one entry immediately before rendering it (TOCTOU guard)."""
    if result_manifest.exists():
        return f"result manifest already exists: {result_manifest}"
    d = ent["dir"]
    for sub in ("work", "output"):
        if (d / sub).exists():
            return f"pre-existing {sub!r} folder appeared in {d}"
    for _rel, ab, digest in ent["files"]:
        if not ab.is_file():
            return f"missing file before render: {ab}"
        if _is_reparse(ab):
            return f"symlink/reparse point appeared: {ab}"
        if sha256_file(ab) != digest:
            return f"hash changed before render: {ab}"
    current, problems = _walk_entry(d)
    if problems:
        return "; ".join(problems)
    expected = {_normkey(ab.relative_to(d).as_posix()) for _norm, ab, _digest in ent["files"]}
    if {_normkey(rel) for rel in current} != expected:
        return f"entry file set changed before render in {d}; new/missing files are refused"
    return None


def run_queue(queue_path: str | Path, *, dry_run: bool = False,
              isolate: str | None = None, approve_test: bool = False,
              log=None, render_entry=None, runtime_missing_fn=None) -> tuple[dict, int]:
    """Validate, then either report (dry-run) or render sequentially.

    Dependency injection: `render_entry(entry_dir, *, height, isolate, log)` and
    `runtime_missing_fn(isolate)` default to the real implementations; tests
    pass fakes explicitly (no monkeypatching of default args).
    Returns (payload dict, exit code). The payload is the single JSON object
    printed to stdout by main().
    """
    log = log if log is not None else (lambda m: None)
    check_runtime = runtime_missing_fn if runtime_missing_fn is not None else runtime_missing
    renderer = render_entry if render_entry is not None else _real_render_entry

    report = validate_queue(queue_path)
    mode = "dry-run" if dry_run else "run"
    base = {
        "schema": RESULT_SCHEMA,
        "mode": mode,
        "signed_by": SIGNED_BY,
        "created": datetime.now(timezone.utc).isoformat(),
        "queue_path": str(report["queue_path"]),
        "queue_sha256": report["queue_sha256"],
        "local_only": True,
        "api_calls": 0,
        "renders": 0,
    }
    if report["output_dir"] is not None:
        base["output_dir"] = str(report["output_dir"])
    if report["result_manifest"] is not None:
        base["result_manifest"] = str(report["result_manifest"])

    # --- validation failure: creates nothing, no result ------------------------
    if not report["ok"]:
        payload = {**base, "ok": False, "valid": False, "errors": report["errors"],
                   "entries": report["entries"], "sources": report["sources"],
                   "result_manifest_created": False}
        if dry_run:
            missing = check_runtime(isolate)
            payload["runtime_ready"] = not missing
            payload["missing_prerequisites"] = missing
        return payload, 2

    parsed = report["_parsed"]
    output_dir: Path = parsed["output_dir"]
    result_manifest: Path = parsed["result_manifest"]

    # --- dry-run: report only, create nothing ------------------------------------
    if dry_run:
        missing = check_runtime(isolate)
        payload = {**base, "ok": True, "valid": True, "errors": [],
                   "runtime_ready": not missing, "missing_prerequisites": missing,
                   "isolate_override": isolate,
                   "entries": report["entries"], "sources": report["sources"],
                   "result_manifest_created": False,
                   "note": ("Rendered duration is quantized to whole frames by the native "
                            "pipeline (round(local_end*fps)/fps); see per-entry "
                            "frame_quantization_delta_seconds. Dry-run created nothing.")}
        return payload, 0

    # --- actual run ----------------------------------------------------------------
    if not approve_test:
        return {**base, "ok": False, "valid": False, "result_manifest_created": False,
                "errors": ["An actual render run requires the explicit --approve-test flag. "
                           "Nothing was rendered; no result manifest was created."],
                "entries": report["entries"]}, 2
    missing = check_runtime(isolate)
    if missing:
        # Pre-render validation failure: no result manifest is created.
        return {**base, "ok": False, "valid": False, "result_manifest_created": False,
                "runtime_ready": False, "missing_prerequisites": missing,
                "errors": ["Runtime prerequisites are missing; refusing to start rendering "
                           "(a pre-render validation failure creates no result):"] + missing,
                "entries": report["entries"]}, 2
    if result_manifest.exists():
        return {**base, "ok": False, "valid": False, "result_manifest_created": False,
                "errors": [f"result manifest already exists; refusing to overwrite: {result_manifest}"],
                "entries": report["entries"]}, 2

    entries = parsed["entries"]
    completed: list[dict] = []
    failed: list[dict] = []
    renders = 0
    stop_index = len(entries)
    for i, ent in enumerate(entries):
        problem = _reverify_entry(ent, result_manifest)
        if problem is None:
            log(f"[{i + 1}/{len(entries)}] rendering {ent['id']} ...")
            renders += 1
            try:
                run = uuid4().hex
                mark = receipt.active_run.set(run)
                try:
                    output = renderer(ent["dir"], height=None, isolate=isolate, log=log)
                finally:
                    receipt.active_run.reset(mark)
                out_path = Path(output)
                if not _is_within(out_path, ent["dir"]):
                    raise QueueError(f"renderer returned an output outside the entry folder: {out_path}")
                if not out_path.is_file():
                    raise QueueError(f"renderer returned no output file: {out_path}")
                if Path(os.path.abspath(out_path)) != output_dir / ent["expected_output"]:
                    raise QueueError("renderer returned the wrong file")
                if any(sha256_file(p) != h for _, p, h in ent["files"]):
                    raise QueueError("entry changed while rendering")
                from .pipeline import inputs
                shot = load_shot(ent["dir"])
                if isolate:
                    shot.isolate_vocals = isolate
                digest = receipt.checked(shot, inputs(shot), run, ent["frames"])
            except Exception as exc:  # stop on the first failure; never retry, never delete
                problem = f"{type(exc).__name__}: {exc}"
                log(f"ERROR rendering {ent['id']}: {problem}")
            else:
                completed.append({
                    "id": ent["id"], "folder": ent["folder"],
                    "output": out_path.resolve().relative_to(output_dir.resolve()).as_posix(),
                    "output_sha256": digest,
                    "expected_frames": ent["frames"],
                    "expected_seconds": ent["rendered_seconds"],
                })
                log(f"[{i + 1}/{len(entries)}] {ent['id']} done: {out_path}")
                continue
        failed.append({"id": ent["id"], "folder": ent["folder"], "error": problem})
        stop_index = i + 1
        log(f"stopping on first failure at {ent['id']}; no retry, no delete; "
            "partial output preserved for manual recovery")
        break
    # An earlier file may have changed while later jobs were rendering.
    for item in completed.copy():
        path = output_dir / item["output"]
        try:
            intact = (not _is_reparse(path.parent) and not _is_reparse(path)
                      and path.is_file() and sha256_file(path) == item["output_sha256"])
        except OSError:
            intact = False
        if not intact:
            completed.remove(item)
            failed.append({"id": item["id"], "folder": item["folder"],
                           "error": "output changed before manifest completion"})
    not_run = [{"id": e["id"], "folder": e["folder"]} for e in entries[stop_index:]]

    payload = {**base, "ok": not failed, "valid": not failed, "renders": renders,
               "runtime_ready": True, "missing_prerequisites": [],
               "isolate_override": isolate,
               "completed": completed, "failed": failed, "not_run": not_run,
               "entries": report["entries"], "result_manifest_created": True,
               "note": ("expected_frames/expected_seconds are the native whole-frame "
                        "quantization of local_end, not a measured output duration.")}
    try:
        with open(result_manifest, "x", encoding="utf-8") as f:  # exclusive create
            json.dump(payload, f, indent=2, ensure_ascii=False)
            f.write("\n")
    except FileExistsError:
        return {**payload, "ok": False, "result_manifest_created": False,
                "errors": [f"result manifest appeared during the run; refusing to overwrite: "
                           f"{result_manifest}"]}, 2
    except OSError as exc:
        return {**payload, "ok": False, "result_manifest_created": False,
                "errors": [f"could not create the result manifest: {exc}"]}, 2
    log(f"result manifest written: {result_manifest}")
    return payload, (0 if not failed else 1)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main(argv=None) -> int:
    p = argparse.ArgumentParser(
        prog="lipsync.queue",
        description="Validate and run an item 4(d) Lip Sync Studio queue (aaa-lipsync-queue-v1). "
                    "Stdout is exactly one JSON object; logs go to stderr.")
    p.add_argument("queue", help="path to the cutter-produced queue.json")
    p.add_argument("--dry-run", action="store_true",
                   help="validate only; create nothing; print a JSON report")
    p.add_argument("--isolate", choices=["auto", "on", "off"],
                   help="override isolate_vocals (queue entries ship 'off')")
    p.add_argument("--approve-test", action="store_true",
                   help="explicit attestation required for an actual test render run")
    args = p.parse_args(argv)

    def log(msg: str) -> None:
        print(msg, file=sys.stderr, flush=True)

    try:
        payload, code = run_queue(args.queue, dry_run=args.dry_run,
                                 isolate=args.isolate, approve_test=args.approve_test,
                                 log=log)
    except QueueError as exc:
        payload, code = {"schema": RESULT_SCHEMA,
                         "mode": "dry-run" if args.dry_run else "run",
                         "signed_by": SIGNED_BY, "ok": False,
                         "errors": [str(exc)]}, 2
    except Exception as exc:  # stdout must never be left without its single JSON object
        payload, code = {"schema": RESULT_SCHEMA,
                         "mode": "dry-run" if args.dry_run else "run",
                         "signed_by": SIGNED_BY, "ok": False,
                         "errors": [f"internal error: {type(exc).__name__}: {exc}"]}, 1
    sys.stdout.write(json.dumps(payload, indent=2) + "\n")
    sys.stdout.flush()
    return code


if __name__ == "__main__":
    sys.exit(main())
