from __future__ import annotations

import json
from pathlib import Path

from .settings import PROJECT_ROOT

DATA_DIR = PROJECT_ROOT / "data"


def read_jsonl(path: Path) -> list[dict]:
    lines = path.read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines if line.strip()]


def load_knowledge() -> list[dict]:
    return read_jsonl(DATA_DIR / "knowledge.jsonl")


def load_cases(split: str) -> list[dict]:
    return read_jsonl(DATA_DIR / f"cases_{split}.jsonl")


def load_service_state() -> dict:
    return json.loads((DATA_DIR / "service_state.json").read_text(encoding="utf-8"))


def load_identities() -> dict[str, dict]:
    state = load_service_state()
    return {item["user_id"]: item for item in state["identities"]}
