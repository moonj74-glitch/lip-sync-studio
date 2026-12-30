"""Detail puts hair back, never the old teeth."""
import unittest

import numpy as np

from engines.musetalk import face


class OldTeeth(unittest.TestCase):
    def test_a_thin_row_of_old_teeth_stays_out_and_hair_comes_back(self):
        made = np.full((440, 440, 3), (90, 120, 170), np.uint8)
        old = made.copy()
        old[200:205, 150:290] = (225, 235, 240)              # what is left of a row of teeth, five spots high
        rng = np.random.default_rng(4)
        for x in rng.integers(20, 420, 900):                 # beard hairs, up and down
            y = int(rng.integers(290, 400))
            old[y:y + 22, x:x + 2] = rng.choice(((40, 60, 90), (120, 160, 210)))
        got = face.Detail(1.0)(made, [old]).astype(int)
        self.assertLess(np.abs(got - made)[190:215, 140:300].max(), 14)
        self.assertGreater(got[300:400, 60:380].std(), 0.75 * old[300:400, 60:380].astype(int).std())


if __name__ == "__main__":
    unittest.main()
