LSS SPECv1
This goes to GPT (image drawing)

Received by: GPT

# Mouth Set Spec: drawing the nine mouths for a character

Lip Sync Studio makes a character sing by swapping mouth pictures in time with the vocal. For each character it needs **one character picture and nine mouth pictures**. This sheet says exactly how to draw them so they drop in cleanly.

## What to deliver for each character

1. **character.png**: the character, full picture, with the **mouth area left as plain skin** (no mouth drawn). Any size; 1920x1080 or larger is best. If the art isn't 16:9, it still works (the tool adds side bars or crops, as Jason chooses).
2. **character_blink.png** (optional): the exact same picture with the **eyes closed** and nothing else changed. Same size, same position, same everything. Used for an occasional blink.
3. **mouths/A.png … mouths/X.png**: nine mouth pictures, named exactly `A.png B.png C.png D.png E.png F.png G.png H.png X.png`.
4. One note with the **mouth centre point**: the pixel position (x across, y down) on character.png where the middle of the mouth belongs, for example "mouth centre: x 960, y 700".

## Rules every mouth picture must follow

- **Transparent background (PNG with alpha).** Only the lips, teeth, tongue and inside of the mouth are drawn. No skin patch, no face, no box around it, unless the skin patch is needed to cover something; then it must match the face colour exactly and fade to transparent at its edges.
- **All nine on the same canvas size** (for example 300x200 pixels), with the mouth **centred on the canvas**. The middle of the closed mouth (X) sits at the canvas centre, and every other mouth opens around that same point. Mouths that open wider grow downward more than upward, as a real jaw does.
- **Same scale and angle as the character.** Draw the mouths at the size they appear on character.png, so that pasting them at the mouth centre point needs no resizing. If the face is turned three-quarters, every mouth is turned the same way.
- **Same style as the character**: the same line weight, the same outline colour, the same lip and shading colours, the same level of detail. A mouth should look like it was drawn in the same pass as the face.
- **Same lips in every picture.** Keep the lip colour, outline thickness and corner positions consistent, so the swap reads as one mouth moving and not nine different mouths.
- No text, numbers, watermarks or labels inside the pictures.

## The nine shapes

These are the standard mouth shapes used by Rhubarb Lip Sync (the free program that times them). Draw them in this order:

| File | Sounds | What it looks like |
|---|---|---|
| **A.png** | M, B, P | **Lips pressed shut**, a little tension, slightly flatter and wider than resting. |
| **B.png** | K, S, T, EE, and most consonants | **Slightly open, teeth together.** Lips parted so the closed rows of teeth show. The most common shape after X. |
| **C.png** | EH, AE (as in "bed", "cat") | **Open mouth**, medium. Upper teeth show; dark mouth inside. |
| **D.png** | AA (as in "father") | **Wide open**, the biggest shape: jaw dropped, upper and lower teeth visible at the edges, tongue low at the bottom. Used for big sung vowels. |
| **E.png** | AO, ER (as in "off", "bird") | **Rounded and slightly open**: a softer, taller-than-wide oval, less open than C. |
| **F.png** | UW, OW, W (as in "you", "go", "we") | **Puckered**: small, tight round "oo" shape with lips pushed forward. |
| **G.png** | F, V | **Upper teeth resting on the lower lip.** Mouth nearly closed; the top teeth bite down on the bottom lip. |
| **H.png** | L | **Open with the tongue raised**: like C, but the tongue tip is up behind the upper teeth. |
| **X.png** | Rest / silence | **Relaxed and closed**: the character's natural resting mouth. Shown between phrases and when not singing. |

Singing note: the character is singing, not talking, so D, C and E can be a little bigger and rounder than they'd be in speech. Keep A and X clearly closed so the mouth visibly shuts between lines.

## Quick check before handing them over

- Open all nine together: they should look like one mouth in nine positions, the same size and style.
- Lay X.png over character.png at the mouth centre point: it should look like a finished face.
- Every file is a PNG with a transparent background, and all nine are the same width and height.

LSS SPECv1
This goes to GPT (image drawing)
