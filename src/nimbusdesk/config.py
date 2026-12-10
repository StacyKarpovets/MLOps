from __future__ import annotations

import hashlib
import os
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

from .settings import PROJECT_ROOT, _abs


class Config:
    def __init__(self, data: dict[str, Any], path: Path):
        self.data = data
        self.path = path
        self.version: str = str(data.get("version", path.stem))

    def get(self, dotted: str, default: Any = None) -> Any:
        node: Any = self.data
        for part in dotted.split("."):
            if not isinstance(node, dict) or part not in node:
                return default
            node = node[part]
        return node

    @property
    def prompt_text(self) -> str:
        prompt_path = _abs(str(self.get("prompt")))
        return prompt_path.read_text(encoding="utf-8")

    @property
    def prompt_version(self) -> str:
        return hashlib.sha256(self.prompt_text.encode("utf-8")).hexdigest()[:12]

    def fingerprint(self) -> str:
        payload = yaml.safe_dump(self.data, sort_keys=True, allow_unicode=True)
        return hashlib.sha256((payload + self.prompt_text).encode("utf-8")).hexdigest()[:16]


_ENV_PATTERN = re.compile(r"\$\{([A-Z0-9_]+)(?::-([^}]*))?\}")


def _expand(value: Any) -> Any:
    if isinstance(value, str):
        return _ENV_PATTERN.sub(lambda m: os.environ.get(m.group(1), m.group(2) or ""), value)
    if isinstance(value, dict):
        return {k: _expand(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_expand(v) for v in value]
    return value


@lru_cache(maxsize=16)
def load_config(path: str | Path | None = None) -> Config:
    raw_path = Path(path or os.environ.get("CONFIG_PATH", "config/baseline.yaml"))
    full = raw_path if raw_path.is_absolute() else PROJECT_ROOT / raw_path
    data = yaml.safe_load(full.read_text(encoding="utf-8")) or {}
    data = _expand(data)
    data.setdefault("version", full.stem)
    return Config(data, full)
