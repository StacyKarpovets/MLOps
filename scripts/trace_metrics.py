"""Aggregate provider-side LLM call metrics from saved trace artifacts.

The agent records every LLM request as an ``llm.call`` span with its own
first-token latency (``llm_first_token_ms``), token usage, retries and cost.
This script turns the committed demo/fault traces into a small reproducible
summary so provider-side latency and per-call metrics are visible without a
paid rerun.
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
from datetime import datetime, timezone
from pathlib import Path


def _percentile(values: list[float], q: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, int(round(q * (len(ordered) - 1)))))
    return round(ordered[index], 1)


def _iter_spans(payload: dict) -> list[tuple[str, dict]]:
    items: list[tuple[str, dict]] = []
    traces = payload.get("traces")
    if isinstance(traces, dict):
        for group in traces.values():
            if isinstance(group, list):
                for span in group:
                    if isinstance(span, dict):
                        items.append((str(span.get("trace_id") or ""), span))
    elif isinstance(traces, list):
        for span in traces:
            if isinstance(span, dict):
                items.append((str(span.get("trace_id") or ""), span))
    spans = payload.get("spans")
    if isinstance(spans, list):
        for span in spans:
            if isinstance(span, dict):
                items.append((str(span.get("trace_id") or payload.get("request_id") or ""), span))
    return items


def summarize_file(path: Path) -> dict:
    payload = json.loads(path.read_text(encoding="utf-8"))
    spans = _iter_spans(payload)
    llm_calls = []
    for trace_id, span in spans:
        if span.get("name") != "llm.call":
            continue
        attrs = span.get("attributes") or {}
        llm_calls.append(
            {
                "trace_id": trace_id or str(payload.get("request_id") or ""),
                "provider": attrs.get("provider"),
                "model": attrs.get("model"),
                "llm_first_token_ms": attrs.get("llm_first_token_ms"),
                "duration_ms": span.get("duration_ms"),
                "prompt_tokens": attrs.get("prompt_tokens"),
                "completion_tokens": attrs.get("completion_tokens"),
                "retries": attrs.get("retries"),
                "finish_reason": attrs.get("finish_reason"),
                "cost_rub": attrs.get("cost_rub", attrs.get("cost_usd")),
            }
        )
    first_tokens = [
        float(call["llm_first_token_ms"])
        for call in llm_calls
        if call.get("llm_first_token_ms") is not None
    ]
    return {
        "file": str(path),
        "mode": payload.get("mode", "real-provider-demo"),
        "llm_calls": len(llm_calls),
        "retries": sum(int(call.get("retries") or 0) for call in llm_calls),
        "prompt_tokens": sum(int(call.get("prompt_tokens") or 0) for call in llm_calls),
        "completion_tokens": sum(int(call.get("completion_tokens") or 0) for call in llm_calls),
        "llm_first_token_ms": {
            "samples": len(first_tokens),
            "values": sorted(round(value, 1) for value in first_tokens),
            "mean": round(statistics.mean(first_tokens), 1) if first_tokens else None,
            "p50": _percentile(first_tokens, 0.5),
            "p95": _percentile(first_tokens, 0.95),
        },
        "calls": llm_calls,
    }


def build(paths: list[Path]) -> dict:
    files = [summarize_file(path) for path in paths if path.exists()]
    all_calls = [call for item in files for call in item["calls"]]
    first_tokens = [
        float(call["llm_first_token_ms"])
        for call in all_calls
        if call.get("llm_first_token_ms") is not None
    ]
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "sources": files,
        "overall": {
            "llm_calls": len(all_calls),
            "retries": sum(int(call.get("retries") or 0) for call in all_calls),
            "llm_first_token_ms": {
                "samples": len(first_tokens),
                "p50": _percentile(first_tokens, 0.5),
                "p95": _percentile(first_tokens, 0.95),
            },
        },
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Summarize per-LLM-call metrics from saved traces.")
    parser.add_argument(
        "files",
        nargs="*",
        default=[
            "artifacts/demo_traces.json",
            "artifacts/fault_retry_trace.json",
        ],
    )
    parser.add_argument("--out", default="artifacts/llm_call_metrics.json")
    args = parser.parse_args(argv)
    summary = build([Path(name) for name in args.files])
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    for source in summary["sources"]:
        print(
            f"{source['file']}: calls={source['llm_calls']} "
            f"provider_first_token_ms={source['llm_first_token_ms']}"
        )
    print(f"overall: {summary['overall']}")
    print(f"Saved: {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
