from .test_runner import Base, MARK, drawn, write_voice, Pretend, face, video, sound, RunnerError
import json, unittest, wave
from fractions import Fraction
import numpy as np


class Regression(Base):
    def test_w04_match(self):
        with self.assertRaisesRegex(RunnerError, 'lowest-match'):
            f = face.Follower([face.Mark(**MARK)], float('nan'))
            f.add(0, drawn(0))
            f.add(1, drawn(1, face_there=False))
