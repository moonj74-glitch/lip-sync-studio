"""v0.2 additions: frame windows, picture-only output, batch runs, the mouth-set cutter and the preview page."""

import json
import random
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from lipsync import MOUTH_SHAPES, batch, cutmouths
from lipsync.config import ShotError, load_shot
from lipsync.cues import load_cues, read_identity, shapes_per_frame
from lipsync.pipeline import make_shot

from .helpers import beep_wav, make_art, probe, write_shot_json

REPO = Path(__file__).resolve().parent.parent
QUIET = lambda *a, **k: None  # noqa: E731


def hand_timed_shot(folder: Path, seconds=2.0, **cfg):
    make_art(folder, char_size=(640, 360), mouth_size=(40, 40))
    beep_wav(folder / "song.wav", seconds, [0.5, 1.2])
    (folder / "cues_override.tsv").write_text("0.00\tX\n0.50\tD\n0.60\tA\n0.70\tC\n1.20\tD\n1.40\tX\n",
                                              encoding="utf-8")
    write_shot_json(folder, **cfg)


class FrameWindow(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_start_and_end_frames(self):
        hand_timed_shot(self.dir, seconds=4.0, start_frame=12, end_frame=60)
        s = load_shot(self.dir)
        self.assertAlmostEqual(s.start, 0.5)
        self.assertAlmostEqual(s.end, 2.5)

    def test_frames_and_seconds_together_refused(self):
        hand_timed_shot(self.dir, start="0:01", start_frame=24)
        with self.assertRaisesRegex(ShotError, "start_frame"):
            load_shot(self.dir)

    def test_picture_only_output_has_exact_length_and_no_sound(self):
        hand_timed_shot(self.dir, seconds=4.0, start_frame=12, end_frame=60, output={"audio": False})
        out = make_shot(self.dir, log=QUIET)
        self.assertTrue(out.name.endswith("_silent.mp4"))
        info = probe(out)
        kinds = [s["codec_type"] for s in info["streams"]]
        self.assertEqual(kinds, ["video"])
        self.assertEqual(int(info["streams"][0]["nb_frames"]), 48)

    def test_singing_settings_checked(self):
        hand_timed_shot(self.dir, singing={"closures": "sometimes"})
        with self.assertRaisesRegex(ShotError, "closures"):
            load_shot(self.dir)


class Batch(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        hand_timed_shot(self.root / "shot one", name="one")
        hand_timed_shot(self.root / "broken", name="broken")
        (self.root / "broken" / "mouths" / "C.png").unlink()
        hand_timed_shot(self.root / "Song" / "verse 1", name="verse1")
        (self.root / "notes").mkdir()

    def tearDown(self):
        self.tmp.cleanup()

    def test_runs_every_shot_and_reports_problems(self):
        lines = []
        rc = batch.run_all(self.root, log=lines.append)
        self.assertEqual(rc, 1)
        self.assertTrue((self.root / "shot one" / "output" / "one_lipsync_720p.mp4").is_file())
        self.assertTrue((self.root / "Song" / "verse 1" / "output" / "verse1_lipsync_720p.mp4").is_file())
        text = "\n".join(lines)
        self.assertIn("3 shot folders", text)
        self.assertIn("broken: PROBLEM", text)
        self.assertIn("2 of 3 shots fine, 1 need attention", text)
        # second run skips what's already made
        lines.clear()
        batch.run_all(self.root, log=lines.append)
        self.assertEqual(sum("skipped (up to date)" in l for l in lines), 2)
        # an edit is noticed, and left alone until someone says so
        (self.root / "shot one" / "cues_override.tsv").write_text("0.00\tX\n0.50\tE\n", encoding="utf-8")
        lines.clear()
        self.assertEqual(batch.run_all(self.root, log=lines.append), 1)
        self.assertTrue(any(l.startswith("  shot one: NOT REMADE: changed since the video was made: cues_override.tsv")
                            for l in lines), lines)
        lines.clear()
        batch.run_all(self.root, log=lines.append, ask=lambda q: True)
        self.assertTrue(any(l.startswith("  shot one: done") for l in lines))
        self.assertTrue((self.root / "shot one" / "previous" / "1" / "output" / "one_lipsync_720p.mp4").is_file())

    def test_empty_folder(self):
        empty = self.root / "notes"
        self.assertEqual(batch.run_all(empty, log=QUIET), 2)


class CutMouths(unittest.TestCase):
    BOX = (300, 220, 380, 270)   # where the mouth differs, on 640x400 pictures

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.src = self.dir / "edits"
        self.src.mkdir()
        rng = random.Random(3)
        base = Image.new("RGB", (640, 400))
        base.putdata([((x * 3) % 256, (y * 2) % 256, 120) for y in range(400) for x in range(640)])
        self.pics = {}
        for i, s in enumerate(MOUTH_SHAPES):
            im = base.copy()
            # image tools change a few far-away pixels a little; those must be ignored
            px = im.load()
            for _ in range(400):
                x, y = rng.randrange(640), rng.randrange(400)
                r, g, b = px[x, y]
                px[x, y] = (min(255, r + 6), g, b)
            if s != "X":
                im.paste((30 * i, 255 - 20 * i, 60), (310, 230, 370, 260))
            else:
                im.paste((90, 40, 40), (320, 242, 360, 248))  # a closed resting mouth line
            im.save(self.src / f"Guitar {s}.png")
            self.pics[s] = im

    def tearDown(self):
        self.tmp.cleanup()

    def test_cut_finds_the_mouth_and_rebuilds_each_picture(self):
        shot = self.dir / "LS1"
        res = cutmouths.cut(self.src, shot, log=QUIET)
        l, t, r, b = res.box
        self.assertLessEqual(l, 310)
        self.assertLessEqual(t, 230)
        self.assertGreaterEqual(r, 370)
        self.assertGreaterEqual(b, 260)
        self.assertLess((r - l) * (b - t), 0.05 * 640 * 400)
        self.assertEqual(res.warnings, [])
        cfg = json.loads((shot / "shot.json").read_text())
        self.assertEqual((cfg["mouth"]["x"], cfg["mouth"]["y"]), res.center)
        char = Image.open(shot / "character.png").convert("RGB")
        for s in MOUTH_SHAPES:
            m = Image.open(shot / "mouths" / f"{s}.png")
            self.assertEqual(m.size, (r - l, b - t))
            rebuilt = char.copy()
            rebuilt.paste(m, (l, t), m)
            # inside the patch the rebuilt frame is the edited picture
            self.assertEqual(rebuilt.crop((310, 230, 370, 260)).tobytes(), self.pics[s].crop((310, 230, 370, 260)).tobytes())
        self.assertTrue((shot / "mouth_sheet.png").is_file())
        # and the folder is a working shot once a song and timing are added
        beep_wav(shot / "song.wav", 1.0, [0.3])
        (shot / "cues_override.tsv").write_text("0\tX\n0.3\tD\n", encoding="utf-8")
        out = make_shot(shot, log=QUIET)
        self.assertTrue(out.is_file())

    def test_other_changes_are_flagged(self):
        im = self.pics["D"].copy()
        im.paste((255, 255, 255), (20, 20, 90, 80))   # the tool also changed something far from the mouth
        im.save(self.src / "Guitar D.png")
        res = cutmouths.cut(self.src, self.dir / "LS2", log=QUIET)
        self.assertTrue(any("Other parts" in w for w in res.warnings))
        self.assertGreaterEqual(res.box[0], 250)  # still cut the mouth, not the stray change

    def test_manual_box_and_safety(self):
        shot = self.dir / "LS3"
        res = cutmouths.cut(self.src, shot, box=(300, 220, 80, 50), log=QUIET)
        self.assertEqual(res.box, (300, 220, 380, 270))
        with self.assertRaisesRegex(cutmouths.CutError, "already has"):
            cutmouths.cut(self.src, shot, log=QUIET)
        (self.src / "Guitar G.png").unlink()
        with self.assertRaisesRegex(cutmouths.CutError, "mouth G"):
            cutmouths.cut(self.src, self.dir / "LS4", log=QUIET)


@unittest.skipUnless(shutil.which("node"), "Node.js not installed")
class PreviewPage(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name) / "my shot"
        self.dir.mkdir()
        hand_timed_shot(self.dir)

    def tearDown(self):
        self.tmp.cleanup()

    def _page(self):
        make_shot(self.dir, log=QUIET)
        html = (self.dir / "work" / "preview.html").read_text(encoding="utf-8")
        data = json.loads(re.search(r"const DATA = (\{.*?\});\n", html, re.S).group(1))
        js = html.split("/*LOGIC-START*/")[1].split("/*LOGIC-END*/")[0]
        return html, data, js

    def test_page_points_at_the_shot_files(self):
        html, data, _ = self._page()
        self.assertEqual(data["audio"], "mix_cut.wav")
        self.assertEqual(data["character"]["src"], "../character.png")
        self.assertEqual(data["mouths"]["A"]["src"], "../mouths/A.png")
        for rel in [data["audio"], data["character"]["src"]]:
            self.assertTrue((self.dir / "work" / rel).resolve().is_file())

    def test_saved_timing_gives_the_same_video_timing(self):
        _, data, js = self._page()
        script = js + "\nprocess.stdout.write(LSS.toTSV(" + json.dumps(data["cues"]) + "," + json.dumps(data["header"]) + "));"
        tsv = subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True).stdout
        before = load_cues(self.dir / "work" / "cues_to_edit.tsv")
        (self.dir / "cues_override.tsv").write_text(tsv, encoding="utf-8")
        self.assertEqual(set(read_identity(tsv)), {"song-sha256", "start"})
        make_shot(self.dir, log=QUIET, redo=True)
        after = load_cues(self.dir / "work" / "cues_to_edit.tsv")
        n = round(2.0 * 24)
        self.assertEqual(shapes_per_frame(before, n, 24), shapes_per_frame(after, n, 24))

    def test_a_browsers_numbered_copy_of_the_timing_is_never_passed_over(self):
        (self.dir / "cues_override (1).tsv").write_text("0\tX\n1\tD\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, r"cues_override \(1\)\.tsv"):
            make_shot(self.dir, log=QUIET)
        self.assertFalse((self.dir / "work").exists())

    def test_editing_logic(self):
        _, _, js = self._page()
        script = js + r"""
var c=[[0,"X"],[0.5,"D"],[1.0,"A"],[1.1,"C"]], out=[];
out.push(LSS.shapeAt(c,0.99), LSS.shapeAt(c,1.05));
var r=LSS.addAt(c,0.74,24); out.push(JSON.stringify(r.cues[2]), r.index);
out.push(LSS.nudge(c,2,-1,24)[2][0].toFixed(4), LSS.nudge(c,3,-3,24)===c);
out.push(LSS.remove(c,0)===c, LSS.remove(c,1).length);
process.stdout.write(out.join("|"));"""
        res = subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True).stdout
        self.assertEqual(res, 'D|A|[0.75,"D"]|2|0.9583|true|true|3')


if __name__ == "__main__":
    unittest.main()
