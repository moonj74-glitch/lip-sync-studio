"""Bad or mismatched inputs are refused before anything is written, and a video only gets its
finished name when it is finished. All fixtures are made up here: flat colours and silence."""

from __future__ import annotations

import io
import json
import subprocess
import threading
import sys
import tempfile
import unittest
import wave
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from lipsync import audio, config, pipeline, render  # noqa: E402
from lipsync.__main__ import main  # noqa: E402
from lipsync.cues import Cue, CueError, load_cues, parse_json, parse_tsv, read_identity, write_tsv  # noqa: E402
from tests.helpers import make_art, probe, write_shot_json  # noqa: E402


def wav(path: Path, seconds: float, level: int = 0) -> None:
    with wave.open(str(path), "wb") as f:
        f.setparams((1, 2, 8000, 0, "NONE", ""))
        f.writeframes(level.to_bytes(2, "little") * int(8000 * seconds))


class Shots(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.root = Path(td.name)

    def shot(self, folder="shot", cues="0.00\tX\n0.50\tD\n1.00\tX\n", seconds=2.0, **cfg) -> Path:
        d = self.root / folder
        d.mkdir()
        make_art(d, char_size=(320, 180), mouth_size=(20, 20))
        wav(d / "song.wav", seconds)
        if cues is not None:
            (d / "cues_override.tsv").write_text(cues, encoding="utf-8")
        write_shot_json(d, **{"mouth": {"x": 160, "y": 90}, **cfg})
        return d

    def make(self, d: Path, **kw):
        log: list[str] = []
        out = pipeline.make_shot(d, log=log.append, **kw)
        return out, "\n".join(log)

    def refused(self, d: Path, *words: str, kind=ValueError):
        with self.assertRaises(kind) as cm:
            self.make(d)
        for w in words:
            self.assertIn(w, str(cm.exception))
        self.assertFalse((d / "work").exists(), "a refused shot must not leave a work folder")
        self.assertFalse((d / "output").exists(), "a refused shot must not leave an output folder")


class FinishedVideos(Shots):
    def test_crash_while_drawing_leaves_no_finished_looking_video(self):
        d = self.shot()
        real = render.FrameMaker.frame

        def boom(self, shape, i=0, *a, **k):
            if i >= 12:
                raise MemoryError("made-up crash")
            return real(self, shape, i, *a, **k)

        with mock.patch.object(render.FrameMaker, "frame", boom), self.assertRaises(MemoryError):
            self.make(d)
        self.assertEqual([p.name for p in (d / "output").glob("*") if "unfinished" not in p.name], [])

    def while_drawing(self, d: Path, act):
        """Make the shot; `act` happens once, when the first frame is drawn."""
        real, todo = render.FrameMaker.frame, [act]

        def frame(maker, *a, **k):
            if todo:
                todo.pop()()
            return real(maker, *a, **k)
        with mock.patch.object(render.FrameMaker, "frame", frame), redirect_stderr(io.StringIO()) as said, redirect_stdout(io.StringIO()):
            code = main([str(d)])
        return code, said.getvalue()

    def test_a_file_that_changes_or_goes_while_drawing_leaves_no_finished_looking_video(self):
        """Claude (claude-opus-5-6), 2027-01-02. Found by Vibe Computer Code in 6347061."""
        for name, act in (("mouths/A.png", lambda p: p.write_bytes(p.read_bytes() + b"x")), ("song.wav", lambda p: p.rename(p.with_name("elsewhere.bin")))):
            with self.subTest(name):
                d = self.shot("shot " + name[:4])
                code, said = self.while_drawing(d, lambda: act(d / name))
                self.assertEqual(code, 2)
                self.assertIn(Path(name).name, said)
                self.assertIn("while the video was being made", said)
                self.assertNotIn("Errno", said)
                left = [p.name for p in (d / "output").iterdir()]
                self.assertEqual(len(left), 1)
                self.assertIn(".unfinished.", left[0])
                self.assertIn(left[0], said)
                self.assertFalse((d / "work" / "complete.json").exists())

    def test_a_stop_is_told_in_words(self):
        def stop():
            raise KeyboardInterrupt
        d = self.shot()
        code, said = self.while_drawing(d, stop)
        self.assertEqual(code, 130)
        self.assertIn("Stopped.", said)
        self.assertTrue(all(".unfinished." in p.name for p in (d / "output").iterdir()))

    def test_ffmpeg_killed_part_way(self):
        d = self.shot()
        real = subprocess.Popen

        def killed(cmd, **k):
            p = real(cmd, **k)
            if "rawvideo" in cmd:
                p.kill()
            return p

        with mock.patch.object(render.subprocess, "Popen", killed), self.assertRaisesRegex(RuntimeError, "exit code"):
            self.make(d)
        self.assertFalse((d / "output" / "shot_lipsync_720p.mp4").exists())

    def test_a_flood_of_ffmpeg_messages_does_not_freeze_the_render(self):
        """Stand-in FFmpeg: 1 MB of messages before it takes a single picture, then an error."""
        d = self.shot()
        real = subprocess.Popen
        flood = "import sys; sys.stderr.write('x' * 1_000_000 + ' the real reason'); sys.stderr.flush(); sys.stdin.buffer.read(); sys.exit(3)"
        started = []

        def talkative(cmd, **k):
            if "rawvideo" not in cmd:
                return real(cmd, **k)
            started.append(real([sys.executable, "-c", flood], **k))
            timer = threading.Timer(20, started[0].kill)
            timer.daemon = True
            timer.start()
            return started[0]

        with mock.patch.object(render.subprocess, "Popen", talkative), \
                self.assertRaisesRegex(RuntimeError, r"exit code 3[\s\S]*the real reason"):
            self.make(d)

    def test_short_video_is_not_called_finished(self):
        d = self.shot()
        with mock.patch.object(render, "_video_frames", return_value=47), \
                self.assertRaisesRegex(RuntimeError, "47 frames instead of 48"):
            self.make(d)
        self.assertEqual([p.name for p in (d / "output").iterdir()], ["shot_lipsync_720p.unfinished.mp4"])

    def test_finished_video_is_whole_and_alone(self):
        out, _ = self.make(self.shot())
        self.assertEqual([p.name for p in out.parent.iterdir()], ["shot_lipsync_720p.mp4"])
        video = next(s for s in probe(out)["streams"] if s["codec_type"] == "video")
        self.assertEqual(int(video["nb_frames"]), 48)

    def test_never_replaces_a_video_that_appeared_meanwhile(self):
        part, out = self.root / "a.unfinished.mp4", self.root / "a.mp4"
        part.write_bytes(b"new")
        out.write_bytes(b"someone else's")
        with self.assertRaisesRegex(ValueError, "Refusing to overwrite"):
            render._finish(part, out)
        self.assertEqual((part.read_bytes(), out.read_bytes()), (b"new", b"someone else's"))

    def test_leftover_unfinished_video_is_kept(self):
        maker = render.FrameMaker(self.shot() / "character.png", {}, 1, 1, 1, "center", 180)
        old = self.root / "v.unfinished.mp4"
        old.write_bytes(b"keep")
        with self.assertRaisesRegex(ValueError, "unfinished"):
            render.encode(maker, [], 24, self.root / "x.wav", 1, self.root / "v.mp4")
        self.assertEqual(old.read_bytes(), b"keep")


class ShotSettings(Shots):
    def test_video_name_stays_in_the_output_folder(self):
        for i, bad in enumerate(["../../escaped", "Verse 1/2", "a\\b", "C:x", "what?", "NUL", "con.1", "..", "a\nb"]):
            with self.subTest(bad):
                self.refused(self.shot(f"s{i}", name=bad), "name")
        self.assertEqual(config.load_shot(self.shot("ok", name="Día 1 (take 2)")).output.name,
                         "Día 1 (take 2)_lipsync_720p.mp4")

    def test_frame_rate_is_never_quietly_changed(self):
        for i, bad in enumerate([23.976, 29.97, 0, -24, "24fps", float("nan"), True, None]):
            with self.subTest(bad):
                self.refused(self.shot(f"s{i}", output={"fps": bad}), "output fps")
        self.assertEqual(config.load_shot(self.shot("ok", output={"fps": "30"})).fps, 30)

    def test_other_numbers(self):
        for i, (cfg, word) in enumerate([
            ({"mouth": {"x": "left", "y": 1}}, "mouth x"), ({"mouth": {"x": 1, "y": None}}, "mouth y"),
            ({"mouth": {"x": 1, "y": 1, "scale": 0}}, "mouth scale"), ({"mouth": [1, 2]}, "mouth"),
            ({"output": {"height": 719.5}}, "output height"), ({"output": {"background": "#zzzzzz"}}, "background"),
            ({"output": {"background": [0, 0, 999]}}, "background"), ({"end": "nan"}, "end"), ({"start": "inf"}, "start"),
            ({"head_bob": {"amount_px": "lots"}}, "head_bob"), ({"blink": {"duration_frames": 2.5}}, "blink"),
            ({"start": 1, "end": 1.01}, "less than one frame"), ({"start": 5}, "past the end of the song"),
        ]):
            with self.subTest(cfg):
                self.refused(self.shot(f"s{i}", **cfg), word)

    def test_shot_json_that_is_not_a_group(self):
        d = self.shot()
        (d / "shot.json").write_text("[1, 2]")
        self.refused(d, "curly brackets")

    def test_unreadable_picture(self):
        d = self.shot()
        (d / "mouths" / "C.png").write_bytes(b"not a picture")
        self.refused(d, "pictures", "C.png")
        with redirect_stderr(io.StringIO()) as err:
            self.assertEqual(main([str(d)]), 2)
        self.assertNotIn("Traceback", err.getvalue())

    def test_two_songs_says_which_is_used(self):
        d = self.shot()
        (d / "song.mp3").write_bytes(b"x")
        self.assertTrue(any("using song.wav" in w for w in config.load_shot(d).warnings))


class MouthTiming(Shots):
    def test_bad_times_name_the_line(self):
        for bad in ("nan", "inf", "-3", "soon"):
            with self.subTest(bad), self.assertRaisesRegex(CueError, "line 2"):
                parse_tsv(f"0.0\tX\n{bad}\tD\n9.0\tA\n")

    def test_bad_json(self):
        for bad in ('{"mouthCues": [{"value": "A"}]}', '{"mouthCues": [{"start": 0}]}', '{"mouthCues": ["A"]}',
                    '{"mouthCues": {"start": 0}}', '{"mouthCues": [{"start": null, "value": "A"}]}', '{"mouthCues": [',
                    '{"mouthCues": [{"start": NaN, "value": "A"}]}'):
            with self.subTest(bad), self.assertRaises(CueError):
                parse_json(bad)

    def test_notepad_encodings(self):
        p = self.root / "c.tsv"
        for enc in ("utf-8", "utf-8-sig", "utf-16", "cp1252"):
            with self.subTest(enc):
                p.write_bytes("# café\r\n0.00\tX\r\n0.50\tD\r\n".encode(enc))
                self.assertEqual(load_cues(p), [Cue(0.0, "X"), Cue(0.5, "D")])
        p.write_bytes("Don’t stop\r\n".encode("cp1252"))
        self.assertEqual(pipeline.clean_lyrics(p, self.root / "l.txt").read_text(), "Don't stop\n")
        p.write_bytes("Don’t stop\r\n".encode("utf-16"))
        self.assertEqual(pipeline.clean_lyrics(p, self.root / "l.txt").read_text(), "Don't stop\n")

    def test_saved_times_do_not_drift(self):
        cues = [Cue(0.0, "X"), Cue(0.1875, "D"), Cue(1 / 3, "A"), Cue(0.5, "B")]
        write_tsv(cues, self.root / "c.tsv")
        for a, b in zip(cues, load_cues(self.root / "c.tsv")):
            self.assertLess(abs(a.start - b.start), 1e-4)
        self.assertIn("0.50\tB", (self.root / "c.tsv").read_text())

    def test_fixing_a_typo_does_not_need_a_clean_up(self):
        d = self.shot(cues="0.0\tX\n0.5\tQ\n")
        self.refused(d, "cues_override.tsv", "'Q'")
        (d / "cues_override.tsv").write_text("0.0\tX\n0.5\tD\n")
        self.assertTrue(self.make(d)[0].exists())

    def test_song_times_instead_of_shot_times(self):
        self.refused(self.shot(cues="61.0\tD\n62.0\tX\n"), "never move")
        out, log = self.make(self.shot("some", cues="0.0\tX\n0.5\tD\n9.0\tA\n"))
        self.assertIn("1 mouth changes in cues_override.tsv are after the end", log)

    def test_two_timing_files(self):
        d = self.shot()
        (d / "cues_override.json").write_text('{"mouthCues": [{"start": 0, "end": 1, "value": "B"}]}')
        self.refused(d, "cues_override.tsv, cues_override.json")
        cfg = json.loads((d / "shot.json").read_text())
        (d / "shot.json").write_text(json.dumps({**cfg, "cues_override": "cues_override.json"}))
        self.assertEqual(config.load_shot(d).cues_override.name, "cues_override.json")

    def edited_copy(self):
        """Run once, then set up a second shot the way the README says: with the copied timing."""
        first = self.shot("first", start=0.5)
        self.make(first)
        return (first / "work" / "cues_to_edit.tsv").read_text(encoding="utf-8")

    def test_edited_copy_works_in_the_same_shot(self):
        text = self.edited_copy()
        self.assertEqual(set(read_identity(text)), {"song-sha256", "start"})
        out, log = self.make(self.shot("again", cues=text.replace("0.50\tD", "0.58\tD"), start=0.5))
        self.assertNotIn("doesn't say which piece", log)
        self.assertEqual(load_cues(out.parent.parent / "work" / "cues.tsv")[1], Cue(0.58, "D"))

    def test_moved_start_is_caught(self):
        self.refused(self.shot("moved", cues=self.edited_copy(), start=1.0), "starting at 0.500s", "0.500s out")

    def test_changed_song_is_caught_and_can_be_accepted(self):
        text = self.edited_copy()
        d = self.shot("remix", cues=text, start=0.5)
        wav(d / "song.wav", 2.0, level=7)
        self.refused(d, "different audio file", "song-sha256")
        kept = "\n".join(line for line in text.splitlines() if "song-sha256" not in line) + "\n"
        (d / "cues_override.tsv").write_text(kept)
        self.assertTrue(self.make(d)[0].exists())

    def test_older_timing_files_still_work_with_a_reminder(self):
        out, log = self.make(self.shot(cues="0.000\tX\n0.500\tD\n1.000\tX\n"))
        self.assertTrue(out.exists())
        self.assertIn("doesn't say which piece", log)
        self.assertNotIn("Rhubarb will guess", log)


class Vocals(Shots):
    def setUp(self):
        super().setUp()

        def fake_rhubarb(vocal, out, lyrics, recognizer="x"):
            out.write_text("0.00\tX\n0.50\tD\n")
            return load_cues(out)

        for target, name, value in ((audio, "run_rhubarb", fake_rhubarb), (pipeline.tools, "rhubarb", lambda: "rhubarb")):
            p = mock.patch.object(target, name, value)
            p.start()
            self.addCleanup(p.stop)

    def test_vocal_that_ends_before_the_shot(self):
        d = self.shot(cues=None, seconds=4.0, start=3)
        wav(d / "vocal.wav", 2.0)
        self.refused(d, "vocal.wav", "ends before the shot")

    def test_vocal_of_another_length_is_mentioned(self):
        d = self.shot(cues=None)
        wav(d / "vocal.wav", 3.0)
        out, log = self.make(d)
        self.assertIn("vocal.wav is 3.00s but song.wav is 2.00s", log)
        self.assertEqual((d / "work" / "cues.tsv").read_text(), "0.00\tX\n0.50\tD\n", "Rhubarb's own file is untouched")

    def test_missing_rhubarb_is_found_before_any_work(self):
        def missing():
            raise pipeline.tools.ToolMissing("no rhubarb")
        with mock.patch.object(pipeline.tools, "rhubarb", missing):
            self.refused(self.shot(cues=None), "no rhubarb", kind=pipeline.tools.ToolMissing)


if __name__ == "__main__":
    unittest.main()
