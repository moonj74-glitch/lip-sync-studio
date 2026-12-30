from .test_runner import Base, MARK, drawn, write_voice, Pretend, face, video, sound, RunnerError
import json, unittest, wave
from fractions import Fraction
import numpy as np


class Regression(Base):
    def test_w07_jawrecord(self):
        files = self.shot([drawn(i) for i in range(8)])
        first=dict(MARK,mouth=[280,200,340,240],jaw=[260,190,360,255])
        files[2].write_text(json.dumps(dict(faces=[first,dict(MARK,frame=4,cut=True)],
                                           relaxed=[0,4],open=[2,6])))
        with unittest.mock.patch.object(sound,'fullness',return_value=np.ones(8)):
            r=self.run_it(files)
        self.assertEqual(r['jaw_area_share'],[1.]*4+[0.]*4)
        self.assertEqual(r['opening_for_each_picture'],[1.]*8)
