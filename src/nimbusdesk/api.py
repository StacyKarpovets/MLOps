from __future__ import annotations

import asyncio
import hashlib
import json
import time
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx
from fastapi import Depends, FastAPI, Header, HTTPException, Request as HttpRequest
from fastapi.responses import HTMLResponse, StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select, text, update

from .agent import RunCancelled, run_agent
from .config import Config, load_config
from .db import init_db, session_scope
from .llm import LLMError, build_provider
from .memory import MemoryError, delete_fact, get_fact, list_facts, rebuild_index, save_fact, search_memory
from .orm import (
    Conversation,
    IdempotencyRecord,
    Message,
    Proposal,
    Request as RequestRow,
    new_id,
)
from .proposals import ProposalError, confirm_proposal
from .security import (
    Identity,
    auth_dependency,
    fault_mode,
    is_service_token,
    namespace_dependency,
    service_guard_ok,
)
from .settings import get_settings
from .tracing import get_tracer
from .vectors import get_vector_store

MAX_MESSAGE_CHARS = 4000

_conversation_locks: dict[str, asyncio.Lock] = {}
_semaphore: asyncio.Semaphore | None = None


def _sem() -> asyncio.Semaphore:
    global _semaphore
    if _semaphore is None:
        _semaphore = asyncio.Semaphore(int(load_config().get("limits.max_parallel_requests", 16)))
    return _semaphore


def _close_interrupted_requests() -> None:
    # A process that died mid-request leaves rows in "running"; they would
    # block their dialogue with 409 forever. Nothing is running at startup.
    with session_scope() as session:
        session.execute(
            update(RequestRow)
            .where(RequestRow.status.in_(["running", "cancelling"]))
            .values(status="failed", error="interrupted by restart", finished_at=datetime.now(timezone.utc))
        )


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    _close_interrupted_requests()
    yield


app = FastAPI(title="NimbusDesk LLM support agent", version="1.0.0", lifespan=lifespan)


# --------------------------------------------------------------------------- schemas


class ChatIn(BaseModel):
    message: str = Field(min_length=1, max_length=MAX_MESSAGE_CHARS)
    conversation_id: str | None = None
    session: str | None = None
    idempotency_key: str | None = Field(default=None, max_length=128)


class MemoryIn(BaseModel):
    key: str = Field(min_length=1, max_length=64)
    value: str = Field(min_length=1, max_length=2000)


class ConfirmIn(BaseModel):
    idempotency_key: str = Field(min_length=1, max_length=128)


# --------------------------------------------------------------------------- helpers


def _request_config(x_config: str | None) -> Config:
    if not x_config:
        return load_config()
    name = x_config.strip()
    if name in {"baseline", "candidate"}:
        return load_config(f"config/{name}.yaml")
    raise HTTPException(status_code=400, detail="unknown config; use baseline|candidate")


def _conversation_id(identity: Identity, namespace: str, body: ChatIn) -> str:
    if body.conversation_id:
        cid = body.conversation_id.strip()
        if not cid or len(cid) > 64 or not all(c.isalnum() or c in "_-" for c in cid):
            raise HTTPException(status_code=400, detail="invalid conversation_id")
        return cid
    session = (body.session or "default").strip()
    raw = f"{namespace}|{identity.user_id}|{session}"
    return "conv_" + hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]


def _get_or_create_conversation(
    identity: Identity, namespace: str, conversation_id: str, config: Config
) -> Conversation:
    with session_scope() as session:
        conv = session.get(Conversation, conversation_id)
        if conv is None:
            conv = Conversation(
                id=conversation_id,
                user_id=identity.user_id,
                tenant_id=identity.tenant_id,
                namespace=namespace,
                config_version=config.version,
                prompt_version=config.prompt_version,
            )
            session.add(conv)
        elif conv.user_id != identity.user_id or conv.namespace != namespace:
            raise HTTPException(status_code=403, detail="conversation belongs to another user")
        session.flush()
        session.expunge(conv)
        return conv


def _history(conversation_id: str) -> list[dict]:
    with session_scope() as session:
        rows = session.scalars(
            select(Message)
            .where(Message.conversation_id == conversation_id)
            .order_by(Message.id.desc())
            .limit(24)
        ).all()
    return [{"role": r.role, "content": r.content} for r in reversed(rows)]


def _sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False, default=str)}\n\n"


def _hash_request(conversation_id: str, message: str) -> str:
    return hashlib.sha256(f"{conversation_id}|{message}".encode("utf-8")).hexdigest()


# --------------------------------------------------------------------------- health


@app.get("/health")
async def health():
    checks: dict[str, Any] = {}
    try:
        with session_scope() as session:
            session.execute(text("SELECT 1"))
        checks["database"] = {"status": "ok"}
    except Exception as exc:
        checks["database"] = {"status": "error", "error": str(exc)}
    try:
        get_vector_store().ping()
        checks["vector_store"] = {"status": "ok", "backend": get_settings().vector_store}
    except Exception as exc:
        checks["vector_store"] = {"status": "error", "error": str(exc)}
    try:
        async with httpx.AsyncClient(timeout=3.0) as client:
            response = await client.get(f"{get_settings().domain_api_url}/health")
        checks["domain_api"] = {"status": "ok" if response.status_code == 200 else "error", "code": response.status_code}
    except Exception as exc:
        checks["domain_api"] = {"status": "error", "error": str(exc)}
    provider = get_settings().llm_provider
    if provider == "mock":
        checks["llm"] = {"status": "simulator", "provider": "mock"}
    elif provider == "openai":
        if not get_settings().openai_api_key:
            checks["llm"] = {"status": "not_configured", "provider": "openai-compatible"}
        else:
            try:
                async with httpx.AsyncClient(timeout=5.0) as client:
                    response = await client.get(
                        f"{get_settings().openai_base_url.rstrip('/')}/models",
                        headers={"Authorization": f"Bearer {get_settings().openai_api_key}"},
                    )
                checks["llm"] = {
                    "status": "available" if response.status_code == 200 else "unavailable",
                    "provider": "openai-compatible",
                    "model": get_settings().llm_model,
                    "http_code": response.status_code,
                }
            except Exception as exc:
                checks["llm"] = {
                    "status": "unavailable",
                    "provider": "openai-compatible",
                    "error": str(exc),
                }
    else:
        checks["llm"] = {"status": "unknown_provider", "provider": provider}
    ok = all(v.get("status") in {"ok", "simulator", "available", "configured"} for v in checks.values())
    return {"status": "ok" if ok else "degraded", "checks": checks}


@app.get("/config")
async def config_info():
    cfg = load_config()
    return {
        "version": cfg.version,
        "fingerprint": cfg.fingerprint(),
        "prompt_version": cfg.prompt_version,
        "model": cfg.get("model.name"),
        "retrieval": cfg.get("retrieval"),
        "agent": cfg.get("agent"),
    }


# --------------------------------------------------------------------------- chat


@app.post("/chat")
async def chat(
    body: ChatIn,
    http_request: HttpRequest,
    identity: Identity = Depends(auth_dependency),
    namespace: str = Depends(namespace_dependency),
    x_config: str | None = Header(default=None, alias="X-Config"),
    x_fault_mode: str | None = Header(default=None, alias="X-Fault-Mode"),
):
    x_fault_mode = fault_mode(x_fault_mode)
    config = _request_config(x_config)
    conversation_id = _conversation_id(identity, namespace, body)
    _get_or_create_conversation(identity, namespace, conversation_id, config)
    request_hash = _hash_request(conversation_id, body.message)

    # Idempotent replay of a completed chat request.
    if body.idempotency_key:
        with session_scope() as session:
            record = session.scalar(
                select(IdempotencyRecord).where(
                    IdempotencyRecord.user_id == identity.user_id,
                    IdempotencyRecord.namespace == namespace,
                    IdempotencyRecord.scope == "chat",
                    IdempotencyRecord.key == body.idempotency_key,
                )
            )
            if record:
                if record.request_hash != request_hash:
                    raise HTTPException(status_code=409, detail="idempotency key reused with different message")
                stored = dict(record.response)

                async def replay():
                    yield _sse("request", {"request_id": stored.get("request_id"), "conversation_id": conversation_id, "state": "completed", "replayed": True, "config_version": stored.get("config_version")})
                    for event in stored.get("events", []):
                        yield _sse(event["event"], event["data"])

                return StreamingResponse(replay(), media_type="text/event-stream")

    # Reject a second in-flight request for the same conversation.
    with session_scope() as session:
        running = session.scalar(
            select(func.count()).select_from(RequestRow).where(
                RequestRow.conversation_id == conversation_id,
                RequestRow.status.in_(["running", "cancelling"]),
            )
        )
    lock = _conversation_locks.setdefault(conversation_id, asyncio.Lock())
    if running or lock.locked():
        raise HTTPException(status_code=409, detail="another request is running in this conversation")
    # Acquire before creating the running RequestRow so two simultaneous POSTs
    # cannot both observe "no running request" and start duplicating work.
    await lock.acquire()
    try:
        request_id = new_id("req_")
        history = _history(conversation_id)
        # Re-check after acquiring the lock (covers an interleaved request that
        # inserted a running row just before we acquired it).
        with session_scope() as session:
            running_now = session.scalar(
                select(func.count()).select_from(RequestRow).where(
                    RequestRow.conversation_id == conversation_id,
                    RequestRow.status.in_(["running", "cancelling"]),
                )
            )
            if running_now:
                raise HTTPException(status_code=409, detail="another request is running in this conversation")
            session.add(
                RequestRow(
                    id=request_id,
                    conversation_id=conversation_id,
                    user_id=identity.user_id,
                    tenant_id=identity.tenant_id,
                    namespace=namespace,
                    status="running",
                    idempotency_key=body.idempotency_key,
                    request_hash=request_hash,
                    config_version=config.version,
                    prompt_version=config.prompt_version,
                )
            )
            session.add(
                Message(conversation_id=conversation_id, role="user", content=body.message, request_id=request_id)
            )
    except Exception:
        lock.release()
        raise

    async def stream():
        started = time.monotonic()
        first_token_ms: float | None = None
        queue: asyncio.Queue = asyncio.Queue()
        cancelled = False
        captured: list[dict] = []

        async def emit(event: str, data: dict) -> None:
            nonlocal first_token_ms
            if event == "token" and data.get("text") and first_token_ms is None:
                first_token_ms = (time.monotonic() - started) * 1000
            captured.append({"event": event, "data": data})
            await queue.put((event, data))

        last_cancel_check = [0.0]

        def is_cancelled() -> bool:
            if cancelled:
                return True
            now = time.monotonic()
            if now - last_cancel_check[0] < 0.25:
                return False
            last_cancel_check[0] = now
            with session_scope() as check_session:
                row = check_session.get(RequestRow, request_id)
                return bool(row and row.status in {"cancelling", "cancelled"})

        async def worker():
            nonlocal cancelled
            try:
                provider = build_provider(config)
                with get_tracer().span(
                    request_id,
                    "request.run",
                    user_id=identity.user_id,
                    namespace=namespace,
                    conversation_id=conversation_id,
                    config_version=config.version,
                ):
                    result = await asyncio.wait_for(run_agent(
                        request_id=request_id,
                        identity=identity,
                        namespace=namespace,
                        conversation_id=conversation_id,
                        user_text=body.message,
                        history=history,
                        config=config,
                        provider=provider,
                        tracer=get_tracer(),
                        emit=emit,
                        is_cancelled=is_cancelled,
                        fault=x_fault_mode,
                    ), timeout=float(config.get("agent.request_timeout_s", 90)))
                for source in result.sources:
                    await emit("source", source)
                for proposal in result.proposals:
                    await emit("proposal", proposal)
                duration = (time.monotonic() - started) * 1000
                currency = str(config.get("model.price_currency", "USD"))
                cur = currency.lower()
                done_data = {
                    "request_id": request_id,
                    "state": result.status,
                    "answer": result.answer,
                    "usage": {
                        "prompt_tokens": result.prompt_tokens,
                        "completion_tokens": result.completion_tokens,
                        f"cost_{cur}": round(result.cost_usd, 8),
                        "cost_currency": currency,
                        "llm_calls": result.llm_calls,
                        "tool_calls": result.tool_calls,
                    },
                    "citations": {
                        "model": result.model_citations,
                        "model_cited": bool(result.model_citations),
                        "sources_added_by_app": result.sources_added_by_app,
                    },
                    "config_version": config.version,
                    "prompt_version": config.prompt_version,
                    "first_token_ms": round(first_token_ms, 1) if first_token_ms else None,
                    "duration_ms": round(duration, 1),
                }
                with session_scope() as session:
                    row = session.get(RequestRow, request_id)
                    if row:
                        row.status = result.status
                        row.answer = result.answer
                        row.first_token_ms = first_token_ms
                        row.duration_ms = duration
                        row.input_tokens = result.prompt_tokens
                        row.output_tokens = result.completion_tokens
                        row.cost_usd = result.cost_usd
                        row.llm_calls = result.llm_calls
                        row.tool_calls_count = result.tool_calls
                        row.finished_at = datetime.now(timezone.utc)
                    if result.status in {"completed", "limited"}:
                        session.add(
                            Message(
                                conversation_id=conversation_id,
                                role="assistant",
                                content=result.answer,
                                request_id=request_id,
                            )
                        )
                    if body.idempotency_key and result.status in {"completed", "limited"}:
                        session.add(
                            IdempotencyRecord(
                                user_id=identity.user_id,
                                namespace=namespace,
                                scope="chat",
                                key=body.idempotency_key,
                                request_hash=request_hash,
                                response={
                                    "request_id": request_id,
                                    "config_version": config.version,
                                    "events": captured + [{"event": "done", "data": done_data}],
                                },
                            )
                        )
                # Persist first, then tell the client the request is done. A
                # client may close the connection immediately after `done`.
                await emit("done", done_data)
            except RunCancelled:
                cancelled = True
                await queue.put(("__cancelled__", {}))
            except asyncio.TimeoutError:
                await emit("error", {"request_id": request_id, "code": "request_timeout", "message": "overall request deadline exceeded"})
                await emit("done", {"request_id": request_id, "state": "failed", "error": "request_timeout"})
                await queue.put(("__failed__", {"code": "request_timeout", "message": "overall request deadline exceeded"}))
            except LLMError as exc:
                await emit(
                    "error",
                    {
                        "request_id": request_id,
                        "code": exc.kind,
                        "message": exc.message,
                        "retryable": exc.retryable,
                    },
                )
                await emit(
                    "done",
                    {"request_id": request_id, "state": "failed", "error": exc.kind},
                )
                await queue.put(("__failed__", {"code": exc.kind, "message": exc.message}))
            except asyncio.CancelledError:
                queue.put_nowait(("__cancelled__", {}))
            except Exception as exc:  # keep the stream protocol intact
                await emit(
                    "error",
                    {"request_id": request_id, "code": "internal_error", "message": str(exc)},
                )
                await emit(
                    "done",
                    {"request_id": request_id, "state": "failed", "error": "internal_error"},
                )
                await queue.put(("__failed__", {"code": "internal_error", "message": str(exc)}))
            finally:
                await queue.put(None)

        async with _sem():
            task = asyncio.create_task(worker())
            terminal = None
            try:
                # The first event tells the client the request id before any work.
                yield _sse(
                    "request",
                    {
                        "request_id": request_id,
                        "conversation_id": conversation_id,
                        "state": "running",
                        "config_version": config.version,
                        "prompt_version": config.prompt_version,
                    },
                )
                while True:
                    item = await queue.get()
                    if item is None:
                        break
                    event, data = item
                    if event == "__cancelled__":
                        terminal = "cancelled"
                        continue
                    if event == "__failed__":
                        terminal = "failed"
                        continue
                    yield _sse(event, data)
                    if await http_request.is_disconnected():
                        cancelled = True
                        terminal = "cancelled"
                        task.cancel()
                        break
            finally:
                lock.release()
                if not task.done():
                    if terminal is None:
                        terminal = "cancelled"
                        cancelled = True
                    task.cancel()
                    try:
                        await task
                    except (asyncio.CancelledError, Exception):
                        pass
                if terminal in {"cancelled", "failed"}:
                    duration = (time.monotonic() - started) * 1000
                    with session_scope() as session:
                        row = session.get(RequestRow, request_id)
                        if row and row.status == "running":
                            row.status = terminal
                            row.duration_ms = duration
                            row.finished_at = datetime.now(timezone.utc)
                            if terminal == "failed":
                                row.error = "stream terminated"

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


# --------------------------------------------------------------------------- requests


@app.get("/requests/{request_id}")
async def request_state(
    request_id: str,
    identity: Identity = Depends(auth_dependency),
    namespace: str = Depends(namespace_dependency),
):
    with session_scope() as session:
        row = session.get(RequestRow, request_id)
        if row is None or row.user_id != identity.user_id or row.namespace != namespace:
            raise HTTPException(status_code=404, detail="request not found")
        currency = str(load_config().get("model.price_currency", "USD"))
        cur = currency.lower()
        return {
            "request_id": row.id,
            "conversation_id": row.conversation_id,
            "status": row.status,
            "answer": row.answer,
            "error": row.error,
            "first_token_ms": row.first_token_ms,
            "duration_ms": row.duration_ms,
            "input_tokens": row.input_tokens,
            "output_tokens": row.output_tokens,
            f"cost_{cur}": row.cost_usd,
            "cost_currency": currency,
            "config_version": row.config_version,
            "prompt_version": row.prompt_version,
        }


@app.post("/requests/{request_id}/cancel")
async def cancel_request(
    request_id: str,
    identity: Identity = Depends(auth_dependency),
    namespace: str = Depends(namespace_dependency),
):
    with session_scope() as session:
        row = session.get(RequestRow, request_id)
        if row is None or row.user_id != identity.user_id or row.namespace != namespace:
            raise HTTPException(status_code=404, detail="request not found")
        if row.status == "running":
            row.status = "cancelling"
        return {"request_id": request_id, "status": row.status}


@app.get("/conversations")
async def conversations(
    identity: Identity = Depends(auth_dependency),
    namespace: str = Depends(namespace_dependency),
):
    with session_scope() as session:
        rows = session.scalars(
            select(Conversation)
            .where(Conversation.user_id == identity.user_id, Conversation.namespace == namespace)
            .order_by(Conversation.created_at.desc())
        ).all()
        return {"conversations": [{"id": c.id, "config_version": c.config_version, "created_at": c.created_at} for c in rows]}


@app.get("/conversations/{conversation_id}/messages")
async def conversation_messages(
    conversation_id: str,
    identity: Identity = Depends(auth_dependency),
    namespace: str = Depends(namespace_dependency),
):
    with session_scope() as session:
        conv = session.get(Conversation, conversation_id)
        if conv is None or conv.user_id != identity.user_id or conv.namespace != namespace:
            raise HTTPException(status_code=404, detail="conversation not found")
        rows = session.scalars(
            select(Message).where(Message.conversation_id == conversation_id).order_by(Message.id)
        ).all()
        return {
            "conversation_id": conversation_id,
            "messages": [
                {"role": m.role, "content": m.content, "request_id": m.request_id} for m in rows
            ],
        }


# --------------------------------------------------------------------------- memory


@app.get("/memory")
async def memory_list(
    identity: Identity = Depends(auth_dependency),
    namespace: str = Depends(namespace_dependency),
):
    return {"facts": list_facts(identity, namespace)}


@app.get("/memory/search")
async def memory_search(
    q: str,
    identity: Identity = Depends(auth_dependency),
    namespace: str = Depends(namespace_dependency),
    x_config: str | None = Header(default=None, alias="X-Config"),
):
    config = _request_config(x_config)
    facts, rejected = search_memory(identity, namespace, q, config, return_meta=True)
    return {"facts": facts, "rejected": rejected}


@app.post("/memory", status_code=201)
async def memory_save(
    body: MemoryIn,
    identity: Identity = Depends(auth_dependency),
    namespace: str = Depends(namespace_dependency),
    x_config: str | None = Header(default=None, alias="X-Config"),
):
    try:
        return save_fact(identity, namespace, body.key, body.value, _request_config(x_config))
    except MemoryError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.patch("/memory/{key}")
async def memory_update(
    key: str,
    body: MemoryIn,
    identity: Identity = Depends(auth_dependency),
    namespace: str = Depends(namespace_dependency),
    x_config: str | None = Header(default=None, alias="X-Config"),
):
    if body.key != key:
        raise HTTPException(status_code=400, detail="key mismatch")
    return await memory_save(body, identity, namespace, x_config)


@app.delete("/memory/{key}")
async def memory_delete(
    key: str,
    identity: Identity = Depends(auth_dependency),
    namespace: str = Depends(namespace_dependency),
    x_fault_mode: str | None = Header(default=None, alias="X-Fault-Mode"),
):
    try:
        return delete_fact(identity, namespace, key, fault=fault_mode(x_fault_mode))
    except MemoryError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


# --------------------------------------------------------------------------- proposals


@app.get("/proposals/{proposal_id}")
async def proposal_get(
    proposal_id: str,
    identity: Identity = Depends(auth_dependency),
    namespace: str = Depends(namespace_dependency),
):
    with session_scope() as session:
        proposal = session.get(Proposal, proposal_id)
        if proposal is None or proposal.user_id != identity.user_id or proposal.namespace != namespace:
            raise HTTPException(status_code=404, detail="proposal not found")
        return {
            "proposal_id": proposal.id,
            "status": proposal.status,
            "payload": proposal.payload,
            "revision": proposal.revision,
            "ticket_id": proposal.ticket_id,
        }


@app.post("/proposals/{proposal_id}/confirm")
async def proposal_confirm(
    proposal_id: str,
    body: ConfirmIn,
    identity: Identity = Depends(auth_dependency),
    namespace: str = Depends(namespace_dependency),
    x_fault_mode: str | None = Header(default=None, alias="X-Fault-Mode"),
):
    x_fault_mode = fault_mode(x_fault_mode)
    trace_id = proposal_id
    with session_scope() as session:
        row = session.get(Proposal, proposal_id)
        if row is not None and row.user_id == identity.user_id and row.namespace == namespace:
            trace_id = row.request_id
    try:
        with get_tracer().span(
            trace_id,
            "proposal.confirm",
            proposal_id=proposal_id,
            idempotency_key=body.idempotency_key,
            fault=x_fault_mode,
            user_id=identity.user_id,
        ) as span:
            result = await confirm_proposal(
                identity, namespace, proposal_id, body.idempotency_key, fault=x_fault_mode
            )
            span["attributes"].update(
                {"ticket_id": result.get("ticket_id"), "replayed": result.get("replayed")}
            )
            return result
    except ProposalError as exc:
        raise HTTPException(status_code=exc.status, detail={"code": exc.code, "message": exc.message})


# --------------------------------------------------------------------------- traces


def _trace_owner(trace_id: str, identity: Identity, namespace: str) -> bool:
    with session_scope() as session:
        row = session.get(RequestRow, trace_id)
        return bool(row and row.user_id == identity.user_id and row.namespace == namespace)


@app.get("/traces")
async def traces(
    limit: int = 100,
    identity: Identity = Depends(auth_dependency),
    namespace: str = Depends(namespace_dependency),
    x_service_token: str | None = Header(default=None, alias="X-Service-Token"),
):
    items = get_tracer().traces(limit=limit * 5 if not is_service_token(x_service_token) else limit)
    if not is_service_token(x_service_token):
        with session_scope() as session:
            owned = {
                row.id
                for row in session.scalars(
                    select(RequestRow).where(
                        RequestRow.user_id == identity.user_id,
                        RequestRow.namespace == namespace,
                    )
                ).all()
            }
        items = [item for item in items if item.get("trace_id") in owned][:limit]
    return {"traces": items}


@app.get("/traces/{trace_id}")
async def trace_detail(
    trace_id: str,
    identity: Identity = Depends(auth_dependency),
    namespace: str = Depends(namespace_dependency),
    x_service_token: str | None = Header(default=None, alias="X-Service-Token"),
):
    if not is_service_token(x_service_token) and not _trace_owner(trace_id, identity, namespace):
        raise HTTPException(status_code=404, detail="trace not found")
    spans = get_tracer().spans(trace_id)
    if not spans:
        raise HTTPException(status_code=404, detail="trace not found")
    return {"trace_id": trace_id, "spans": spans}


# --------------------------------------------------------------------------- admin


@app.post("/admin/memory/rebuild")
async def admin_memory_rebuild(
    x_service_token: str | None = Header(default=None, alias="X-Service-Token"),
    x_config: str | None = Header(default=None, alias="X-Config"),
):
    service_guard_ok(x_service_token)
    count = rebuild_index(_request_config(x_config))
    return {"status": "rebuilt", "facts": count}


@app.post("/admin/reload")
async def admin_reload(x_service_token: str | None = Header(default=None, alias="X-Service-Token")):
    service_guard_ok(x_service_token)
    load_config.cache_clear()
    global _semaphore
    _semaphore = None
    return {"status": "reloaded", "config": load_config().version}


# --------------------------------------------------------------------------- demo UI


@app.get("/", response_class=HTMLResponse)
async def index():
    return HTMLResponse(DEMO_HTML)


DEMO_HTML = """<!doctype html>
<html lang="ru"><meta charset="utf-8"><title>NimbusDesk agent</title>
<style>body{font-family:system-ui,sans-serif;max-width:760px;margin:2rem auto;padding:0 1rem}
#log{border:1px solid #ddd;border-radius:8px;padding:1rem;min-height:240px;white-space:pre-wrap}
input,button{font:inherit;padding:.5rem}#msg{width:72%}.meta{color:#666;font-size:.85em}</style>
<h2>NimbusDesk · агент поддержки</h2>
<p class="meta">Токены тестовых пользователей: tok-alice, tok-olga, tok-boris, tok-anton.</p>
<p><input id="token" value="tok-alice" size="16"> <input id="session" value="s1" size="8"></p>
<div id="log"></div>
<p><input id="msg" placeholder="Вопрос..."><button onclick="send()">Отправить</button></p>
<script>
let lastProposal=null;
let baseText='', streamText='';
function render(){const l=document.getElementById('log');l.textContent=baseText+streamText;l.scrollTop=l.scrollHeight}
function commitStream(){if(streamText){baseText+=streamText;streamText=''}}
function add(t){commitStream();baseText+=t+"\\n";render()}
async function send(){
  const msg=document.getElementById('msg').value; if(!msg) return;
  const token=document.getElementById('token').value, session=document.getElementById('session').value;
  add('> '+msg); streamText=''; document.getElementById('msg').value='';
  const res=await fetch('/chat',{method:'POST',headers:{'Content-Type':'application/json','Authorization':'Bearer '+token},body:JSON.stringify({message:msg,session})});
  if(!res.ok){add('HTTP '+res.status+': '+await res.text());return}
  const reader=res.body.getReader(); const dec=new TextDecoder(); let buf='';
  while(true){const {done,value}=await reader.read(); if(done)break; buf+=dec.decode(value,{stream:true});
    let i; while((i=buf.indexOf('\\n\\n'))>=0){const raw=buf.slice(0,i);buf=buf.slice(i+2);
      const ev=(raw.match(/^event: (.*)$/m)||[])[1]; const data=JSON.parse((raw.match(/^data: (.*)$/m)||[])[1]||'{}');
      if(ev==='token'){streamText+=data.text;render()}
      else if(ev==='reset'){streamText='';baseText+='[промежуточный текст отброшен]\\n';render()}
      else if(ev==='proposal'){lastProposal=data.proposal_id; add('[proposal '+data.proposal_id+'] '+(data.message||''));}
      else if(ev==='source') add('  source: '+data.document_id+'@'+data.version);
      else if(ev==='done') add('[done '+data.state+']');
      else if(ev==='error') add('[error '+data.code+'] '+data.message);
    }}
}
async function confirmProposal(){
  if(!lastProposal){add('нет предложения');return}
  const token=document.getElementById('token').value;
  const key='ui-'+Date.now();
  const res=await fetch('/proposals/'+lastProposal+'/confirm',{method:'POST',headers:{'Content-Type':'application/json','Authorization':'Bearer '+token},body:JSON.stringify({idempotency_key:key})});
  add('confirm: '+res.status+' '+await res.text());
}
</script>
<p><button onclick="confirmProposal()">Подтвердить последнее предложение</button></p>
</html>"""
