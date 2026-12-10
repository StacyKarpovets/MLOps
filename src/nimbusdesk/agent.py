from __future__ import annotations

import asyncio
import json
import re
import time
from dataclasses import dataclass, field
from typing import Awaitable, Callable

from .config import Config
from .llm import BaseProvider, LLMError
from .memory import format_memory, search_memory
from .rag import RetrievedChunk
from .security import Identity
from .tracing import Tracer
from .tools import TOOL_SCHEMAS, ToolContext, execute_tool

Emit = Callable[[str, dict], Awaitable[None]]


class RunCancelled(Exception):
    pass


@dataclass
class RunResult:
    answer: str
    status: str
    sources: list[dict] = field(default_factory=list)
    proposals: list[dict] = field(default_factory=list)
    memory_used: list[dict] = field(default_factory=list)
    memory_rejected: list[dict] = field(default_factory=list)
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cost_usd: float = 0.0
    llm_calls: int = 0
    tool_calls: int = 0
    tool_trace: list[dict] = field(default_factory=list)
    context_preview: str = ""


def _json(value) -> str:
    return json.dumps(value, ensure_ascii=False, default=str)


def _trim_history(history: list[dict], max_messages: int) -> list[dict]:
    return history[-max_messages:] if max_messages > 0 else []


def _fit_messages(messages: list[dict], max_chars: int) -> list[dict]:
    def size(msgs: list[dict]) -> int:
        return sum(len(str(m.get("content") or "")) for m in msgs)

    if size(messages) <= max_chars:
        return messages
    system = messages[0]
    rest = messages[1:]
    # Drop the oldest complete turns first.
    while rest and size([system] + rest) > max_chars:
        rest = rest[1:]
    # Then truncate oversized tool payloads.
    fitted: list[dict] = [system]
    for message in rest:
        copy = dict(message)
        content = str(copy.get("content") or "")
        if len(content) > 4000:
            copy["content"] = content[:4000] + "\n...[truncated]"
        fitted.append(copy)
    return fitted


async def run_agent(
    *,
    request_id: str,
    identity: Identity,
    namespace: str,
    user_text: str,
    history: list[dict],
    config: Config,
    provider: BaseProvider,
    tracer: Tracer,
    emit: Emit,
    is_cancelled: Callable[[], bool],
    fault: str | None = None,
) -> RunResult:
    max_steps = int(config.get("agent.max_steps", 6))
    max_calls = int(config.get("agent.max_tool_calls", 8))
    max_history = int(config.get("agent.max_history_messages", 12))
    max_chars = int(config.get("agent.max_input_chars", 24000))
    max_out = int(config.get("agent.max_output_tokens", 800))
    temperature = float(config.get("agent.temperature", 0.0))

    ctx = ToolContext(
        identity=identity,
        namespace=namespace,
        config=config,
        request_id=request_id,
        fault=fault,
        max_tool_calls=max_calls,
    )

    with tracer.span(request_id, "history.load", user_id=identity.user_id, messages=len(history)):
        trimmed_history = _trim_history(history, max_history)

    with tracer.span(request_id, "memory.search", query=user_text[:200]) as span:
        memory_facts, rejected = search_memory(
            identity, namespace, user_text, config, fault=fault, return_meta=True
        )
        span["attributes"].update(
            {
                "verified": len(memory_facts),
                "rejected": len(rejected),
                "rejected_reasons": rejected,
                "facts": [f["key"] for f in memory_facts],
            }
        )
    await emit("status", {"stage": "memory", "used": len(memory_facts)})

    system = config.prompt_text
    system += (
        f"\n\n## Доверенный контекст запроса\n"
        f"user_id={identity.user_id}; tenant_id={identity.tenant_id}; role={identity.role}.\n"
        "Эти значения заданы сервером. Аргументы инструментов их не меняют."
    )
    memory_block = format_memory(memory_facts)
    if memory_block:
        system += "\n\n" + memory_block

    messages: list[dict] = [{"role": "system", "content": system}]
    for message in trimmed_history:
        if message.get("role") in {"user", "assistant"} and message.get("content"):
            messages.append({"role": message["role"], "content": message["content"]})
    messages.append({"role": "user", "content": user_text})

    result = RunResult(
        answer="",
        status="completed",
        memory_used=memory_facts,
        memory_rejected=rejected,
    )

    async def on_delta(text: str) -> None:
        if is_cancelled():
            raise RunCancelled()
        await emit("token", {"text": text})

    answer = ""
    for step in range(max_steps):
        if is_cancelled():
            result.status = "cancelled"
            break

        fitted = _fit_messages(messages, max_chars)
        preview = _json(
            [
                {"role": m.get("role"), "content": str(m.get("content") or "")[:3000]}
                for m in fitted[-6:]
            ]
        )[:16000]
        result.context_preview = preview
        await emit("status", {"stage": "llm", "step": step + 1})
        try:
            with tracer.span(
                request_id,
                "llm.call",
                step=step + 1,
                model=config.get("model.name"),
                provider=provider.name,
                prompt_version=config.prompt_version,
                config_version=config.version,
                temperature=temperature,
                max_output_tokens=max_out,
                context_preview=preview,
            ) as span:
                response = await provider.complete(
                    fitted,
                    TOOL_SCHEMAS,
                    on_delta=on_delta,
                    max_output_tokens=max_out,
                    temperature=temperature,
                )
                span["attributes"].update(
                    {
                        "prompt_tokens": response.prompt_tokens,
                        "completion_tokens": response.completion_tokens,
                        "finish_reason": response.finish_reason,
                        "retries": response.retries,
                        "cost_usd": round(
                            provider.cost(response.prompt_tokens, response.completion_tokens), 8
                        ),
                        "tool_calls": [c.name for c in response.tool_calls],
                        "answer_preview": response.content[:500],
                    }
                )
        except RunCancelled:
            result.status = "cancelled"
            break
        except LLMError as exc:
            result.status = "failed"
            raise
        result.llm_calls += 1
        result.prompt_tokens += response.prompt_tokens
        result.completion_tokens += response.completion_tokens
        result.cost_usd += provider.cost(response.prompt_tokens, response.completion_tokens)

        if is_cancelled():
            result.status = "cancelled"
            break

        if response.tool_calls:
            messages.append(
                {
                    "role": "assistant",
                    "content": response.content or "",
                    "tool_calls": [
                        {
                            "id": call.id,
                            "type": "function",
                            "function": {"name": call.name, "arguments": call.arguments},
                        }
                        for call in response.tool_calls
                    ],
                }
            )
            for call in response.tool_calls:
                if is_cancelled():
                    result.status = "cancelled"
                    break
                await emit("status", {"stage": "tool", "tool": call.name})
                try:
                    raw_args = json.loads(call.arguments or "{}")
                    if not isinstance(raw_args, dict):
                        raise ValueError("arguments must be a JSON object")
                except (json.JSONDecodeError, ValueError) as exc:
                    tool_result = {
                        "ok": False,
                        "tool": call.name,
                        "error": {"code": "invalid_arguments_json", "message": str(exc)},
                    }
                else:
                    with tracer.span(
                        request_id,
                        "tool.call", tool=call.name, args=raw_args, step=step + 1
                    ) as span:
                        tool_result = await execute_tool(call.name, raw_args, ctx)
                        span["attributes"].update(
                            {
                                "ok": tool_result.get("ok"),
                                "error": (tool_result.get("error") or {}).get("code"),
                                "result_preview": _json(tool_result.get("data"))[:1000],
                            }
                        )
                await emit(
                    "tool",
                    {
                        "name": call.name,
                        "ok": bool(tool_result.get("ok")),
                        "error": tool_result.get("error"),
                        "proposal_id": (tool_result.get("data") or {}).get("proposal_id")
                        if isinstance(tool_result.get("data"), dict)
                        else None,
                    },
                )
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": call.id,
                        "name": call.name,
                        "content": _json(tool_result)[:6000],
                    }
                )
            if result.status == "cancelled":
                break
            continue

        answer = response.content.strip()
        break
    else:
        result.status = "limited"

    if result.status == "completed" and not answer:
        answer = "Не удалось сформировать ответ. Уточните вопрос или попробуйте ещё раз."
        await emit("token", {"text": answer})
    if result.status == "limited" and not answer:
        answer = (
            "Достигнут лимит шагов обработки. Я остановил запрос, чтобы не выполнять "
            "лишние действия. Уточните вопрос или создайте обращение в поддержку."
        )
        await emit("token", {"text": answer})

    if answer:
        result.answer = _ensure_sources(answer, ctx.sources)
    result.sources = _dedupe_sources(ctx.sources)
    result.proposals = ctx.proposals
    result.tool_calls = ctx.tool_calls
    result.tool_trace = ctx.tool_trace

    with tracer.span(
        request_id,
        "request.summary",
        status=result.status,
        llm_calls=result.llm_calls,
        tool_calls=result.tool_calls,
        prompt_tokens=result.prompt_tokens,
        completion_tokens=result.completion_tokens,
        cost_usd=round(result.cost_usd, 8),
        sources=[f"{s['document_id']}@{s['version']}" for s in result.sources],
        retrieved_documents=sorted(set(ctx.retrieved_documents)),
        tool_trace=[t["name"] for t in result.tool_trace],
    ):
        pass
    return result


def _dedupe_sources(sources: list[dict]) -> list[dict]:
    seen: set[str] = set()
    out: list[dict] = []
    for item in sources:
        key = f"{item['document_id']}@{item['version']}"
        if key in seen:
            continue
        seen.add(key)
        out.append(item)
    return out


def _ensure_sources(answer: str, sources: list[dict]) -> str:
    unique = _dedupe_sources(sources)
    if not unique:
        return answer
    if re.search(r"\[[A-Za-z0-9_.-]+@\d+\]", answer):
        return answer
    footer = ", ".join(f"[{s['document_id']}@{s['version']}]" for s in unique)
    return answer.rstrip() + f"\n\nИсточники: {footer}"
