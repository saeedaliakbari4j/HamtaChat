from __future__ import annotations

import hashlib
import re
from collections.abc import Iterable

import numpy as np

EMBEDDING_DIM = 384


def tokenize_bilingual(text: str) -> list[str]:
    """Unicode tokenizer supporting Persian, Arabic, and English alphanumeric tokens."""
    normalized = (
        text.lower()
        .replace("\u200c", " ")
        .replace("ي", "ی")
        .replace("ك", "ک")
    )
    return re.findall(r"[\w\u0600-\u06FF]+", normalized)


def local_offline_embed(text: str, dim: int = EMBEDDING_DIM) -> list[float]:
    """Deterministic 100% offline signed feature-hashing embedding (words + char 3-grams)."""
    vec = np.zeros(dim, dtype=np.float32)
    tokens = tokenize_bilingual(text)
    if not tokens:
        return vec.tolist()

    for tok in tokens:
        digest = hashlib.blake2b(tok.encode("utf-8"), digest_size=8).digest()
        h = int.from_bytes(digest, "little")
        bucket = h % dim
        sign = 1.0 if ((h >> 16) & 1) == 0 else -1.0
        vec[bucket] += sign * 1.5

        if len(tok) >= 3:
            for i in range(len(tok) - 2):
                gram = tok[i : i + 3]
                gd = hashlib.blake2b(gram.encode("utf-8"), digest_size=8).digest()
                gh = int.from_bytes(gd, "little")
                vec[gh % dim] += (1.0 if ((gh >> 8) & 1) == 0 else -1.0) * 0.5

    norm = float(np.linalg.norm(vec))
    if norm > 0:
        vec /= norm
    return vec.astype(np.float32).tolist()


def batch_local_embed(texts: Iterable[str], dim: int = EMBEDDING_DIM) -> list[list[float]]:
    return [local_offline_embed(t, dim=dim) for t in texts]
