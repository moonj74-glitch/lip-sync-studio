"""Draws the placeholder demo character and its nine mouths with Pillow.

python devtools/make_demo_art.py demo/demo_shot
"""

from __future__ import annotations

import sys
from pathlib import Path

from PIL import Image, ImageDraw

SS = 4  # draw big, then shrink, for smooth edges

INK = (40, 28, 30, 255)
LIP = (196, 84, 92, 255)
DARK = (92, 22, 34, 255)
TEETH = (250, 248, 240, 255)
TONGUE = (226, 120, 128, 255)
SKIN = (246, 205, 170, 255)


def _canvas(w, h, color=(0, 0, 0, 0)):
    im = Image.new("RGBA", (w * SS, h * SS), color)
    return im, ImageDraw.Draw(im)


def _s(*v):
    return [x * SS for x in v]


def character(blink: bool) -> Image.Image:
    W, H = 1200, 1200
    im, d = _canvas(W, H, (78, 104, 150, 255))
    # backdrop stripes and a spotlight
    for i in range(0, H, 60):
        d.rectangle(_s(0, i, W, i + 30), fill=(70, 95, 140, 255))
    d.ellipse(_s(150, 120, 1050, 1300), fill=(108, 134, 182, 255))
    lw = 7 * SS
    # shoulders / shirt
    d.rounded_rectangle(_s(250, 930, 950, 1400), radius=180 * SS, fill=(214, 92, 60, 255), outline=INK, width=lw)
    d.polygon(_s(520, 935, 600, 1040, 680, 935), fill=SKIN, outline=INK, width=lw)
    # neck
    d.rectangle(_s(530, 820, 670, 960), fill=SKIN)
    d.line(_s(530, 820, 530, 940), fill=INK, width=lw)
    d.line(_s(670, 820, 670, 940), fill=INK, width=lw)
    # head
    d.ellipse(_s(330, 300, 870, 900), fill=SKIN, outline=INK, width=lw)
    # ears
    for x in (318, 842):
        d.ellipse(_s(x - 25, 560, x + 45, 680), fill=SKIN, outline=INK, width=lw)
    d.ellipse(_s(330, 300, 870, 900), outline=INK, width=lw)
    # hair
    d.chord(_s(310, 260, 890, 700), 180, 360, fill=(70, 46, 34, 255), outline=INK, width=lw)
    d.ellipse(_s(400, 230, 560, 360), fill=(70, 46, 34, 255), outline=INK, width=lw)
    d.ellipse(_s(530, 210, 720, 350), fill=(70, 46, 34, 255), outline=INK, width=lw)
    # brows
    d.arc(_s(440, 455, 560, 515), 200, 340, fill=INK, width=lw)
    d.arc(_s(640, 455, 760, 515), 200, 340, fill=INK, width=lw)
    # eyes
    if blink:
        d.arc(_s(455, 520, 545, 590), 10, 170, fill=INK, width=lw)
        d.arc(_s(655, 520, 745, 590), 10, 170, fill=INK, width=lw)
    else:
        for cx in (500, 700):
            d.ellipse(_s(cx - 42, 515, cx + 42, 615), fill=(255, 255, 255, 255), outline=INK, width=lw)
            d.ellipse(_s(cx - 20, 548, cx + 20, 600), fill=INK)
            d.ellipse(_s(cx - 6, 556, cx + 6, 568), fill=(255, 255, 255, 255))
    # nose and cheeks
    d.arc(_s(570, 610, 630, 690), 300, 120, fill=INK, width=lw)
    d.ellipse(_s(410, 660, 480, 710), fill=(240, 160, 150, 255))
    d.ellipse(_s(720, 660, 790, 710), fill=(240, 160, 150, 255))
    # microphone
    d.line(_s(860, 1200, 800, 880), fill=(60, 60, 66, 255), width=26 * SS)
    d.ellipse(_s(745, 790, 855, 900), fill=(150, 150, 160, 255), outline=INK, width=lw)
    # mouth area left blank on purpose: the mouth set is pasted at (600, 770)
    return im.resize((W, H), Image.Resampling.LANCZOS)


MW, MH = 220, 160  # every mouth on the same canvas, centred at (110, 80)
CX, CY = MW // 2, MH // 2


def mouth(shape: str) -> Image.Image:
    im, d = _canvas(MW, MH)
    lw = 6 * SS

    def opening(w, h, teeth_top=0, teeth_bottom=0, tongue=False, dy=0):
        # Draw the inside of the mouth on its own layer and clip it to the lip outline,
        # so teeth and tongue never spill outside the lips.
        box = _s(CX - w / 2, CY - h / 2 + dy, CX + w / 2, CY + h / 2 + dy)
        top, bot = CY - h / 2 + dy, CY + h / 2 + dy
        layer = Image.new("RGBA", im.size, (0, 0, 0, 0))
        ld = ImageDraw.Draw(layer)
        ld.ellipse(box, fill=DARK)
        if tongue:
            ld.ellipse(_s(CX - w / 3, bot - h * 0.45, CX + w / 3, bot + h * 0.2), fill=TONGUE)
        if teeth_top:
            ld.rectangle(_s(CX - w / 2, top, CX + w / 2, top + teeth_top), fill=TEETH)
        if teeth_bottom:
            ld.rectangle(_s(CX - w / 2, bot - teeth_bottom, CX + w / 2, bot), fill=TEETH)
        mask = Image.new("L", im.size, 0)
        ImageDraw.Draw(mask).ellipse(box, fill=255)
        im.paste(layer, (0, 0), mask)
        d.ellipse(box, outline=INK, width=lw)

    if shape == "A":   # M, B, P: lips pressed shut
        d.line(_s(CX - 50, CY, CX + 50, CY), fill=INK, width=lw + 2 * SS)
        d.line(_s(CX - 40, CY + 12, CX + 40, CY + 12), fill=LIP, width=4 * SS)
    elif shape == "B":  # K, S, T, EE: slightly open, teeth together
        d.rounded_rectangle(_s(CX - 60, CY - 16, CX + 60, CY + 16), radius=14 * SS, fill=TEETH, outline=INK, width=lw)
        d.line(_s(CX - 54, CY, CX + 54, CY), fill=(200, 196, 190, 255), width=3 * SS)
    elif shape == "C":  # EH, AE: open
        opening(120, 60, teeth_top=12)
    elif shape == "D":  # AA: wide open
        opening(140, 110, teeth_top=14, teeth_bottom=10, tongue=True)
    elif shape == "E":  # AO, ER: rounded, a bit open
        opening(90, 76, teeth_top=8)
    elif shape == "F":  # UW, OW, W: puckered
        d.ellipse(_s(CX - 30, CY - 26, CX + 30, CY + 26), fill=LIP, outline=INK, width=lw)
        d.ellipse(_s(CX - 12, CY - 12, CX + 12, CY + 12), fill=DARK)
    elif shape == "G":  # F, V: top teeth on the lower lip
        d.rounded_rectangle(_s(CX - 56, CY - 12, CX + 56, CY + 18), radius=12 * SS, fill=DARK, outline=INK, width=lw)
        d.rectangle(_s(CX - 46, CY - 8, CX + 46, CY + 6), fill=TEETH)
        d.line(_s(CX - 50, CY + 14, CX + 50, CY + 14), fill=LIP, width=5 * SS)
    elif shape == "H":  # L: open, tongue tip up behind the top teeth
        opening(110, 70, teeth_top=10)
        d.ellipse(_s(CX - 22, CY - 26, CX + 22, CY + 20), fill=TONGUE)
        d.ellipse(_s(CX - 55, CY - 35, CX + 55, CY + 35), outline=INK, width=lw)
    elif shape == "X":  # resting
        d.arc(_s(CX - 50, CY - 30, CX + 50, CY + 14), 20, 160, fill=INK, width=lw)
    else:
        raise ValueError(shape)
    return im.resize((MW, MH), Image.Resampling.LANCZOS)


def main(out: str) -> None:
    folder = Path(out)
    (folder / "mouths").mkdir(parents=True, exist_ok=True)
    character(False).save(folder / "character.png")
    character(True).save(folder / "character_blink.png")
    for s in "ABCDEFGHX":
        mouth(s).save(folder / "mouths" / f"{s}.png")
    # a contact sheet of all nine, handy for checking a mouth set at a glance
    sheet = Image.new("RGBA", (MW * 9, MH + 40), (246, 205, 170, 255))
    dd = ImageDraw.Draw(sheet)
    for i, s in enumerate("ABCDEFGHX"):
        sheet.alpha_composite(mouth(s), (i * MW, 0))
        dd.text((i * MW + MW // 2 - 4, MH + 12), s, fill=(0, 0, 0, 255))
    sheet.convert("RGB").save(folder.parent / "demo_mouth_sheet.png")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "demo/demo_shot")
