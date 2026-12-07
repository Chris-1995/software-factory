"""Per-project knowledge base.

Markdown lives in `<repo>/.factory/knowledge/` and is committed. The vector index
lives next to it in `.index/` and is ignored by git; a fresh clone rebuilds it on
first use.
"""
from __future__ import annotations

import sqlite3
import threading
import time
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from .embedder import Embedder

STUB = """# Project knowledge

What this project decided, how it is built and tested, and what bit us before.
Keep it short. One fact per heading, with the date when it was learned.
"""


def _chunks(text: str, max_chars: int, overlap: int) -> list[tuple[int, int, str]]:
    lines = text.splitlines()
    out: list[tuple[int, int, str]] = []
    current: list[str] = []
    size = 0
    start = 1
    for number, line in enumerate(lines, 1):
        if size + len(line) + 1 > max_chars and current:
            out.append((start, number - 1, "\n".join(current)))
            back: list[str] = []
            back_size = 0
            for previous in reversed(current):
                if back_size + len(previous) + 1 > overlap:
                    break
                back.insert(0, previous)
                back_size += len(previous) + 1
            current = back
            size = back_size
            start = number - len(back)
        current.append(line)
        size += len(line) + 1
    if current:
        out.append((start, len(lines), "\n".join(current)))
    return [item for item in out if item[2].strip()]


@dataclass
class Hit:
    path: str
    start_line: int
    end_line: int
    text: str
    score: float


class KnowledgeBase:
    def __init__(self, checkout: Path, cfg: dict, embedder: Embedder | None = None):
        self.checkout = Path(checkout)
        self.cfg = cfg
        self.root = self.checkout / ".factory" / "knowledge"
        self.index_dir = self.root / ".index"
        self.db_path = self.index_dir / "kb.sqlite"
        self.embedder = embedder or Embedder(cfg)
        self._lock = threading.Lock()
        self._connection: sqlite3.Connection | None = None
        self._last_sync = 0.0

    def ensure_layout(self) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        self.index_dir.mkdir(parents=True, exist_ok=True)
        ignore = self.root / ".gitignore"
        if not ignore.exists():
            ignore.write_text(".index/\n", encoding="utf-8")
        readme = self.root / "README.md"
        if not readme.exists():
            readme.write_text(STUB, encoding="utf-8")

    def _conn(self) -> sqlite3.Connection:
        if self._connection is None:
            self.index_dir.mkdir(parents=True, exist_ok=True)
            conn = sqlite3.connect(self.db_path, check_same_thread=False)
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS chunks (
                    id INTEGER PRIMARY KEY,
                    path TEXT NOT NULL,
                    start_line INTEGER NOT NULL,
                    end_line INTEGER NOT NULL,
                    text TEXT NOT NULL,
                    vector BLOB NOT NULL
                );
                CREATE TABLE IF NOT EXISTS files (
                    path TEXT PRIMARY KEY,
                    mtime REAL NOT NULL,
                    size INTEGER NOT NULL
                );
                """
            )
            self._connection = conn
        return self._connection

    def _files(self) -> list[Path]:
        if not self.root.exists():
            return []
        return sorted(self.root.rglob("*.md"))

    def _stale(self) -> bool:
        conn = self._conn()
        known = {row[0]: (row[1], row[2]) for row in conn.execute("SELECT path, mtime, size FROM files")}
        current = {}
        for path in self._files():
            rel = str(path.relative_to(self.root))
            stat = path.stat()
            current[rel] = (stat.st_mtime, stat.st_size)
        return current != known

    def sync(self, force: bool = False) -> dict:
        self.ensure_layout()
        with self._lock:
            conn = self._conn()
            if not force and not self._stale():
                return {"changed": False, "files": len(self._files())}
            files = self._files()
            conn.execute("DELETE FROM chunks")
            conn.execute("DELETE FROM files")
            total = 0
            for path in files:
                rel = str(path.relative_to(self.root))
                text = path.read_text(encoding="utf-8", errors="replace")
                pieces = _chunks(
                    text,
                    int(self.cfg.get("max_chars", 1200)),
                    int(self.cfg.get("overlap_chars", 150)),
                )
                if not pieces:
                    continue
                vectors = self.embedder.passages([piece[2] for piece in pieces])
                for (start, end, body), vector in zip(pieces, vectors):
                    conn.execute(
                        "INSERT INTO chunks (path, start_line, end_line, text, vector) "
                        "VALUES (?, ?, ?, ?, ?)",
                        (rel, start, end, body, np.asarray(vector, dtype=np.float32).tobytes()),
                    )
                    total += 1
                stat = path.stat()
                conn.execute(
                    "INSERT INTO files (path, mtime, size) VALUES (?, ?, ?)",
                    (rel, stat.st_mtime, stat.st_size),
                )
            conn.commit()
            self._last_sync = time.time()
            return {"changed": True, "files": len(files), "chunks": total}

    def search(self, query: str, limit: int = 5) -> list[Hit]:
        self.ensure_layout()
        if time.time() - self._last_sync > 60 and self._stale():
            self.sync()
        with self._lock:
            conn = self._conn()
            rows = conn.execute("SELECT path, start_line, end_line, text, vector FROM chunks").fetchall()
        if not rows:
            return []
        query_vector = np.asarray(self.embedder.query(query), dtype=np.float32)
        scored: list[Hit] = []
        for path, start, end, text, blob in rows:
            vector = np.frombuffer(blob, dtype=np.float32)
            score = float(np.dot(vector, query_vector))
            scored.append(Hit(path=path, start_line=start, end_line=end, text=text, score=score))
        scored.sort(key=lambda hit: hit.score, reverse=True)
        limit = max(1, min(int(limit), 20))
        return scored[:limit]

    def read(self, path: str, max_chars: int = 20000) -> dict:
        target = (self.root / path).resolve()
        if not str(target).startswith(str(self.root.resolve())):
            return {"error": "path is outside the knowledge base"}
        if not target.is_file():
            return {"error": "file not found"}
        text = target.read_text(encoding="utf-8", errors="replace")
        if len(text) > max_chars:
            text = text[:max_chars] + "\n… (truncated)"
        return {"path": str(target.relative_to(self.root)), "content": text}

    def status(self) -> dict:
        self.ensure_layout()
        conn = self._conn()
        files = conn.execute("SELECT COUNT(*) FROM files").fetchone()[0]
        chunks = conn.execute("SELECT COUNT(*) FROM chunks").fetchone()[0]
        return {
            "project": self.checkout.name,
            "root": str(self.root),
            "files": files,
            "chunks": chunks,
            "index": str(self.db_path),
        }
