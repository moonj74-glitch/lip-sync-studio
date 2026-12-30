from unittest import mock

from .test_runner import Base, Pretend, drawn, make, video


class Memory(Base):
    def test_the_model_is_let_go_before_the_video_files_are_made(self):
        """On Jason's PC the viewing copy failed: the model still held the memory that x264 asked for."""
        order = []

        class Held(Pretend):
            def __init__(self, *_, **__):
                super().__init__()

            def rest(self):
                order.append("model let go")

        class Writer(video.Writer):
            def __init__(self, *a, **k):
                order.append("video begun")
                super().__init__(*a, **k)

        with mock.patch.multiple("engines.musetalk.model", Engine=Held, needed_files=lambda _: []), mock.patch.object(
                video, "Writer", Writer):
            make(*self.shot([drawn(i) for i in range(4)]), self.dir / "out", self.dir / "none", log=lambda *_: None)
        self.assertEqual(order[0], "model let go")
        self.assertIn("video begun", order)
