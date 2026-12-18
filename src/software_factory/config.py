"""Configuration loading for the factory."""
from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

PACKAGE_ROOT = Path(__file__).resolve().parent.parent.parent


def _expand(value: Any) -> Any:
    if isinstance(value, str):
        return str(Path(value).expanduser())
    if isinstance(value, list):
        return [_expand(v) for v in value]
    if isinstance(value, dict):
        return {k: _expand(v) for k, v in value.items()}
    return value


def deep_merge(base: dict, override: dict) -> dict:
    out = dict(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = deep_merge(out[key], value)
        else:
            out[key] = value
    return out


@dataclass
class Config:
    raw: dict = field(default_factory=dict)
    source: Path | None = None

    def get(self, *keys: str, default: Any = None) -> Any:
        node: Any = self.raw
        for key in keys:
            if not isinstance(node, dict) or key not in node:
                return default
            node = node[key]
        return node

    @property
    def workspaces(self) -> Path:
        return Path(self.get("paths", "workspaces"))

    @property
    def state_dir(self) -> Path:
        return Path(self.get("paths", "state"))

    @property
    def max_rounds(self) -> int:
        return int(self.get("run", "max_rounds", default=3))

    @property
    def timeout_minutes(self) -> int:
        return int(self.get("run", "timeout_minutes", default=90))

    @property
    def local_build(self) -> bool:
        value = self.get("run", "local_build", default=True)
        if isinstance(value, bool):
            return value
        return str(value).strip().lower() not in {"0", "false", "no", "off"}


def load(
    path: Path | str | None = None,
    repo: Path | None = None,
    project: str | None = None,
) -> Config:
    """Load factory.toml, project overrides, then a target repo's .factory/config.toml."""
    base_path = Path(path) if path else PACKAGE_ROOT / "factory.toml"
    raw: dict = {}
    source: Path | None = None
    if base_path.exists():
        raw = tomllib.loads(base_path.read_text(encoding="utf-8"))
        source = base_path
    if project:
        override = (raw.get("projects") or {}).get(project)
        if isinstance(override, dict):
            raw = deep_merge(raw, override)
    if repo is not None:
        override_path = Path(repo) / ".factory" / "config.toml"
        if override_path.exists():
            raw = deep_merge(raw, tomllib.loads(override_path.read_text(encoding="utf-8")))
    return Config(raw=_expand(raw), source=source)
