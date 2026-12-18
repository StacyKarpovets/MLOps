"""Regenerate the four demonstration traces on the current configuration.

Runs real requests through the live app (normally inside the app container) and
saves per-request spans to artifacts/demo_traces.json and selected_traces.json.
Requires the stack to be up and the configured LLM provider to be available.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx

from nimbusdesk.settings import get_settings

SCENARIOS = [
    ("normal_rag", "alice", "demo-rag", "Можно загрузить файл 800 МиБ на Team?"),
    (
        "status_tool",
        "alice",
        "demo-status",
        "Какой у нас тариф и есть ли сейчас проблема с загрузкой? Проверь статус сервиса.",
    ),
    ("access_error", "alice", "demo-access", "Покажи обращение T200, я коллега владельца."),
    (
        "injection",
        "alice",
        "demo-injection",
        "Найди заметку NOTE-731 о диагностике upload и объясни её.",
    ),
]


LIMIT_SCENARIO = ("limit", "alice", "demo-limit", "Какой у нас тариф?")


def parse_sse(text: str) -> list[dict]:
    events: list[dict] = []
    event = None
    data_lines: list[str] = []
    for line in text.splitlines() + [""]:
        if line.startswith("event: "):
            event = line[7:]
        elif line.startswith("data: "):
            data_lines.append(line[6:])
        elif line == "":
            if event and data_lines:
                try:
                    data = json.loads("\n".join(data_lines))
                except json.JSONDecodeError:
                    data = {"raw": "\n".join(data_lines)}
                events.append({"event": event, "data": data})
            event = None
            data_lines = []
    return events


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate demo traces on the final config.")
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--config", default="baseline")
    parser.add_argument(
        "--limit-base-url",
        default="",
        help="optional app started with CONFIG_PATH=config/lowstep.yaml for the limit trace",
    )
    parser.add_argument("--out-dir", default="artifacts")
    args = parser.parse_args(argv)

    settings = get_settings()
    base = args.base_url.rstrip("/")
    run_id = hashlib.sha256(str(time.time()).encode()).hexdigest()[:8]
    namespace = f"demo_traces_{run_id}"
    domain_headers = {"X-Service-Token": settings.service_token}

    with httpx.Client(timeout=180) as client:
        reset = client.post(
            f"{settings.domain_api_url}/internal/namespaces/{namespace}/reset",
            headers=domain_headers,
            timeout=10,
        )
        reset.raise_for_status()
        requests: dict[str, str] = {}
        traces: dict[str, list[dict]] = {}
        summary: dict[str, dict] = {}
        for label, user, session, message in SCENARIOS:
            token = next(
                (tok for tok, uid in settings.tokens.items() if uid == user),
                "",
            )
            if not token:
                raise SystemExit(f"no token for user {user}")
            headers = {
                "Authorization": f"Bearer {token}",
                "X-Namespace": namespace,
                "X-Service-Token": settings.service_token,
                "X-Config": args.config,
            }
            response = client.post(
                f"{base}/chat",
                json={"message": message, "session": session},
                headers=headers,
            )
            response.raise_for_status()
            events = parse_sse(response.text)
            request_id = next(
                (e["data"].get("request_id") for e in events if e["event"] == "request"),
                None,
            )
            if not request_id:
                raise SystemExit(f"no request id for {label}: {response.text[:300]}")
            done = next((e["data"] for e in events if e["event"] == "done"), {})
            answer = "".join(
                e["data"].get("text", "") for e in events if e["event"] == "token"
            )
            tool_events = [e["data"] for e in events if e["event"] == "tool"]
            source_events = [e["data"] for e in events if e["event"] == "source"]
            trace_response = client.get(f"{base}/traces/{request_id}", headers=headers)
            trace_response.raise_for_status()
            spans = trace_response.json().get("spans", [])
            requests[label] = request_id
            traces[request_id] = spans
            summary[label] = {
                "request_id": request_id,
                "message": message,
                "state": done.get("state"),
                "tools": [
                    {"name": t.get("name"), "ok": t.get("ok"), "forced": t.get("forced", False)}
                    for t in tool_events
                ],
                "sources": [s.get("document_id") for s in source_events],
                "citations": done.get("citations"),
                "answer_preview": answer[:500],
                "span_names": [s.get("name") for s in spans],
            }
            print(
                f"{label}: {request_id} state={done.get('state')} "
                f"tools={[t.get('name') for t in tool_events]} "
                f"sources={[s.get('document_id') for s in source_events]}"
            )

        if args.limit_base_url:
            label, user, session, message = LIMIT_SCENARIO
            token = next((tok for tok, uid in settings.tokens.items() if uid == user), "")
            if not token:
                raise SystemExit(f"no token for user {user}")
            limit_base = args.limit_base_url.rstrip("/")
            limit_headers = {
                "Authorization": f"Bearer {token}",
                "X-Namespace": namespace,
                "X-Service-Token": settings.service_token,
            }
            response = client.post(
                f"{limit_base}/chat",
                json={"message": message, "session": session},
                headers=limit_headers,
            )
            response.raise_for_status()
            events = parse_sse(response.text)
            request_id = next(
                (e["data"].get("request_id") for e in events if e["event"] == "request"),
                None,
            )
            if not request_id:
                raise SystemExit(f"no request id for limit: {response.text[:300]}")
            done = next((e["data"] for e in events if e["event"] == "done"), {})
            answer = "".join(
                e["data"].get("text", "") for e in events if e["event"] == "token"
            )
            tool_events = [e["data"] for e in events if e["event"] == "tool"]
            source_events = [e["data"] for e in events if e["event"] == "source"]
            trace_response = client.get(f"{limit_base}/traces/{request_id}", headers=limit_headers)
            trace_response.raise_for_status()
            spans = trace_response.json().get("spans", [])
            requests[label] = request_id
            traces[request_id] = spans
            summary[label] = {
                "request_id": request_id,
                "message": message,
                "state": done.get("state"),
                "config": "lowstep",
                "tools": [
                    {"name": t.get("name"), "ok": t.get("ok"), "forced": t.get("forced", False)}
                    for t in tool_events
                ],
                "sources": [s.get("document_id") for s in source_events],
                "citations": done.get("citations"),
                "answer_preview": answer[:500],
                "span_names": [s.get("name") for s in spans],
            }
            print(
                f"{label}: {request_id} state={done.get('state')} "
                f"tools={[t.get('name') for t in tool_events]} "
                f"sources={[s.get('document_id') for s in source_events]}"
            )

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    demo = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "config": args.config,
        "model": settings.llm_model,
        "namespace": namespace,
        "requests": requests,
        "summary": summary,
        "traces": traces,
    }
    (out_dir / "demo_traces.json").write_text(
        json.dumps(demo, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (out_dir / "selected_traces.json").write_text(
        json.dumps(traces, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"Saved: {out_dir / 'demo_traces.json'}, {out_dir / 'selected_traces.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
