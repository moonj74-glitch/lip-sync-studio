from .test_runner import Base, MARK, drawn, write_voice, Pretend, face, video, sound, RunnerError
import json, unittest, wave
from fractions import Fraction
import numpy as np


class Regression(Base):
    def test_w08_kept_echo(self):
        seen=[]
        class Keeps(Pretend):
            def mouths(self,faces,heard,**kw):
                seen.append(len(faces))
                return [255-f for f in faces]
        class Partial(Pretend):
            def mouths(self,faces,heard,**kw):
                return [f if i==3 else 255-f for i,f in enumerate(faces)]
        files=self.shot([drawn(i) for i in range(7)])
        files[2].write_text(json.dumps(dict(faces=[MARK],keep=[[3,3]])))
        try:
            r=self.run_it(files,engine=Keeps(),batch=7)
        except RunnerError as e:
            self.fail(str(e))
        self.assertEqual(r['check']['pictures_left_the_same'],[3])
        self.assertEqual(sum(seen),6)       # the kept picture is not sent to the model at all
        files[2].write_text(json.dumps(dict(faces=[MARK])))
        with self.assertRaisesRegex(RunnerError,'picture 3'):
            self.run_it(files,'bad',engine=Partial(),batch=7)
