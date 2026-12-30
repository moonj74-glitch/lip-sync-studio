"""The engine's own command, with a stand-in for the model. Drawn faces only."""
import functools
import sys
import time

from engines.musetalk import __main__ as engine
from engines.musetalk.tests.test_runner import Pretend


class Slow(Pretend):
    def mouths(self, faces, *a, **k):
        time.sleep(0.05)
        return super().mouths(faces, *a, **k)


engine.make = functools.partial(engine.make, engine=Slow())
sys.exit(engine.main())
