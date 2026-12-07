"""Text embeddings, local on the CPU.

The model is shared with the machine knowledge base: same name, same cache
directory. Only the index is new per project.
"""
from __future__ import annotations

import gc
import threading

from fastembed import TextEmbedding
from fastembed.common.model_description import ModelSource, PoolingType

_registered: set[str] = set()


class Embedder:
    def __init__(self, cfg: dict):
        self.cfg = cfg
        self._model: TextEmbedding | None = None
        self._lock = threading.Lock()

    def _ensure(self) -> TextEmbedding:
        if self._model is not None:
            return self._model
        key = self.cfg["model"]
        if key not in _registered:
            try:
                TextEmbedding.add_custom_model(
                    model=key,
                    pooling=PoolingType.MEAN,
                    normalization=True,
                    sources=ModelSource(hf=key),
                    dim=int(self.cfg["dim"]),
                    model_file=self.cfg.get("model_file", "onnx/model.onnx"),
                )
            except Exception:
                pass
            _registered.add(key)
        self._model = TextEmbedding(
            model_name=key,
            cache_dir=str(self.cfg["model_cache"]),
        )
        return self._model

    def passages(self, texts: list[str]) -> list[list[float]]:
        with self._lock:
            model = self._ensure()
            prefix = self.cfg.get("prefix_passage", "")
            return [list(vector) for vector in model.embed([prefix + t for t in texts], batch_size=8)]

    def query(self, text: str) -> list[float]:
        with self._lock:
            model = self._ensure()
            prefix = self.cfg.get("prefix_query", "")
            return list(next(iter(model.embed([prefix + text]))))

    def release(self) -> bool:
        with self._lock:
            if self._model is None:
                return False
            self._model = None
            gc.collect()
            try:
                import ctypes

                ctypes.CDLL("libc.so.6").malloc_trim(0)
            except Exception:
                pass
            return True
