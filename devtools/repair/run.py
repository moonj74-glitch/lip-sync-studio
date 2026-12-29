"""Run original checks from the repair bundle, retaining scratch fixtures."""
import os, sys, subprocess, shutil, tempfile
from pathlib import Path
tools=Path(__file__).resolve().parent
source=tools.parents[1]
here=Path(tempfile.mkdtemp(prefix="lss-check-")).resolve()
print("Retained scratch:",here,flush=True)
for name in ("lipsync","tests"):
    dest=here/"candidate"/name
    dest.mkdir(parents=True)
    for file in (source/name).glob("*.py"):
        shutil.copyfile(file,dest/file.name)
(here/"scratch").mkdir()
for name in ("review.py","windows.py","ui.js","more.js","measure.py","stress.py","sitecustomize.py"):
    shutil.copyfile(tools/name,here/"scratch"/name)
os.chdir(here)
env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1", LSS_RETAIN_TESTS=str(here/"retained"),LSS_PYTHON=sys.executable,
         LSS_RHUBARB=str(here/"intentionally-unavailable"),
         PYTHONPATH=os.pathsep.join(str(here/x) for x in ("candidate","scratch")))
jobs={"existing":("candidate",[sys.executable,"-B","-m","unittest","discover","-v"]),
      "review":(".",[sys.executable,"-B","scratch/review.py"]),
      "windows":(".",[sys.executable,"-B","scratch/windows.py"]),
      "ui":(".",["node","--test","scratch/ui.js"])}
jobs["measure"]=(".",[sys.executable,"-B","scratch/measure.py"])
jobs["stress"]=(".",[sys.executable,"-B","scratch/stress.py"])
jobs["more"]=(".",["node","--test","scratch/more.js"])
rc=0
for name in sys.argv[1:] or jobs:
    cwd,cmd=jobs[name]
    print(name,cmd,flush=True)
    rc |= subprocess.run(cmd,env=env,cwd=cwd).returncode
sys.exit(rc)
