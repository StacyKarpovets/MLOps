"""Real restart check using only the Python standard library.

Run from the host after `make up`: `make restart-demo`.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

BASE = "http://127.0.0.1:8000"
TOKEN = "tok-alice"
NAMESPACE = "restart-demo"


def _service_token() -> str:
    value = os.environ.get("SERVICE_TOKEN", "")
    if value:
        return value
    env_path = Path(__file__).resolve().parents[1] / ".env"
    if env_path.exists():
        for line in env_path.read_text(encoding="utf-8").splitlines():
            if line.startswith("SERVICE_TOKEN="):
                return line.split("=", 1)[1].strip()
    return ""


def request(path: str, method: str = "GET", payload: dict | None = None) -> dict:
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(
        BASE + path,
        data=data,
        method=method,
        headers={
            "Authorization": f"Bearer {TOKEN}",
            "X-Namespace": NAMESPACE,
            "X-Service-Token": _service_token(),
            "Content-Type": "application/json",
        },
    )
    with urllib.request.urlopen(req, timeout=30) as response:
        return json.load(response)


def main() -> int:
    request("/memory", "POST", {"key": "restart_check", "value": "survives-real-restart"})
    before = request("/memory/search?q=survives-real-restart")
    result = {"before": before, "restart": None, "after": None, "health": None}
    result["restart"] = subprocess.run(
        ["docker", "compose", "restart", "app"], capture_output=True, text=True, timeout=120
    ).returncode
    for _ in range(60):
        try:
            with urllib.request.urlopen(BASE + "/health", timeout=3) as response:
                health = json.load(response)
            if health.get("status") == "ok":
                result["health"] = health
                break
        except Exception:
            pass
        time.sleep(2)
    result["after"] = request("/memory/search?q=survives-real-restart")
    ok = any(f.get("key") == "restart_check" for f in result["after"].get("facts", []))
    result["ok"] = ok
    with open("artifacts/restart_demo.json", "w", encoding="utf-8") as fh:
        json.dump(result, fh, ensure_ascii=False, indent=2)
    print(json.dumps({"ok": ok, "restart": result["restart"], "after": result["after"]}, ensure_ascii=False, indent=2))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
