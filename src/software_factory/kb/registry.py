"""Project registry: project name -> repository checkout.

The knowledge base lives inside the target repository, so the server needs to
know where each project's checkout is. The factory registers a repo on its first
run; the file is small and can be edited by hand.
"""
from __future__ import annotations

import json
from pathlib import Path

DEFAULT_PATH = Path("~/.config/software-factory/projects.json").expanduser()


def _path(path: Path | str | None = None) -> Path:
    return Path(path).expanduser() if path else DEFAULT_PATH


def load(path: Path | str | None = None) -> dict:
    target = _path(path)
    if not target.exists():
        return {"projects": {}}
    data = json.loads(target.read_text(encoding="utf-8"))
    if "projects" not in data:
        data = {"projects": data}
    return data


def save(data: dict, path: Path | str | None = None) -> None:
    target = _path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def register(project: str, repo: str, checkout: Path, path: Path | str | None = None) -> str:
    data = load(path)
    projects = data["projects"]
    key = project
    existing = projects.get(key)
    if existing and existing.get("repo") not in (None, repo):
        key = f"{repo.split('/')[0]}__{project}"
    projects[key] = {"repo": repo, "path": str(checkout)}
    save(data, path)
    return key


def resolve(project: str, path: Path | str | None = None) -> Path | None:
    entry = load(path)["projects"].get(project)
    if not entry:
        return None
    checkout = Path(entry["path"]).expanduser()
    return checkout if checkout.exists() else None
