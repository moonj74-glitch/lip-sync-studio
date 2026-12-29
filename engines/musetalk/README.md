# MuseTalk runner (0.1.0, test version)

Gives a singing face in a finished video clip a new mouth that follows the voice. For comparing with the paid lip-sync services. It is separate from the drawn-mouth route in `lipsync` and changes nothing there.

**State, 2026-12-29:** tested with drawn faces, made-up sound and tiny untrained models. The real model has not been run with it. How good the mouths look: DO NOT KNOW.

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

1. **Mark the face** in a small file, `marks.json`. The numbers are spots on the picture, counted from its top left corner:

```json
{"faces": [{"frame": 0, "left": 512, "right": 760, "nose": 300, "chin": 452}]}
```

   `left` and `right` are the edges of the face at the cheeks. `nose` is the height of the nose ridge a little below the eyes, about a third of the way up from the tip. `chin` is the lowest point of the chin. Picture 0 must be marked. Add another mark where the head turns or the shot changes.

2. **Look first.** No model needed; it draws the marks on nine pictures:

```
python -m engines.musetalk "clip.mp4" "voice only.wav" "marks.json" "look 1" --look
```

   Green is the part that may change. It should cover the mouth and chin. The yellow line should cross the nose ridge.

3. **Make it:**

```
python -m engines.musetalk "clip.mp4" "voice only.wav" "marks.json" "try 1" --models "models" --song "same piece of the master.wav"
```

The clip and the voice must begin at the same moment. The new folder holds:

- `new mouth - lossless.mkv`: for the edit. Picture only.
- `new mouth - to watch.mp4`: for watching.
- `marked faces.png`: where the face was found.
- `record.json`: every file's SHA-256, versions, time taken, graphics memory, and the check.

| Choice | What it does |
|---|---|
| `--area mouth` | Changes less of the lower face. Try it if the chin or beard looks wrong. |
| `--shift-ms 20` | The mouth comes earlier by that much; minus for later. |
| `--batch 1` | Uses the least memory. |
| `--full-precision` | Slower and needs about twice the memory. For damaged (black) results. |
| `--lowest-match 0.5` | Accepts a less certain face. Look at `marked faces.png` afterward. |

## What it guarantees

- Every picture of the clip is kept, at the same rate, in order. Nothing is played backward, repeated or stretched to fill time.
- Each picture hears the same piece of sound as in MuseTalk's training, at 23.976, 24, 25, 29.97, 30 and more. The original script is 40 ms off at 24 and drifts at 23.976 and 29.97.
- Outside the green area no spot changes at all. The finished file is read back and compared with the original, picture by picture.
- A lost face, a missing model file, a silent voice or a dropped picture stops the run with a plain message. A file with its normal name is always complete, and nothing is ever overwritten.
- The same input gives the same picture file on the same machine.

## What it cannot do

- The model paints the face at 256 x 256. In a close-up the mouth can look softer than the rest.
- The box follows moves and size, not a tilted or turning head. Mark again where that happens.
- A hand or microphone in front of the mouth will be painted over.
- One face for each run.

## Tests

```
python -m unittest engines.musetalk.tests.test_runner
```

24 tests. The three with tiny models are left out when PyTorch is not installed.

The model steps in `model.py` follow MuseTalk 1.5, MIT License, Copyright (c) 2024 Tencent Music Entertainment Group.
