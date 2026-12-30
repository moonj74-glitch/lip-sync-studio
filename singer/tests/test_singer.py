"""python -m unittest singer.tests.test_singer     Drawn faces and a stand-in for the model."""
import http.client
import json
import threading
import time
import unittest
import unittest.mock
from pathlib import Path

import numpy as np

from engines.musetalk import RunnerError, video
from engines.musetalk.tests.test_runner import MARK, Base, drawn
from singer.__main__ import serve
from singer.shot import MASTER, Shot, places

EMPTY = {"faces": [], "relaxed": [], "open": [], "keep": [], "protect": []}


class Window(Base):
    def setUp(self):
        super().setUp()
        self.files = self.shot([drawn(i) for i in range(24)])
        self.server, self.studio = serve(self.dir / "work", self.dir / "no models")
        self.studio.job.engine = "singer.tests.pretend_engine"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.addCleanup(self.finished)
        have = unittest.mock.patch("engines.musetalk.model.needed_files", lambda _: [])
        have.start()
        self.addCleanup(have.stop)

    def ask(self, how, path, data=None, **headers):
        port = self.server.server_address[1]
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=60)
        c.request(how, path, json.dumps(data) if data is not None else None, {"X-Key": self.studio.key, **headers})
        r = c.getresponse()
        body = r.read()
        c.close()
        return r, body

    def do(self, what, fails=None, **d):
        d.setdefault("shot", self.studio.shot.folder.name if self.studio.shot else None)
        r, body = self.ask("POST", "/do/" + what, d)
        body = json.loads(body)
        if fails:
            self.assertEqual(r.status, 400, body)
            self.assertIn(fails, body["problem"])
        else:
            self.assertEqual(r.status, 200, body)
        return body

    def open(self):
        return self.do("open", clip=f'"{self.files[0]}"', voice=str(self.files[1]))

    def finished(self):
        until = time.time() + 60
        while self.studio.job.state["busy"] and time.time() < until:
            time.sleep(0.05)
        return self.studio.job.state

    def ready(self, **more):
        self.open()
        self.do("marks", marks={**EMPTY, "faces": [MARK], **more})

    def test_choose_mark_try_check_keep(self):
        self.ready()
        before = {p: video.digest(p) for p in self.files[:2]}
        self.do("run", only=[6, 13])
        state = self.finished()
        self.assertEqual((state["problem"], state["result"]), ("", "try 1"))
        t = self.do("state")["shot"]["tries"][0]
        self.assertTrue(set(range(6, 14)) <= set(t["new"]) and len(t["new"]) <= 12)        # and at most two mixed ones on each side
        clip = self.studio.shot.clip
        both = zip(video.read_frames(clip), video.read_master(self.studio.shot.folder / "try 1" / MASTER, clip.width, clip.height, 24))
        changed = [i for i, (a, b) in enumerate(both) if (a != b).any()]
        self.assertEqual(changed, t["new"])
        r, body = self.ask("GET", "/mouths/try%201?k=" + self.studio.key)
        self.assertEqual((r.status, body[:2]), (200, b"\xff\xd8"))
        first, second = self.do("keep", **{"try": "try 1"})["files"], self.do("keep", **{"try": "try 1"})["files"]
        self.assertFalse(set(first) & set(second))
        self.assertEqual(video.digest(Path(first[0])), video.digest(self.studio.shot.folder / "try 1" / MASTER))
        self.assertEqual({p: video.digest(p) for p in before}, before)

    def test_whole_shot_then_everything_is_there_again_after_a_restart(self):
        self.ready(protect=[[0, 0, 20, 20]])
        self.do("run")
        self.assertEqual(self.finished()["result"], "try 1")
        again = Shot(self.dir / "work", str(self.files[0]), str(self.files[1]))
        self.assertEqual(again.marks["faces"], [MARK])
        self.assertEqual([len(t["new"]) for t in again.tries()], [24])
        self.assertEqual(again.next_try().name, "try 2")

    def test_stop_leaves_nothing_half_made(self):
        self.ready()
        self.do("run")
        self.do("run", fails="still working")
        self.do("marks", fails="still working", marks=EMPTY)
        self.do("stop")
        self.assertIn("Stopped", self.finished()["problem"])
        self.assertEqual([p for p in self.studio.shot.folder.iterdir() if p.is_dir() and p.name != "pictures"], [])
        self.do("run", only=[0, 3])
        self.assertEqual(self.finished()["problem"], "")

    def test_the_engines_own_words_reach_the_window(self):
        self.ready(open=[7])
        self.do("run")
        self.assertIn("relaxed", self.finished()["problem"])

    def test_short_of_memory_is_said_plainly(self):
        self.studio.job.engine = "singer.tests.pretend_short"
        self.ready()
        self.do("run")
        said = self.finished()["problem"]
        self.assertIn("short of memory", said)
        self.assertNotIn("CUDA", said)

    def test_a_silent_death_and_low_memory_are_said_in_plain_words(self):
        self.ready()
        with unittest.mock.patch("singer.shot.free_memory", lambda: 2.0):
            self.do("run", only=[0, 3])
        self.assertIn("Only 2.0 GB", self.studio.job.state["note"])
        self.assertEqual(self.finished()["result"], "try 1")
        self.studio.job.engine = "singer.tests.dies"
        with unittest.mock.patch("singer.shot.free_memory", lambda: None):
            self.do("run")
        self.assertIn("Close some programs", self.finished()["problem"])
        self.assertEqual(self.studio.job.state["note"], "")

    def test_plain_refusals(self):
        self.do("marks", fails="Choose a video", marks=EMPTY)
        self.do("open", fails="No video file here", clip="nowhere.mp4", voice=str(self.files[1]))
        self.do("open", fails="No voice file here", clip=str(self.files[0]), voice="")
        self.open()
        self.do("run", fails="Mark the face")
        self.do("marks", fails="shape", marks={"faces": [], "else": 1})
        self.do("marks", shot="another", fails="second window", marks=EMPTY)
        self.do("marks", marks={**EMPTY, "faces": [MARK]})
        for wrong in ([5, 99], [9, 3], ["a", 3]):
            self.do("run", fails="A try runs", only=wrong)
        self.do("marks", marks={**EMPTY, "faces": [MARK], "keep": [[4, 9]]})
        self.do("run", fails="stay as it was", only=[5, 8])
        self.do("keep", fails="no finished try", **{"try": "../work"})

    def test_a_missing_model_is_named_before_anything_starts(self):
        self.ready()
        with unittest.mock.patch("engines.musetalk.model.needed_files", side_effect=RunnerError("These model files are missing")):
            self.do("run", fails="missing")
        self.assertFalse(self.studio.job.state["busy"])

    def test_keep_and_try_join(self):
        self.ready(keep=[[2, 4], [15, 18]])
        self.assertEqual(self.studio.shot.for_run([6, 13])["keep"], [[0, 5], [14, 23]])
        self.assertEqual(self.studio.shot.for_run([0, 13])["keep"], [[2, 4], [14, 23]])
        self.assertEqual(self.studio.shot.for_run()["keep"], [[2, 4], [15, 18]])

    def test_only_this_page_on_this_computer(self):
        self.open()
        for headers in ({"Host": "evil.example"}, {"Origin": "https://evil.example"}, {"X-Key": "wrong"}, {"X-Key": "é"}):
            r, _ = self.ask("POST", "/do/state", {}, **headers)
            self.assertEqual(r.status, 403, headers)
        self.assertEqual(self.ask("GET", "/picture/0")[0].status, 403)
        self.assertEqual(self.ask("GET", "/", Host="evil.example")[0].status, 403)
        k = "?k=" + self.studio.key
        for path in ("/picture/24", "/picture/..%2f..%2fmarks", "/watch/..", "/look/x", "/nothing"):
            self.assertEqual(self.ask("GET", path + k)[0].status, 404, path)
        self.assertEqual(self.ask("GET", "/picture/3" + k)[0].status, 200)

    def test_video_can_be_read_from_the_middle(self):
        self.open()
        k = "/original?k=" + self.studio.key
        whole = self.ask("GET", k)[1]
        r, part = self.ask("GET", k, Range="bytes=100-199")
        self.assertEqual((r.status, part), (206, whole[100:200]))
        self.assertEqual(self.ask("GET", k, Range="bytes=-50")[1], whole[-50:])
        self.assertEqual(self.ask("GET", k, Range=f"bytes={len(whole)}-")[0].status, 416)


class Places(unittest.TestCase):
    def test_most_likely_trouble_first_and_only_where_the_mouth_is_new(self):
        r = {"new_mouth_share": [1, 1, 0, 1], "face_match": [0.99, 0.6, 0.2, 0.9], "opened_wider_by_spots": [0, 0, 0, 7.5],
             "opening_for_each_picture": [0, 0, 0, 1], "old_mouth_may_fit": [[1, 2]]}
        self.assertEqual([p["picture"] for p in places(r)], [1, 3, 3, 1])
        self.assertEqual(places({"new_mouth_share": [1]}), [])


if __name__ == "__main__":
    unittest.main()
