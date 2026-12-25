"""Focused no-overwrite guard tests — Vibe Computer Code, 2026-12-18.

Synthetic only. Pillow-dependent tests skip honestly when Pillow is absent;
FFmpeg-dependent behavior tests skip when FFmpeg is absent. Source-text flag
checks read the .py files directly, so they run anywhere.
"""

from __future__ import annotations

import importlib.util
import os
import tempfile
import unittest
import wave
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
import sys
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from lipsync import audio, tools  # noqa: E402
from lipsync.cues import Cue, write_tsv  # noqa: E402

HAS_PIL = importlib.util.find_spec("PIL") is not None


def _have_ffmpeg() -> bool:
    try:
        tools.ffmpeg()
        return True
    except tools.ToolMissing:
        return False


def _write_wav(path: Path, seconds: float = 1.0, rate: int = 48000, channels: int = 2) -> None:
    n = int(round(seconds * rate))
    with wave.open(str(path), "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(b"\x00\x00" * channels * n)


def _source(name: str) -> str:
    return (REPO / "lipsync" / name).read_text(encoding="utf-8")


class WriteTsvGuard(unittest.TestCase):
    def test_exclusive_create_and_content(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "cues.tsv"
            write_tsv([Cue(0.0, "X"), Cue(0.5, "D")], p)
            self.assertEqual(p.read_text(encoding="utf-8"), "0.00\tX\n0.50\tD\n")
            with self.assertRaises(ValueError):
                write_tsv([Cue(0.0, "A")], p)
            self.assertEqual(p.read_text(encoding="utf-8"), "0.00\tX\n0.50\tD\n",
                             "existing cues file was modified")

    def test_source_uses_exclusive_mode(self):
        src = _source("cues.py")
        self.assertIn('"x"', src)
        self.assertNotIn("write_text", src.split("def write_tsv")[1])


class AudioGuards(unittest.TestCase):
    def test_ffmpeg_no_clobber_flags_in_source(self):
        src = _source("audio.py")
        self.assertNotIn('"-y"', src)
        self.assertGreaterEqual(src.count('"-n"'), 2)  # cut_segment + to_mono16k
        self.assertNotIn("rmtree", src)                 # isolate_vocals never deletes
        self.assertNotIn("import shutil", src)

    @unittest.skipUnless(_have_ffmpeg(), "FFmpeg not found")
    def test_cut_segment_refuses_existing_then_works_fresh(self):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            src = td / "src.wav"
            _write_wav(src, 1.0)
            dst = td / "cut.wav"
            dst.write_bytes(b"sentinel")
            with self.assertRaises(ValueError):
                audio.cut_segment(src, dst, 0.0, 0.5)
            self.assertEqual(dst.read_bytes(), b"sentinel")
            dst.unlink()  # manual removal, exactly as the error message instructs
            audio.cut_segment(src, dst, 0.0, 0.5)  # fresh target works
            self.assertTrue(dst.is_file())
            with self.assertRaises(ValueError):
                audio.cut_segment(src, dst, 0.0, 0.5)  # never overwrites

    @unittest.skipUnless(_have_ffmpeg(), "FFmpeg not found")
    def test_to_mono16k_refuses_existing(self):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            src = td / "src.wav"
            _write_wav(src, 1.0)
            dst = td / "m16k.wav"
            dst.write_bytes(b"sentinel")
            with self.assertRaises(ValueError):
                audio.to_mono16k(src, dst)
            self.assertEqual(dst.read_bytes(), b"sentinel")

    def test_isolate_vocals_refuses_existing_demucs_output(self):
        with tempfile.TemporaryDirectory() as td:
            work = Path(td)
            demucs = work / "demucs"
            demucs.mkdir()
            sentinel = demucs / "keep.txt"
            sentinel.write_text("keep me")
            mix = work / "mix.wav"
            _write_wav(mix, 0.5)
            old = os.environ.get("LSS_DEMUCS_CMD")
            os.environ["LSS_DEMUCS_CMD"] = "fake-demucs --two-stems=vocals"
            try:
                with self.assertRaises(ValueError):
                    audio.isolate_vocals(mix, work, log=lambda m: None)
            finally:
                if old is None:
                    os.environ.pop("LSS_DEMUCS_CMD", None)
                else:
                    os.environ["LSS_DEMUCS_CMD"] = old
            self.assertEqual(sentinel.read_text(), "keep me", "Demucs output was deleted")

    def test_run_rhubarb_refuses_existing_output(self):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            vocal = td / "vocal.wav"
            _write_wav(vocal, 0.5)
            out = td / "cues.tsv"
            out.write_text("sentinel")
            # Raises before tools.rhubarb() is even consulted, so no Rhubarb needed.
            with self.assertRaises(ValueError):
                audio.run_rhubarb(vocal, out, None)
            self.assertEqual(out.read_text(), "sentinel")


class RenderGuards(unittest.TestCase):
    def test_encode_no_clobber_flag_in_source(self):
        src = _source("render.py")
        self.assertNotIn('"-y"', src)
        self.assertIn('"-n"', src)

    @unittest.skipUnless(HAS_PIL, "Pillow not installed")
    def test_encode_refuses_existing_output(self):
        from PIL import Image

        from lipsync import MOUTH_SHAPES
        from lipsync.render import FrameMaker, encode

        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            Image.new("RGBA", (64, 64), (128, 128, 128, 255)).save(td / "character.png")
            mouths = {}
            for s in MOUTH_SHAPES:
                p = td / f"{s}.png"
                Image.new("RGBA", (16, 16), (255, 255, 255, 255)).save(p)
                mouths[s] = p
            maker = FrameMaker(td / "character.png", mouths, 32, 32, 1.0, "center", 720,
                               warn=lambda m: None)
            out = td / "out.mp4"
            out.write_bytes(b"sentinel")
            with self.assertRaises(ValueError):
                encode(maker, ["X"] * 24, 24, td / "character.png", 1.0, out,
                       log=lambda m: None)
            self.assertEqual(out.read_bytes(), b"sentinel")


class PipelineGuards(unittest.TestCase):
    def test_work_mkdir_exclusive_in_source(self):
        src = _source("pipeline.py")
        self.assertIn("exist_ok=False", src)

    @unittest.skipUnless(HAS_PIL, "Pillow not installed")
    def test_make_shot_refuses_preexisting_work_and_output(self):
        from lipsync.pipeline import make_shot

        def build_shot(root: Path) -> Path:
            shot = root / "shot"
            (shot / "mouths").mkdir(parents=True)
            (shot / "character.png").write_bytes(b"\x89PNG\r\n\x1a\nfake")
            for s in ("A", "B", "C", "D", "E", "F", "G", "H", "X"):
                (shot / "mouths" / f"{s}.png").write_bytes(b"\x89PNG\r\n\x1a\nfake")
            _write_wav(shot / "song.wav", 2.0)
            (shot / "cues_override.tsv").write_text("0\tX\n")
            (shot / "shot.json").write_text(
                '{"character": "character.png", "audio": "song.wav",'
                ' "mouths_folder": "mouths", "start": 0, "end": 2.0,'
                ' "mouth": {"x": 32, "y": 32},'
                ' "output": {"height": 720, "fps": 24, "fit": "contain", "background": "#000000"},'
                ' "isolate_vocals": "off", "head_bob": {"enabled": false},'
                ' "blink": {"enabled": false}}')
            return shot

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)

            # pre-existing work folder: refused, sentinel intact
            shot = build_shot(root / "caseA")
            (shot / "work").mkdir()
            sentinel = shot / "work" / "keep.txt"
            sentinel.write_text("keep")
            with self.assertRaises(ValueError) as cm:
                make_shot(shot, log=lambda m: None)
            self.assertIn("Work folder already exists", str(cm.exception))
            self.assertEqual(sentinel.read_text(), "keep")

            # pre-existing output folder: refused, sentinel intact
            shot = build_shot(root / "caseB")
            (shot / "output").mkdir()
            sentinel = shot / "output" / "keep.txt"
            sentinel.write_text("keep")
            with self.assertRaises(ValueError) as cm:
                make_shot(shot, log=lambda m: None)
            self.assertIn("Output folder already exists", str(cm.exception))
            self.assertEqual(sentinel.read_text(), "keep")

            # fresh folder: passes the guard and fails later for an unrelated
            # reason (dummy PNG), proving the guard itself did not fire
            shot = build_shot(root / "caseC")
            with self.assertRaises(Exception) as cm:
                make_shot(shot, log=lambda m: None)
            self.assertNotIn("Refusing to overwrite", str(cm.exception))
            self.assertNotIn("already exists", str(cm.exception))


class OddCharacters(unittest.TestCase):
    def test_a_tool_that_worked_is_not_broken_by_an_odd_character(self):
        done = tools.run([sys.executable, "-c", r"import sys; sys.stderr.buffer.write(b'title \xff end')"], "Test")
        self.assertTrue(done.stderr.startswith("title ") and done.stderr.endswith(" end"))


if __name__ == "__main__":
    unittest.main()
