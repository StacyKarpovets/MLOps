"""Reproducible fault-retry demo trace on the deterministic simulator.

Starts isolated in-process API + domain servers with SQLite, in-memory vectors,
hash embeddings and LLM_PROVIDER=mock (no network, no paid calls), sends one chat
request with X-Fault-Mode: llm_429_once, and saves the resulting trace to
artifacts/fault_retry_trace.json.

Run from the repository root:
    python scripts/fault_retry_demo.py
"""
from __future__ import annotations

import json
import os
import socket
import sys
import tempfile
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _wait_port(port: int, path: str = "/health", timeout: float = 20.0) -> None:
    import httpx

    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            if httpx.get(f"http://127.0.0.1:{port}{path}", timeout=1.0).status_code < 500:
                return
        except Exception:
            pass
        time.sleep(0.1)
    raise RuntimeError(f"server on port {port} did not start")


def main() -> int:
    tmp = tempfile.TemporaryDirectory(prefix="nimbus-fault-retry-")
    try:
        domain_port, api_port = _free_port(), _free_port()
        os.environ.update(
            {
                "PROJECT_ROOT": str(ROOT),
                "DATABASE_URL": f"sqlite:///{Path(tmp.name) / 'fault.sqlite3'}",
                "VECTOR_STORE": "memory",
                "LLM_PROVIDER": "mock",
                "LLM_MODEL": "mock",
                "OPENAI_API_KEY": "",
                "EMBEDDING_PROVIDER": "hash",
                "CONFIG_PATH": "config/baseline.yaml",
                "TRACES_DIR": str(Path(tmp.name) / "traces"),
                "DOMAIN_STATE_PATH": str(Path(tmp.name) / "domain.json"),
                "DOMAIN_API_URL": f"http://127.0.0.1:{domain_port}",
                "OTEL_EXPORTER_OTLP_ENDPOINT": "",
                "SERVICE_TOKEN": "fault-trace-service-token",
                "ALLOW_FAULT_INJECTION": "true",
                "USER_TOKENS": '{"tok-alice":"alice","tok-anton":"anton","tok-olga":"olga","tok-boris":"boris"}',
            }
        )
        sys.path.insert(0, str(ROOT / "src"))

        import httpx
        import uvicorn

        from nimbusdesk import api
        from nimbusdesk.domain_app import app as domain_app

        domain_server = uvicorn.Server(
            uvicorn.Config(domain_app, host="127.0.0.1", port=domain_port, log_level="error")
        )
        api_server = uvicorn.Server(
            uvicorn.Config(api.app, host="127.0.0.1", port=api_port, log_level="error")
        )
        domain_thread = threading.Thread(target=domain_server.run, daemon=True)
        api_thread = threading.Thread(target=api_server.run, daemon=True)
        domain_thread.start()
        _wait_port(domain_port)
        api_thread.start()
        _wait_port(api_port)

        base = f"http://127.0.0.1:{api_port}"
        namespace = "trace-retry-demo"
        headers = {
            "Authorization": "Bearer tok-alice",
            "X-Namespace": namespace,
            "X-Service-Token": "fault-trace-service-token",
            "X-Fault-Mode": "llm_429_once",
        }
        events: list[dict] = []
        with httpx.Client(timeout=60) as client:
            response = client.post(
                f"{base}/chat",
                json={"message": "Какой у нас тариф?", "session": "trace-retry-demo"},
                headers=headers,
            )
            response.raise_for_status()
            event = None
            for line in response.text.splitlines():
                if line.startswith("event: "):
                    event = line[7:]
                elif line.startswith("data: ") and event:
                    data = json.loads(line[6:])
                    events.append({"event": event, "data": data})
                    if event == "done":
                        event = None
            request_event = next(e["data"] for e in events if e["event"] == "request")
            done = next(e["data"] for e in events if e["event"] == "done")
            request_id = request_event["request_id"]
            trace = client.get(f"{base}/traces/{request_id}", headers=headers).json()
            spans = trace.get("spans", [])

        answer = "".join(e["data"].get("text", "") for e in events if e["event"] == "token")
        llm_spans = [s for s in spans if s["name"] == "llm.call"]
        artifact = {
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "scenario": "fault_retry",
            "label": "Controlled recovery after provider 429 on deterministic simulator (LLM_PROVIDER=mock)",
            "mode": "mock-simulator",
            "fault": "llm_429_once",
            "reproduction": "python scripts/fault_retry_demo.py",
            "request_id": request_id,
            "state": done.get("state"),
            "answer": answer,
            "done": done,
            "summary": {
                "span_names": [s["name"] for s in spans],
                "llm_retries": [s["attributes"].get("retries") for s in llm_spans],
                "llm_calls": len(llm_spans),
                "paid_calls": 0,
            },
            "spans": spans,
        }
        out = ROOT / "artifacts" / "fault_retry_trace.json"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(artifact, ensure_ascii=False, indent=2), encoding="utf-8")
        print(
            f"Saved: {out} request_id={request_id} state={done.get('state')} "
            f"retries={[s['attributes'].get('retries') for s in llm_spans]} cost={done.get('usage')}"
        )
        api_server.should_exit = True
        domain_server.should_exit = True
        api_thread.join(timeout=5)
        domain_thread.join(timeout=5)
        return 0
    finally:
        tmp.cleanup()


if __name__ == "__main__":
    raise SystemExit(main())
