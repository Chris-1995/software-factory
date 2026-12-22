"""Text embeddings, local on the CPU or from the shared embedding service.

The model is shared with the machine knowledge base: same name, same cache
directory. Only the index is new per project. Normally the shared service in
the knowledge base (wdb/embed_service.py) holds the model once for every
session; embedding here locally is only the fallback when that service is not
reachable.
"""
from __future__ import annotations

import gc
import json
import os
import socket
import threading
from pathlib import Path

_registered: set[str] = set()


def default_socket_path(cfg: dict) -> str:
    explicit = cfg.get("embed_socket") or os.environ.get("WDB_EMBED_SOCKET")
    if explicit:
        return str(explicit)
    runtime = os.environ.get("XDG_RUNTIME_DIR")
    if runtime:
        return str(Path(runtime) / "wdb-embedder.sock")
    return "/run/user/1000/wdb-embedder.sock"


def request_vectors(socket_path: str, prefix: str, texts: list[str], timeout: float) -> list[list[float]]:
    if not texts:
        return []
    payload = json.dumps(
        {"prefix": prefix, "texts": texts}, ensure_ascii=False, separators=(",", ":")
    ).encode("utf-8") + b"\n"
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
        sock.settimeout(timeout)
        sock.connect(socket_path)
        sock.sendall(payload)
        chunks: list[bytes] = []
        while True:
            data = sock.recv(65536)
            if not data:
                break
            chunks.append(data)
            if b"\n" in data:
                break
    line = b"".join(chunks).split(b"\n", 1)[0]
    if not line:
        raise ValueError("embedding service returned no answer")
    answer = json.loads(line.decode("utf-8"))
    if "error" in answer:
        raise ValueError(str(answer["error"]))
    vectors = answer.get("vectors")
    if not isinstance(vectors, list):
        raise ValueError("embedding service returned no vectors")
    return [[float(value) for value in vector] for vector in vectors]


class Embedder:
    def __init__(self, cfg: dict):
        self.cfg = cfg
        self._model: TextEmbedding | None = None
        self._lock = threading.Lock()

    def _ensure(self):
        if self._model is not None:
            return self._model
        # Erst hier importieren: im Normalfall antwortet der gemeinsame Dienst,
        # fastembed/ONNX kostet nur unnoetig Startzeit.
        from fastembed import TextEmbedding
        from fastembed.common.model_description import ModelSource, PoolingType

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

    def _remote(self, prefix: str, texts: list[str], timeout: float) -> list[list[float]] | None:
        try:
            return request_vectors(
                default_socket_path(self.cfg),
                prefix,
                texts,
                timeout,
            )
        except (OSError, ValueError):
            return None

    def passages(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        prefix = self.cfg.get("prefix_passage", "")
        batch_size = max(1, int(self.cfg.get("embed_batch_size", 8) or 8))
        timeout = float(self.cfg.get("embed_passages_timeout_seconds", 300))
        result: list[list[float]] = []
        for start in range(0, len(texts), batch_size):
            batch = texts[start:start + batch_size]
            remote = self._remote(prefix, batch, timeout)
            if remote is None:
                with self._lock:
                    model = self._ensure()
                    rest = texts[start:]
                    return result + [
                        list(vector) for vector in model.embed([prefix + t for t in rest], batch_size=8)
                    ]
            result.extend(remote)
        return result

    def query(self, text: str) -> list[float]:
        prefix = self.cfg.get("prefix_query", "")
        timeout = float(self.cfg.get("embed_query_timeout_seconds", 20))
        remote = self._remote(prefix, [text], timeout)
        if remote is not None:
            return remote[0]
        with self._lock:
            model = self._ensure()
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
