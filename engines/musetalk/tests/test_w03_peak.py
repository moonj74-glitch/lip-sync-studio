from .test_runner import Base, MARK, drawn, write_voice, Pretend, face, video, sound, RunnerError
import json, unittest, wave
from fractions import Fraction
import numpy as np


class Regression(Base):
    def test_w03_peak(self):
        spots = [face.Spot((0,0,100,100), 1, i in (0, 10)) for i in range(15)]
        old = np.zeros(15)
        old[6] = 1
        got = face.wider_area(spots, old, np.zeros_like(old))
        self.assertEqual(got[6], 1)
        self.assertTrue((got[10:] == 0).all())
        self.assertLess(np.abs(np.diff(got[:10])).max(), .45)
