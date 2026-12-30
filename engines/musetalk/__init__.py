"""New mouth for a singing face in a finished video clip, made with the MuseTalk 1.5 model.

Only three model parts are used: the MuseTalk 1.5 model, sd-vae-ft-mse and whisper-tiny.
No face finder and no face-outline file: the face is marked by hand and followed here.
"""
VERSION = "0.10.0"


class RunnerError(ValueError):
    """Something the person running it needs to fix. Nothing has been written when it is raised early."""
