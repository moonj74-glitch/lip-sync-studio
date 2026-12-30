from .test_runner import Base, MARK, drawn, write_voice, Pretend, face, video, sound, RunnerError
import json, unittest, wave
from fractions import Fraction
import numpy as np


class Regression(Base):
    def test_w10_cut(self):
        class Gap(Pretend):
            def mouths(self,faces,heard,**kw):
                out = [np.full_like(f,180) for f in faces]
                for p in out:
                    p[172:188,94:162] = 8
                return out
        files=self.shot([drawn(i) for i in range(20)],rate="25",marks=[MARK,dict(MARK,frame=10,cut=True)])
        t=np.arange(12800)/16000
        v=8000*np.sin(2*np.pi*np.where(t<.4,800,150)*t)
        with wave.open(str(files[1]),"wb") as w:
            w.setparams((1,2,16000,0,'NONE','none'))
            w.writeframes(v.astype('<i2').tobytes())
        r=self.run_it(files,engine=Gap(),open_more=.08)
        self.assertGreater(r['opened_wider_by_spots'][8],4)
        self.assertEqual(r['opened_wider_by_spots'][10:],[0.]*10)
        with wave.open(str(files[1]),"wb") as w:
            w.setparams((1,2,16000,0,'NONE','none'))
            w.writeframes((8000*np.sin(2*np.pi*800*t)).astype('<i2').tobytes())
        held=self.run_it(files,'held',engine=Gap(),open_more=.08)
        levels=held['opened_wider_by_spots']
        self.assertEqual(levels[8:12],[levels[5]]*4)
