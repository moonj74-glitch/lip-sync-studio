"""End-to-end timing tests: they run the real pipeline (FFmpeg encode + mux) and read the MP4 back."""

import subprocess
import tempfile
import unittest
from pathlib import Path

from lipsync import tools
from lipsync.pipeline import make_shot

from .helpers import beep_wav, decode_audio, make_art, mouth_brightness_per_frame, onsets, probe, write_shot_json

FPS = 24
BOX = (600, 320, 680, 400)  # where an 80x80 mouth centred at (640, 360) lands in a 1280x720 frame


def beep_times(first: float, until: float, step: float = 2.37) -> list[float]:
    out, t, k = [], first, 0
    while t < until:
        out.append(round(t + 0.013 * (k % 5), 4))  # deliberately off the frame grid
        k += 1
        t = first + k * step
    return out


class SixtySecondSync(unittest.TestCase):
    """Mouth opens exactly on each beep for a full minute; checks drift and trimming together."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        shot = Path(cls.tmp.name) / "sync shot"  # space in the name, like Jason's Dropbox paths
        shot.mkdir()
        make_art(shot)
        cls.start, cls.end = 5.0, 65.0
        cls.song_beeps = beep_times(1.0, 74.0)
        beep_wav(shot / "song.wav", 75.0, cls.song_beeps)
        cls.expected = [t - cls.start for t in cls.song_beeps if cls.start <= t < cls.end - 0.1]
        cues = ["0.000\tX"]
        for t in cls.expected:
            cues += [f"{t:.4f}\tD", f"{t + 0.25:.4f}\tA"]
        (shot / "cues_override.tsv").write_text("\n".join(cues) + "\n")
        write_shot_json(shot, start=cls.start, end=cls.end, name="sync")
        cls.video = make_shot(shot, log=lambda m: None)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_lengths_match(self):
        info = probe(self.video)
        v = next(s for s in info["streams"] if s["codec_type"] == "video")
        a = next(s for s in info["streams"] if s["codec_type"] == "audio")
        self.assertEqual(int(v["nb_frames"]), 60 * FPS)
        self.assertAlmostEqual(float(v["duration"]), 60.0, delta=1 / FPS)
        self.assertAlmostEqual(float(a["duration"]), 60.0, delta=1 / FPS)

    def test_trim_keeps_the_right_audio(self):
        got = onsets(decode_audio(self.video))
        self.assertEqual(len(got), len(self.expected))
        for want, have in zip(self.expected, got):
            self.assertAlmostEqual(have, want, delta=0.005)

    def test_mouth_opens_on_every_beep_under_one_frame(self):
        audio_onsets = onsets(decode_audio(self.video))
        bright = mouth_brightness_per_frame(self.video, BOX)
        self.assertEqual(len(bright), 60 * FPS)
        open_frames = [i for i in range(1, len(bright)) if bright[i] > 200 and bright[i - 1] <= 200]
        self.assertEqual(len(open_frames), len(audio_onsets))
        worst = 0.0
        for f, t in zip(open_frames, audio_onsets):
            err = abs(f / FPS - t)
            worst = max(worst, err)
            self.assertLess(err, 1 / FPS, f"beep at {t:.3f}s but mouth opened at frame {f}")
        # the last beep is near the end of the minute: no drift build-up
        self.assertGreater(audio_onsets[-1], 55.0)
        print(f"\n  60 s sync: {len(open_frames)} beeps, worst picture/sound gap {worst * 1000:.1f} ms "
              f"(one frame = {1000 / FPS:.1f} ms)")


class Mp3Trim(unittest.TestCase):
    """MP3s carry encoder padding; the cut must still land on the right spot."""

    def test_mp3_start_end(self):
        with tempfile.TemporaryDirectory() as td:
            shot = Path(td)
            make_art(shot)
            beeps = [3.0, 10.5, 12.0, 15.25, 20.5, 25.0]
            beep_wav(shot / "tmp.wav", 30.0, beeps)
            subprocess.run([tools.ffmpeg(), "-v", "error", "-i", str(shot / "tmp.wav"), "-c:a", "libmp3lame",
                            "-b:a", "192k", str(shot / "song.mp3")], check=True)
            (shot / "tmp.wav").unlink()
            (shot / "cues_override.tsv").write_text("0\tX\n")
            write_shot_json(shot, start="0:10.25", end="0:20.75", name="mp3")
            video = make_shot(shot, log=lambda m: None)
            got = onsets(decode_audio(video))
            want = [b - 10.25 for b in beeps if 10.25 <= b < 20.75]
            self.assertEqual(len(got), len(want))
            for w, g in zip(want, got):
                self.assertAlmostEqual(g, w, delta=0.005)
            v = next(s for s in probe(video)["streams"] if s["codec_type"] == "video")
            self.assertEqual(int(v["nb_frames"]), round(10.5 * FPS))

    def test_end_past_song_is_padded_with_silence(self):
        with tempfile.TemporaryDirectory() as td:
            shot = Path(td)
            make_art(shot)
            beep_wav(shot / "song.wav", 4.0, [1.0])
            (shot / "cues_override.tsv").write_text("0\tX\n")
            write_shot_json(shot, start=0, end=6.0, name="pad")
            video = make_shot(shot, log=lambda m: None)
            info = probe(video)
            a = next(s for s in info["streams"] if s["codec_type"] == "audio")
            self.assertAlmostEqual(float(a["duration"]), 6.0, delta=1 / FPS)


class HdOutput(unittest.TestCase):
    def test_1080_from_small_art_is_upscaled(self):
        with tempfile.TemporaryDirectory() as td:
            shot = Path(td)
            make_art(shot)  # 1280x720 art -> drawn at 720 and upscaled
            beep_wav(shot / "song.wav", 2.0, [0.5])
            (shot / "cues_override.tsv").write_text("0\tX\n0.5\tD\n")
            write_shot_json(shot, name="hd")
            video = make_shot(shot, height=1080, log=lambda m: None)
            v = next(s for s in probe(video)["streams"] if s["codec_type"] == "video")
            self.assertEqual((v["width"], v["height"]), (1920, 1080))
            self.assertTrue(video.name.endswith("_1080p.mp4"))


if __name__ == "__main__":
    unittest.main()
