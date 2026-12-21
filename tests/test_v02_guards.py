"""v0.2's convenience and main's no-overwrite rules together: making things again never loses anything."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

from PIL import Image

from lipsync import MOUTH_SHAPES, batch, config, cutmouths, pipeline, previous, singing
from lipsync.cues import load_cues, read_identity
from tests.test_inputs_and_finish import Shots, wav


class MakingAgain(Shots):
    def test_refused_without_redo_and_kept_with_it(self):
        d = self.shot()
        out, _ = self.make(d)
        first = out.read_bytes()
        with self.assertRaisesRegex(ValueError, "already exists"):
            self.make(d)
        (d / "cues_override.tsv").write_text("0.0\tX\n1.0\tE\n")
        out, log = self.make(d, redo=True)
        self.assertEqual((d / "previous" / "1" / "output" / out.name).read_bytes(), first)
        self.assertTrue((d / "previous" / "1" / "work" / "cues.tsv").is_file())
        self.assertNotEqual(out.read_bytes(), first)
        self.make(d, redo=True)
        self.assertEqual(sorted(p.name for p in (d / "previous").iterdir()), ["1", "2"])

    def test_a_bad_input_leaves_the_old_video_where_it_is(self):
        d = self.shot()
        out, _ = self.make(d)
        (d / "cues_override.tsv").write_text("0.0\tQ\n")
        with self.assertRaises(ValueError):
            self.make(d, redo=True)
        self.assertTrue(out.is_file())
        self.assertFalse((d / "previous").exists())

    def test_a_locked_folder_is_put_back_whole(self):
        d = self.shot()
        out, _ = self.make(d)
        real = Path.rename

        def locked(self, target):
            if self.name == "output" and "previous" not in self.parts:
                raise PermissionError("in use")
            return real(self, target)

        with mock.patch.object(Path, "rename", locked), self.assertRaisesRegex(OSError, "old output.*Nothing was changed"):
            previous.set_aside(d)
        self.assertTrue((d / "work" / "cues.tsv").is_file() and out.is_file())
        self.assertEqual(list((d / "previous").iterdir()), [])

    def test_a_script_is_refused_and_not_left_waiting(self):
        d = self.shot()
        self.make(d)
        cmd = [sys.executable, "-m", "lipsync", str(d)]
        cwd = Path(__file__).resolve().parent.parent
        r = subprocess.run(cmd, cwd=cwd, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertIn("already exists", r.stderr)
        r = subprocess.run(cmd + ["--redo"], cwd=cwd, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue((d / "previous" / "1").is_dir())


class AllShots(Shots):
    def run_all(self, **kw):
        lines: list[str] = []
        rc = batch.run_all(self.root, log=lines.append, **kw)
        return rc, "\n".join(lines[lines.index("===== Summary ====="):])

    def test_an_older_file_swapped_in_is_noticed(self):
        d = self.shot()
        self.assertEqual(self.run_all()[0], 0)
        wav(d / "song.wav", 2.0, level=9)
        os.utime(d / "song.wav", (1, 1))  # copied in with an old date
        rc, text = self.run_all()
        self.assertEqual(rc, 1)
        self.assertIn("NOT REMADE: changed since the video was made: song.wav", text)

    def test_saying_no_changes_nothing(self):
        d = self.shot()
        self.run_all()
        (d / "lyrics.txt").write_text("words")
        asked = []
        rc, text = self.run_all(ask=lambda q: asked.append(q) or False)
        self.assertEqual((rc, len(asked)), (1, 1))
        self.assertFalse((d / "previous").exists())

    def test_unfinished_and_other_size_are_told_apart(self):
        a, b = self.shot("a"), self.shot("b")
        (a / "work").mkdir()
        self.make(b)
        rc, text = self.run_all(height=1080)
        self.assertIn("a: NOT REMADE: an earlier run didn't finish", text)
        self.assertIn("b: NOT REMADE: it was made as b_lipsync_720p.mp4 instead", text)

    def test_old_results_are_never_taken_for_shots(self):
        d = self.shot()
        self.make(d)
        self.make(d, redo=True)
        self.assertEqual(batch.shot_folders(self.root), [d])
        self.assertEqual(batch.shot_folders(d), [])


class Settings(Shots):
    def test_switches_must_be_true_or_false(self):
        for i, (cfg, word) in enumerate([
            ({"output": {"audio": "false"}}, "output audio"), ({"head_bob": {"enabled": "false"}}, "head_bob enabled"),
            ({"blink": {"enabled": 0}}, "blink enabled"), ({"singing": {"fill_voiced_rests": "no"}}, "fill_voiced_rests"),
            ({"singing": {"dip_db": 0}}, "dip_db"), ({"singing": {"min_hold_frames": 1.5}}, "min_hold_frames"),
            ({"singing": ["auto"]}, "singing"), ({"start_frame": 12.5}, "start_frame"), ({"end_frame": -1}, "end_frame"),
            ({"start_frame": 24, "end_frame": 24}, "later than start"),
        ]):
            with self.subTest(cfg):
                self.refused(self.shot(f"s{i}", **cfg), word)

    def test_frame_window_is_exact_and_remembered(self):
        d = self.shot(start_frame=7, end_frame=31)
        out, _ = self.make(d)
        s = config.load_shot(d)
        self.assertEqual(round((s.end - s.start) * 24), 24)
        self.assertEqual(read_identity((d / "work" / "cues_to_edit.tsv").read_text())["start"], f"{7 / 24:.6f}")

    def test_closures_off_looks_for_nothing(self):
        levels = [-10.0] * 10 + [-50.0] + [-10.0] * 10
        settings = singing.SingingSettings(closures="off")
        _, rep = singing.apply(["C"] * 21, 24, settings, levels, None, False)
        self.assertEqual(rep.dips, [])
        _, rep = singing.apply(["C"] * 21, 24, singing.SingingSettings(), levels, None, False)
        self.assertEqual(len(rep.dips), 1)

    def test_hand_timing_is_used_exactly(self):
        d = self.shot(cues="0.0\tX\n0.5\tD\n0.542\tC\n0.583\tD\n1.0\tX\n")
        self.make(d)
        got = [(round(c.start * 24), c.shape) for c in load_cues(d / "work" / "cues_to_edit.tsv")]
        self.assertEqual(got, [(0, "X"), (12, "D"), (13, "C"), (14, "D"), (24, "X")])


class CutMouthsKeeps(Shots):
    def test_force_keeps_the_old_set(self):
        src = self.root / "nine"
        src.mkdir()
        for i, s in enumerate(MOUTH_SHAPES):
            im = Image.new("RGB", (320, 200), (90, 90, 90))
            im.paste((25 * i, 255 - 20 * i, 60), (140, 100, 180, 120))
            im.save(src / f"Guitar {s}.png")
        shot = self.root / "shot"
        (shot / "mouths").mkdir(parents=True)
        (shot / "character.png").write_bytes(b"hand painted")
        (shot / "mouths" / "A.png").write_bytes(b"hand painted mouth")
        with self.assertRaises(cutmouths.CutError):
            cutmouths.cut(src, shot, log=lambda m: None)
        cutmouths.cut(src, shot, force=True, log=lambda m: None)
        self.assertEqual((shot / "previous" / "1" / "character.png").read_bytes(), b"hand painted")
        self.assertEqual((shot / "previous" / "1" / "mouths" / "A.png").read_bytes(), b"hand painted mouth")
        (src / "Guitar C.png").write_bytes(b"broken")
        with self.assertRaisesRegex(cutmouths.CutError, "Guitar C.png"):
            cutmouths.cut(src, self.root / "other", log=lambda m: None)


if __name__ == "__main__":
    unittest.main()
