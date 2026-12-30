"""New mouth for a singing face in a finished video clip, made with the MuseTalk 1.5 model.

Only three model parts are used: the MuseTalk 1.5 model, sd-vae-ft-mse and whisper-tiny.
No face finder and no face-outline file: the face is marked by hand and followed here.
"""
import os

os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")    # before numpy: its spare threads set 1.5 GB aside for nothing
VERSION = "0.10.1"


class RunnerError(ValueError):
    """Something the person running it needs to fix. Nothing has been written when it is raised early."""
