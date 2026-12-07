"""MCP server for project knowledge bases.

One process serves every registered project. Every tool takes the project name,
so the server can stay in the opencode config and be available in any session.
"""
from __future__ import annotations

import json
import os
import threading
import time
import traceback
from pathlib import Path

from mcp.server.mcpserver import MCPServer

from .. import config
from . import registry
from .embedder import Embedder
from .index import KnowledgeBase

INSTRUCTIONS = """\
Knowledge bases of the projects this factory works on. One project per target
repository, stored in `.factory/knowledge/` inside that repository.

Pass the project name to every tool. Search before you claim how a project is
built, tested or decided. The hit carries a file and line range; read the file
when the snippet is not enough.
"""

server = MCPServer(
    name="software-factory-knowledge",
    title="Project knowledge",
    instructions=INSTRUCTIONS,
)

_cfg = config.load()
_embedder = Embedder(_cfg.get("knowledge", default={}) or {})
_bases: dict[str, KnowledgeBase] = {}
_lock = threading.Lock()
_last_use = time.time()
_IDLE_SECONDS = int(os.environ.get("FACTORY_KB_IDLE_SECONDS", "900"))


def _base(project: str) -> KnowledgeBase:
    with _lock:
        if project in _bases:
            return _bases[project]
        checkout = registry.resolve(project)
        if checkout is None:
            raise LookupError(
                f"unknown project {project!r}; registered: "
                f"{sorted(registry.load()['projects'])}"
            )
        base = KnowledgeBase(checkout, _cfg.get("knowledge", default={}) or {}, _embedder)
        base.ensure_layout()
        _bases[project] = base
        return base


def _touch() -> None:
    global _last_use
    _last_use = time.time()


@server.tool(
    name="kb_search",
    description=(
        "Search a project's knowledge base. Returns the best matching passages "
        "with file and line range. Use it before claiming how a project is built, "
        "tested, or why something is the way it is."
    ),
)
def kb_search(project: str, query: str, limit: int = 5) -> str:
    """Find passages in one project's knowledge base."""
    try:
        base = _base(project)
        hits = base.search(query, limit=limit)
        payload = {
            "project": project,
            "hits": [
                {
                    "path": hit.path,
                    "start_line": hit.start_line,
                    "end_line": hit.end_line,
                    "score": round(hit.score, 4),
                    "text": hit.text,
                }
                for hit in hits
            ],
        }
        if not hits:
            payload["hint"] = "Nothing found. Try other words or call kb_ingest."
        _touch()
        return json.dumps(payload, ensure_ascii=False, indent=1)
    except Exception:
        return json.dumps(
            {"error": traceback.format_exc(limit=2)}, ensure_ascii=False, indent=1
        )


@server.tool(
    name="kb_read",
    description="Read a file from a project knowledge base, by the path kb_search returned.",
)
def kb_read(project: str, path: str, max_chars: int = 20000) -> str:
    """Read one knowledge file."""
    try:
        base = _base(project)
        _touch()
        return json.dumps(base.read(path, max_chars=max_chars), ensure_ascii=False, indent=1)
    except Exception:
        return json.dumps(
            {"error": traceback.format_exc(limit=2)}, ensure_ascii=False, indent=1
        )


@server.tool(
    name="kb_ingest",
    description="Rebuild a project's index from its Markdown files.",
)
def kb_ingest(project: str, force: bool = False) -> str:
    """Re-index one project."""
    try:
        result = _base(project).sync(force=force)
        _touch()
        return json.dumps(result, ensure_ascii=False, indent=1)
    except Exception:
        return json.dumps(
            {"error": traceback.format_exc(limit=2)}, ensure_ascii=False, indent=1
        )


@server.tool(
    name="kb_status",
    description="Show which projects are registered and how large their knowledge base is.",
)
def kb_status(project: str | None = None) -> str:
    """Report the registered projects and index sizes."""
    try:
        data = registry.load()["projects"]
        if project:
            data = {project: data[project]} if project in data else {}
        out = {}
        for name, entry in data.items():
            base = _base(name)
            out[name] = {**base.status(), "repo": entry.get("repo")}
        _touch()
        return json.dumps(out, ensure_ascii=False, indent=1)
    except Exception:
        return json.dumps(
            {"error": traceback.format_exc(limit=2)}, ensure_ascii=False, indent=1
        )


def _idle_watch() -> None:
    """Give the embedding model back when the server sits idle."""
    while True:
        time.sleep(30)
        if time.time() - _last_use < _IDLE_SECONDS:
            continue
        with _lock:
            if time.time() - _last_use < _IDLE_SECONDS:
                continue
            _embedder.release()


def main() -> None:
    threading.Thread(target=_idle_watch, daemon=True).start()
    server.run("stdio")


if __name__ == "__main__":
    main()
