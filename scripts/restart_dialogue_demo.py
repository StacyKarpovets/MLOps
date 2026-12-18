"""Real Postgres/Docker restart check for dialogue persistence.

Run from the host after `make up`: `make restart-dialogue-demo`.
Sends one real chat request, restarts the `app` container via docker compose,
and proves that the same conversation and both messages are readable afterwards
from PostgreSQL. Uses only the Python standard library.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

BASE = os.environ.get("DEMO_BASE_URL", "http://127.0.0.1:8000")
TOKEN = "tok-alice"
ROOT = Path(__file__).resolve().parents[1]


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


def _headers(namespace: str) -> dict:
    return {
        "Authorization": f"Bearer {TOKEN}",
        "X-Namespace": namespace,
        "X-Service-Token": _service_token(),
        "Content-Type": "application/json",
    }


def _request(path: str, namespace: str, payload: dict | None = None) -> dict:
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(
        BASE + path, data=data, method="GET" if data is None else "POST", headers=_headers(namespace)
    )
    with urllib.request.urlopen(req, timeout=60) as response:
        return json.load(response)


def _parse_sse(body: str) -> list[dict]:
    events, event, lines = [], None, []
    for line in body.splitlines() + [""]:
        if line.startswith("event: "):
            event = line[7:]
        elif line.startswith("data: "):
            lines.append(line[6:])
        elif line == "":
            if event and lines:
                events.append({"event": event, "data": json.loads("\n".join(lines))})
            event, lines = None, []
    return events


def main() -> int:
    namespace = f"restart-dialogue-{int(time.time())}"
    req = urllib.request.Request(
        BASE + "/chat",
        data=json.dumps({"message": "Какой у нас тариф?", "session": "restart-dialogue"}).encode(),
        method="POST",
        headers=_headers(namespace),
    )
    with urllib.request.urlopen(req, timeout=180) as response:
        events = _parse_sse(response.read().decode("utf-8"))
    request_event = next(e["data"] for e in events if e["event"] == "request")
    done = next((e["data"] for e in events if e["event"] == "done"), {})
    request_id = request_event.get("request_id")
    conversation_id = request_event.get("conversation_id")
    before = _request(f"/conversations/{conversation_id}/messages", namespace)
    before_state = _request(f"/requests/{request_id}", namespace)

    restart_rc = subprocess.run(
        ["docker", "compose", "restart", "app"],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        timeout=180,
    ).returncode
    health = None
    for _ in range(60):
        try:
            with urllib.request.urlopen(BASE + "/health", timeout=3) as response:
                health = json.load(response)
            if health.get("status") == "ok":
                break
        except Exception:
            pass
        time.sleep(2)

    after = _request(f"/conversations/{conversation_id}/messages", namespace)
    after_state = _request(f"/requests/{request_id}", namespace)
    messages_before = before.get("messages", [])
    messages_after = after.get("messages", [])
    same = (
        conversation_id is not None
        and messages_before == messages_after
        and len(messages_after) >= 2
        and [m.get("role") for m in messages_after][:2] == ["user", "assistant"]
        and after_state.get("status") == before_state.get("status") == (done.get("state") or "completed")
    )
    result = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "scenario": "restart_dialogue_persistence_postgres",
        "mode": "docker compose (Postgres 16.6 + Qdrant + real provider)",
        "code_version": os.environ.get("CODE_VERSION", "unknown"),
        "namespace": namespace,
        "conversation_id": conversation_id,
        "request_id": request_id,
        "chat_state": done.get("state"),
        "restart_returncode": restart_rc,
        "health_after": health,
        "messages_before": messages_before,
        "messages_after": messages_after,
        "request_state_after": after_state,
        "same_conversation_visible": same,
        "ok": bool(same and restart_rc == 0 and health and health.get("status") == "ok"),
    }
    out = ROOT / "artifacts" / "restart_dialogue_demo.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"ok": result["ok"], "conversation_id": conversation_id, "messages": len(messages_after)}, ensure_ascii=False, indent=2))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
