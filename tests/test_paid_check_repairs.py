"""The six faults a full code check found on 2026-12-26. Made-up sound and pictures only."""

import contextlib
import io
import json
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
import wave
from pathlib import Path
from unittest import mock

from PIL import Image

from lipsync import audio, cutmouths, preview, queue


def logic(call):
    js = preview.TEMPLATE.split("/*LOGIC-START*/")[1].split("/*LOGIC-END*/")[0]
    out = subprocess.run(["node", "-e", js + f"\nprocess.stdout.write(JSON.stringify({call}));"], capture_output=True, text=True, check=True)
    return json.loads(out.stdout)


class Sound(unittest.TestCase):
    def test_a_cut_is_the_right_length_whatever_rate_the_song_has(self):
        with tempfile.TemporaryDirectory() as tmp:
            for rate in (22050, 44100, 48000, 96000):
                src, dst = Path(tmp) / f"{rate}.wav", Path(tmp) / f"{rate}_cut.wav"
                with wave.open(str(src), "wb") as w:
                    w.setnchannels(1), w.setsampwidth(2), w.setframerate(rate)
                    w.writeframes(struct.pack("<h", 8000) * rate * 3)
                audio.cut_segment(src, dst, 0, 2)
                with wave.open(str(dst)) as w:
                    self.assertEqual((w.getnframes(), w.getframerate()), (96000, 48000), rate)
                    last = struct.unpack("<h", w.readframes(96000)[-4800 * 4:][:2])[0]
                self.assertGreater(last, 4000, f"{rate}: silent near the end")


@unittest.skipUnless(shutil.which("node"), "Node.js not installed")
class Preview(unittest.TestCase):
    def test_adding_where_a_change_already_is_picks_that_one(self):
        for fps in (24, 25, 30):
            for frame in range(1, 7):
                cues = [[0, "X"], [round(frame / fps, 4), "C"]]
                self.assertEqual(logic(f"LSS.addAt({cues!r}, {frame / fps + .001}, {fps})"), {"cues": cues, "index": 1})

    def test_a_change_moves_onto_any_free_frame_and_no_other(self):
        for a, b, c in ((1, 3, 6), (2, 4, 6), (4, 6, 8), (5, 7, 9)):
            cues = [[0, "X"]] + [[round(f / 24, 4), "D"] for f in (a, b, c)]
            self.assertAlmostEqual(logic(f"LSS.nudge({cues!r}, 2, -1, 24)")[2][0], (b - 1) / 24)
            self.assertAlmostEqual(logic(f"LSS.nudge({cues!r}, 2, 1, 24)")[2][0], (b + 1) / 24)
            self.assertEqual(logic(f"LSS.nudge({cues!r}, 2, {a - b}, 24)"), cues)
            self.assertEqual(logic(f"LSS.nudge({cues!r}, 2, {c - b}, 24)"), cues)

    def test_a_missing_picture_is_looked_for_beside_the_shot_and_never_stops_the_page(self):
        # A page kept in previous\1\work is two folders deeper than when it was made.
        function = re.search(r"  function picture\(src\) \{.*?\n  \}", preview.TEMPLATE, re.S)[0]
        for page, tried in (("/p/scenes/s/work/preview.html", ["../a.png"]),
                            ("/p/scenes/s/previous/1/work/preview.html", ["../a.png", "../../../a.png"])):
            js = (f"var location = {{pathname: {page!r}}}, tried = []; function Image() {{}} Object.defineProperty(Image.prototype, 'src',"
                  f" {{set: function (v) {{ tried.push(v); if (this.onerror) this.onerror(); }}}}); {function} picture('../a.png');")
            out = subprocess.run(["node", "-e", js + "process.stdout.write(JSON.stringify(tried));"], capture_output=True, text=True, check=True)
            self.assertEqual(json.loads(out.stdout), tried, page)
        self.assertEqual(len(re.findall(r"\.naturalWidth\) g\.drawImage", preview.TEMPLATE)), 2)
        self.assertNotIn(".complete) g.drawImage", preview.TEMPLATE)


class Messages(unittest.TestCase):
    def test_a_folder_that_cannot_be_made_is_a_problem_line(self):
        with tempfile.TemporaryDirectory() as tmp:
            pictures = Path(tmp) / "pictures"
            pictures.mkdir()
            for i, s in enumerate("ABCDEFGHX"):
                im = Image.new("RGB", (320, 180), (90, 90, 90))
                im.paste((20 * i + 10, 30, 30), (140, 100, 180, 120))
                im.save(pictures / f"face_{s}.png")
            (Path(tmp) / "file").write_text("x")
            err = io.StringIO()
            with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
                code = cutmouths.main([str(pictures), str(Path(tmp) / "file" / "shot")])
            self.assertEqual(code, 2)
            self.assertIn("PROBLEM:", err.getvalue())

    def test_the_queue_answer_goes_through_an_old_windows_pipe(self):
        raw = io.BytesIO()
        with mock.patch.object(sys, "stdout", io.TextIOWrapper(raw, encoding="cp1252")), contextlib.redirect_stderr(io.StringIO()):
            code = queue.main(["日本/queue.json", "--dry-run"])
            sys.stdout.flush()
            answer = json.loads(raw.getvalue().decode("cp1252"))
        self.assertEqual((code, answer["ok"]), (2, False))
        self.assertIn("日本", json.dumps(answer, ensure_ascii=False))


if __name__ == "__main__":
    unittest.main()
