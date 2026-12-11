"""Shot folder checks, Demucs plumbing, and a real Rhubarb run when Rhubarb is installed."""

import os
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

from lipsync import tools
from lipsync.config import ShotError, load_shot, parse_time
from lipsync.pipeline import clean_lyrics, make_shot

from .helpers import beep_wav, make_art, write_shot_json

REPO = Path(__file__).resolve().parent.parent


class ShotFolder(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        make_art(self.dir)
        beep_wav(self.dir / "song.wav", 2.0, [0.5])

    def tearDown(self):
        self.tmp.cleanup()

    def test_times(self):
        self.assertEqual(parse_time("1:23.5", "t"), 83.5)
        self.assertEqual(parse_time("0:01:00", "t"), 60.0)
        self.assertEqual(parse_time(12, "t"), 12.0)
        self.assertIsNone(parse_time(None, "t"))
        for bad in ("abc", "-3", "1:2:3:4"):
            with self.assertRaises(ShotError):
                parse_time(bad, "t")

    def test_defaults(self):
        write_shot_json(self.dir)
        s = load_shot(self.dir)
        self.assertEqual((s.height, s.fps, s.start, s.end, s.mouth_anchor), (720, 24, 0.0, None, "center"))
        self.assertEqual(s.audio.name, "song.wav")
        self.assertTrue(any("lyrics" in w for w in s.warnings))

    def test_missing_mouth_is_named(self):
        write_shot_json(self.dir)
        (self.dir / "mouths" / "G.png").unlink()
        with self.assertRaisesRegex(ShotError, "G.png"):
            load_shot(self.dir)

    def test_lowercase_mouth_names_are_fine(self):
        write_shot_json(self.dir)
        (self.dir / "mouths" / "H.png").rename(self.dir / "mouths" / "h.PNG")
        self.assertEqual(load_shot(self.dir).mouths["H"].name, "h.PNG")

    def test_json_typo_is_explained(self):
        (self.dir / "shot.json").write_text('{"mouth": {"x": 1, "y": 2},}')
        with self.assertRaisesRegex(ShotError, "typo near line 1"):
            load_shot(self.dir)

    def test_end_before_start(self):
        write_shot_json(self.dir, start=5, end=3)
        with self.assertRaises(ShotError):
            load_shot(self.dir)

    def test_lyrics_cleanup(self):
        src = self.dir / "lyrics.txt"
        src.write_text("[Chorus]\n“Don’t” stop — café\n", encoding="utf-8")
        out = clean_lyrics(src, self.dir / "clean.txt").read_text()
        self.assertEqual(out, "\"Don't\" stop  -  cafe\n")


class DemucsPlumbing(unittest.TestCase):
    """Uses a stand-in for Demucs that writes vocals.wav where real Demucs does, to check the wiring.
    Real Demucs is NOT exercised here."""

    def test_stub_demucs_path_is_used(self):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            stub = td / "fake_demucs.py"
            stub.write_text(textwrap.dedent("""
                import shutil, sys
                from pathlib import Path
                args = sys.argv[1:]
                assert "--two-stems=vocals" in args, args
                out = Path(args[args.index("-o") + 1]); src = Path(args[-1])
                d = out / "htdemucs" / src.stem; d.mkdir(parents=True)
                shutil.copy(src, d / "vocals.wav")
                Path(out / "called").write_text("yes")
            """))
            shot = td / "shot"
            shot.mkdir()
            make_art(shot)
            beep_wav(shot / "song.wav", 3.0, [1.0])
            write_shot_json(shot)
            old = os.environ.get("LSS_DEMUCS_CMD")
            os.environ["LSS_DEMUCS_CMD"] = f'"{sys.executable}" "{stub}"'
            try:
                try:
                    tools.rhubarb()
                except tools.ToolMissing:
                    self.skipTest("Rhubarb not installed")
                make_shot(shot, log=lambda m: None)
            finally:
                if old is None:
                    os.environ.pop("LSS_DEMUCS_CMD", None)
                else:
                    os.environ["LSS_DEMUCS_CMD"] = old
            self.assertTrue((shot / "work" / "demucs" / "called").exists())
            self.assertTrue((shot / "work" / "cues.tsv").exists())


class RealRhubarb(unittest.TestCase):
    def test_demo_vocal(self):
        try:
            tools.rhubarb()
        except tools.ToolMissing:
            self.skipTest("Rhubarb not installed")
        demo = REPO / "demo" / "demo_shot"
        with tempfile.TemporaryDirectory() as td:
            import shutil
            shot = Path(td) / "demo copy"
            shutil.copytree(demo, shot, ignore=shutil.ignore_patterns("work", "output"))
            video = make_shot(shot, log=lambda m: None)
            self.assertTrue(video.exists())
            from lipsync.cues import load_cues
            cues = load_cues(shot / "work" / "cues.tsv")
            shapes = {c.shape for c in cues}
            self.assertGreater(len(cues), 20)
            self.assertTrue(shapes & {"C", "D", "E"}, "expected some open-mouth shapes while singing")
            # nothing before the first sung word (0.5 s into the shot) except rest
            self.assertTrue(all(c.shape == "X" for c in cues if c.start < 0.4))


if __name__ == "__main__":
    unittest.main()
