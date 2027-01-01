"""Synthetic media only. The painter is a stand-in; the codecs and file checks are real."""
import io
import json
import subprocess
import wave
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np

from engines.musetalk import RunnerError, sound, video
from engines.musetalk.tests.test_runner import Base, MARK, Pretend, drawn, write_clip, write_voice
from lipsync import tools
from singer.shot import Job, MASTER, WATCH, Shot


def mux(out, *args):
    subprocess.run([tools.ffmpeg(), "-nostdin", "-v", "error", "-n", *map(str, args), str(out)],
                   check=True)
    return out


def samples(path):
    raw = subprocess.check_output([tools.ffmpeg(), "-v", "error", "-i", str(path), "-map", "0:a:0",
                                   "-ac", "1", "-ar", "16000", "-f", "f32le", "-"])
    return np.frombuffer(raw, "<f4")


class Delivery(Base):
    def test_losing_job_leaves_other_render_alone(self):
        # Two windows choose the same try before either engine creates staging.
        out = self.dir / "try 1"
        half = self.dir / "try 1 (unfinished)"
        half.mkdir()
        job = Job()
        job.proc = SimpleNamespace(stdout=io.StringIO(f"PROBLEM: Refusing to use a folder that already exists: {half}\n"),
                                   wait=lambda: 1)
        with patch("singer.shot.shutil.rmtree", side_effect=lambda path, **kw: path.rmdir()) as remove:
            job._follow(out)
        remove.assert_not_called()  # Only an empty temporary directory stands in for the render.

    def test_keep_rejects_damaged_master(self):
        files = self.shot([drawn(0)] * 4)
        shot = Shot(self.dir / "work", *files[:2])
        folder = shot.next_try()
        record = self.run_it(files, out=folder, song=files[1])
        with (folder / MASTER).open("r+b") as f:
            f.truncate(32)  # Simulate a damaged scratch copy after its checks passed.
        self.assertNotEqual(record["files"][MASTER], video.digest(folder / MASTER))
        with self.assertRaises(RunnerError):
            shot.keep(folder.name)

    def test_preview_follows_replacement_mix(self):
        clip, voice, _ = self.shot([drawn(0)] * 12)
        work = self.dir / "work"
        Shot(work, clip, voice).original()  # First listen: 220 Hz voice.
        mix = mux(self.dir / "mix.wav", "-f", "lavfi", "-i", "sine=f=880:d=0.5")
        heard = samples(Shot(work, clip, voice, mix).original())
        peak = np.argmax(abs(np.fft.rfft(heard))) * 16000 / len(heard)
        self.assertAlmostEqual(peak, 880, delta=5)

    def test_empty_output_is_not_finished(self):
        out = self.dir / "try 1"
        out.mkdir()
        job = Job()
        job.proc = SimpleNamespace(stdout=io.StringIO(), wait=lambda: 0)
        job._follow(out)
        self.assertTrue(job.state["problem"] and not job.state["result"], job.state)


class Media(Base):
    def test_default_singer_not_first_track(self):
        first, _, _ = self.shot([drawn(0, dx=-130)] * 4)
        main = self.dir / "main.mp4"
        write_clip(main, [drawn(0, dx=130)] * 4)
        both = mux(self.dir / "two.mp4", "-i", first, "-i", main, "-map", "0:v", "-map", "1:v",
                   "-c", "copy", "-disposition:v:0", "0", "-disposition:v:1", "default")
        try:
            selected = video.probe(both)
        except RunnerError:
            return  # Refusing an ambiguous clip is safe too.
        actual = next(video.read_frames(selected))
        self.assertFalse(np.array_equal(actual, next(video.read_frames(video.probe(first)))),
                         "Decoded the explicitly non-default singer on the left")
        self.assertTrue(np.array_equal(actual, next(video.read_frames(video.probe(main)))))

    def test_delayed_mix_does_not_finish_out_of_sync(self):
        clip, voice, marks = self.shot([drawn(0)] * 24)
        song = mux(self.dir / "delay.mov", "-i", clip, "-itsoffset", "0.25", "-i", voice,
                   "-map", "0:v", "-map", "1:a", "-c", "copy")
        self.assertAlmostEqual(sound.length(song)[1], .25, places=2)
        try:
            self.run_it((clip, voice, marks), song=song)
        except RunnerError:
            return
        duration, start = sound.length(self.dir / "out" / WATCH)
        self.assertLessEqual(abs(start), 1 / 48)
        self.assertAlmostEqual(duration, 1, delta=1 / 24)

    def test_container_length_cannot_hide_short_sound(self):
        clip, voice, marks = self.shot([drawn(0)] * 24)
        short = self.dir / "short.wav"
        write_voice(short, .25)
        song = mux(self.dir / "short.mkv", "-i", clip, "-i", short, "-map", "0:v", "-map", "1:a", "-c", "copy")
        self.assertEqual(len(samples(song)), 4000)
        with self.assertRaises(RunnerError):  # No --fit: don't invent 750 ms of silence.
            self.run_it((clip, voice, marks), song=song)

    def test_non_square_pixels_keep_display_shape(self):
        clip, voice, marks = self.shot([drawn(0)] * 4)
        wide = mux(self.dir / "wide.mp4", "-i", clip, "-vf", "setsar=2/1")

        def aspect(path):
            return subprocess.check_output([tools.ffprobe(), "-v", "error", "-select_streams", "v:0",
                                            "-show_entries", "stream=sample_aspect_ratio", "-of", "csv=p=0",
                                            str(path)], text=True).strip()
        self.assertEqual(aspect(wide), "2:1")
        try:
            self.run_it((wide, voice, marks))
        except RunnerError:
            return
        self.assertEqual(aspect(self.dir / "out" / MASTER), aspect(wide))

    def test_record_cannot_claim_late_microphone_protection(self):
        files = self.shot([drawn(0)] * 4)
        painter = Pretend()
        paint = painter.mouths

        def add_protection(*args, **kwargs):
            files[2].write_text(json.dumps({"faces": [MARK], "protect": [[300, 212, 320, 232]]}))
            return paint(*args, **kwargs)

        painter.mouths = add_protection
        try:
            record = self.run_it(files, engine=painter)
        except RunnerError:
            return
        if record["marks"].get("protect"):
            old = next(video.read_frames(video.probe(files[0])))
            new = next(video.read_master(self.dir / "out" / MASTER, 640, 360, 4))
            self.assertTrue(np.array_equal(old[212:232, 300:320], new[212:232, 300:320]))

    def test_noise_floor_does_not_drive_singing(self):
        # Only two PCM counts RMS of hiss, no singer.
        files = self.shot([drawn(0)] * 23 + [drawn(0, mouth=14)])
        files[2].write_text(json.dumps({"faces": [MARK], "relaxed": [0], "open": [23]}))
        noise = np.random.default_rng(3).normal(0, 2, sound.RATE).round().astype("<i2")
        with wave.open(str(files[1]), "wb") as f:
            f.setparams((1, 2, sound.RATE, 0, "NONE", ""))
            f.writeframes(noise.tobytes())
        try:
            record = self.run_it(files)
        except RunnerError:
            return
        opening = record["opening_for_each_picture"]
        self.assertLess(max(opening), .1, opening)
