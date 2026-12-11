import tempfile
import unittest
from pathlib import Path

from PIL import Image

from lipsync import MOUTH_SHAPES
from lipsync.render import FrameMaker, blink_schedule, make_layout

from .helpers import MOUTH_LEVELS, make_art


class Compositing(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        make_art(self.dir, char_size=(1280, 720), mouth_size=(80, 60), blink=True)
        self.mouths = {s: self.dir / "mouths" / f"{s}.png" for s in MOUTH_SHAPES}

    def tearDown(self):
        self.tmp.cleanup()

    def maker(self, **kw):
        args = dict(character=self.dir / "character.png", mouths=self.mouths, mouth_x=640, mouth_y=400,
                    mouth_scale=1.0, anchor="center", out_height=720, warn=lambda m: None)
        args.update(kw)
        return FrameMaker(**args)

    def test_each_shape_lands_centred_on_the_anchor(self):
        m = self.maker()
        for s in MOUTH_SHAPES:
            img = m.frame(s)
            self.assertEqual(img.size, (1280, 720))
            l, t, r, b = m.mouth_box(s)
            self.assertEqual((l, t, r, b), (600, 370, 680, 430))
            self.assertEqual(img.getpixel((640, 400)), (MOUTH_LEVELS[s],) * 3)
            self.assertEqual(img.getpixel((l - 2, t - 2)), (128, 128, 128))  # character just outside

    def test_top_left_anchor_and_scale(self):
        m = self.maker(anchor="top-left", mouth_scale=0.5, mouth_x=100, mouth_y=50)
        self.assertEqual(m.mouth_box("D"), (100, 50, 140, 80))

    def test_transparency_shows_the_character(self):
        hole = Image.new("RGBA", (80, 60), (255, 255, 255, 255))
        hole.paste((0, 0, 0, 0), (20, 20, 60, 40))
        hole.save(self.dir / "mouths" / "D.png")
        img = self.maker().frame("D")
        self.assertEqual(img.getpixel((640, 400)), (128, 128, 128))
        self.assertEqual(img.getpixel((605, 375)), (255, 255, 255))

    def test_art_is_scaled_into_the_frame(self):
        # A 2560x1440 picture renders into 1280x720; the mouth position scales with it.
        Image.new("RGBA", (2560, 1440), (128, 128, 128, 255)).save(self.dir / "character.png")
        m = self.maker(mouth_x=1280, mouth_y=800)
        self.assertEqual(m.mouth_box("D"), (620, 385, 660, 415))

    def test_contain_and_cover_for_square_art(self):
        contain = make_layout((1000, 1000), 720)
        self.assertEqual((contain.char_w, contain.char_h, contain.offset_x, contain.offset_y), (720, 720, 280, 0))
        cover = make_layout((1000, 1000), 720, fit="cover")
        self.assertEqual((cover.char_w, cover.offset_y), (1280, -280))

    def test_head_bob_moves_mouth_and_character_together(self):
        m = self.maker(bob_px=4, bob_period=2.0)
        offsets = [m.bob_offset(i, 24) for i in range(48)]
        self.assertEqual(max(offsets), 4)
        self.assertEqual(min(offsets), -4)
        f = 12  # quarter period: full +4 px
        l, t, r, b = m.mouth_box("D", m.bob_offset(f, 24))
        img = m.frame("D", f, 24)
        self.assertEqual(img.getpixel(((l + r) // 2, (t + b) // 2)), (255, 255, 255))
        # zoomed in enough that no background shows at the top or bottom edge
        for i in range(48):
            fr = m.frame("X", i, 24)
            self.assertEqual(fr.getpixel((640, 0)), (128, 128, 128))
            self.assertEqual(fr.getpixel((640, 719)), (128, 128, 128))

    def test_blink_swaps_the_character(self):
        m = self.maker(character_blink=self.dir / "character_blink.png")
        self.assertEqual(m.frame("X", blinking=True).getpixel((10, 10)), (128, 60, 60))
        self.assertEqual(m.frame("X", blinking=False).getpixel((10, 10)), (128, 128, 128))

    def test_blink_schedule(self):
        s = blink_schedule(24 * 60, 24, 4.0, 3)
        starts = [i for i in range(1, len(s)) if s[i] and not s[i - 1]]
        self.assertTrue(10 <= len(starts) <= 25)
        self.assertEqual(s, blink_schedule(24 * 60, 24, 4.0, 3))  # same every run


if __name__ == "__main__":
    unittest.main()
