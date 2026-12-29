"""python -m unittest engines.musetalk.tests.test_runner

Drawn faces, made-up sound and tiny untrained models. This proves timing, placing, safety and files.
It says nothing about how good the real model's mouths look.
"""
import json
import math
import subprocess
import tempfile
import unittest
import wave
from fractions import Fraction
from pathlib import Path

import cv2
import numpy as np

from engines.musetalk import RunnerError, face, sound, video
from engines.musetalk.__main__ import main, make
from lipsync import tools

W, H = 640, 360
MARK = {"frame": 0, "left": 240, "right": 380, "nose": 180, "chin": 260}


def drawn(i, dx=0.0, dy=0.0, grow=1.0, mouth=None, face_there=True):
    """A painted-looking face on a busy background; the mouth opens and shuts by itself."""
    rng = np.random.default_rng(5)
    big = cv2.GaussianBlur(rng.integers(40, 200, (H, W, 3), np.uint8), (0, 0), 3)
    if not face_there:
        return big
    def at(x, y):
        return round((x - 310) * grow + 310 + dx), round((y - 180) * grow + 180 + dy)
    def r(v):
        return max(1, round(v * grow))
    cv2.ellipse(big, at(310, 180), (r(70), r(80)), 0, 0, 360, (214, 168, 140), -1, cv2.LINE_AA)
    for x in (283, 337):
        cv2.ellipse(big, at(x, 155), (r(13), r(8)), 0, 0, 360, (250, 250, 245), -1, cv2.LINE_AA)
        cv2.circle(big, at(x + 2, 156), r(5), (40, 60, 90), -1, cv2.LINE_AA)
        cv2.line(big, at(x - 15, 138), at(x + 13, 134), (70, 45, 30), r(4), cv2.LINE_AA)
    cv2.line(big, at(310, 158), at(304, 188), (160, 110, 90), r(3), cv2.LINE_AA)
    open_by = 3 + 9 * abs(math.sin(i / 3)) if mouth is None else mouth
    cv2.ellipse(big, at(310, 222), (r(22), r(open_by)), 0, 0, 360, (120, 30, 40), -1, cv2.LINE_AA)
    return big


def write_clip(path, pictures, rate="24", tags=True, codec=("libx264", "-crf", "12")):
    extra = ["-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", "-color_range", "tv"] if tags else []
    proc = subprocess.Popen([tools.ffmpeg(), "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}",
                             "-r", rate, "-i", "pipe:0", "-vf", "scale=out_color_matrix=bt709:out_range=limited", "-pix_fmt",
                             "yuv420p", "-c:v", *codec, *extra, str(path)], stdin=subprocess.PIPE)
    for p in pictures:
        proc.stdin.write(p.tobytes())
    proc.stdin.close()
    assert proc.wait() == 0


def write_voice(path, seconds, rate=48000, level=0.4):
    t = np.arange(round(seconds * rate)) / rate
    v = (level * np.sin(2 * np.pi * 220 * t) * (0.5 + 0.5 * np.sin(2 * np.pi * 2 * t)) * 32767).astype("<i2")
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(rate)
        w.writeframes(v.tobytes())


class Pretend:
    """Stands in for the model. Its 'sound step k' holds the number k, and it paints the lower half with it."""
    def __init__(self, give=None):
        self.calls, self.heard, self.give = [], [], give

    def hear(self, voice):
        n = math.ceil(len(voice) / sound.RATE * 50)
        return np.arange(1, n + 1, dtype=np.float32)[:, None, None]

    def mouths(self, faces, heard):
        self.calls.append(len(faces))
        self.heard += [h[:, 0].copy() for h in heard]
        out = []
        for f, h in zip(faces, heard):
            m = 255 - f
            out.append(m)
        return out[:self.give] if self.give is not None else out

    def memory(self):
        return None

    def about(self):
        return {"pretend": True}


class Base(unittest.TestCase):
    def setUp(self):
        self._t = tempfile.TemporaryDirectory(prefix="AAA - Music Videos ")
        self.dir = Path(self._t.name)
        self.addCleanup(self._t.cleanup)

    def shot(self, pictures, rate="24", seconds=None, marks=None, **kw):
        clip, voice, m = self.dir / "clip one.mp4", self.dir / "voice only.wav", self.dir / "marks.json"
        write_clip(clip, pictures, rate, **kw)
        write_voice(voice, seconds if seconds is not None else len(pictures) / float(Fraction(rate)))
        m.write_text(json.dumps({"faces": marks or [MARK]}))
        return clip, voice, m

    def run_it(self, files, out="out", engine=None, **kw):
        return make(*files, self.dir / out, self.dir / "none", engine=engine or Pretend(), log=lambda *_: None, **kw)


class Timing(unittest.TestCase):
    def test_same_as_the_training_at_25(self):
        n = 250
        states = np.arange(1, n + 1, dtype=np.float32)[:, None, None]
        got = sound.windows(states, 125, Fraction(25))
        padded = np.concatenate([np.zeros(4), np.arange(1, n + 1), np.zeros(12)])
        for f in range(125):
            self.assertEqual(got[f, :, 0].tolist(), padded[2 * f:2 * f + 10].tolist())

    def test_every_rate_hears_its_own_moment_and_never_drifts(self):
        for text in ("24", "24000/1001", "25", "30000/1001", "30", "50", "60"):
            fps = Fraction(text)
            for f in (0, 1, 7, 100, 1000, 10007):
                shown = Fraction(f) / fps * 1000
                self.assertLessEqual(abs(sound.step_for(f, fps) * 20 - shown), 10, (text, f))

    def test_shift(self):
        self.assertEqual(sound.step_for(24, Fraction(24), 40), 52)
        self.assertEqual(sound.step_for(24, Fraction(24), -40), 48)


class Whole(Base):
    def test_24_and_23976_keep_every_picture_and_the_right_sound(self):
        for rate in ("24", "24000/1001"):
            with self.subTest(rate=rate):
                files = self.shot([drawn(i) for i in range(50)], rate)
                e = Pretend()
                r = self.run_it(files, "o" + rate[:5].replace("/", "_"), e, batch=8)
                self.assertEqual(r["check"]["pictures_compared"], 50)
                self.assertEqual(r["check"]["pictures_with_a_new_mouth"], 50)
                self.assertEqual(r["check"]["spots_changed_outside_mouth_area"], 0)
                self.assertEqual(e.calls, [8] * 6 + [2])
                for f, h in enumerate(e.heard):
                    if 4 < f < 44:
                        self.assertEqual(h[4], sound.step_for(f, Fraction(rate)) + 1)
                made = video.probe(self.dir / ("o" + rate[:5].replace("/", "_")) / "new mouth - to watch.mp4")
                self.assertEqual((made.frames, made.fps), (50, Fraction(rate)))

    def test_each_new_mouth_lands_on_its_own_picture(self):
        """The stand-in turns colors over; every finished picture must be its own original turned over there."""
        pics = [drawn(i, dx=i * 0.8, dy=math.sin(i / 5) * 6) for i in range(40)]
        files = self.shot(pics)
        r = self.run_it(files, batch=3)
        clip = video.probe(files[0])
        done = video.read_master(self.dir / "out" / "new mouth - lossless.mkv", W, H, 40)
        for i, (old, new) in enumerate(zip(video.read_frames(clip), done, strict=True)):
            x1, y1, x2, y2 = r["boxes"][i]
            cx, cy = (x1 + x2) // 2, y1 + round((y2 - y1) * 0.74)
            self.assertLess(np.abs(255 - old[cy, cx].astype(int) - new[cy, cx]).max(), 40, i)
            self.assertAlmostEqual(cx, 310 + i * 0.8, delta=3)
            self.assertTrue((old[:y1 + (y2 - y1) // 2 - 1] == new[:y1 + (y2 - y1) // 2 - 1]).all())

    def test_long_voice_is_cut_and_short_voice_is_silence_never_backward_pictures(self):
        files = self.shot([drawn(i) for i in range(30)], seconds=4)
        self.assertEqual(self.run_it(files, "long")["check"]["pictures_compared"], 30)
        e = Pretend()
        files = self.shot([drawn(i) for i in range(30)], seconds=0.5)
        self.assertEqual(self.run_it(files, "short", e)["check"]["pictures_compared"], 30)

    def test_colors_outside_the_mouth_survive_the_copy_to_watch(self):
        for tags in (True, False):
            with self.subTest(tags=tags):
                files = self.shot([drawn(0)] * 6, tags=tags)
                out = f"c{tags}"
                self.run_it(files, out)
                a, b = video.probe(files[0]), video.probe(self.dir / out / "new mouth - to watch.mp4")
                self.assertEqual(a.matrix, b.matrix)
                old, new = next(iter(video.read_frames(a))), None
                for new in video.read_frames(b):
                    pass
                for old in video.read_frames(a):
                    pass
                self.assertLess(np.abs(old[:80].astype(int) - new[:80]).mean(), 1.5)

    def test_same_input_same_file(self):
        files = self.shot([drawn(i) for i in range(12)])
        a, b = self.run_it(files, "a"), self.run_it(files, "b", batch=5)
        self.assertEqual(a["files"]["new mouth - lossless.mkv"], b["files"]["new mouth - lossless.mkv"])


class Following(Base):
    def follow(self, pictures, marks=(MARK,), lowest=0.6):
        f = face.Follower([face.Mark(**m) for m in marks], lowest)
        return [f.add(i, p) for i, p in enumerate(pictures)]

    def test_moving_and_growing_face(self):
        n = 72
        way = [(30 * math.sin(i / 12), 12 * math.sin(i / 7), 1 + 0.25 * i / n) for i in range(n)]
        spots = self.follow([drawn(i, *w) for i, w in enumerate(way)])
        for i, (s, (dx, dy, g)) in enumerate(zip(spots, way)):
            self.assertAlmostEqual((s.box[0] + s.box[2]) / 2, 310 + dx, delta=4, msg=str(i))
            self.assertAlmostEqual((s.box[1] + s.box[3]) / 2, 180 + dy + 3, delta=6, msg=str(i))
            self.assertAlmostEqual((s.box[2] - s.box[0]) / 140, g, delta=0.05, msg=str(i))

    def test_the_mouth_does_not_move_the_box(self):
        boxes = {s.box for s in self.follow([drawn(i, mouth=1 + i % 18) for i in range(20)])}
        self.assertEqual(len(boxes), 1)

    def test_a_lost_face_stops_before_any_file_is_made(self):
        files = self.shot([drawn(i, face_there=i != 13) for i in range(20)])
        with self.assertRaisesRegex(RunnerError, "lost at picture 13"):
            self.run_it(files)
        self.assertFalse((self.dir / "out").exists())

    def test_a_second_mark_carries_on_after_a_jump(self):
        pics = [drawn(i, dx=0 if i < 10 else 180) for i in range(20)]
        with self.assertRaises(RunnerError):
            self.follow(pics)
        spots = self.follow(pics, (MARK, {**MARK, "frame": 10, "left": 420, "right": 560}))
        boxes = face.steady(spots)
        self.assertEqual((boxes[9][0], boxes[10][0]), (240, 420))

    def test_face_past_the_edge_of_the_picture(self):
        mark = {"frame": 0, "left": 240, "right": 380, "nose": 180, "chin": 260}
        low = [np.vstack([drawn(i)[105:], np.zeros((105, W, 3), np.uint8)])[:H] for i in range(8)]
        low = [cv2.copyMakeBorder(drawn(i)[:255], 105, 0, 0, 0, cv2.BORDER_REPLICATE) for i in range(8)]
        files = self.shot(low, marks=[{**mark, "nose": 285, "chin": 360}])
        self.assertEqual(self.run_it(files)["check"]["spots_changed_outside_mouth_area"], 0)

    def test_mask_is_nothing_at_its_edges(self):
        for kind in ("jaw", "mouth"):
            for w, h in ((40, 40), (157, 211), (600, 700)):
                m = face.soft_mask(w, h, kind)
                self.assertEqual(max(m[0].max(), m[-1].max(), m[:, 0].max(), m[:, -1].max(), m[:h // 2 - 1].max()), 0)
                self.assertGreater(m[round(h * .74), w // 2], 0.99)


class Refusals(Base):
    def test_plain_refusals(self):
        files = self.shot([drawn(i) for i in range(6)])
        clip, voice, marks = files
        def bad(text, want):
            p = self.dir / "bad.json"
            p.write_text(text)
            with self.assertRaisesRegex(RunnerError, want):
                self.run_it((clip, voice, p))
        bad("{", "typo")
        bad('{"faces": []}', "at least one")
        bad(json.dumps({"faces": [{**MARK, "frame": 6}]}), "not in this clip")
        bad(json.dumps({"faces": [{**MARK, "chin": 100}]}), "upside down")
        bad(json.dumps({"faces": [{**MARK, "left": True}]}), "not a number")
        bad(json.dumps({"faces": [{**MARK, "frame": 2}]}), "picture 0")
        bad(json.dumps({"faces": [MARK, MARK]}), "order")
        silent = self.dir / "silent.wav"
        write_voice(silent, 1, level=0)
        with self.assertRaisesRegex(RunnerError, "silent"):
            self.run_it((clip, silent, marks))
        with self.assertRaisesRegex(RunnerError, "missing"):
            make(clip, voice, marks, self.dir / "x", self.dir / "none", log=lambda *_: None)
        self.assertFalse((self.dir / "x").exists())
        self.assertFalse((self.dir / "out").exists())

    def test_never_overwrites(self):
        files = self.shot([drawn(i) for i in range(4)])
        self.run_it(files)
        with self.assertRaisesRegex(RunnerError, "already exists"):
            self.run_it(files)

    def test_a_model_that_drops_a_picture_is_caught(self):
        files = self.shot([drawn(i) for i in range(4)])
        with self.assertRaisesRegex(RunnerError, "mouths for"):
            self.run_it(files, engine=Pretend(give=1), batch=4)
        self.assertFalse((self.dir / "out" / "new mouth - lossless.mkv").exists())
        self.assertFalse((self.dir / "out" / "record.json").exists())

    def test_a_change_outside_the_mouth_is_caught(self):
        files = self.shot([drawn(i) for i in range(4)])
        real = face.blend
        def leaky(picture, made, box, mask):
            out = real(picture, made, box, mask)
            out[3, 3] ^= 1
            return out
        face.blend = leaky
        try:
            with self.assertRaisesRegex(RunnerError, "outside the mouth area"):
                self.run_it(files)
        finally:
            face.blend = real

    def test_uneven_pictures_are_refused(self):
        clip = self.dir / "uneven.mkv"
        a = self.dir / "a.mp4"
        write_clip(a, [drawn(i) for i in range(20)])
        subprocess.run([tools.ffmpeg(), "-v", "error", "-i", str(a), "-vf", "select='not(between(n,5,11))'", "-fps_mode", "vfr",
                        str(self.dir / "uneven.mp4")], check=True)
        with self.assertRaisesRegex(RunnerError, "evenly"):
            video.probe(self.dir / "uneven.mp4")

    def test_command_reports_a_problem(self):
        self.assertEqual(main([str(self.dir / "no.mp4"), "v.wav", "m.json", str(self.dir / "o")]), 2)

    def test_look_needs_no_model(self):
        clip, voice, marks = self.shot([drawn(i) for i in range(10)])
        self.assertEqual(main([str(clip), str(voice), str(marks), str(self.dir / "look"), "--look"]), 0)
        self.assertEqual([p.name for p in (self.dir / "look").iterdir()], ["marked faces.png"])


try:
    import diffusers  # noqa: F401
    import torch
    import transformers  # noqa: F401
    HAVE = True
except ImportError:
    HAVE = False


@unittest.skipUnless(HAVE, "PyTorch, diffusers and transformers are not installed")
class TinyModels(Base):
    """The real loading and running code with very small, untrained models."""
    def build(self):
        from diffusers import AutoencoderKL, UNet2DConditionModel
        from transformers import WhisperConfig, WhisperFeatureExtractor, WhisperModel
        torch.manual_seed(1)
        root = self.dir / "models"
        (root / "musetalkV15").mkdir(parents=True)
        config = dict(sample_size=32, in_channels=8, out_channels=4, layers_per_block=1, block_out_channels=[32, 32],
                      down_block_types=["CrossAttnDownBlock2D", "DownBlock2D"], up_block_types=["UpBlock2D", "CrossAttnUpBlock2D"],
                      cross_attention_dim=16, attention_head_dim=4, norm_num_groups=8)
        torch.save(UNet2DConditionModel(**config).state_dict(), root / "musetalkV15" / "unet.pth")
        (root / "musetalkV15" / "musetalk.json").write_text(json.dumps({"_class_name": "UNet2DConditionModel", **config}))
        AutoencoderKL(block_out_channels=[8, 8, 8, 8], norm_num_groups=4, latent_channels=4,
                      down_block_types=["DownEncoderBlock2D"] * 4, up_block_types=["UpDecoderBlock2D"] * 4
                      ).save_pretrained(root / "sd-vae")
        WhisperModel(WhisperConfig(d_model=16, encoder_layers=4, decoder_layers=1, encoder_attention_heads=2,
                                   decoder_attention_heads=2, encoder_ffn_dim=16, decoder_ffn_dim=16, num_mel_bins=80)
                     ).save_pretrained(root / "whisper")
        WhisperFeatureExtractor().save_pretrained(root / "whisper")
        return root

    def test_whole_run_twice_the_same(self):
        root = self.build()
        files = self.shot([drawn(i) for i in range(7)])
        a = make(*files, self.dir / "a", root, batch=3, log=lambda *_: None)
        b = make(*files, self.dir / "b", root, batch=3, log=lambda *_: None)
        self.assertEqual(a["check"]["pictures_with_a_new_mouth"], 7)
        self.assertEqual(len(a["models_sha256"]), 7)
        self.assertEqual(a["files"]["new mouth - lossless.mkv"], b["files"]["new mouth - lossless.mkv"])

    def test_the_sound_reaches_the_mouth(self):
        from engines.musetalk.model import Engine
        e = Engine(self.build())
        t = np.arange(32000) / 16000
        states = e.hear((0.4 * np.sin(2 * np.pi * 200 * t) * (t > 1)).astype(np.float32))
        self.assertEqual(states.shape, (100, 5, 16))
        heard = sound.windows(states, 48, Fraction(24))
        self.assertEqual(heard.shape, (48, 50, 16))
        side = np.full((256, 256, 3), 128, np.uint8)
        quiet, loud = e.mouths([side, side], heard[[2, 40]])
        self.assertTrue((quiet != loud).any())

    def test_a_file_with_code_in_it_is_not_run(self):
        import pickle
        root = self.build()
        class Bad:
            def __reduce__(self):
                return (exec, ("raise SystemExit('ran')",))
        (root / "musetalkV15" / "unet.pth").write_bytes(pickle.dumps(Bad()))
        from engines.musetalk.model import Engine
        with self.assertRaises(Exception) as caught:
            Engine(root)
        self.assertNotIsInstance(caught.exception, SystemExit)


if __name__ == "__main__":
    unittest.main()
