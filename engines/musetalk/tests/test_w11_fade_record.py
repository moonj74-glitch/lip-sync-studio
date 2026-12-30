from .test_runner import Base, MARK, drawn, write_voice, Pretend, face, video, sound, RunnerError
import json, unittest, wave
from fractions import Fraction
import numpy as np


class Regression(Base):
    def test_w11_fade_record(self):
        class Gap(Pretend):
            def mouths(self,faces,heard,**kw):
                out=[np.full_like(f,180) for f in faces]
                for p in out:
                    p[172:188,94:162]=8
                return out
        files=self.shot([drawn(0)]*9)
        files[2].write_text(json.dumps(dict(faces=[MARK],keep=[[4,4]])))
        amounts=[]
        orig=face.open_mouth
        def observe(*a,**kw):
            p,k=orig(*a,**kw)
            amounts.append(round(k,1))
            return p,k
        with unittest.mock.patch.object(sound,'fullness',return_value=np.ones(9)), unittest.mock.patch.object(face,'open_mouth',observe):
            r=self.run_it(files,engine=Gap(),open_more=.08)
        amounts.insert(4,0.)
        self.assertEqual(r['opened_wider_by_spots'],amounts)
        np.testing.assert_allclose(r['new_mouth_share'],[1,1,2/3,1/3,0,1/3,2/3,1,1])
