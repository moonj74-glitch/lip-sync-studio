"""python -m unittest engines.musetalk.tests.test_runner

Drawn faces, made-up sound and tiny untrained models. This proves timing, placing, safety and files.
It says nothing about how good the real model's mouths look.
"""
import json
import math
import subprocess
import tempfile
import unittest
import unittest.mock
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
        self.calls, self.heard, self.give, self.examples = [], [], give, []

    def hear(self, voice):
        n = math.ceil(len(voice) / sound.RATE * 50)
        return np.arange(1, n + 1, dtype=np.float32)[:, None, None]

    def mouths(self, faces, heard, silence=None, strength=1.0, examples=None):
        self.examples += examples or []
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
        kw = {"jaw_room": 0, "detail": 0, **kw}
        return make(*files, self.dir / out, self.dir / "none", engine=engine or Pretend(), log=lambda *_: None, **kw)


    def unfinished(self, why, out="out"):
        """Nothing has the finished name, and the folder that is left says why."""
        self.assertFalse((self.dir / out).exists())
        left = self.dir / f"{out} (unfinished)"
        self.assertIn(why, (left / "NOT FINISHED.txt").read_text())
        self.assertFalse((left / "record.json").exists())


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
        self.assertEqual(self.run_it(files, "long", fit=True)["check"]["pictures_compared"], 30)
        e = Pretend()
        files = self.shot([drawn(i) for i in range(30)], seconds=0.5)
        self.assertEqual(self.run_it(files, "short", e, fit=True)["check"]["pictures_compared"], 30)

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
        for i, p in enumerate(pictures):
            f.add(i, p)
        return f.spots

    def test_moving_and_growing_face(self):
        n = 72
        way = [(30 * math.sin(i / 12), 12 * math.sin(i / 7), 1 + 0.25 * i / n) for i in range(n)]
        spots = self.follow([drawn(i, *w) for i, w in enumerate(way)])
        for i, (s, (dx, dy, g)) in enumerate(zip(spots, way)):
            self.assertAlmostEqual((s.box[0] + s.box[2]) / 2, 310 + dx, delta=4, msg=str(i))
            self.assertAlmostEqual((s.box[1] + s.box[3]) / 2, 180 + dy + 3, delta=6, msg=str(i))
            self.assertAlmostEqual((s.box[2] - s.box[0]) / 140, g, delta=0.05, msg=str(i))

    def test_the_mouth_does_not_move_the_box(self):
        boxes = np.array([s.box for s in self.follow([drawn(i, mouth=1 + i % 18) for i in range(20)])])
        self.assertLess(np.ptp(boxes, axis=0).max(), 0.6)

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
                m = face.soft_mask(w, h, face.AREAS[kind])
                self.assertEqual(max(m[0].max(), m[-1].max(), m[:, 0].max(), m[:, -1].max(), m[:h // 2 - 1].max()), 0)
                self.assertGreater(m[round(h * .74), w // 2], 0.99)


    def test_marks_in_one_shot_do_not_make_the_square_jump(self):
        pics = [drawn(i, dx=i * 1.0) for i in range(24)]
        second = {**MARK, "frame": 12, "left": 258, "right": 398, "chin": 263}       # marked 6 pixels further right
        spots = self.follow(pics, (MARK, second))
        self.assertFalse(spots[12].begins)
        lefts = np.array([b[0] for b in face.steady(spots)])
        self.assertEqual((lefts[0], lefts[12]), (240, 258))
        self.assertLessEqual(np.abs(np.diff(lefts)).max(), 3)
        cut = self.follow(pics, (MARK, {**second, "cut": True}))
        self.assertTrue(cut[12].begins)

    def test_a_fast_nod_is_followed_without_lag(self):
        drop = [0] * 8 + [2, 8, 18, 32, 46, 56, 62, 64] + [64] * 8
        boxes = face.steady(self.follow([drawn(i, dy=d) for i, d in enumerate(drop)]))
        for i, (b, d) in enumerate(zip(boxes, drop)):
            self.assertAlmostEqual(b[1], 100 + d, delta=2, msg=str(i))

    def test_the_mouth_area_goes_where_the_marks_say(self):
        first = {**MARK, "mouth": [245, 195, 315, 255]}
        second = {**MARK, "frame": 10, "mouth": [305, 195, 375, 255]}
        files = self.shot([drawn(i) for i in range(16)], marks=[first, second])
        r = self.run_it(files)
        clip = video.probe(files[0])
        middle = []
        for old, new in zip(video.read_frames(clip), video.read_master(self.dir / "out" / "new mouth - lossless.mkv", W, H, 16)):
            _, xs = np.nonzero((old != new).any(axis=2))
            self.assertGreaterEqual(xs.min(), 244)
            self.assertLessEqual(xs.max(), 376)
            middle.append((xs.min() + xs.max()) / 2)
        self.assertAlmostEqual(middle[0], 280, delta=3)
        self.assertAlmostEqual(middle[5], 310, delta=4)
        self.assertAlmostEqual(middle[10], 340, delta=3)
        self.assertLess(np.abs(np.diff(middle)).max(), 9)
        self.assertEqual(len(r["areas"]), 16)


def uneven(path, expression, rate="25", base="1/1000", count=25):
    subprocess.run([tools.ffmpeg(), "-v", "error", "-f", "lavfi", "-i", f"testsrc2=s=64x64:r={rate}", "-frames:v", str(count),
                    "-vf", f"settb={base},setpts='{expression}'", "-fps_mode", "passthrough", "-enc_time_base", base, "-c:v", "ffv1",
                    str(path)], check=True)


class Better(Base):
    """What the first runs with the real model asked for."""
    def test_room_for_the_jaw_keeps_the_nose_halfway(self):
        a, b = face.Mark(0, 240, 380, 180, 260), face.Mark(0, 240, 380, 180, 260, room=0.25)
        self.assertEqual(a.square()[:3], (240, 100, 380))
        x1, y1, x2, y2 = b.square()
        self.assertEqual((x1, y1, x2), (240, 80, 380))
        self.assertAlmostEqual(y2, 180 + 100 * (1 + 20 / 300))
        self.assertEqual(a.box(), b.box())      # following does not depend on it

    def test_beard_stays_sharp_and_a_new_mouth_stays_new(self):
        rng = np.random.default_rng(2)
        old = np.full((400, 340, 3), (150, 110, 80), np.uint8)
        for _ in range(4000):
            x, y = rng.integers(0, 330), rng.integers(200, 380)
            cv2.line(old, (int(x), int(y)), (int(x + 3), int(y + 12)), (60, 40, 30), 1, cv2.LINE_AA)
        made = cv2.GaussianBlur(old, (0, 0), 6)
        cv2.ellipse(made, (170, 280), (60, 30), 0, 0, 360, (30, 5, 5), -1)       # the new open mouth
        out = face.Detail()(made, [old])
        def fine(p, part):
            p = p.astype(np.float32)
            return float((p - cv2.GaussianBlur(p, (0, 0), 3))[part].std())
        beard, mouth = np.s_[330:370, 40:300], np.s_[270:290, 140:200]
        self.assertGreater(fine(out, beard), 0.8 * fine(old, beard))
        self.assertLess(fine(made, beard), 0.2 * fine(old, beard))
        self.assertLess(np.abs(out[mouth].astype(int) - made[mouth]).max(), 12)
        self.assertTrue((face.Detail(0)(made, [old]) == made).all())

    def test_the_beard_comes_from_the_relaxed_picture_where_the_old_mouth_was_open(self):
        rng = np.random.default_rng(3)
        calm = np.full((400, 340, 3), (150, 110, 80), np.uint8)
        for _ in range(4000):
            x, y = rng.integers(0, 330), rng.integers(200, 380)
            cv2.line(calm, (int(x), int(y)), (int(x + 3), int(y + 12)), (60, 40, 30), 1, cv2.LINE_AA)
        old = calm.copy()
        cv2.ellipse(old, (170, 300), (80, 60), 0, 0, 360, (20, 5, 5), -1)
        made = cv2.GaussianBlur(calm, (0, 0), 6)        # the new mouth is closed: beard where the hole was
        spot = np.s_[290:330, 130:210]
        fine = lambda p: float((p.astype(np.float32) - cv2.GaussianBlur(p.astype(np.float32), (0, 0), 3))[spot].std())
        alone, both = face.Detail()(made, [old]), face.Detail()(made, [old, calm])
        self.assertLess(fine(alone), 0.4 * fine(calm))
        self.assertGreater(fine(both), 0.7 * fine(calm))

    def test_examples_follow_the_pose_and_fade(self):
        spots = [face.Spot((0, 0, 9, 9), 1, i in (0, 20)) for i in range(30)]
        up, down = np.zeros((48, 64), np.float32), np.zeros((48, 64), np.float32)
        up[0, 0] = down[0, 1] = 1
        poses = [up] * 10 + [down] * 20
        got = face.choose_examples(spots, poses, [2, 15])
        self.assertEqual((got[0], got[4], got[15]), ([(2, 1)], [(2, 1)], [(15, 1)]))
        self.assertTrue(any(len(g) == 2 for g in got[7:13]))
        for g in got[:20]:
            self.assertAlmostEqual(sum(s for _, s in g), 1)
        self.assertEqual(got[25], [])       # another shot has no relaxed picture: its own pictures are used
        share = [dict(g).get(15, 0) for g in got[:20]]
        self.assertLessEqual(max(np.diff(share)), 0.17)

    def test_relaxed_pictures_in_a_whole_run(self):
        files = self.shot([drawn(i, mouth=2 if i < 5 else 20) for i in range(16)])
        files[2].write_text(json.dumps({"faces": [MARK], "relaxed": [1, 3]}))
        e = Pretend()
        r = self.run_it(files, engine=e, detail=1)
        self.assertEqual(len(e.examples), 16)
        self.assertTrue(all(name in (1, 3) for some in e.examples for name, _, _ in some))
        self.assertEqual(len(r["example_for_each_picture"]), 16)
        self.assertEqual(r["check"]["spots_changed_outside_mouth_area"], 0)
        for wrong in ([99], "x", [True]):
            files[2].write_text(json.dumps({"faces": [MARK], "relaxed": wrong}))
            with self.assertRaisesRegex(RunnerError, "relaxed"):
                self.run_it(files, "w")
        files[2].write_text(json.dumps({"faces": [MARK], "relaxd": [1]}))
        with self.assertRaisesRegex(RunnerError, "unknown"):
            self.run_it(files, "w")

    def test_fullness_follows_the_open_vowel_not_the_hum(self):
        t = np.arange(sound.RATE) / sound.RATE
        def note(formant, loud=1.0):        # a 150 Hz voice, strongest near its formant
            return loud * sum(np.sin(2 * np.pi * 150 * k * t) * np.exp(-((150 * k - formant) / 250) ** 2) for k in range(1, 20)).astype(np.float32)
        ah, mm, none = note(800), note(150), np.zeros(sound.RATE, np.float32)
        voice = np.concatenate([none, ah, mm, ah * 0.1, none]) * 0.2
        got = sound.fullness(voice, 120, Fraction(24))
        self.assertLess(got[6:18].max(), 0.02)
        self.assertGreater(got[30:42].min(), 0.95)
        self.assertLess(got[54:66].max(), 0.35)
        self.assertTrue(0.05 < got[78:90].mean() < 0.6)
        self.assertLess(got[102:].max(), 0.02)
        self.assertLess(np.abs(np.diff(got)).max(), 0.7)
        half = int(np.argmax(got > 0.5))
        self.assertLessEqual(abs(half - 24), 1)                      # opens where the note starts
        later = sound.fullness(voice, 96, Fraction(24), lead_in=1.0)
        self.assertLess(np.abs(later - got[24:])[1:].max(), 0.01)    # a lead-in only moves the start; its silence shuts no first picture
        self.assertGreater(later[0], got[24])
        self.assertLess(np.abs(sound.fullness(voice, 100, Fraction(24), shift_ms=250) - got[6:106]).max(), 0.01)

    def test_the_example_opens_with_the_voice(self):
        files = self.shot([drawn(i, mouth=2 if i < 5 else 20) for i in range(16)])
        files[2].write_text(json.dumps({"faces": [MARK], "relaxed": [1], "open": [9]}))
        full = np.linspace(0, 1, 16)
        with unittest.mock.patch.object(sound, "fullness", lambda *a: full):
            e = Pretend()
            r = self.run_it(files, engine=e, detail=1)
            half = Pretend()
            self.run_it(files, "half", engine=half, opening=0.5)
        shares = [{name: s for name, _, s in some} for some in e.examples]
        self.assertEqual((shares[0], shares[15]), ({1: 1}, {9: 1}))
        for i, s in enumerate(shares):
            self.assertAlmostEqual(s.get(9, 0), full[i])
            self.assertAlmostEqual(sum(s.values()), 1)
        self.assertAlmostEqual({n: s for n, _, s in half.examples[15]}[9], 0.5)
        self.assertEqual(r["check"]["spots_changed_outside_mouth_area"], 0)
        self.assertEqual(len(r["opening_for_each_picture"]), 16)
        for wrong, word in (({"open": [9]}, "relaxed"), ({"relaxed": [9], "open": [9]}, "only be one"), ({"relaxed": [1], "open": [99]}, "open")):
            files[2].write_text(json.dumps({"faces": [MARK], **wrong}))
            with self.assertRaisesRegex(RunnerError, word):
                self.run_it(files, "w")

    def test_old_opening_is_read_from_the_named_pictures(self):
        def view(gap, light=0, beside=(90, 60, 40)):
            p = np.full((400, 340, 3), 120 + light, np.uint8)
            p[260:, :60] = beside                                   # a microphone standing still
            cv2.ellipse(p, (170, 290), (60, gap), 0, 0, 360, (15 + light,) * 3, -1)
            return p
        gaps = [2, 10, 20, 30, 40, 2]
        lowers = [face.lower(view(g, light)) for g, light in zip(gaps, [0, 0, 0, 0, 0, 25])]
        got = face.old_opening(lowers, [[(0, 1.0)]] * 6, [[(4, 1.0)]] * 6)
        self.assertEqual((got[0], got[4]), (0, 1))
        self.assertTrue((np.diff(got[:5]) > 0.1).all())
        self.assertLess(got[5], 0.12)                               # only brighter, not open
        self.assertTrue((face.old_opening(lowers, [[(0, 1.0)]] * 6, [[]] * 6) == 0).all())

    def test_the_larger_area_comes_early_and_goes_late_but_not_across_a_cut(self):
        spots = [face.Spot((0, 0, 9, 9), 1, i in (0, 20)) for i in range(40)]
        old, new = np.zeros(40), np.zeros(40)
        old[8:12], new[17:20] = 1, 1
        got = face.wider_area(spots, old, new)
        self.assertTrue((got[8:12] == 1).all() or got[8:12].min() > 0.95)
        self.assertGreater(got[7], 0.8)
        self.assertGreater(got[12], 0.8)
        self.assertEqual(got[1], 0)
        self.assertTrue((got[20:] == 0).all())
        self.assertGreater(got[19], 0.95)
        self.assertLess(np.abs(np.diff(got[:20])).max(), 0.45)

    def test_jaw_area_in_a_whole_run(self):
        files = self.shot([drawn(i, mouth=2 if i < 8 else 20) for i in range(20)])
        x1, y1, x2, y2 = face.Mark(0, *(MARK[k] for k in ("left", "right", "nose", "chin"))).square()
        w, h = x2 - x1, y2 - y1
        part = lambda a, b, c, d: [round(x1 + a * w, 1), round(y1 + b * h, 1), round(x1 + c * w, 1), round(y1 + d * h, 1)]
        mark = {**MARK, "mouth": part(.3, .6, .7, .8), "jaw": part(.25, .58, .75, .95)}
        files[2].write_text(json.dumps({"faces": [mark], "relaxed": [1], "open": [15]}))
        with unittest.mock.patch.object(sound, "fullness", lambda *a: np.zeros(20)):
            r = self.run_it(files)
        self.assertEqual(r["jaw_area_share"][0], 0)
        self.assertEqual(r["jaw_area_share"][15], 1)
        self.assertLess(r["areas"][0][3], 0.85)
        self.assertGreater(r["areas"][15][3], 0.93)
        self.assertEqual(r["check"]["spots_changed_outside_mouth_area"], 0)
        for marks, word in (({"faces": [mark]}, "jaw"), ({"faces": [{**mark, "jaw": part(.4, .6, .7, .8)}], "relaxed": [1], "open": [15]}, "lies inside"),
                            ({"faces": [{**mark, "jaw": part(.25, .58, .75, 1.2)}], "relaxed": [1], "open": [15]}, "inside the face square")):
            files[2].write_text(json.dumps(marks))
            with self.assertRaisesRegex(RunnerError, word):
                self.run_it(files, "w")

    # The review of December 29 (Perplexity, 13 faults in 0.6.0), one check for each.

    def note(self, seconds, *parts, loud=0.2):
        t = np.arange(round(seconds * sound.RATE)) / sound.RATE
        return (loud * sum(a * np.sin(2 * np.pi * f * t) for f, a in parts)).astype(np.float32)

    def test_a_short_note_and_a_hum_do_not_open_the_silence(self):
        z = np.zeros(sound.RATE, np.float32)
        ah = self.note(0.08, (300, .5), (750, 1), (1200, .7))
        got = sound.fullness(np.concatenate([z, ah, z, z]), 72, Fraction(24))
        self.assertGreater(got[24:26].max(), 0.5)
        self.assertLess(np.delete(got, range(22, 29)).max(), 0.01)
        self.assertLess(sound.fullness(self.note(2, (120, 1), (240, .3)), 48, Fraction(24)).max(), 0.05)       # a loud hum
        self.assertLess(sound.fullness(self.note(2, (6000, 1), (5000, 1)), 48, Fraction(24)).max(), 0.05)      # a bright noise

    def test_the_mouth_closes_beyond_the_ends_of_the_sound_and_at_every_rate_alike(self):
        ah = self.note(2, (300, .5), (750, 1), (1200, .7))
        got = sound.fullness(ah, 48, Fraction(24), shift_ms=400)
        self.assertTrue((got[-8:] == 0).all())
        self.assertGreater(got[20], 0.9)
        z = np.zeros(sound.RATE, np.float32)
        for fps in (Fraction(24000, 1001), Fraction(24), Fraction(25), Fraction(30), Fraction(60)):
            got = sound.fullness(np.concatenate([z, ah]), int(3 * fps), fps)
            first = int(np.argmax(got > 0.5))
            self.assertLessEqual(abs((sound.step_for(first, fps) + 1) / 50 - 1.0), 0.5 / float(fps) + 0.02, fps)

    def test_a_clip_that_is_silent_itself_is_refused(self):
        clip, voice, marks = self.shot([drawn(i) for i in range(24)])
        with wave.open(str(voice), "wb") as w:
            w.setnchannels(1), w.setsampwidth(2), w.setframerate(16000)
            w.writeframes((8000 * np.sin(np.arange(32000) / 13) * (np.arange(32000) < 15900)).astype("<i2").tobytes())
        with self.assertRaisesRegex(RunnerError, "silent for the whole clip"):
            self.run_it((clip, voice, marks), lead_in=1.0)

    def test_the_copy_to_watch_keeps_the_whole_sound(self):
        pictures = [drawn(i) for i in range(3)]
        clip, voice, marks = self.shot(pictures)
        self.run_it((clip, voice, marks), song=voice)
        raw = subprocess.run([tools.ffmpeg(), "-v", "error", "-i", str(self.dir / "out" / "new mouth - to watch.mp4"), "-f", "f32le", "-ac", "1",
                              "-ar", "48000", "pipe:1"], capture_output=True, check=True).stdout
        self.assertGreaterEqual(len(raw) / 4 / 48000, 3 / 24 - 0.001)

    def test_a_marked_picture_keeps_its_own_area(self):
        pictures = [drawn(i, dx=round(6 * math.sin(i)), dy=round(5 * math.cos(1.7 * i))) for i in range(15)]
        files = self.shot(pictures)
        x1, y1, x2, y2 = face.Mark(0, *(MARK[k] for k in ("left", "right", "nose", "chin"))).square()
        w, h = x2 - x1, y2 - y1
        def at(i):
            dx, dy = round(6 * math.sin(i)), round(5 * math.cos(1.7 * i))
            part = [round(x1 + .3 * w + dx), round(y1 + .6 * h + dy), round(x1 + .7 * w + dx), round(y1 + .8 * h + dy)]
            return {"frame": i, "left": MARK["left"] + dx, "right": MARK["right"] + dx, "nose": MARK["nose"] + dy, "chin": MARK["chin"] + dy, "mouth": part}
        marks = [at(0), at(7)]
        files[2].write_text(json.dumps({"faces": marks}))
        self.run_it(files)
        new = list(video.read_master(self.dir / "out" / "new mouth - lossless.mkv", 640, 360, 15))
        old = list(video.read_frames(video.probe(files[0])))
        for m in marks:
            different = (new[m["frame"]] != old[m["frame"]]).any(axis=2)
            a, b, c, d = m["mouth"]
            self.assertTrue(different[b:d, a:c].any())
            different[b:d, a:c] = False
            self.assertEqual(int(different.sum()), 0)

    def test_a_wrong_lowest_match_is_refused(self):
        files = self.shot([drawn(i) for i in range(3)])
        for wrong in (0, -1, 1.1, float("nan")):
            with self.assertRaisesRegex(RunnerError, "lowest-match"):
                self.run_it(files, "w", lowest=wrong)

    def test_an_example_comes_in_without_a_jump(self):
        rng = np.random.default_rng(5)
        old = np.full((300, 260, 3), 120, np.uint8)
        other = np.clip(120 + rng.normal(0, 40, old.shape), 0, 255).astype(np.uint8)
        made = old.copy()
        look = lambda share: face.Detail()(made, [old, other], [1.0, share]).astype(int)
        self.assertLessEqual(np.abs(look(1e-7) - face.Detail()(made, [old])).max(), 1)
        steps = [look(s) for s in np.linspace(0, 1, 41)]
        self.assertLess(max(np.abs(a - b).mean() for a, b in zip(steps, steps[1:])), 3)
        self.assertGreater(np.abs(steps[-1] - steps[0]).mean(), 8)

    def test_the_record_and_the_jaw_rule_go_by_the_shot(self):
        def two(i):
            return drawn(i, mouth=2 if i % 10 < 5 else 20)
        files = self.shot([two(i) for i in range(20)])
        second = {**MARK, "frame": 10, "cut": True}
        files[2].write_text(json.dumps({"faces": [MARK, second], "relaxed": [1, 11], "open": [7]}))
        with unittest.mock.patch.object(sound, "fullness", lambda *a: np.ones(20)):
            r = self.run_it(files)
            self.assertEqual(r["opening_for_each_picture"], [1.0] * 10 + [0.0] * 10)
            x1, y1, x2, y2 = face.Mark(0, *(MARK[k] for k in ("left", "right", "nose", "chin"))).square()
            w, h = x2 - x1, y2 - y1
            part = lambda a, b, c, d: [round(x1 + a * w), round(y1 + b * h), round(x1 + c * w), round(y1 + d * h)]
            areas = {"mouth": part(.3, .6, .7, .8), "jaw": part(.25, .58, .75, .95)}
            for faces in ([{**MARK, **areas}, {**second, **areas}], [{**MARK, **areas}, {**MARK, "frame": 5}]):
                files[2].write_text(json.dumps({"faces": faces, "relaxed": [1, 11], "open": [7]}))
                with self.assertRaisesRegex(RunnerError, "jaw"):
                    self.run_it(files, "w")

    def test_a_microphone_in_front_is_never_touched(self):
        pictures = [drawn(i) for i in range(6)]
        files = self.shot(pictures)
        x1, y1, x2, y2 = [round(v) for v in face.Mark(0, *(MARK[k] for k in ("left", "right", "nose", "chin"))).square()]
        cx, cy = (x1 + x2) // 2, y1 + round(.75 * (y2 - y1))
        files[2].write_text(json.dumps({"faces": [MARK], "protect": [[cx, cy, 9], [x1, y1, cx - 14, y2]]}))
        r = self.run_it(files)
        self.assertEqual(r["check"]["spots_changed_outside_mouth_area"], 0)
        old = list(video.read_frames(video.probe(files[0])))
        new = list(video.read_master(self.dir / "out" / "new mouth - lossless.mkv", 640, 360, 6))
        for a, b in zip(old, new):
            self.assertTrue((a[cy - 6:cy + 7, cx - 6:cx + 7] == b[cy - 6:cy + 7, cx - 6:cx + 7]).all())
            self.assertTrue((a[:, x1:cx - 14] == b[:, x1:cx - 14]).all())
            self.assertTrue((a[cy, cx + 14:cx + 20] != b[cy, cx + 14:cx + 20]).any())
        for wrong in ([[1, 2]], [[5, 5, 2, 9]], [[5, 5, 0]], ["x"], 3):
            files[2].write_text(json.dumps({"faces": [MARK], "protect": wrong}))
            with self.assertRaisesRegex(RunnerError, "protect"):
                self.run_it(files, "w")

    # Jason, December 29, 2:54 PM, on stretching for lip sync: "Yes, mouth only"

    def painted(self, gap, mic=False):
        p = np.full((440, 300, 3), (190, 140, 110), np.uint8)
        p[::8] = (170, 120, 95)                                      # lines, so every movement can be seen
        cv2.ellipse(p, (150, 320), (46, gap + 12), 0, 0, 360, (190, 80, 80), -1)
        if gap:
            cv2.ellipse(p, (150, 320), (36, gap), 0, 0, 360, (25, 8, 8), -1)
        if mic:
            cv2.circle(p, (262, 340), 40, (15, 15, 15), -1)
        return p, face.soft_mask(300, 440, (0.15, 0.6, 0.9, 0.95))

    def test_the_opening_is_found_and_a_microphone_is_not_a_mouth(self):
        for mic in (False, True):
            new, mask = self.painted(10, mic)
            x, top, high, wide = face.find_opening(new, mask)
            self.assertTrue(abs(x - 150) < 3 and abs(top - 310) < 3 and abs(high - 21) < 4 and abs(wide - 72) < 6, (x, top, high, wide))
            self.assertIsNone(face.find_opening(*self.painted(0, mic)))

    def test_opening_moves_the_lower_lip_and_nothing_else(self):
        new, mask = self.painted(10)
        place = face.find_opening(new, mask)
        got, _ = face.open_mouth(new, *place, 12.0, end=410.0)
        again = face.find_opening(got, mask)
        self.assertLess(abs(again[1] - place[1]), 1.5)                # the upper lip stays
        self.assertLess(abs(again[2] - place[2] - 12), 2.5)           # the opening is 12 higher
        moved = (got != new).any(axis=2)
        ys, xs = np.nonzero(moved)
        self.assertGreaterEqual(ys.min(), place[1] - 2)
        self.assertLessEqual(ys.max(), 410)                           # nothing at the chin edge
        self.assertTrue(xs.min() > 85 and xs.max() < 215)             # not the cheeks
        line = got[:, 150].astype(int).sum(axis=1)
        self.assertLessEqual(line.max(), new.astype(int).sum(axis=2).max() + 12)       # nothing new is drawn
        self.assertAlmostEqual(_, 12.0)
        tight, really = face.open_mouth(new, *place, 40.0, end=365.0)         # no room: it opens less instead of folding the skin
        self.assertLessEqual(np.nonzero((tight != new).any(axis=2))[0].max(), 366)
        self.assertTrue(0 < really < 20)                              # and says how far it really opened

    def test_a_quick_close_and_a_silence_are_never_pulled_open(self):
        """GPT's finding of December 29 in 0.9.0: one closed picture between two open ones was opened by 6.5 spots."""
        spots = [face.Spot((0, 0, 9, 9), 1, i == 0) for i in range(60)]
        boxes, place = [(0, 0, 300, 440)] * 60, (150.0, 310.0, 21.0, 72.0)
        get = lambda found, full: np.array([k[4] if k else 0 for k in face.plan_opening(found, boxes, spots, full, 0.06, 24.0)])
        for long in (1, 2, 3):
            shut = slice(30, 30 + long)
            found = [place] * 60
            found[shut] = [None] * long
            amount = get(found, np.ones(60))
            self.assertTrue((amount[shut] == 0).all(), long)
            self.assertTrue(5 < amount[29] < amount[27] and 5 < amount[30 + long] < amount[33 + long], long)
            quiet = np.ones(60)
            quiet[shut] = 0
            self.assertTrue((get([place] * 60, quiet)[shut] == 0).all(), long)

    def test_a_narrow_mouth_opened_far_stays_smooth_inside(self):
        """Found with the real model: opened by more than its own height, the mouth got a light patch in the middle."""
        shade = np.tile(np.linspace(0, 200, 440)[:, None, None], (1, 300, 3)).astype(np.uint8)
        got = face.open_mouth(shade, 150.0, 300.0, 5.0, 72.0, 14.0, end=410.0)[0].astype(int)
        steps = np.diff(got[:, :, 0], axis=0)
        self.assertGreaterEqual(steps.min(), -1)                      # it only ever gets lighter downward, as before
        self.assertLessEqual(steps.max(), 3)
        self.assertLessEqual(np.abs(np.diff(got[:, :, 0], axis=1)).max(), 2)

    def test_no_old_texture_lands_inside_the_opened_mouth(self):
        new, mask = self.painted(10)
        place = face.find_opening(new, mask)
        got, _ = face.open_mouth(new, *place, 12.0, end=410.0)
        noisy = np.clip(got.astype(int) + np.random.default_rng(2).integers(-25, 26, got.shape), 0, 255).astype(np.uint8)
        leave = face.inside_mouth(got.shape, *place, 12.0)
        with_it, without = face.Detail()(got, [noisy], leave=leave).astype(int), face.Detail()(got, [noisy]).astype(int)
        middle = np.s_[315:335, 130:170]
        self.assertGreater(np.abs(without - got)[middle].max(), 5)
        self.assertEqual(np.abs(with_it - got)[middle].max(), 0)
        self.assertTrue((with_it[380:] == without[380:]).all())       # the beard below is as before
        self.assertLess(face.inside_mouth(got.shape, *place, 0.05).max(), 0.05)

    def test_the_amount_follows_voice_and_model_and_stops_at_a_cut(self):
        spots = [face.Spot((0, 0, 9, 9), 1, i in (0, 30)) for i in range(60)]
        boxes = [(0, 0, 300, 440)] * 60
        found = [(150.0, 310.0, 21.0, 72.0)] * 60
        found[14:17] = [None] * 3                                     # the model closed the mouth for an "m"
        full = np.r_[np.zeros(5), np.ones(25), np.zeros(30)]
        plan = face.plan_opening(found, boxes, spots, full, 0.06, 24.0)
        amount = np.array([k[4] if k else 0 for k in plan])
        self.assertTrue((amount[:3] == 0).all() and (amount[30:] == 0).all())
        self.assertAlmostEqual(amount[22], 0.06 / 2 * 440, places=1)
        self.assertGreater(amount[29], 12)                            # full until the cut
        self.assertTrue((amount[14:17] == 0).all())
        self.assertEqual(face.plan_opening([None] * 60, boxes, spots, full, 0.06, 24.0), [None] * 60)

    def test_a_whole_run_opened_wider_changes_nothing_outside(self):
        files = self.shot([drawn(i) for i in range(12)])
        class Mouths(Pretend):
            def mouths(self, faces, heard, **kw):
                out = [f.copy() for f in faces]
                for f in out:
                    f[150:] = (200, 150, 120)
                    cv2.ellipse(f, (128, 180), (34, 8), 0, 0, 360, (20, 5, 5), -1)
                return out
        with unittest.mock.patch.object(sound, "fullness", lambda *a: np.r_[np.zeros(4), np.ones(8)]):
            plain = self.run_it(files, "plain", engine=Mouths())
            wide = self.run_it(files, "wide", engine=Mouths(), open_more=0.06)
        self.assertEqual(plain["opened_wider_by_spots"], [])
        self.assertEqual(wide["opened_wider_by_spots"][0], 0)
        self.assertGreater(wide["opened_wider_by_spots"][10], 3)
        self.assertEqual(wide["check"]["spots_changed_outside_mouth_area"], 0)
        a, b = (list(video.read_master(self.dir / d / "new mouth - lossless.mkv", 640, 360, 12)) for d in ("plain", "wide"))
        self.assertTrue((a[0] == b[0]).all())
        self.assertGreater((b[10].sum(axis=2) < 120).sum(), 1.2 * (a[10].sum(axis=2) < 120).sum())
        self.assertFalse(list((self.dir / "wide").glob("*.tmp")))
        for wrong in (-0.01, 0.2):
            with self.assertRaisesRegex(RunnerError, "open-more"):
                self.run_it(files, "w", open_more=wrong)

    def test_an_old_mouth_that_fits_can_stay(self):
        files = self.shot([drawn(i, mouth=2 if i < 8 else 20) for i in range(20)])
        files[2].write_text(json.dumps({"faces": [MARK], "relaxed": [1], "open": [15], "keep": [[10, 14]]}))
        said = []
        with unittest.mock.patch.object(sound, "fullness", lambda *a: np.ones(20)):
            r = make(*files, self.dir / "k", "none", engine=Pretend(), detail=0, log=said.append)
        self.assertEqual(r["check"]["pictures_left_the_same"], [10, 11, 12, 13, 14])
        self.assertEqual(r["old_mouth_kept"], [[10, 14]])
        self.assertEqual(r["old_mouth_may_fit"], [[8, 19]])
        self.assertTrue(any("8 to 19" in str(x) for x in said))
        old = list(video.read_frames(video.probe(files[0])))
        new = list(video.read_master(self.dir / "k" / "new mouth - lossless.mkv", 640, 360, 20))
        change = [int(np.abs(a.astype(int) - b).sum()) for a, b in zip(old, new)]
        self.assertTrue(0 < change[9] < change[8] < change[7])
        self.assertTrue(0 < change[15] < change[16] < change[17])
        for wrong in ([[3, 1]], [[0, 25]], [[1, 5], [5, 8]], [1, 2], "x"):
            files[2].write_text(json.dumps({"faces": [MARK], "keep": wrong}))
            with self.assertRaisesRegex(RunnerError, "keep"):
                self.run_it(files, "w")

    def test_keeping_never_fades_across_a_cut(self):
        spots = [face.Spot((0, 0, 9, 9), 1, i in (0, 5)) for i in range(12)]
        self.assertEqual(face.new_share(spots, [(5, 7)]).round(2).tolist(), [1, 1, 1, 1, 1, 0, 0, 0, .33, .67, 1, 1])
        old = new = np.array([1, 1, 1, 1, 1, 1, 1, 1, 1, 0, 1, 1.0])
        self.assertEqual(face.fitting(old, new, spots), [(0, 4), (5, 8)])

    def test_open_without_relaxed_in_one_shot_is_refused(self):
        spots = [face.Spot((0, 0, 9, 9), 1, i in (0, 5)) for i in range(10)]
        with self.assertRaisesRegex(RunnerError, "picture 5"):
            face.mix_examples(spots, [[(1, 1.0)]] * 5 + [[]] * 5, [[]] * 5 + [[(7, 1.0)]] * 5, np.ones(10))
        got = face.mix_examples(spots, [[(1, 1.0)]] * 10, [[]] * 5 + [[(7, 1.0)]] * 5, np.full(10, 0.25))
        self.assertEqual((got[0], got[9]), ([(1, 1.0)], [(1, 0.75), (7, 0.25)]))

    def test_whole_run_with_both_changes_nothing_outside(self):
        r = self.run_it(self.shot([drawn(i, dx=i) for i in range(20)]), jaw_room=0.12, detail=1)
        self.assertEqual((r["jaw_room"], r["detail"]), (0.12, 1))
        self.assertEqual(r["check"]["spots_changed_outside_mouth_area"], 0)

    def test_limits(self):
        files = self.shot([drawn(i) for i in range(3)])
        for wrong, name in (({"strength": 1.5}, "strength"), ({"jaw_room": 1}, "jaw-room"), ({"detail": 2}, "detail")):
            with self.assertRaisesRegex(RunnerError, name):
                self.run_it(files, **wrong)


class PictureTimes(Base):
    def test_same_average_but_early_and_late_pictures(self):
        """GPT's finding of December 29: 25 a second by both rates, but the steps are 30 and 50 ms."""
        p = self.dir / "u.mkv"
        uneven(p, "N*40+10*mod(N\\,2)")
        with self.assertRaisesRegex(RunnerError, "not evenly spaced"):
            video.probe(p)

    def test_one_late_picture(self):
        p = self.dir / "one.mkv"
        uneven(p, "N*40+15*eq(N\\,12)")
        with self.assertRaisesRegex(RunnerError, "not evenly spaced: picture 12"):
            video.probe(p)

    def test_late_start(self):
        p = self.dir / "late.mkv"
        uneven(p, "N*40+400")
        with self.assertRaisesRegex(RunnerError, "not shown until 0.400"):
            video.probe(p)

    def test_even_clips_pass_also_when_the_file_only_keeps_thousandths(self):
        for rate in ("24", "24000/1001", "25", "30000/1001", "30", "60"):
            for end in ("mp4", "mkv"):
                p = self.dir / f"{rate.replace('/', '_')}.{end}"
                write_clip(p, [drawn(0)] * 40, rate)
                clip = video.probe(p)
                self.assertEqual((clip.fps, clip.frames), (Fraction(rate), 40), p.name)
                self.assertLessEqual(clip.worst_time, 0.00101)


class Refusals(Base):
    def test_a_voice_of_another_length_needs_a_clear_yes(self):
        files = self.shot([drawn(i) for i in range(24)], seconds=1.5)
        with self.assertRaisesRegex(RunnerError, "1.500 s and the clip is 1.000 s"):
            self.run_it(files)
        self.assertEqual(self.run_it(files, fit=True)["voice"]["seconds_left_out_at_end"], 0.5)
        short = self.dir / "short.wav"
        write_voice(short, 0.25)
        r = self.run_it((files[0], short, files[2]), "s", fit=True)
        self.assertEqual(r["voice"]["seconds_of_silence_added_at_end"], 0.75)

    def test_a_voice_that_begins_earlier(self):
        clip, _, marks = self.shot([drawn(i) for i in range(24)])
        long = self.dir / "long.wav"
        write_voice(long, 5.0)
        e = Pretend()
        r = self.run_it((clip, long, marks), engine=e, lead_in=1.5)
        for f, h in enumerate(e.heard):
            self.assertEqual(h[4], sound.step_for(f, Fraction(24)) + 75 + 1)     # 1.5 s are 75 steps
            self.assertTrue((h > 0).all())                                       # no silence before the first picture
        self.assertEqual((r["voice"]["lead_in_seconds"], r["voice"]["seconds_left_out_at_end"]), (1.5, 0.5))
        write_voice(long, 2.0)
        with self.assertRaisesRegex(RunnerError, "are needed"):
            self.run_it((clip, long, marks), "b", lead_in=1.5)

    def test_everything_used_is_in_the_record(self):
        files = self.shot([drawn(i) for i in range(24)])
        song = self.dir / "song.wav"
        write_voice(song, 1.0)
        r = self.run_it(files, song=song)
        self.assertEqual(r["song"]["sha256"], video.digest(song))
        self.assertEqual(r["clip"]["sha256"], video.digest(files[0]))
        self.assertEqual(r["marks_sha256"], video.digest(files[2]))
        for name, value in r["files"].items():
            self.assertEqual(value, video.digest(self.dir / "out" / name))
        self.assertEqual(sorted(p.name for p in (self.dir / "out").iterdir()), sorted([*r["files"], "record.json"]))
        write_voice(song, 3.0)
        with self.assertRaisesRegex(RunnerError, "song.wav is 3.000"):
            self.run_it(files, "other", song=song)

    def test_a_result_without_any_new_mouth_is_no_result(self):
        class Lazy(Pretend):
            def mouths(self, faces, heard, **kw):
                return faces
        real = face.blend
        face.blend = lambda picture, *a: picture.copy()
        try:
            with self.assertRaisesRegex(RunnerError, "gave picture 0 back as it was"):
                self.run_it(self.shot([drawn(i) for i in range(4)]), engine=Lazy())
        finally:
            face.blend = real
        self.unfinished("gave picture 0 back")

    def test_a_bad_copy_to_watch_leaves_nothing_finished(self):
        real = video.viewing_copy
        def broken(*a):
            real(*a)
            raise RunnerError("The viewing copy has 3 pictures")
        video.viewing_copy = broken
        try:
            with self.assertRaisesRegex(RunnerError, "3 pictures"):
                self.run_it(self.shot([drawn(i) for i in range(4)]))
        finally:
            video.viewing_copy = real
        self.unfinished("3 pictures")

    def test_a_folder_that_appears_meanwhile_is_left_alone(self):
        mine = self.dir / "out" / "mine.txt"
        class Meddler(Pretend):
            def mouths(self, faces, heard, **kw):
                mine.parent.mkdir(exist_ok=True)
                mine.write_text("keep")
                return super().mouths(faces, heard)
        with self.assertRaisesRegex(RunnerError, "appeared while"):
            self.run_it(self.shot([drawn(i) for i in range(4)]), engine=Meddler())
        self.assertEqual([p.name for p in mine.parent.iterdir()], ["mine.txt"])
        self.assertTrue((self.dir / "out (unfinished)" / "record.json").exists())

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
        bad(json.dumps({"faces": [{**MARK, "mouth": [250, 150, 300, 250]}]}), "below the nose line")
        bad(json.dumps({"faces": [{**MARK, "mouth": [300, 200, 250, 250]}]}), "turned around")
        bad(json.dumps({"faces": [{**MARK, "mouth": [1, 2]}]}), "four numbers")
        bad(json.dumps({"faces": [{**MARK, "mouht": 1}]}), "unknown")
        silent = self.dir / "silent.wav"
        write_voice(silent, 0.25, level=0)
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
        self.unfinished("mouths for")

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
        self.unfinished("outside the mouth area")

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
        again = e.mouths([side, side], heard[[2, 40]], silence=heard[2:3], strength=1.5)
        self.assertLessEqual(np.abs(again[0].astype(int) - quiet).max(), 1)        # silence stays silence
        self.assertTrue((again[1] != loud).any())

    def test_a_long_voice_is_heard_in_pieces_that_fit_together(self):
        from types import SimpleNamespace as S
        from engines.musetalk.model import BEFORE, Engine
        e, before = Engine(self.build()), []
        def features(x, **_):
            before.append(x[:BEFORE * 16000].copy())
            return S(input_features=torch.from_numpy(np.pad(x, (0, 480000 - len(x)))[None, ::320, None].copy()))
        e.features, e.ears = features, S(encoder=lambda mel, **_: S(hidden_states=(mel,)))
        voice = np.repeat(np.arange(53 * 50) % 1999 + 1, 320).astype(np.float32)        # small enough for half-size numbers
        got = e.hear(voice)[:, 0, 0]
        self.assertTrue((got == voice[::320]).all())                 # nothing lost, doubled or moved
        self.assertEqual(len(before), 3)
        self.assertTrue((before[0] == 0).all())                      # silence before the voice
        self.assertTrue((before[1] == voice[10 * 16000:20 * 16000]).all())      # then the voice itself

    def test_an_example_changes_the_look_and_its_own_picture_changes_nothing(self):
        from engines.musetalk.model import Engine
        e = Engine(self.build())
        a, b = np.full((256, 256, 3), 120, np.uint8), np.full((256, 256, 3), 120, np.uint8)
        b[180:, 60:200] = 10
        h = np.zeros((1, 50, 16), np.float32)
        own = e.mouths([b], h)[0]
        same = e.mouths([b], h, examples=[[(1, b, 1.0)]])[0]
        other = e.mouths([b], h, examples=[[(1, a, 1.0)]])[0]        # the same number, from another clip
        self.assertLessEqual(np.abs(own.astype(int) - same).max(), 1)
        self.assertTrue((own != other).any())

    def test_a_stronger_run_from_start_to_end(self):
        files = self.shot([drawn(i) for i in range(5)])
        r = make(*files, self.dir / "s", self.build(), strength=1.3, log=lambda *_: None)
        self.assertEqual((r["strength"], r["check"]["pictures_compared"]), (1.3, 5))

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
