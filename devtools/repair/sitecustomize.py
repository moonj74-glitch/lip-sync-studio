"""Optional test runner guard: preserve temporary fixtures instead of deleting."""
import os
if os.environ.get("LSS_RETAIN_TESTS"):
    import tempfile
    from pathlib import Path
    from uuid import uuid4
    root = Path(os.environ["LSS_RETAIN_TESTS"]).resolve()
    root.mkdir(exist_ok=True, parents=True)
    tempfile.tempdir = str(root)
    class Kept:
        def __init__(self,*args,**kwargs):
            self.name=tempfile.mkdtemp(*args,**kwargs)
        def __enter__(self): return self.name
        def __exit__(self,*args): pass
        def cleanup(self): pass
    tempfile.TemporaryDirectory=Kept
    def keep(path,*args,**kwargs):
        path=Path(path)
        if not path.resolve().is_relative_to(root):
            raise RuntimeError("Not a scratch fixture: "+str(path))
        path.rename(root/(uuid4().hex+"-"+path.name))
    Path.unlink=keep
    Path.rmdir=keep
