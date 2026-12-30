from .test_runner import Base, MARK, drawn, write_voice, Pretend, face, video, sound, RunnerError
import json, unittest, wave
from fractions import Fraction
import numpy as np


class Regression(Base):
    def test_w02_audio(self):
        rate = Fraction(30000, 1001)
        c = video.Clip(self.dir / 'x', 64, 64, rate, 3, 'bt709', True, False)
        w = video.Writer(self.dir / 'm.mkv', c)
        for _ in range(3):
            w.add(np.zeros((64, 64, 3), np.uint8))
        w.close()
        s, out = self.dir / 's.wav', self.dir / 'out.mp4'
        write_voice(s, float(3/rate))
        video.viewing_copy(w.path, c, s, out)
        self.assertAlmostEqual(sound.length(out)[0], float(3/rate), delta=.0011)
