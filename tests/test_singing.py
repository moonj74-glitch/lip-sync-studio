"""Singing fixes: held notes, closures from dips in the voice, flicker, and the closure guarantee."""

import math
import unittest

from lipsync import singing
from lipsync.cues import Cue, frames_to_cues, shapes_per_frame
from lipsync.singing import Dip, SingingSettings

FPS = 24
RATE = 16000


def tone_with_dips(seconds, sung, dips, dip_gain=0.05, rate=RATE):
    """A 220 Hz 'voice' sounding during `sung` (list of (start, end) seconds), with
    short drops in level at `dips` (list of (time, length_s)). Silence elsewhere."""
    n = int(seconds * rate)
    out = [0.0] * n
    for a, b in sung:
        for i in range(int(a * rate), min(n, int(b * rate))):
            out[i] = 0.5 * math.sin(2 * math.pi * 220 * i / rate)
    for t, ln in dips:
        for i in range(int(t * rate), min(n, int((t + ln) * rate))):
            out[i] *= dip_gain
    return out


class Levels(unittest.TestCase):
    def test_voiced_and_silent_frames(self):
        s = tone_with_dips(2.0, [(0.5, 1.5)], [])
        lv = singing.frame_levels(s, RATE, FPS, 48)
        v = singing.voiced_frames(lv)
        self.assertFalse(any(v[:11]))
        self.assertTrue(all(v[13:35]))
        self.assertFalse(any(v[37:]))

    def test_dips_found_where_the_voice_drops(self):
        # dips at 0.5 s (2 frames, humming level) and 1.25 s (1 frame); a 0.4 s silent gap at 2.0 s
        s = tone_with_dips(3.0, [(0.2, 2.0), (2.4, 2.9)], [(0.5, 2 / FPS), (1.25, 1 / FPS)])
        lv = singing.frame_levels(s, RATE, FPS, 72)
        dips = singing.find_dips(lv, singing.voiced_frames(lv))
        frames = [d.frame for d in dips]
        self.assertEqual(len([f for f in frames if abs(f - 12) <= 1]), 1, frames)
        self.assertEqual(len([f for f in frames if abs(f - 30) <= 1]), 1, frames)
        self.assertTrue(all(d.likely_closure for d in dips if abs(d.frame - 12) <= 1 or abs(d.frame - 30) <= 1))
        gap = [d for d in dips if 48 <= d.frame <= 58]
        self.assertTrue(all(not d.likely_closure for d in gap))  # a long drop to silence is a gap, not lips

    def test_no_dips_in_steady_singing(self):
        s = tone_with_dips(2.0, [(0.0, 2.0)], [])
        lv = singing.frame_levels(s, RATE, FPS, 48)
        self.assertEqual(singing.find_dips(lv, singing.voiced_frames(lv)), [])


class Lyrics(unittest.TestCase):
    def test_expected_closures(self):
        self.assertEqual(singing.expected_closures("My baby"), 3)          # m, b, b
        self.assertEqual(singing.expected_closures("happy summer"), 2)     # doubled letters count once
        self.assertEqual(singing.expected_closures("lamb psalm phone doubt"), 2)  # silent b, p; ph is F
        self.assertEqual(singing.expected_closures("[Chorus]\nshine on"), 0)
        self.assertEqual(singing.expected_closures("jump number"), 2)      # mp, mb: one closure each


class FrameFixes(unittest.TestCase):
    def test_voiced_rest_keeps_the_note_open(self):
        frames = list("XXDDXXXEXX")
        voiced = [True, True, True, True, True, True, False, True, True, False]
        out, n = singing.fill_voiced_rests(frames, voiced)
        # starts mid-note: open on the first vowel to come; held note keeps D; silent frame stays rest
        self.assertEqual("".join(out), "DDDDDDXEEX")
        self.assertEqual(n, 5)

    def test_closures_go_at_short_dips_up_to_the_limit(self):
        frames = list("CCCCCCCCCCCCCCCCCCCC")
        dips = [Dip(3, 1, 12.0, -30), Dip(9, 2, 20.0, -30), Dip(15, 4, 60.0, -120)]
        out, used = singing.insert_closures(frames, dips, limit=1)
        self.assertEqual([d.frame for d in used], [3])                 # shortest first
        self.assertEqual("".join(out), "CCCACCCCCCCCCCCCCCCC")
        out, used = singing.insert_closures(frames, dips, limit=None)
        self.assertEqual([d.frame for d in used], [3, 9])              # the long silent gap is never closed
        self.assertEqual(out[9:11], ["A", "A"])

    def test_existing_closure_not_doubled(self):
        frames = list("CCCACCC")
        out, used = singing.insert_closures(frames, [Dip(4, 1, 15.0, -30)], limit=None)
        self.assertEqual(used, [])
        self.assertEqual(out, frames)

    def test_smooth_removes_one_frame_flicker_but_keeps_closures(self):
        out, n = singing.smooth(list("DDDBDDDADDDXDD"), 2)
        self.assertEqual("".join(out), "DDDDDDDADDDDDD")
        self.assertEqual(n, 2)
        out, n = singing.smooth(list("DDBBDD"), 2)
        self.assertEqual(n, 0)

    def test_short_closure_cue_still_gets_a_frame(self):
        # a 15 ms closure between two frame centres would vanish under nearest-frame mapping
        cues = [Cue(0, "C"), Cue(0.40, "A"), Cue(0.41, "D")]
        self.assertNotIn("A", shapes_per_frame(cues, 24, FPS, keep_closures=False))
        self.assertIn("A", shapes_per_frame(cues, 24, FPS))

    def test_frames_to_cues_round_trip(self):
        frames = list("XXXCCCAADDDDDXX")
        cues = frames_to_cues(frames, FPS)
        self.assertEqual(shapes_per_frame(cues, len(frames), FPS), frames)


class Apply(unittest.TestCase):
    def setUp(self):
        s = tone_with_dips(2.0, [(0.0, 1.8)], [(0.5, 1 / FPS), (1.0, 1 / FPS)])
        self.levels = singing.frame_levels(s, RATE, FPS, 48)
        self.frames = ["X"] * 4 + ["D"] * 36 + ["X"] * 8     # Rhubarb labelled the held opening note as rest

    def test_suggest_reports_but_does_not_close(self):
        out, rep = singing.apply(self.frames, FPS, SingingSettings(), self.levels, "my baby", hand_timed=False)
        self.assertEqual(out[:4], ["D"] * 4)
        self.assertNotIn("A", out)
        self.assertEqual(rep.expected_closures, 3)
        self.assertGreaterEqual(len(rep.dips), 2)

    def test_auto_closes_lips_at_dips(self):
        out, rep = singing.apply(self.frames, FPS, SingingSettings(closures="auto"), self.levels, "my baby",
                                 hand_timed=False)
        self.assertEqual(rep.final_closures, len(rep.inserted))
        self.assertGreaterEqual(rep.final_closures, 2)
        for d in rep.inserted:
            self.assertEqual(out[d.frame], "A")

    def test_hand_timing_is_left_alone(self):
        out, rep = singing.apply(self.frames, FPS, SingingSettings(closures="auto"), self.levels, None,
                                 hand_timed=True)
        self.assertEqual(out, self.frames)
        self.assertGreaterEqual(len(rep.dips), 2)   # still reported

    def test_no_vocal_track_no_level_fixes(self):
        out, rep = singing.apply(list("XXDDBDD"), FPS, SingingSettings(), None, None, hand_timed=False)
        self.assertEqual("".join(out), "XXDDDDD")  # only flicker removal
        self.assertTrue(any("vocal-only" in n for n in rep.notes))


if __name__ == "__main__":
    unittest.main()
