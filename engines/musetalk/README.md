# MuseTalk runner (0.11.0, test version)

Gives a singing face in a finished video clip a new mouth that follows the voice. For comparing with the paid lip-sync services. It is separate from the drawn-mouth route in `lipsync` and changes nothing there.

**State, 2026-12-29:** 0.3.0 ran with the real model on Jason's PC (RTX 4070 Laptop, 8 GB) on three shots, 53 to 87 seconds for 3 to 6 seconds of video, 2.3 GB of graphics memory. Good on a face seen from the front. Weak where the old mouth was wide open: the old jaw stayed under the new mouth. 0.4.0 ran on the same shots and was better on two of the three; loud notes still opened too little. 0.5.0 is made for that ("open" pictures), and 0.6.0 lets the area over the chin grow by itself while a mouth is open; on Jason's three real shots they did not make a better mouth: a little wider, with rougher lips. The model has a small opening of its own. 0.7.0 puts ten seconds of silence in front of the voice, which opened the first pictures about a third wider on the painting (six starting points), and can keep the old mouth where it already fits. Neither has run on a real shot yet. 0.8.0 repairs the faults Perplexity found in 0.6.0 and can protect a microphone. 0.9.0 can open the painted mouth further on loud notes (`--open-more`). 0.9.1 never pulls a quick close open; on the three real shots it was better on one, mixed on one and no better on one (judged from stills). 0.9.2 takes in the eleven repairs of Perplexity's review PRG-PX-20261229-W: no opening in real silence or across a cut, a closed line between the lips is not taken for a gap, the opening lands on the mouth of its own picture, and short viewing copies keep all their sound. 0.9.3 no longer carries a thin row of the old teeth into the new mouth with the beard. 0.10.0 skips the pictures that stay as they were, so a short try is quick. 0.11.0 puts a bright strip of painted lower teeth in shade (tried on 42 stills of two real shots, not yet run on them). Whether it is good enough: Jason decides by eye.

## What it uses

| Part | File in the model folder | License, as the makers state it |
|---|---|---|
| MuseTalk 1.5, about 3.4 GB | `musetalkV15/unet.pth`, `musetalkV15/musetalk.json` | MIT. Trained on HDTF and a private set; the makers say to ask HDTF about commercial use |
| sd-vae-ft-mse, about 0.3 GB | `sd-vae/config.json`, `sd-vae/diffusion_pytorch_model.safetensors` | MIT |
| whisper-tiny, about 0.15 GB | `whisper/config.json`, `whisper/preprocessor_config.json`, `whisper/model.safetensors` | See its own page |

Not used, not needed, not downloaded: the face-outline file (face-parse-bisent), S3FD, DWPose, mmcv, mmdet, mmpose, SyncNet, MuseTalk 1.0, TensorFlow. The MuseTalk program itself is not needed either.

Sources: `TMElyralab/MuseTalk` (only the folder `musetalkV15`), `stabilityai/sd-vae-ft-mse` and `openai/whisper-tiny` on Hugging Face. The download needs Jason's yes first.

## Setting up

Its own Python environment (3.10 or newer), so nothing else on the PC changes:

```
pip install torch --index-url https://download.pytorch.org/whl/cu126
pip install -r engines/musetalk/requirements.txt
```

FFmpeg 5.1 or newer is needed; it is found the same way as for Lip Sync Studio. Run everything from the Lip Sync Studio folder.

## Using it

The easy way is `new_mouth.bat` in the Lip Sync Studio folder: a window that does all of this with clicks. It uses the Python in `.venv-musetalk`, or the one named in `LSS_MUSETALK_PY`, and the models in `models`, or the folder named in `LSS_MUSETALK_MODELS`. Below is the same by hand.

1. **Mark the face** in a small file, `marks.json`. The numbers are spots on the picture, counted from its top left corner:

```json
{"faces": [{"frame": 0, "left": 512, "right": 760, "nose": 300, "chin": 452}]}
```

   **Name the pictures with a relaxed mouth.** This matters most when the old mouth is sometimes wide open:

```json
{"faces": [ ... ], "relaxed": [12, 59, 97]}
```

   These are picture numbers in which the old mouth is closed or nearly closed (slightly open looked better than shut on one real shot) and nothing is in front of it. The model then takes the look of the lower face from them, not from the wide-open old mouth, and the beard comes from them too. Name one for every way the head is held; the runner picks the most alike and fades between them. With this, let the mouth area take in the whole old chin. If none is named, every picture is its own example, as before.

   **Name one or two pictures with a well open mouth**, so loud notes open properly:

```json
{"faces": [ ... ], "relaxed": [12, 59, 97], "open": [31, 84]}
```

   The model copies how far the mouth is open mostly from its example, not from the voice. With closed examples only, loud notes stay nearly shut; with an open one alone, the mouth hangs open in silence. With both, the runner moves between them as the voice swells and fades. Choose a natural singing "ah" with clean lips and teeth and nothing in front of it, held like the relaxed pictures, not the widest shout. Every shot with an open picture needs a relaxed one too. The marked mouth area must have room for the open mouth. `--opening 0.7` makes it open less. How open it asked for in every picture is in the record. It follows how strong the voice is where open vowels are strong; it does not read words.

   On a turned face, also say where the mouth is, so only that part changes: `"mouth": [540, 340, 690, 445]` (left, top, right, bottom of the part that may change, in picture spots). It must be below the nose line and inside the face square; if not, the message says the most it can be. Make it a little larger than the open mouth.

   **Protect what stands in front of the face.** `"protect": [[830, 430, 60], [820, 480, 960, 720]]`: a circle (x, y, radius) or a box (left, top, right, bottom), in picture spots. Nothing inside is ever changed, in any picture, with a soft edge of three spots around it. It is for something that stands still, such as a microphone on a stand. The mouth area may then reach past it.

   **Keep the old mouth where it already fits.** This model paints small openings. Where the voice is loud and the old mouth is naturally wide open, the old one is often better: `"keep": [[0, 7], [70, 78]]` (first and last picture of every stretch). Those pictures stay exactly as they were, with two mixed pictures on each side. With `"relaxed"` and `"open"` pictures named, the runner says which stretches are worth a look. It cannot read lips, so a person decides, and should begin and end a stretch where the old and the new mouth are about equally open.

   **When the old jaw hangs open below that area**, add a second, larger one to the same mark: `"jaw": [525, 330, 705, 490]`. It must contain the `mouth` area and may reach to the chin edge. The runner uses the small area while both mouths are closed and lets it grow while the old or the new mouth is open, so the old lip does not show and the beard is left alone the rest of the time. It needs `"relaxed"` and `"open"` pictures; it reads from them how far the old mouth is open. Give it to every mark of the shot. Keep it off a microphone: everything inside it may be repainted.

   `left` and `right` are the edges of the face at the cheeks. `nose` is the height of the nose ridge a little below the eyes, about a third of the way up from the tip. `chin` is the lowest point of the chin. Picture 0 must be marked. Add another mark where the head turns: between two marks the square and the mouth area move evenly from one to the other. Where a new shot begins, add `"cut": true` to its mark.

2. **Look first.** No model needed; it draws the marks on nine pictures:

```
python -m engines.musetalk "clip.mp4" "voice only.wav" "marks.json" "look 1" --look
```

   Green is the part that may change. It should cover the mouth and chin. The yellow line should cross the nose ridge.

3. **Make it:**

```
python -m engines.musetalk "clip.mp4" "voice only.wav" "marks.json" "try 1" --models "models" --song "same piece of the master.wav"
```

The clip, the voice and the song must be the same piece: same beginning, same length. Everything is first made in a folder with "(unfinished)" in its name; it gets its real name only when every check has passed. The new folder holds:

- `new mouth - lossless.mkv`: for the edit. Picture only.
- `new mouth - to watch.mp4`: for watching.
- `marked faces.png`: where the face was found.
- `record.json`: the SHA-256 of everything used and made, versions, picture times, time taken, graphics memory, and the check.

| Choice | What it does |
|---|---|
| `--area mouth` | Changes less of the lower face where a mark does not say. A `mouth` in the marks is better. |
| `--detail 0` | Turns off putting back the beard, brush strokes and grain. It is on by default. With it on, a larger mouth area (the whole chin) no longer costs the beard, so the old chin shape can be covered. |
| `--lead-in 2` | The voice file begins 2 seconds before the clip (and may end later). Use it when a clip begins in the middle of a note: the model then hears what came before. |
| `--jaw-room 0.12` | More room below the chin. It opened the mouth clearly more on a painting, and not on Hold On 2:56. Try it, do not count on it. Above 0.2 the chin gets longer. |
| `--opening 0.7` | How far loud notes may go toward the `"open"` pictures, 0 to 1. 1 is the normal value. |
| `--open-more 0.06` | Opens the painted mouth further on loud notes, 0 to 0.1; 0 is the normal value. 0.06 is about 10 to 13 spots on a face 170 to 220 spots from nose to chin. **It stretches the mouth.** Jason bans stretching pictures and allowed this one exception on December 29, 2026: "Yes, mouth only". Only the mouth the model has just painted is moved: the lower lip goes down, the upper lip stays, a mouth the model closed stays closed, and beard and brush strokes go back on afterwards, unbent. Keep a version without it beside it so he can compare. The amount for every picture is in the record. |
| `--teeth 0` | Turns off the shade on the lower teeth. The model often paints them as one bright strip on the lip. The shade makes that strip darker and warmer, as teeth inside a mouth are; nothing is moved. It tells teeth from lip by color, so it does nothing on a pale or grey lip. |
| `--strength 1.2` | An experiment, not recommended. At 1.5 and 2 lips turned white and black holes appeared in the mouth, so it stops at 1.3. |
| `--fit` | Allows a voice or song of another length. The record says what was left out or added. |
| `--shift-ms 20` | The mouth comes earlier by that much; minus for later. |
| `--batch 1` | Uses the least memory. |
| `--full-precision` | Slower and needs about twice the memory. For damaged (black) results. |
| `--lowest-match 0.5` | Accepts a less certain face. Look at `marked faces.png` afterward. |

## What it guarantees

- Every picture of the clip is kept, at the same rate, in order. Nothing is played backward, repeated or stretched to fill time.
- Each picture hears the same piece of sound as in MuseTalk's training, at 23.976, 24, 25, 29.97, 30 and more. The original script is 40 ms off at 24 and drifts at 23.976 and 29.97.
- Outside the green area no spot changes at all. The finished file is read back and compared with the original, picture by picture.
- The time of every single picture is checked, not only the average. An uneven clip is refused; it is never retimed quietly.
- A lost face, a missing model file, a silent voice, a voice of another length, a dropped picture or a result without any new mouth stops the run with a plain message. A folder with its normal name is always complete, and nothing is ever overwritten.
- The same input gives the same picture file on the same machine.

## What it cannot do

- The model paints the face at 256 x 256. In a close-up the mouth can look softer than the rest.
- The square follows moves and size, not a tilt. Mark again where the head turns or tilts.
- A hand or microphone in front of the mouth will be painted over.
- One face for each run.

## Tests

```
python -m unittest engines.musetalk.tests.test_runner
```

71 tests. The five with tiny models are left out when PyTorch is not installed.

The model steps in `model.py` follow MuseTalk 1.5, MIT License, Copyright (c) 2024 Tencent Music Entertainment Group.
