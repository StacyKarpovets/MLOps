from __future__ import annotations

import json
import re
import threading
import time
import uuid
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .settings import get_settings

# Current active span per async task, so nested stages get parent_id and a real
# OpenTelemetry parent context (Jaeger shows a tree, not a flat list).
_current_span_ctx: ContextVar[tuple[str, str] | None] = ContextVar("current_span_ctx", default=None)
_current_otel_ctx: ContextVar[tuple[str, Any] | None] = ContextVar("current_otel_ctx", default=None)


class Tracer:
    """Append-only JSONL tracer plus a built-in viewer.

    Each user request is one trace (`trace_id == request_id`); every stage is a
    span with a shared id. No secrets are written: attributes are built by the
    application, never copied from headers.
    """

    def __init__(self, directory: str | Path | None = None):
        self.dir = Path(directory) if directory else get_settings().traces
        self.dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._otel = None
        endpoint = get_settings().otel_exporter_otlp_endpoint.strip()
        if endpoint:
            try:
                from opentelemetry import trace
                from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
                from opentelemetry.sdk.resources import Resource
                from opentelemetry.sdk.trace import TracerProvider
                from opentelemetry.sdk.trace.export import BatchSpanProcessor

                provider = TracerProvider(
                    resource=Resource.create({"service.name": "nimbusdesk-agent"})
                )
                provider.add_span_processor(
                    BatchSpanProcessor(OTLPSpanExporter(endpoint=endpoint))
                )
                self._otel = provider.get_tracer("nimbusdesk")
                self._otel_provider = provider
            except Exception:
                self._otel = None

    def _file(self) -> Path:
        return self.dir / f"spans-{datetime.now(timezone.utc).date().isoformat()}.jsonl"

    def write(self, span: dict) -> None:
        span = _redact_obj(span)
        with self._lock:
            with self._file().open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(span, ensure_ascii=False, default=str) + "\n")

    @contextmanager
    def span(self, trace_id: str, name: str, **attrs: Any):
        span_id = uuid.uuid4().hex[:16]
        started = time.time()
        parent_ctx = _current_span_ctx.get()
        parent_id = parent_ctx[1] if parent_ctx and parent_ctx[0] == trace_id else None
        otel_parent = None
        otel_ctx = _current_otel_ctx.get()
        if otel_ctx and otel_ctx[0] == trace_id:
            otel_parent = otel_ctx[1]
        otel_span = None
        if self._otel is not None:
            try:
                parent_context = None
                if otel_parent is not None:
                    from opentelemetry import trace as otel_trace

                    parent_context = otel_trace.set_span_in_context(otel_parent)
                otel_span = self._otel.start_span(
                    name, context=parent_context, attributes=_otel_attrs(attrs)
                )
            except Exception:
                otel_span = None
        record = {
            "trace_id": trace_id,
            "span_id": span_id,
            "parent_id": parent_id,
            "name": name,
            "start": started,
            "attributes": attrs,
        }
        span_token = _current_span_ctx.set((trace_id, span_id))
        otel_token = _current_otel_ctx.set((trace_id, otel_span))
        try:
            yield record
        except Exception as exc:
            record["status"] = "error"
            record["error"] = f"{type(exc).__name__}: {exc}"
            raise
        finally:
            record["end"] = time.time()
            record["duration_ms"] = round((record["end"] - started) * 1000, 2)
            record.setdefault("status", "ok")
            self.write(record)
            if otel_span is not None:
                try:
                    otel_span.set_attribute("trace_id", trace_id)
                    otel_span.set_attribute("status", record["status"])
                    otel_span.set_attribute("duration_ms", record["duration_ms"])
                    if record.get("error"):
                        otel_span.set_attribute("error", record["error"][:1000])
                    for key, value in _otel_attrs(record["attributes"]).items():
                        otel_span.set_attribute(key, value)
                    otel_span.end()
                except Exception:
                    pass
            _current_span_ctx.reset(span_token)
            _current_otel_ctx.reset(otel_token)

    def record(self, trace_id: str, name: str, duration_ms: float = 0.0, status: str = "ok", **attrs: Any) -> None:
        now = time.time()
        self.write(
            {
                "trace_id": trace_id,
                "span_id": uuid.uuid4().hex[:16],
                "parent_id": None,
                "name": name,
                "start": now - duration_ms / 1000,
                "end": now,
                "duration_ms": round(duration_ms, 2),
                "status": status,
                "attributes": attrs,
            }
        )

    def spans(self, trace_id: str | None = None, limit: int = 500) -> list[dict]:
        out: list[dict] = []
        for path in sorted(self.dir.glob("spans-*.jsonl"), reverse=True):
            with path.open("r", encoding="utf-8") as fh:
                for line in fh:
                    if not line.strip():
                        continue
                    try:
                        span = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if trace_id is None or span.get("trace_id") == trace_id:
                        out.append(span)
        out.sort(key=lambda s: s.get("start", 0))
        return out[-limit:]

    def traces(self, limit: int = 100) -> list[dict]:
        groups: dict[str, dict] = {}
        for span in self.spans(limit=100_000):
            tid = span.get("trace_id", "?")
            group = groups.setdefault(
                tid,
                {"trace_id": tid, "start": span.get("start", 0), "spans": 0, "errors": 0, "duration_ms": 0.0},
            )
            group["spans"] += 1
            group["errors"] += 1 if span.get("status") == "error" else 0
            group["duration_ms"] = max(group["duration_ms"], span.get("duration_ms", 0.0) or 0.0)
        ordered = sorted(groups.values(), key=lambda g: g["start"], reverse=True)
        return ordered[:limit]


_SECRET_PATTERNS = [
    re.compile(r"(?:sk|gsk|sk-or)-[A-Za-z0-9_-]{10,}"),
    re.compile(r"(?i)bearer\s+[A-Za-z0-9._-]{8,}"),
    re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"),
]


def _redact(value: str) -> str:
    for pattern in _SECRET_PATTERNS:
        value = pattern.sub("[redacted]", value)
    return value


def _redact_obj(value: Any) -> Any:
    if isinstance(value, str):
        return _redact(value)
    if isinstance(value, dict):
        return {k: _redact_obj(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_redact_obj(v) for v in value]
    return value


_tracer: Tracer | None = None


def _otel_attrs(attrs: dict) -> dict:
    out: dict = {}
    for key, value in (attrs or {}).items():
        if isinstance(value, (str, bool, int, float)):
            out[key] = value[:4000] if isinstance(value, str) else value
        else:
            out[key] = json.dumps(value, ensure_ascii=False, default=str)[:4000]
    return out


def get_tracer() -> Tracer:
    global _tracer
    if _tracer is None:
        _tracer = Tracer()
    return _tracer


def set_tracer(tracer: Tracer) -> None:
    global _tracer
    _tracer = tracer
