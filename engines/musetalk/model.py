"""The three model parts, loaded straight from their own files.

The steps follow MuseTalk 1.5 (MIT License, Copyright (c) 2024 Tencent Music Entertainment Group), commit
69963839c0cdb66f63a6530c98a329dc3015138b, with one change: the picture part gives its most likely value instead of
a random one near it, as in their training. The same input therefore gives the same mouth every time.
"""
from __future__ import annotations

import gc
import json
import hashlib
import math
from pathlib import Path

import cv2
import numpy as np

from . import RunnerError
from .face import SIDE
from .sound import RATE

FILES = {
    "main": ("musetalkV15/unet.pth", "musetalkV15/musetalk.json"),
    "picture": ("sd-vae/config.json",),
    "sound": ("whisper/config.json", "whisper/preprocessor_config.json"),
}
WEIGHTS = {"sd-vae": ("diffusion_pytorch_model.safetensors", "diffusion_pytorch_model.bin"),
           "whisper": ("model.safetensors", "pytorch_model.bin")}


BEFORE = 10      # seconds heard before every piece of the voice


def needed_files(folder: Path) -> list[Path]:
    """Every model file that will be used. Stops with a plain list if one is missing."""
    folder = Path(folder)
    found = [folder / f for group in FILES.values() for f in group]
    missing = [str(p.relative_to(folder)) for p in found if not p.is_file()]
    for part, names in WEIGHTS.items():
        hit = next((folder / part / n for n in names if (folder / part / n).is_file()), None)
        if hit:
            found.append(hit)
        else:
            missing.append(f"{part}/{names[0]} (or {names[1]})")
    if missing:
        raise RunnerError(f"These model files are missing from {folder}: " + ", ".join(missing))
    return found


class Engine:
    def __init__(self, folder: Path, device: str | None = None, half: bool | None = None):
        import torch
        from diffusers import AutoencoderKL, UNet2DConditionModel
        from transformers import WhisperFeatureExtractor, WhisperModel
        folder = Path(folder)
        needed_files(folder)
        self.torch = torch
        self.device = device or ("cuda" if torch.cuda.is_available() else "cpu")
        half = (self.device != "cpu") if half is None else half
        self.kind = torch.float16 if half else torch.float32
        config = json.loads((folder / "musetalkV15/musetalk.json").read_text(encoding="utf-8"))
        # weights_only: the file may hold numbers, never program code. The empty model keeps the big file from being in
        # memory twice. On a card each piece goes straight there: on Windows mmap sets the whole 3.4 GB aside as well.
        with torch.device("meta"):
            self.unet = UNet2DConditionModel(**{k: v for k, v in config.items() if not k.startswith("_")})
        self.unet.load_state_dict(torch.load(folder / "musetalkV15/unet.pth", map_location=self.device, weights_only=True,
                                             mmap=self.device == "cpu"),
                                  assign=True)
        self.vae = AutoencoderKL.from_pretrained(folder / "sd-vae", local_files_only=True)
        self.ears = WhisperModel.from_pretrained(folder / "whisper", local_files_only=True)
        self.features = WhisperFeatureExtractor.from_pretrained(folder / "whisper", local_files_only=True)
        for part in (self.unet, self.vae, self.ears):
            part.to(self.device, self.kind).eval().requires_grad_(False)
        if self.device.startswith("cuda"):
            torch.cuda.empty_cache()
        size = self.unet.config.cross_attention_dim
        length = 10 * (self.ears.config.encoder_layers + 1)
        place = torch.arange(length).float()[:, None] * torch.exp(torch.arange(0, size, 2).float() * (-math.log(10000.0) / size))
        self.order = torch.zeros(length, size)
        self.order[:, 0::2], self.order[:, 1::2] = torch.sin(place), torch.cos(place)
        self.known: dict = {}
        self.order = self.order.to(self.device, self.kind)

    def hear(self, voice: np.ndarray) -> np.ndarray:
        """steps x layers x size, 50 steps a second, cut to the voice's real length.

        The first seconds of whatever it listens to come out wrong: with nothing before a clip the mouth opened about a
        third less in the first pictures (tested on a painting). So ten seconds go in front of every piece and are thrown
        away again: silence before the voice begins, and the voice itself where a long one is heard in several pieces."""
        torch, parts = self.torch, []
        ready = np.concatenate([np.zeros(BEFORE * RATE, np.float32), voice])
        with torch.no_grad():
            for a in range(0, len(voice), (30 - BEFORE) * RATE):
                mel = self.features(ready[a:a + 30 * RATE], sampling_rate=RATE, return_tensors="pt").input_features
                out = self.ears.encoder(mel.to(self.device, self.kind), output_hidden_states=True).hidden_states
                parts.append(torch.stack(out, dim=2)[0, BEFORE * 50:].float().cpu().numpy())
        return np.concatenate(parts)[:(len(voice) * 50 + RATE - 1) // RATE]

    def _see(self, faces: list[np.ndarray], half_hidden: bool):
        torch = self.torch
        x = torch.from_numpy(np.stack(faces)).permute(0, 3, 1, 2).to(self.device, self.kind) / 127.5 - 1
        if half_hidden:
            x[:, :, SIDE // 2:] = -1
        return self.vae.encode(x).latent_dist.mode() * self.vae.config.scaling_factor

    def _look(self, faces, examples):
        if not examples or not any(examples):
            return self._see(faces, False)
        out = []
        for face, some in zip(faces, examples):
            if not some:
                out.append(self._see([face], False))
                continue
            mixed = []
            for _, example, share in some:
                name = hashlib.sha256(example.tobytes()).digest()       # the picture itself, not its number: another clip has a picture 12 too
                if name not in self.known:
                    if len(self.known) > 100:
                        self.known.clear()
                    self.known[name] = self._see([example], False)
                mixed.append(self.known[name] * share)
            out.append(sum(mixed))
        return self.torch.cat(out)

    def mouths(self, faces: list[np.ndarray], heard: np.ndarray, silence: np.ndarray | None = None,
               strength: float = 1.0, examples: list | None = None) -> list[np.ndarray]:
        """faces: 256 x 256 pictures. heard: one row of sound for each. Gives the repainted 256 x 256 pictures.

        examples: for each picture a list of (name, 256 x 256 face, share). The model takes the look of the lower face
        from them instead of from the picture itself, whose old mouth may be wide open.

        With a strength above 1 every picture is also made for silence, and the difference the voice makes is
        enlarged by that much before the picture is painted. This is an experiment, not part of MuseTalk."""
        torch = self.torch
        with torch.no_grad():
            seen = torch.cat([self._see(faces, True), self._look(faces, examples)], dim=1)
            voice = torch.from_numpy(heard).to(self.device, self.kind) + self.order
            zero = torch.tensor([0], device=self.device)
            latent = self.unet(seen, zero, encoder_hidden_states=voice).sample
            if strength != 1.0:
                calm = (torch.from_numpy(silence).to(self.device, self.kind) + self.order).expand_as(voice)
                quiet = self.unet(seen, zero, encoder_hidden_states=calm).sample
                latent = quiet + (latent - quiet) * strength
            made = self.vae.decode(latent / self.vae.config.scaling_factor).sample.float()
        if not bool(torch.isfinite(made).all()):
            raise RunnerError("The model gave damaged pictures (not a number). Run again with --full-precision.")
        made = ((made / 2 + 0.5).clamp(0, 1) * 255).round().byte().permute(0, 2, 3, 1).cpu().numpy()
        return list(made)

    def rest(self) -> None:
        """Lets go of the model. Making the video files after it needs that room."""
        self.unet = self.vae = self.ears = None
        gc.collect()
        if self.device.startswith("cuda"):
            self.torch.cuda.empty_cache()

    def memory(self) -> int | None:
        return int(self.torch.cuda.max_memory_allocated()) if self.device.startswith("cuda") else None

    def about(self) -> dict:
        import diffusers
        import transformers
        card = self.torch.cuda.get_device_name(0) if self.device.startswith("cuda") else "none"
        return {"torch": self.torch.__version__, "diffusers": diffusers.__version__, "transformers": transformers.__version__,
                "device": self.device, "card": card, "numbers": str(self.kind).replace("torch.", "")}


def to_side(face: np.ndarray) -> np.ndarray:
    return cv2.resize(face, (SIDE, SIDE), interpolation=cv2.INTER_LANCZOS4)


def from_side(face: np.ndarray, width: int, height: int) -> np.ndarray:
    small = width * height < SIDE * SIDE
    return cv2.resize(face, (width, height), interpolation=cv2.INTER_AREA if small else cv2.INTER_CUBIC)
