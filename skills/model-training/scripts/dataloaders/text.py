"""Text helpers for fine-tuning: length statistics and a torch Dataset with truncation.

The truncation length (`max_length`) is a modeling choice: report the token
length distribution (length_stats) and say what share of texts is cut, in the
experiment record and the report (SPEC 11).
"""
from __future__ import annotations

import numpy as np


def length_stats(texts, tokenizer=None) -> dict:
    """Length percentiles in words, and in tokens when a tokenizer is given."""
    texts = ["" if t is None else str(t) for t in texts]
    words = np.array([len(t.split()) for t in texts])
    out = {"words": {f"p{q}": float(np.percentile(words, q)) for q in (50, 90, 95, 99)} | {"max": int(words.max(initial=0))}}
    if tokenizer is not None:
        toks = np.array([len(tokenizer(t, add_special_tokens=True)["input_ids"]) for t in texts[:5000]])
        out["tokens"] = {f"p{q}": float(np.percentile(toks, q)) for q in (50, 90, 95, 99)} | {"max": int(toks.max(initial=0))}
    return out


def share_truncated(texts, tokenizer, max_length: int) -> float:
    lens = [len(tokenizer(str(t), add_special_tokens=True)["input_ids"]) for t in list(texts)[:5000]]
    return float(np.mean([n > max_length for n in lens])) if lens else 0.0


class TorchTexts:
    """A torch Dataset of tokenized texts, truncated and padded to max_length."""

    def __init__(self, texts, labels, tokenizer, max_length):
        self.enc = tokenizer([str(t) for t in texts], truncation=True, padding="max_length", max_length=max_length, return_tensors="pt")
        self.labels = labels

    def __len__(self):
        return self.enc["input_ids"].shape[0]

    def __getitem__(self, i):
        item = {k: v[i] for k, v in self.enc.items()}
        y = -1 if self.labels is None else int(self.labels[i])
        return item, y
