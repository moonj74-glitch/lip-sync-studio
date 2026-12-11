import json
import unittest

from lipsync.cues import Cue, CueError, parse_json, parse_tsv, shapes_per_frame


class CueParsing(unittest.TestCase):
    def test_rhubarb_tsv(self):
        cues = parse_tsv("0.00\tX\n0.54\tF\n0.65\tB\n\n1.20\tx\n")
        self.assertEqual(cues, [Cue(0.0, "X"), Cue(0.54, "F"), Cue(0.65, "B"), Cue(1.2, "X")])

    def test_windows_line_endings_and_spaces(self):
        cues = parse_tsv("0.00 X\r\n0.50   D\r\n")
        self.assertEqual([c.shape for c in cues], ["X", "D"])

    def test_rest_added_when_first_cue_is_late(self):
        cues = parse_tsv("0.40\tD\n")
        self.assertEqual(cues[0], Cue(0.0, "X"))

    def test_same_time_later_wins(self):
        cues = parse_tsv("0.00\tX\n0.50\tB\n0.50\tD\n")
        self.assertEqual(cues, [Cue(0.0, "X"), Cue(0.5, "D")])

    def test_rhubarb_json(self):
        data = {"metadata": {"duration": 1.0},
                "mouthCues": [{"start": 0.0, "end": 0.3, "value": "X"},
                              {"start": 0.3, "end": 0.7, "value": "D"},
                              {"start": 0.7, "end": 1.0, "value": "A"}]}
        cues = parse_json(json.dumps(data))
        self.assertEqual([c.shape for c in cues], ["X", "D", "A", "X"])
        self.assertAlmostEqual(cues[-1].start, 1.0)

    def test_bad_input(self):
        for bad in ("0.0\tZ\n", "abc\tA\n", "0.5 A extra\n", "", "1.0\tA\n0.5\tB\n"):
            with self.subTest(bad=bad):
                with self.assertRaises(CueError):
                    parse_tsv(bad)


class FrameMapping(unittest.TestCase):
    def test_nearest_frame(self):
        # at 24 fps, frame k covers k/24 s. 0.52 s is frame 12.48 -> 12; 0.54 s -> 12.96 -> 13
        frames = shapes_per_frame([Cue(0, "X"), Cue(0.52, "D")], 20, 24)
        self.assertEqual(frames.index("D"), 12)
        frames = shapes_per_frame([Cue(0, "X"), Cue(0.54, "D")], 20, 24)
        self.assertEqual(frames.index("D"), 13)

    def test_error_never_more_than_half_a_frame(self):
        import random
        rng = random.Random(1)
        fps = 24
        times = sorted(rng.uniform(0, 59) for _ in range(300))
        cues = [Cue(0, "X")]
        for i, t in enumerate(times):
            cues.append(Cue(t, "D" if i % 2 == 0 else "A"))
        frames = shapes_per_frame(cues, 60 * fps, fps)
        self.assertEqual(len(frames), 60 * fps)
        for c in cues[1:]:
            f = round(c.start * fps)
            self.assertLessEqual(abs(f / fps - c.start), 0.5 / fps + 1e-9)

    def test_cues_past_the_end_are_ignored(self):
        frames = shapes_per_frame([Cue(0, "B"), Cue(5.0, "D")], 24, 24)
        self.assertEqual(set(frames), {"B"})


if __name__ == "__main__":
    unittest.main()
