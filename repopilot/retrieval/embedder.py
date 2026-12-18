"""句向量编码器（sentence-transformers，按模型名缓存）。"""
from __future__ import annotations

import os
import threading

import numpy as np

from .. import config

_model_cache: dict[str, object] = {}
_lock = threading.Lock()


def _get_model(name: str):
    with _lock:
        if name not in _model_cache:
            from sentence_transformers import SentenceTransformer
            model = SentenceTransformer(name, cache_folder=str(config.HF_CACHE_DIR))
            _model_cache[name] = model
        return _model_cache[name]


class Embedder:
    def __init__(self, model_name: str | None = None):
        self.model_name = model_name or config.embed_model_name()
        low = self.model_name.lower()
        self._is_e5 = "e5" in low
        self._query_prefix = "query: " if self._is_e5 else ""
        self._passage_prefix = "passage: " if self._is_e5 else ""

    def encode_passages(self, texts: list[str], batch_size: int = 32) -> np.ndarray:
        if not texts:
            return np.zeros((0, 0), dtype="float32")
        model = _get_model(self.model_name)
        prefixed = [self._passage_prefix + t for t in texts]
        vecs = model.encode(
            prefixed,
            normalize_embeddings=True,
            batch_size=batch_size,
            show_progress_bar=False,
        )
        return np.asarray(vecs, dtype="float32")

    def encode_query(self, text: str) -> np.ndarray:
        model = _get_model(self.model_name)
        vec = model.encode(
            [self._query_prefix + text],
            normalize_embeddings=True,
            show_progress_bar=False,
        )
        return np.asarray(vec[0], dtype="float32")
