"""Live baseline -> candidate -> baseline switch/rollback demo.

Run from the host after `make up`: `make rollback-demo`.
Creates one conversation, sends requests under three configurations using the
`X-Config` header and verifies that the history is preserved and each request
records the actually used config version.
"""
from __future__ import annotations

import json
import os
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

BASE = os.environ.get("DEMO_BASE_URL", "http://127.0.0.1:8000")
TOKEN = "tok-alice"
ROOT = Path(__file__).resolve().parents[1]
SESSION = "rollback-demo-session"


def _service_token() -> str:
    value = os.environ.get("SERVICE_TOKEN", "")
    if value:
        return value
    env_path = ROOT / ".env"
    if env_path.exists():
        for line in env_path.read_text(encoding="utf-8").splitlines():
            if line.startswith("SERVICE_TOKEN="):
                return line.split("=", 1)[1].strip()
    return ""


def _headers(namespace: str, config: str | None = None) -> dict:
    headers = {
        "Authorization": f"Bearer {TOKEN}",
        "X-Namespace": namespace,
        "X-Service-Token": _service_token(),
        "Content-Type": "application/json",
    }
    if config:
        headers["X-Config"] = config
    return headers


def _request(path: str, namespace: str, payload: dict | None = None, method: str = "GET") -> str:
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(
        BASE + path, data=data, method=method, headers=_headers(namespace)
    )
    with urllib.request.urlopen(req, timeout=180) as response:
        return response.read().decode("utf-8")


def _chat(namespace: str, config: str, message: str) -> dict:
    req = urllib.request.Request(
        BASE + "/chat",
        data=json.dumps({"message": message, "session": SESSION}).encode(),
        method="POST",
        headers=_headers(namespace, config),
    )
    with urllib.request.urlopen(req, timeout=180) as response:
        body = response.read().decode("utf-8")
    done = None
    event = None
    for line in body.splitlines():
        if line.startswith("event: "):
            event = line[7:]
        elif line.startswith("data: "):
            data = json.loads(line[6:])
            if event == "done":
                done = data
    done = done or {}
    return {
        "config": config,
        "config_seen": done.get("config_version"),
        "prompt_version_seen": done.get("prompt_version"),
        "request_id": done.get("request_id"),
        "state": done.get("state"),
    }


def main() -> int:
    namespace = f"rollback-demo-{int(time.time())}"
    sequence = []
    plan = [
        ("baseline", "Какой у нас тариф?"),
        ("candidate", "Есть ли проблема с загрузкой?"),
        ("baseline", "Сколько дней корзина на Team?"),
    ]
    for config, message in plan:
        sequence.append(_chat(namespace, config, message))
    conversations = json.loads(_request("/conversations", namespace)).get("conversations", [])
    conversation_id = conversations[0]["id"] if conversations else None
    messages = []
    if conversation_id:
        payload = json.loads(_request(f"/conversations/{conversation_id}/messages", namespace))
        messages = payload.get("messages", [])
    result = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "code_version": os.environ.get("CODE_VERSION", "unknown"),
        "namespace": namespace,
        "sequence": sequence,
        "conversation": {"conversation_id": conversation_id, "messages": messages},
        "ok": (
            len(sequence) == 3
            and all(s["state"] == "completed" for s in sequence)
            and [s["config_seen"] for s in sequence] == ["baseline", "candidate", "baseline"]
            and len(messages) >= 6
        ),
    }
    out = ROOT / "artifacts" / "rollback_demo.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"ok": result["ok"], "sequence": sequence, "messages": len(messages)}, ensure_ascii=False, indent=2))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
