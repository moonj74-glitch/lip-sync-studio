"""Opens the Lip Sync Studio singer window:  python -m singer"""
from __future__ import annotations

import argparse
import json
import os
import re
import secrets
import subprocess
import sys
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

from engines.musetalk import VERSION as ENGINE
from engines.musetalk import RunnerError

from . import VERSION
from .shot import FACES, MASTER, ROOT, WATCH, Job, Shot

PAGE = Path(__file__).with_name("page.html")
KINDS = {"clip": [("Video", "*.mp4 *.mov *.mkv *.avi *.webm")], "voice": [("Sound", "*.wav *.flac *.mp3 *.m4a *.aif *.aiff")]}
ASK = """import sys, tkinter as tk
from tkinter import filedialog
r = tk.Tk(); r.withdraw(); r.attributes("-topmost", True)
sys.stdout.reconfigure(encoding="utf-8")
print(filedialog.askopenfilename(title=sys.argv[1], filetypes=[(sys.argv[2], sys.argv[3]), ("All files", "*.*")]))"""


class Studio:
    def __init__(self, work: Path, models: Path):
        self.work, self.models, self.job = Path(work), Path(models), Job()
        self.shot: Shot | None = None
        self.key, self.opening = secrets.token_urlsafe(18), threading.Lock()

    def need(self) -> Shot:
        if not self.shot:
            raise RunnerError("Choose a video and a voice first.")
        return self.shot

    def idle(self):
        if self.job.state["busy"]:
            raise RunnerError("It is still working. Wait, or press Stop.")

    def about(self) -> dict:
        s = self.shot
        out = {"studio": VERSION, "engine": ENGINE, "job": self.job.state, "shot": None}
        if s:
            c = s.clip
            out["shot"] = {"clip": c.path.name, "voice": s.voice.name, "song": s.song.name if s.song else "", "pictures": c.frames,
                           "rate": float(c.fps), "width": c.width, "height": c.height, "marks": s.marks, "tries": s.tries(),
                           "folder": s.folder.name}
        return out

    def do(self, name: str, d: dict) -> dict:
        if name == "state":
            return self.about()
        if name == "pick":
            kind = "clip" if d.get("kind") == "clip" else "voice"
            title = {"clip": "Choose the finished video", "voice": "Choose the voice alone"}[kind] if d.get("kind") != "song" else "Choose the full song"
            done = subprocess.run([sys.executable, "-c", ASK, title, *KINDS[kind][0]], capture_output=True, text=True, encoding="utf-8",
                                  creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            if done.returncode:
                raise RunnerError("The window for choosing a file did not open. Paste the file's full path instead.")
            return {"path": done.stdout.strip()}
        if name == "open":
            self.idle()
            if not self.opening.acquire(blocking=False):
                raise RunnerError("It is still opening the last one.")
            try:
                clean = lambda k: str(d.get(k) or "").strip().strip('"')
                self.shot = Shot(self.work, clean("clip"), clean("voice"), clean("song"), bool(d.get("fit")))
            finally:
                self.opening.release()
            return self.about()
        if name == "stop":
            self.job.stop()
            return self.about()
        s = self.need()
        if d.get("shot") != s.folder.name:
            raise RunnerError("Another shot was opened in a second window. Reload this page.")
        if name == "marks":
            self.idle()
            s.save(d.get("marks"))
        elif name == "run":
            self.job.start(s, self.models, d.get("only"), bool(d.get("look")), d.get("open_more") or 0.0,
                           1.0 if d.get("detail") is None else d["detail"],
                           0.0 if d.get("teeth") is False else 1.0)
        elif name == "keep":
            return {"files": s.keep(d.get("try"))}
        else:
            raise RunnerError("This page asked for something unknown.")
        return self.about()

    def file(self, parts: list[str]) -> Path:
        s = self.need()
        if parts[0] == "picture" and len(parts) == 2 and parts[1].isdigit() and int(parts[1]) < s.clip.frames:
            return s.pictures / f"{int(parts[1])}.jpg"
        if parts == ["original"]:
            return s.original()
        if len(parts) == 2 and parts[0] == "look" and re.fullmatch(r"look \d+", parts[1]):
            return s.folder / parts[1] / FACES
        if len(parts) == 2 and parts[0] == "watch":
            return s.a_try(parts[1]) / WATCH
        if len(parts) == 2 and parts[0] == "mouths":
            return s.mouths(parts[1])
        raise RunnerError("There is no such file.")


class Handler(BaseHTTPRequestHandler):
    studio: Studio
    protocol_version = "HTTP/1.1"

    def log_message(self, *_):
        pass

    def mine(self) -> bool:
        """Only this computer, only this page: another website cannot use the studio."""
        host = (self.headers.get("Host") or "").rsplit(":", 1)[0]
        origin = self.headers.get("Origin")
        return host in ("127.0.0.1", "localhost") and origin in (None, f"http://{self.headers.get('Host')}")

    def send(self, code: int, kind: str, data: bytes, **more):
        self.send_response(code)
        for k, v in {"Content-Type": kind, "Content-Length": str(len(data)), "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
                     "Referrer-Policy": "no-referrer", "X-Frame-Options": "DENY", **{k.replace("_", "-"): v for k, v in more.items()}}.items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    def say(self, code: int, d: dict):
        self.send(code, "application/json; charset=utf-8", json.dumps(d).encode())

    def do_GET(self):
        u = urlsplit(self.path)
        if not self.mine():
            return self.say(403, {"problem": "Not from here."})
        if u.path == "/":
            page = PAGE.read_text(encoding="utf-8").replace("{{KEY}}", self.studio.key)
            return self.send(200, "text/html; charset=utf-8", page.encode(), Content_Security_Policy="default-src 'none'; script-src 'unsafe-inline'; "
                             "style-src 'unsafe-inline'; img-src 'self' data:; media-src 'self'; connect-src 'self'; base-uri 'none'; form-action 'none'")
        if not secrets.compare_digest((parse_qs(u.query).get("k") or [""])[0].encode(), self.studio.key.encode()):
            return self.say(403, {"problem": "Not from here."})
        try:
            path = self.studio.file([unquote(p) for p in u.path.strip("/").split("/")])
            size = path.stat().st_size
        except (RunnerError, OSError, IndexError) as x:
            return self.say(404, {"problem": str(x)})
        kind = {".jpg": "image/jpeg", ".png": "image/png", ".mp4": "video/mp4"}[path.suffix]
        a, b, code, more = 0, size - 1, 200, {"Accept_Ranges": "bytes"}
        if m := re.fullmatch(r"bytes=(\d*)-(\d*)", self.headers.get("Range") or ""):
            if m[1]:
                a, b = int(m[1]), min(size - 1, int(m[2]) if m[2] else size - 1)
            elif m[2]:
                a = max(0, size - int(m[2]))
            if a > b:
                return self.send(416, "text/plain", b"", Content_Range=f"bytes */{size}")
            code, more["Content_Range"] = 206, f"bytes {a}-{b}/{size}"
        with open(path, "rb") as f:
            f.seek(a)
            self.send(code, kind, f.read(b - a + 1), **more)

    do_HEAD = do_GET

    def do_POST(self):
        try:
            size = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            size = -1
        if not 0 <= size <= 2_000_000:
            self.close_connection = True
            return self.say(413, {"problem": "Too much at once."})
        body = self.rfile.read(size)
        if not self.mine() or not secrets.compare_digest((self.headers.get("X-Key") or "").encode(), self.studio.key.encode()):
            return self.say(403, {"problem": "This page is from an earlier start. Reload it."})
        try:
            d = json.loads(body or b"{}")
            if not isinstance(d, dict):
                raise ValueError("not a list of choices")
            self.say(200, self.studio.do(self.path.removeprefix("/do/"), d))
        except (RunnerError, OSError, RuntimeError, ValueError, KeyError, TypeError) as x:
            self.say(400, {"problem": str(x) if isinstance(x, (RunnerError, RuntimeError)) else f"That did not work: {x}"})


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request, client_address):
        """A browser that drops a video halfway is normal and needs no page of red text."""
        if not isinstance(sys.exc_info()[1], ConnectionError):
            super().handle_error(request, client_address)


def serve(work: Path, models: Path, port: int = 0) -> tuple[ThreadingHTTPServer, Studio]:
    studio = Studio(work, models)
    server = Server(("127.0.0.1", port), type("Mine", (Handler,), {"studio": studio}))
    return server, studio


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="python -m singer", description=__doc__)
    p.add_argument("--models", default=os.environ.get("LSS_MUSETALK_MODELS") or str(ROOT / "models"), help="folder with musetalkV15, sd-vae and whisper")
    p.add_argument("--work", default=str(Path.home() / "Lip Sync Studio Work"), help="where marks and tries are kept")
    p.add_argument("--port", type=int, default=0)
    p.add_argument("--no-browser", action="store_true")
    a = p.parse_args(argv)
    server, studio = serve(Path(a.work), Path(a.models), a.port)
    url = f"http://127.0.0.1:{server.server_address[1]}/"
    print(f"Lip Sync Studio is open at {url}\nKeep this window open while you work. Close it to quit.", flush=True)
    if not a.no_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        studio.job.stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
