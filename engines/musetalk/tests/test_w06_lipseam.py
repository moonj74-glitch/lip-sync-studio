from .test_runner import Base, MARK, drawn, write_voice, Pretend, face, video, sound, RunnerError
import json, unittest, wave
from fractions import Fraction
import numpy as np


class Regression(Base):
    def test_w06_lipseam(self):
        boxes = [(0,0,140,165)]*9
        spots = [face.Spot(b,1,i==0) for i,b in enumerate(boxes)]
        mask = face.soft_mask(140,165,face.AREAS['jaw'])
        found = []
        for i in range(9):
            pic = np.full((165,140,3),180,np.uint8)
            pic[113:129,38:102] = (165,85,85)
            pic[120:122 if i==4 else 130,40:100] = 10
            found.append(face.find_opening(pic,mask))
        plan = face.plan_opening(found,boxes,spots,np.ones(9),.08,25.)
        self.assertIsNotNone(plan[3])
        self.assertIsNotNone(plan[5])
        self.assertEqual(plan[4][-1] if plan[4] else 0,0)
