from .test_runner import Base, MARK, drawn, write_voice, Pretend, face, video, sound, RunnerError
import json, unittest, wave
from fractions import Fraction
import numpy as np


class Regression(Base):
    def test_w01_silence(self):
        t = np.arange(16000) / 16000
        v = .25 * np.sin(2*np.pi*800*t)
        boxes = [(0,0,300,440)] * 25
        spots = [face.Spot(b,1,i in (0,13)) for i,b in enumerate(boxes)]
        for samples,j in ((v*((t<.48)|(t>=.52)),12), (v*(t<.52),13), (v*0,12)):
            full = sound.fullness(samples,25,Fraction(25))
            plan = face.plan_opening([(150.,310.,21.,72.)]*25,boxes,spots,full,.06,25.)
            with self.subTest(frame=j,peak=full.max()):
                self.assertEqual(0 if plan[j] is None else plan[j][-1],0)
                self.assertEqual(full[j],0)
                if samples.any():
                    self.assertGreater(full[4],.9)
