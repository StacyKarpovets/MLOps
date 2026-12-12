"""Real container restart check: memory must survive `docker compose restart app`."""
from __future__ import annotations

import json
import subprocess
import sys
import time

import httpx

BASE = "http://127.0.0.1:8000"
HEADERS = {"Authorization": "Bearer tok-alice", "X-Namespace": "restart-demo"}


def main() -> int:
    client = httpx.Client(base_url=BASE, headers=HEADERS, timeout=30)
    client.post("/memory", json={"key": "restart_check", "value": "survives-real-restart"})
    before = client.get("/memory/search", params={"q": "survives-real-restart"}).json()
    result = {"before": before, "restart": None, "after": None, "health": None}
    try:
        result["restart"] = subprocess.run(
            ["docker", "compose", "restart", "app"],
            capture_output=True, text=True, timeout=120,
        ).returncode
        for _ in range(60):
            try:
                health = httpx.get(f"{BASE}/health", timeout=3).json()
                if health.get("status") == "ok":
                    result["health"] = health
                    break
            except Exception:
                pass
            time.sleep(2)
        result["after"] = client.get("/memory/search", params={"q": "survives-real-restart"}).json()
    finally:
        client.close()
    ok = any(f.get("key") == "restart_check" for f in result["after"].get("facts", []))
    result["ok"] = ok
    with open("artifacts/restart_demo.json", "w", encoding="utf-8") as fh:
        json.dump(result, fh, ensure_ascii=False, indent=2)
    print(json.dumps({"ok": ok, "restart": result["restart"], "after": result["after"]}, ensure_ascii=False, indent=2))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
