"""Image loading for fine-tuning, shared by finetune_torch.py and finetune_tf.py.

Images are read from `path_column`, relative to `image_root` when relative,
converted to RGB, resized to `image_size`, and scaled to 0..1. Augmentation
(training only): random horizontal flip and a random crop of 90 to 100 percent
of the image, resized back. Normalization with ImageNet statistics is applied by
each framework's model code, because pretrained weights expect it.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np

IMAGENET_MEAN = np.array([0.485, 0.456, 0.406], dtype="float32")
IMAGENET_STD = np.array([0.229, 0.224, 0.225], dtype="float32")


def resolve(path: str, root: str | None) -> Path:
    p = Path(path)
    return p if p.is_absolute() or not root else Path(root) / p


def load(path: str, size: int, root: str | None = None, augment: bool = False, rng: np.random.Generator | None = None) -> np.ndarray:
    from PIL import Image
    img = Image.open(resolve(path, root)).convert("RGB")
    if augment:
        rng = rng or np.random.default_rng()
        w, h = img.size
        s = rng.uniform(0.9, 1.0)
        cw, ch = max(1, int(w * s)), max(1, int(h * s))
        x0, y0 = int(rng.integers(0, w - cw + 1)), int(rng.integers(0, h - ch + 1))
        img = img.crop((x0, y0, x0 + cw, y0 + ch))
        if rng.random() < 0.5:
            img = img.transpose(Image.FLIP_LEFT_RIGHT)
    img = img.resize((size, size))
    return np.asarray(img, dtype="float32") / 255.0


def batch(paths, size, root=None, augment=False, rng=None) -> np.ndarray:
    return np.stack([load(p, size, root, augment, rng) for p in paths])


def normalize(x: np.ndarray) -> np.ndarray:
    return (x - IMAGENET_MEAN) / IMAGENET_STD


class TorchImages:
    """A torch Dataset of (CHW float tensor, label index)."""

    def __init__(self, paths, labels, size, root=None, augment=False, seed=0):
        self.paths, self.labels, self.size, self.root, self.augment = list(paths), labels, size, root, augment
        self.rng = np.random.default_rng(seed)

    def __len__(self):
        return len(self.paths)

    def __getitem__(self, i):
        import torch
        x = normalize(load(self.paths[i], self.size, self.root, self.augment, self.rng)).transpose(2, 0, 1)
        y = -1 if self.labels is None else int(self.labels[i])
        return torch.from_numpy(np.ascontiguousarray(x)), y
