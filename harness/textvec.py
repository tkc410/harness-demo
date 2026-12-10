"""Pure-Python text vectors for the precedent kNN: hashed bag of words + cosine.
No numpy, no vector DB. Deterministic across runs (uses a stable hash, not hash())."""
from __future__ import annotations

import math
import re
import zlib

DIM = 512
_WORD = re.compile(r"[a-z0-9][a-z0-9\-]+")
_STOP = {"the", "and", "for", "with", "this", "that", "from", "are", "was", "has", "item",
         "listing", "sale", "condition", "good", "great", "very", "includes", "ships", "only"}


def tokens(text: str) -> list[str]:
    return [w for w in _WORD.findall(text.lower()) if w not in _STOP]


def embed(text: str) -> list[float]:
    v = [0.0] * DIM
    for w in tokens(text):
        h = zlib.crc32(w.encode())
        v[h % DIM] += 1.0 if (h >> 16) & 1 else -1.0
    n = math.sqrt(sum(x * x for x in v)) or 1.0
    return [x / n for x in v]


def cosine(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b))
