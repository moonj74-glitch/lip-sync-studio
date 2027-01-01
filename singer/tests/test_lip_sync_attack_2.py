"""Drawings, tones and a stand-in painter. FFmpeg reads the actual media."""
import hashlib
import json
import subprocess
from fractions import Fraction

import cv2
import numpy as np

from engines.musetalk import RunnerError, sound, video
from engines.musetalk.tests.test_runner import Base, MARK, Pretend, drawn
from lipsync import tools
from singer.shot import MASTER, WATCH, Shot
from .test_attack_20270101 import mux, samples


def tone_hz(path):
    data = samples(path)
    return np.argmax(abs(np.fft.rfft(data))) * 16000 / len(data)


class LastLook(Base):
    def test_transparent_background_survives_master(self):
        clip, voice, marks = self.shot([drawn(0)] * 6)
        layer = mux(self.dir / "layer.mov", "-i", clip, "-vf",
                    "format=rgba,geq=r='r(X,Y)':g='g(X,Y)':b='b(X,Y)':a='255*gte(X,100)'", "-c:v", "png")

        def corner_alpha(path):
            return subprocess.check_output([tools.ffmpeg(), "-v", "error", "-i", str(path),
                                            "-frames:v", "1", "-pix_fmt", "rgba", "-f", "rawvideo", "-"])[3]
        self.assertEqual(corner_alpha(layer), 0)
        try:
            result = self.run_it((layer, voice, marks))
        except RunnerError:
            return  # Refusing an unsupported layer is safer than flattening it.
        self.assertEqual(corner_alpha(self.dir / "out" / MASTER), 0, result["check"])

    def test_vocal_timestamp_gap_stays_silent(self):
        # 500 ms silence, a 250 ms gap in the packet timeline, then 500 ms tone.
        vocal = mux(self.dir / "gap.mka", "-f", "lavfi", "-i", "sine=f=800:r=16000:d=1",
                    "-af", "asetnsamples=n=160,volume=0:enable='lt(t,0.5)',asetpts='PTS+gte(T,0.5)*0.25/TB'",
                    "-c:a", "pcm_s16le")
        times = subprocess.check_output([tools.ffprobe(), "-v", "error", "-show_entries",
                                         "packet=pts_time", "-of", "csv=p=0", str(vocal)], text=True)
        self.assertAlmostEqual(float(times.splitlines()[50]), .75)
        try:
            heard, _ = sound.read_voice(vocal, Fraction(5, 4), Fraction(24), fit=True)
        except RunnerError:
            return
        first = np.flatnonzero(abs(heard) > .01)[0] / sound.RATE
        self.assertAlmostEqual(first, .75, delta=1 / 48)

    def test_default_mix_not_nondefault_guide(self):
        files = self.shot([drawn(0)] * 12)
        song = mux(self.dir / "two.mov", "-i", files[1], "-f", "lavfi", "-i", "sine=f=880:d=0.5",
                   "-map", "0:a", "-map", "1:a", "-c:a", "pcm_s16le",
                   "-disposition:a:0", "0", "-disposition:a:1", "default")
        flags = subprocess.check_output([tools.ffprobe(), "-v", "error", "-select_streams", "a",
                                         "-show_entries", "stream_disposition=default", "-of", "csv=p=0",
                                         str(song)], text=True)
        self.assertEqual(flags.split(), ["0", "1"])
        try:
            self.run_it(files, song=song)
        except RunnerError:
            return
        self.assertAlmostEqual(tone_hz(self.dir / "out" / WATCH), 880, delta=5)

    def test_synced_mix_must_match_render_record(self):
        files = self.shot([drawn(0)] * 12)
        song = mux(self.dir / "mix.wav", "-f", "lavfi", "-i", "sine=f=880:d=0.5")
        original = video.digest(song)

        class SyncDuringPaint(Pretend):
            def hear(self, voice):
                song.write_bytes(files[1].read_bytes())  # Same duration, different take.
                return super().hear(voice)

        try:
            record = self.run_it(files, song=song, engine=SyncDuringPaint())
        except RunnerError:
            return
        if record["song"]["sha256"] == original:
            self.assertAlmostEqual(tone_hz(self.dir / "out" / WATCH), 880, delta=5)

    def test_old_job_with_attached_cover_reopens(self):
        clip, voice, _ = self.shot([drawn(0)] * 12)
        cover = self.dir / "cover.jpg"
        self.assertTrue(cv2.imwrite(str(cover), drawn(2)))
        movie = mux(self.dir / "covered.mp4", "-i", clip, "-i", cover, "-map", "0:v", "-map", "1:v",
                    "-c", "copy", "-disposition:v:1", "attached_pic")
        # df48978 saved marks under this key. Only the first stream is moving video.
        key = hashlib.sha256((video.digest(movie) + video.digest(voice)).encode()).hexdigest()[:8]
        old = self.dir / "work" / f"covered {key}"
        old.mkdir(parents=True)
        (old / "marks.json").write_text(json.dumps({"faces": [MARK]}), encoding="utf-8")
        try:
            reopened = Shot(old.parent, movie, voice)
        except RunnerError as error:
            self.fail(str(error))
        self.assertEqual(reopened.marks["faces"], [MARK])
