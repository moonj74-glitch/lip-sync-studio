from .test_runner import Base, MARK, drawn, write_voice, Pretend, face, video, sound, RunnerError
import json, unittest, wave
from fractions import Fraction
import numpy as np


class Regression(Base):
    def test_w05_steps(self):
        from engines.musetalk.model import Engine
        from contextlib import nullcontext
        from types import SimpleNamespace as S
        class Tensor(np.ndarray):
            def to(self,*a): return self
            def float(self): return self
            def cpu(self): return self
            def numpy(self): return np.asarray(self)
        e = object.__new__(Engine)
        e.device = e.kind = None
        e.torch = S(no_grad=nullcontext, stack=lambda x,dim: np.stack(x,axis=dim).view(Tensor))
        seen = []
        def features(x, **kw):
            seen.append(x.copy())
            y = np.pad(x,(0,480000-len(x)))[::320]
            return S(input_features=y[None,:,None].view(Tensor))
        e.features = features
        e.ears = S(encoder=lambda mel,**kw: S(hidden_states=[mel]))
        for n in (1,2240,17600,319999,320000,320001,640001,960321):
            with self.subTest(n=n):
                v = (np.arange(n,dtype=np.float32)+1)/1000000
                seen.clear()
                y = e.hear(v)
                self.assertTrue((seen[0][:160000]==0).all())
                for i, a in enumerate(seen[1:],1):
                    np.testing.assert_array_equal(a[:160000], v[i*320000-160000:i*320000])
                self.assertEqual(len(y), (n+319)//320)
                np.testing.assert_array_equal(y[:,0,0], v[::320])
