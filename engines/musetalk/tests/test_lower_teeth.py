"""python -m unittest engines.musetalk.tests.test_lower_teeth     Drawn mouths."""
import unittest

import cv2
import numpy as np

from engines.musetalk import face

LIP, SKIN, TOOTH, DARK = (196, 104, 100), (214, 160, 120), (226, 220, 214), (18, 8, 8)


def mouth(teeth=True, lip=LIP, high=26):
    m = np.full((400, 400, 3), SKIN, np.uint8)
    cv2.ellipse(m, (200, 200), (80, high + 24), 0, 0, 360, lip, -1, cv2.LINE_AA)
    cv2.ellipse(m, (200, 200), (62, high), 0, 0, 360, DARK, -1, cv2.LINE_AA)
    cv2.rectangle(m, (170, 200 - high + 3), (230, 200 - high + 9), TOOTH, -1)
    if teeth:
        cv2.rectangle(m, (172, 200 + high - 9), (228, 200 + high), TOOTH, -1)
    return cv2.GaussianBlur(m, (0, 0), 1)


class LowerTeeth(unittest.TestCase):
    def shade(self, m, amount=1.0):
        area = np.zeros(m.shape[:2], np.float32)
        area[100:320, 60:340] = 1
        return face.shade_lower_teeth(m, face.find_opening(m, area), amount)

    def test_only_the_lower_strip_gets_darker(self):
        m = mouth()
        out, found = self.shade(m)
        self.assertGreater(found, 200)
        self.assertLess(out[221, 200].mean(), 0.65 * m[221, 200].mean())
        changed = np.argwhere(np.abs(out.astype(int) - m).max(axis=2) > 6)
        self.assertGreaterEqual(changed[:, 0].min(), 210)
        self.assertLessEqual(changed[:, 0].max(), 232)
        self.assertGreaterEqual(changed[:, 1].min(), 165)
        self.assertLessEqual(changed[:, 1].max(), 235)
        self.assertTrue((out <= m).all())

    def test_nothing_happens_without_teeth_without_a_red_lip_or_when_off(self):
        for m, amount in ((mouth(teeth=False), 1.0), (mouth(lip=(150, 146, 140)), 1.0), (mouth(), 0.0)):
            out, _ = self.shade(m, amount)
            self.assertLessEqual(np.abs(out.astype(int) - m).max(), 10)       # a trace on the rim of the dark, not visible

    def test_it_comes_in_with_the_opening(self):
        m = mouth()
        self.assertEqual(face.shade_lower_teeth(m, (200, 174, 3, 124))[0].tolist(), m.tolist())      # nearly closed
        self.assertLess(self.shade(m)[0].sum(), m.sum())


if __name__ == "__main__":
    unittest.main()
