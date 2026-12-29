"""Item 4(d) queue consumer tests — Vibe Computer Code, 2026-12-18.

Synthetic only: no real song material, no real render, no Rhubarb, no API
calls, no network. This module deliberately does NOT import tests.helpers
(Pillow) so it also runs under a Python without Pillow, proving the lazy
imports. Fake renderers are injected through run_queue's parameters.
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
import wave
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from lipsync import MOUTH_SHAPES, tools  # noqa: E402
from lipsync import queue as lsq  # noqa: E402

RATE = 48000


def _sha(p: Path) -> str:
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def write_wav(path: Path, seconds: float, rate: int = RATE, channels: int = 2) -> None:
    n = int(round(seconds * rate))
    with wave.open(str(path), "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(b"\x00\x00" * channels * n)


DEFAULT_SPECS = [
    ("S1_L1", 1, 0, "la la la", 1.0, 3.0),     # local_end 2.0  -> 48 frames, delta 0
    ("S1_L2", 1, 1, "la la", 3.0, 5.51),        # local_end 2.51 -> 60 frames, delta -0.01
    ("S1_L3", 1, 2, "la", 5.51, 8.0),           # local_end 2.49 -> 60 frames, delta +0.01
]


def build_queue(root: Path, specs=None) -> dict:
    """Create a fully valid synthetic queue under root/. Returns a handle dict."""
    root = Path(root)
    out = root / "out"
    out.mkdir(parents=True)
    src = root / "sources"
    src.mkdir()
    sources = {}
    for key, name, content in (("shotlist", "shotlist.json", b'{"shots": []}'),
                               ("lrc", "timing.lrc", b"[00:01.00] la la la\n"),
                               ("audio", "song.wav", None),
                               ("vocal_stem", "vocal.wav", None)):
        p = src / name
        if content is None:
            write_wav(p, 30.0)
        else:
            p.write_bytes(content)
        sources[key] = {"path": str(p), "sha256": _sha(p)}
    if specs is None:
        specs = DEFAULT_SPECS
    entries = []
    for eid, shot_no, line_index, text, ss, se in specs:
        le = se - ss
        d = out / eid
        (d / "mouths").mkdir(parents=True)
        (d / "character.png").write_bytes(b"\x89PNG\r\n\x1a\nfake-char-" + eid.encode())
        for s in MOUTH_SHAPES:
            (d / "mouths" / f"{s}.png").write_bytes(b"\x89PNG\r\n\x1a\nfake-mouth-" + s.encode())
        write_wav(d / "song.wav", le)
        write_wav(d / "vocal.wav", le)
        (d / "lyrics.txt").write_text(text + "\n", encoding="utf-8")
        shot_json = {
            "character": "character.png", "audio": "song.wav", "vocal": "vocal.wav",
            "lyrics": "lyrics.txt", "mouths_folder": "mouths",
            "start": 0, "end": le,
            "mouth": {"x": 100, "y": 100, "scale": 1.0, "anchor": "center"},
            "output": {"height": 720, "fps": 24, "fit": "contain", "background": "#000000"},
            "isolate_vocals": "off",
            "head_bob": {"enabled": False},
            "blink": {"enabled": False},
        }
        (d / "shot.json").write_text(json.dumps(shot_json, indent=2), encoding="utf-8")
        files = []
        for p in sorted(d.rglob("*")):
            if not p.is_file():
                continue
            rel = p.relative_to(out).as_posix()
            if p.name == "shot.json":
                role = "shot_json"
            elif p.name == "character.png":
                role = "character"
            elif p.name == "song.wav":
                role = "audio"
            elif p.name == "vocal.wav":
                role = "vocal"
            elif p.name == "lyrics.txt":
                role = "lyrics"
            else:
                role = "mouth"
            files.append({"path": rel, "sha256": _sha(p), "role": role})
        entries.append({
            "id": eid, "shot": shot_no, "line_index": line_index, "text": text,
            "song_start": ss, "song_end": se,
            "end_basis": "synthetic next-start derivation (test)",
            "folder": eid, "local_start": 0.0, "local_end": le,
            "files": files, "route": "LIP_SYNC_STUDIO",
            "approval": "TEST_ONLY__NOT_APPROVED",
        })
    queue = {
        "schema": "aaa-lipsync-queue-v1",
        "signed_by": "Vibe Computer Code",
        "created": "2026-12-18T12:00:00+00:00",
        "output_dir": str(out.resolve()),
        "result_manifest": str((out / "result-manifest.json").resolve()),
        "sources": sources,
        "entries": entries,
    }
    handle = {"root": root, "out": out, "queue": queue,
              "queue_path": out / "queue.json"}
    save_queue(handle)
    return handle


def save_queue(handle: dict) -> None:
    handle["queue_path"].write_text(json.dumps(handle["queue"], indent=2), encoding="utf-8")


def rehash(handle: dict, rel_path: str) -> None:
    """Update one listed file's sha256 after a test modified it on disk."""
    digest = _sha(handle["out"] / rel_path)
    for e in handle["queue"]["entries"]:
        for f in e["files"]:
            if f["path"].replace("\\", "/") == rel_path:
                f["sha256"] = digest
    save_queue(handle)


def drawn_queue(handle):
    """Upgrade placeholder pictures for verified renders. No recording or model."""
    from tests.helpers import make_art
    for entry in handle["queue"]["entries"]:
        make_art(handle["out"]/entry["folder"], (320, 180), (20, 20))
        for item in entry["files"]:
            item["sha256"] = _sha(handle["out"]/item["path"])
    save_queue(handle)


def synthetic_render(entry_dir, **kwargs):
    from unittest.mock import patch
    from lipsync import pipeline, cues
    def timing(_vocal, path, *_):
        script = [cues.Cue(0, "X"), cues.Cue(.125, "D"), cues.Cue(.25, "A")]
        cues.write_tsv(script, path)
        return script
    with patch.object(tools, "rhubarb", return_value="unused"), \
            patch.object(pipeline.audio, "run_rhubarb", side_effect=timing):
        return pipeline.make_shot(entry_dir, **kwargs)


def snapshot(root: Path) -> dict:
    snap = {}
    for p in sorted(Path(root).rglob("*")):
        snap[str(p.relative_to(root))] = (_sha(p) if p.is_file() else "<dir>")
    return snap


def run_cli(*args) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-m", "lipsync.queue", *map(str, args)],
                          cwd=REPO, capture_output=True, text=True)


def payload_of(proc: subprocess.CompletedProcess) -> dict:
    """Parse stdout as exactly one JSON object (the adapter contract)."""
    text = proc.stdout
    value, end = json.JSONDecoder().raw_decode(text)
    if text[end:].strip():
        raise AssertionError(f"extra text after the JSON object on stdout: {text[end:]!r}")
    if not isinstance(value, dict):
        raise AssertionError("stdout JSON is not an object")
    return value


def all_errors(payload: dict) -> str:
    parts = list(payload.get("errors", []))
    for e in payload.get("entries", []):
        parts.extend(e.get("errors", []))
    for s in payload.get("sources", []):
        parts.extend(s.get("errors", []))
    return "\n".join(str(p) for p in parts)


class DryRunCLI(unittest.TestCase):
    """CLI-level dry-run tests via `python -m lipsync.queue` (subprocess)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.h = build_queue(Path(self.tmp.name))

    def test_valid_dry_run_single_json_and_creates_nothing(self):
        before = snapshot(self.h["root"])
        proc = run_cli(self.h["queue_path"], "--dry-run")
        self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
        payload = payload_of(proc)
        self.assertEqual(payload["mode"], "dry-run")
        self.assertEqual(payload["schema"], "aaa-lipsync-result-v1")
        self.assertEqual(payload["signed_by"], "Vibe Computer Code")
        self.assertEqual(payload["renders"], 0)
        self.assertIs(payload["local_only"], True)
        self.assertEqual(payload["api_calls"], 0)
        self.assertIs(payload["valid"], True)
        self.assertIs(payload["ok"], True)
        self.assertEqual(payload["queue_sha256"], _sha(self.h["queue_path"]))
        self.assertTrue(payload["queue_path"].endswith("queue.json"))
        self.assertIs(payload["result_manifest_created"], False)
        self.assertEqual(len(payload["entries"]), 3)
        for e in payload["entries"]:
            self.assertIs(e["valid"], True, e)
            self.assertEqual(e["files_verified"], 14, e)
        # honest runtime reporting matches an in-process computation
        missing = lsq.runtime_missing(None)
        self.assertEqual(payload["missing_prerequisites"], missing)
        self.assertEqual(payload["runtime_ready"], not missing)
        # dry-run created nothing anywhere under the queue root
        self.assertEqual(snapshot(self.h["root"]), before)
        self.assertFalse((self.h["out"] / "result-manifest.json").exists())
        for eid, *_ in DEFAULT_SPECS:
            self.assertFalse((self.h["out"] / eid / "work").exists())
            self.assertFalse((self.h["out"] / eid / "output").exists())

    def test_subframe_entry_is_refused(self):
        with tempfile.TemporaryDirectory() as td:
            handle = build_queue(Path(td), specs=[("S1_L0", 1, 0, "tiny", 1.0, 1.001)])
            proc = run_cli(handle["queue_path"], "--dry-run")
            self.assertEqual(proc.returncode, 2, proc.stderr + proc.stdout)
            payload = payload_of(proc)
            self.assertIs(payload["valid"], False)
            self.assertIn("zero native video frames", all_errors(payload))
            self.assertFalse((handle["out"] / "result-manifest.json").exists())

    def test_dry_run_reports_missing_runtime_honestly(self):
        proc = run_cli(self.h["queue_path"], "--dry-run")
        payload = payload_of(proc)
        try:
            tools.rhubarb()
            has_rhubarb = True
        except tools.ToolMissing:
            has_rhubarb = False
        if not has_rhubarb:
            self.assertIs(payload["runtime_ready"], False)
            self.assertTrue(any("rhubarb" in m.lower()
                                for m in payload["missing_prerequisites"]), payload)

    def test_isolate_on_reports_demucs_prerequisite(self):
        proc = run_cli(self.h["queue_path"], "--dry-run", "--isolate", "on")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        payload = payload_of(proc)
        self.assertEqual(payload["missing_prerequisites"], lsq.runtime_missing("on"))
        if tools.demucs_command() is None:
            self.assertTrue(any("demucs" in m.lower()
                                for m in payload["missing_prerequisites"]), payload)

    def test_frame_quantization_reported_honestly(self):
        proc = run_cli(self.h["queue_path"], "--dry-run")
        payload = payload_of(proc)
        by_id = {e["id"]: e for e in payload["entries"]}
        # local_end 2.0 -> exactly 48 frames
        self.assertEqual(by_id["S1_L1"]["frames"], 48)
        self.assertEqual(by_id["S1_L1"]["rendered_seconds"], 2.0)
        self.assertEqual(by_id["S1_L1"]["frame_quantization_delta_seconds"], 0.0)
        # local_end 2.51 -> round(2.51*24)=60 frames -> 2.5 s rendered, delta -0.01
        self.assertEqual(by_id["S1_L2"]["frames"], 60)
        self.assertEqual(by_id["S1_L2"]["rendered_seconds"], 2.5)
        self.assertAlmostEqual(by_id["S1_L2"]["frame_quantization_delta_seconds"], -0.01, places=6)
        self.assertIn("quantiz", payload["note"].lower())

    def test_tampered_entry_file_hash_fails(self):
        target = self.h["out"] / "S1_L1" / "character.png"
        target.write_bytes(target.read_bytes() + b"tamper")
        proc = run_cli(self.h["queue_path"], "--dry-run")
        self.assertEqual(proc.returncode, 2)
        payload = payload_of(proc)
        self.assertIs(payload["valid"], False)
        self.assertIn("sha256 mismatch", all_errors(payload))
        self.assertFalse((self.h["out"] / "result-manifest.json").exists())

    def test_tampered_source_hash_fails(self):
        src = Path(self.h["queue"]["sources"]["audio"]["path"])
        src.write_bytes(src.read_bytes() + b"tamper")
        proc = run_cli(self.h["queue_path"], "--dry-run")
        self.assertEqual(proc.returncode, 2)
        payload = payload_of(proc)
        self.assertIn("sha256 mismatch", all_errors(payload))

    def test_unsafe_paths_rejected(self):
        cases = []

        def bad_file_path(path):
            def mut(h):
                h["queue"]["entries"][0]["files"][0]["path"] = path
            return mut

        def bad_folder(folder):
            def mut(h):
                h["queue"]["entries"][0]["folder"] = folder
            return mut

        def bad_id(eid):
            def mut(h):
                h["queue"]["entries"][0]["id"] = eid
            return mut

        cases.append(("parent escape", bad_file_path("../evil.png")))
        cases.append(("backslash parent escape", bad_file_path("..\\evil.png")))
        cases.append(("absolute posix", bad_file_path("/etc/passwd")))
        cases.append(("absolute drive", bad_file_path("C:/evil.png")))
        cases.append(("folder dotdot", bad_folder("..")))
        cases.append(("id with separator", bad_id("A/B")))
        for name, mut in cases:
            with self.subTest(name=name):
                with tempfile.TemporaryDirectory() as td:
                    h = build_queue(Path(td))
                    mut(h)
                    save_queue(h)
                    proc = run_cli(h["queue_path"], "--dry-run")
                    self.assertEqual(proc.returncode, 2, name)
                    payload = payload_of(proc)
                    self.assertIs(payload["valid"], False, name)
                    self.assertFalse((h["out"] / "result-manifest.json").exists(), name)

    def test_unexpected_file_rejected(self):
        (self.h["out"] / "S1_L1" / "extra.txt").write_text("surprise")
        proc = run_cli(self.h["queue_path"], "--dry-run")
        self.assertEqual(proc.returncode, 2)
        self.assertIn("unexpected file", all_errors(payload_of(proc)))

    def test_missing_listed_file_rejected(self):
        (self.h["out"] / "S1_L1" / "mouths" / "B.png").unlink()
        proc = run_cli(self.h["queue_path"], "--dry-run")
        self.assertEqual(proc.returncode, 2)
        self.assertIn("missing on disk", all_errors(payload_of(proc)))

    def test_duplicate_id_and_files_rejected(self):
        h = self.h
        h["queue"]["entries"][1] = json.loads(json.dumps(h["queue"]["entries"][0]))
        save_queue(h)
        proc = run_cli(h["queue_path"], "--dry-run")
        self.assertEqual(proc.returncode, 2)
        errors = all_errors(payload_of(proc))
        self.assertIn("duplicate entry id", errors)
        self.assertIn("duplicate file path", errors)

    def test_preexisting_work_output_result_rejected(self):
        for name, make in (
            ("work", lambda h: (h["out"] / "S1_L1" / "work").mkdir()),
            ("output", lambda h: (h["out"] / "S1_L1" / "output").mkdir()),
            ("result", lambda h: (h["out"] / "result-manifest.json").write_text("{}")),
        ):
            with self.subTest(name=name):
                with tempfile.TemporaryDirectory() as td:
                    h = build_queue(Path(td))
                    make(h)
                    proc = run_cli(h["queue_path"], "--dry-run")
                    self.assertEqual(proc.returncode, 2, name)
                    payload = payload_of(proc)
                    self.assertIs(payload["valid"], False, name)
                    self.assertIs(payload["result_manifest_created"], False, name)

    def test_unexpected_top_level_item_rejected(self):
        (self.h["out"] / "notes.txt").write_text("not allowed")
        proc = run_cli(self.h["queue_path"], "--dry-run")
        self.assertEqual(proc.returncode, 2)
        self.assertIn("unexpected item in output_dir", all_errors(payload_of(proc)))

    def test_queue_outside_output_dir_rejected(self):
        outside = self.h["root"] / "queue.json"
        outside.write_text(self.h["queue_path"].read_text())
        proc = run_cli(outside, "--dry-run")
        self.assertEqual(proc.returncode, 2)
        self.assertIn("directly inside output_dir", all_errors(payload_of(proc)))

    def test_native_load_shot_and_value_checks(self):
        def corrupt_shot_json(h):
            (h["out"] / "S1_L1" / "shot.json").write_text('{"mouth": {"x": 1,}}')
            rehash(h, "S1_L1/shot.json")

        def end_mismatch(h):
            p = h["out"] / "S1_L1" / "shot.json"
            cfg = json.loads(p.read_text())
            cfg["end"] = 9.0
            p.write_text(json.dumps(cfg))
            rehash(h, "S1_L1/shot.json")

        def isolate_on(h):
            p = h["out"] / "S1_L1" / "shot.json"
            cfg = json.loads(p.read_text())
            cfg["isolate_vocals"] = "on"
            p.write_text(json.dumps(cfg))
            rehash(h, "S1_L1/shot.json")

        def height_1080(h):
            p = h["out"] / "S1_L1" / "shot.json"
            cfg = json.loads(p.read_text())
            cfg["output"]["height"] = 1080
            p.write_text(json.dumps(cfg))
            rehash(h, "S1_L1/shot.json")

        def lyrics_mismatch(h):
            (h["out"] / "S1_L1" / "lyrics.txt").write_text("different words\n")
            rehash(h, "S1_L1/lyrics.txt")

        def wav_mono_16k(h):
            write_wav(h["out"] / "S1_L1" / "song.wav", 2.0, rate=16000, channels=1)
            rehash(h, "S1_L1/song.wav")

        def wav_wrong_duration(h):
            write_wav(h["out"] / "S1_L1" / "vocal.wav", 1.0)
            rehash(h, "S1_L1/vocal.wav")

        for name, mut, needle in (
            ("corrupt shot.json", corrupt_shot_json, "load_shot"),
            ("end mismatch", end_mismatch, "does not match local_end"),
            ("isolate on", isolate_on, "isolate_vocals"),
            ("height 1080", height_1080, "height"),
            ("lyrics mismatch", lyrics_mismatch, "lyrics.txt content"),
            ("wav mono 16k", wav_mono_16k, "48 kHz stereo 16-bit"),
            ("wav wrong duration", wav_wrong_duration, "local_end"),
        ):
            with self.subTest(name=name):
                with tempfile.TemporaryDirectory() as td:
                    h = build_queue(Path(td))
                    mut(h)
                    proc = run_cli(h["queue_path"], "--dry-run")
                    self.assertEqual(proc.returncode, 2, name)
                    self.assertIn(needle, all_errors(payload_of(proc)), name)

    def test_symlink_rejected(self):
        try:
            os.symlink(self.h["out"] / "S1_L1" / "character.png",
                       self.h["out"] / "S1_L1" / "link.png")
        except OSError as exc:
            self.skipTest(f"cannot create symlinks on this Windows account: {exc}")
        proc = run_cli(self.h["queue_path"], "--dry-run")
        self.assertEqual(proc.returncode, 2)
        errors = all_errors(payload_of(proc)).lower()
        self.assertTrue("reparse" in errors or "symlink" in errors or "unexpected" in errors, errors)

    def test_run_without_approve_test_refused(self):
        before = snapshot(self.h["root"])
        proc = run_cli(self.h["queue_path"])  # no --dry-run, no --approve-test
        self.assertEqual(proc.returncode, 2)
        payload = payload_of(proc)
        self.assertEqual(payload["mode"], "run")
        self.assertIs(payload["ok"], False)
        self.assertIn("--approve-test", all_errors(payload))
        self.assertEqual(payload["renders"], 0)
        self.assertEqual(snapshot(self.h["root"]), before)
        self.assertFalse((self.h["out"] / "result-manifest.json").exists())


class RunWithInjectedFakes(unittest.TestCase):
    """In-process run-phase tests using dependency injection (no monkeypatching)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.h = build_queue(Path(self.tmp.name))
        self.no_log = lambda m: None

    def _run(self, **kw):
        kw.setdefault("log", self.no_log)
        return lsq.run_queue(self.h["queue_path"], **kw)

    def test_run_refused_when_runtime_missing(self):
        payload, code = self._run(approve_test=True,
                                  runtime_missing_fn=lambda iso: ["Rhubarb missing (fake)"])
        self.assertEqual(code, 2)
        self.assertIs(payload["ok"], False)
        self.assertIs(payload["runtime_ready"], False)
        self.assertEqual(payload["missing_prerequisites"], ["Rhubarb missing (fake)"])
        self.assertIs(payload["result_manifest_created"], False)
        self.assertFalse((self.h["out"] / "result-manifest.json").exists())
        for eid, *_ in DEFAULT_SPECS:
            self.assertFalse((self.h["out"] / eid / "work").exists())

    def test_fake_renderer_stops_on_first_failure_no_retry(self):
        drawn_queue(self.h)
        calls = []

        def fake(entry_dir, *, height, isolate, log):
            calls.append(Path(entry_dir).name)
            if len(calls) == 2:
                raise RuntimeError("boom (synthetic)")
            return synthetic_render(entry_dir, height=height, isolate=isolate, log=log)

        payload, code = self._run(approve_test=True, render_entry=fake,
                                  runtime_missing_fn=lambda iso: [])
        self.assertEqual(code, 1)
        # sequential, stopped on first failure, no retry, third never attempted
        self.assertEqual(calls, ["S1_L1", "S1_L2"])
        self.assertEqual(payload["renders"], 2)
        self.assertEqual([c["id"] for c in payload["completed"]], ["S1_L1"])
        self.assertEqual([f["id"] for f in payload["failed"]], ["S1_L2"])
        self.assertIn("boom (synthetic)", payload["failed"][0]["error"])
        self.assertEqual([n["id"] for n in payload["not_run"]], ["S1_L3"])
        self.assertIs(payload["local_only"], True)
        self.assertEqual(payload["api_calls"], 0)
        # completed entry carries an output hash and honest expected duration
        comp = payload["completed"][0]
        out_rel = comp["output"]
        self.assertEqual(comp["output_sha256"], _sha(self.h["out"] / out_rel))
        self.assertEqual(comp["expected_frames"], 48)
        self.assertEqual(comp["expected_seconds"], 2.0)
        # result manifest created exclusively, content identical to the payload
        manifest = self.h["out"] / "result-manifest.json"
        self.assertTrue(manifest.is_file())
        self.assertEqual(json.loads(manifest.read_text(encoding="utf-8")), payload)
        # partial output preserved for manual recovery
        self.assertTrue((self.h["out"] / out_rel).is_file())
        self.assertFalse((self.h["out"] / "S1_L3" / "work").exists())

    def test_fake_renderer_success_then_rerun_refused(self):
        drawn_queue(self.h)
        fake = synthetic_render

        payload, code = self._run(approve_test=True, render_entry=fake,
                                  runtime_missing_fn=lambda iso: [])
        self.assertEqual(code, 0, payload)
        self.assertIs(payload["ok"], True)
        self.assertEqual(len(payload["completed"]), 3)
        self.assertEqual(payload["failed"], [])
        self.assertEqual(payload["not_run"], [])
        manifest = self.h["out"] / "result-manifest.json"
        first_hash = _sha(manifest)
        # a second run must be refused (pre-existing output dirs + manifest), no overwrite
        payload2, code2 = self._run(approve_test=True, render_entry=fake,
                                    runtime_missing_fn=lambda iso: [])
        self.assertEqual(code2, 2)
        self.assertIs(payload2["ok"], False)
        self.assertEqual(_sha(manifest), first_hash, "result manifest was overwritten")
        errors = all_errors(payload2)
        self.assertTrue("output" in errors or "result manifest" in errors, errors)

    def test_result_manifest_exclusive_no_overwrite(self):
        manifest = self.h["out"] / "result-manifest.json"
        manifest.write_text("sentinel — do not overwrite")
        payload, code = self._run(approve_test=True,
                                  render_entry=lambda *a, **k: self.fail("must not render"),
                                  runtime_missing_fn=lambda iso: [])
        self.assertEqual(code, 2)
        self.assertIs(payload["result_manifest_created"], False)
        self.assertEqual(manifest.read_text(), "sentinel — do not overwrite")

    def test_renderer_output_outside_entry_refused(self):
        def fake(entry_dir, *, height, isolate, log):
            outside = self.h["root"] / "escape.mp4"
            outside.write_bytes(b"nope")
            return outside

        payload, code = self._run(approve_test=True, render_entry=fake,
                                  runtime_missing_fn=lambda iso: [])
        self.assertEqual(code, 1)
        self.assertEqual([f["id"] for f in payload["failed"]], ["S1_L1"])
        self.assertIn("outside the entry folder", payload["failed"][0]["error"])
        self.assertEqual([n["id"] for n in payload["not_run"]], ["S1_L2", "S1_L3"])

    def test_hash_change_between_validation_and_render_detected(self):
        # _reverify_entry is the TOCTOU guard run immediately before each render.
        report = lsq.validate_queue(self.h["queue_path"])
        self.assertTrue(report["ok"], report["errors"])
        ent = report["_parsed"]["entries"][1]
        target = self.h["out"] / "S1_L2" / "character.png"
        target.write_bytes(target.read_bytes() + b"late tamper")
        problem = lsq._reverify_entry(ent, self.h["out"] / "result-manifest.json")
        self.assertIsNotNone(problem)
        self.assertIn("hash changed", problem)

    def test_new_file_between_validation_and_render_detected(self):
        report = lsq.validate_queue(self.h["queue_path"])
        self.assertTrue(report["ok"], report["errors"])
        ent = report["_parsed"]["entries"][0]
        (self.h["out"] / "S1_L1" / "cues_override.tsv").write_text("0.00\tA\n", encoding="utf-8")
        problem = lsq._reverify_entry(ent, self.h["out"] / "result-manifest.json")
        self.assertIsNotNone(problem)
        self.assertIn("file set changed", problem)


if __name__ == "__main__":
    unittest.main()
