from .test_runner import Base, MARK, drawn, write_voice, Pretend, face, video, sound, RunnerError
import json, unittest, wave
from fractions import Fraction
import numpy as np


class Regression(Base):
    def test_w09_place(self):
        import cv2
        class Painter(Pretend):
            def mouths(self,faces,heard,**kw):
                out=[]
                for f in faces:
                    p=np.full_like(f,180)
                    cx=64 if len(self.calls)!=4 else 192
                    self.calls.append(cx)
                    cv2.ellipse(p,(cx,180),(15,9),0,0,360,(5,)*3,-1)
                    out.append(p)
                return out
        files=self.shot([drawn(0)]*9)
        files[2].write_text(json.dumps(dict(faces=[MARK],protect=[[289,190,330,260]])))
        with unittest.mock.patch.object(sound,'fullness',return_value=np.ones(9)):
            for amt in (0,.08):
                r=self.run_it(files,str(amt),engine=Painter(),open_more=amt)
                arr=list(video.read_master(self.dir/str(amt)/'new mouth - lossless.mkv',640,360,9))
                if not amt:
                    old=arr
        self.assertGreater(r['opened_wider_by_spots'][4],0)
        self.assertTrue((old[4][190:261,289:331]==arr[4][190:261,289:331]).all())
        self.assertTrue((old[4][200:240,334:355]!=arr[4][200:240,334:355]).any(),r['opened_wider_by_spots'][4])
