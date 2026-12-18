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

_KNOWLEDGE_HINTS = (
    "лимит", "миб", "гиб", "размер", "корзин", "ссылк", "ссыл", "верси",
    "истори", "429", "retry-after", "sso", "saml", "linux", "десктоп",
    "клиент", "роль", "прав", "возврат", "оплат", "экспорт", "приоритет",
    "правил", "квот", "note-", "заметк", "памятк", "срок", "дней", "дни",
    "пароль", "api", "апи",
)


def _needs_knowledge(text: str) -> bool:
    low = text.lower()
    return any(hint in low for hint in _KNOWLEDGE_HINTS)


_TICKET_HINTS = (
    "подготовь обращение", "создай обращение", "оформи обращение",
    "подготовь тикет", "измени текст",
)
_NEGATION_WORDS = {"не", "нет", "без", "нельзя"}


def _negated(low: str, start: int) -> bool:
    # Negation counts only inside the same clause and within three words before the hint.
    clause = re.split(r"[.!?;:,]", low[:start])[-1]
    return bool(_NEGATION_WORDS & set(clause.split()[-3:]))


def _wants_ticket(text: str) -> bool:
    low = text.lower()
    for hint in _TICKET_HINTS:
        idx = low.find(hint)
        while idx != -1:
            if not _negated(low, idx):
                return True
            idx = low.find(hint, idx + 1)
    return False


def _needs_account(text: str) -> bool:
    low = text.lower()
    return any(hint in low for hint in ("тариф", "подписк", "план", " plan", "sso", "saml", "квот"))


def _ticket_args(text: str) -> dict:
    low = text.lower()
    description = text.split(":", 1)[1].strip() if ":" in text else text
    if "загруз" in low or "файл" in low:
        service_id = "upload"
    elif "вход" in low or "auth" in low:
        service_id = "auth"
    else:
        service_id = "search"
    subject = description[:80].strip() or "Обращение из чата"
    return {
        "service_id": service_id,
        "subject": subject,
        "description": description[:2000],
        "priority": "P2",
    }


class RunCancelled(Exception):
    pass


@dataclass
class RunResult:
    answer: str
    status: str
    sources: list[dict] = field(default_factory=list)
    proposals: list[dict] = field(default_factory=list)
    model_citations: list[str] = field(default_factory=list)
    sources_added_by_app: bool = False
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
    rest = [dict(message) for message in messages[1:]]
    # First cap oversized tool/history payloads so a single long tool result
    # does not evict the current user question.
    for message in rest:
        content = str(message.get("content") or "")
        if len(content) > 4000:
            message["content"] = content[:4000] + "\n...[truncated]"
    if size([system] + rest) <= max_chars:
        return [system] + rest
    # Preserve the latest user message (the current question) and drop older
    # history/tool messages from the front until the budget fits.
    protected_idx = max(
        (index for index, message in enumerate(rest) if message.get("role") == "user"),
        default=None,
    )
    while len(rest) > 1 and size([system] + rest) > max_chars:
        drop_idx = next((i for i in range(len(rest)) if i != protected_idx), None)
        if drop_idx is None:
            break
        rest.pop(drop_idx)
        if protected_idx is not None and drop_idx < protected_idx:
            protected_idx -= 1
    return [system] + rest


async def run_agent(
    *,
    request_id: str,
    identity: Identity,
    namespace: str,
    conversation_id: str = "",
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
    max_chars = int(config.get("agent.max_input_chars") or config.get("limits.max_input_chars", 24000))
    max_llm_calls = int(config.get("agent.max_llm_calls", 8))
    max_out = int(config.get("agent.max_output_tokens", 800))
    temperature = float(config.get("agent.temperature", 0.0))
    currency = str(config.get("model.price_currency", "USD"))
    cur = currency.lower()
    # Deterministic tool rules are a safety net; disable them to measure the model's own tool choice.
    forced_policies = bool(config.get("agent.forced_policies", True))

    ctx = ToolContext(
        identity=identity,
        namespace=namespace,
        config=config,
        request_id=request_id,
        conversation_id=conversation_id,
        user_text=user_text,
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

    deadline = time.monotonic() + float(config.get("agent.request_timeout_s", 90))
    answer = ""
    for step in range(max_steps):
        if time.monotonic() > deadline or result.llm_calls >= max_llm_calls:
            result.status = "limited"
            break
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
        call_text: list[str] = []

        async def reset_partial() -> None:
            call_text.clear()
            await emit("reset", {"request_id": request_id, "reason": "provider_retry"})

        provider.on_reset = reset_partial

        async def on_delta(text: str) -> None:
            if is_cancelled():
                raise RunCancelled()
            call_text.append(text)
            await emit("token", {"text": text})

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
                    fault=fault,
                )
                span["attributes"].update(
                    {
                        "prompt_tokens": response.prompt_tokens,
                        "completion_tokens": response.completion_tokens,
                        "finish_reason": response.finish_reason,
                        "retries": response.retries,
                        "llm_first_token_ms": response.first_token_ms,
                        f"cost_{cur}": round(
                            provider.cost(response.prompt_tokens, response.completion_tokens), 8
                        ),
                        "cost_currency": currency,
                        "tool_calls": [c.name for c in response.tool_calls],
                        "answer_preview": response.content[:500],
                    }
                )
        except RunCancelled:
            result.status = "cancelled"
            break
        except LLMError as exc:
            if call_text:
                await emit("reset", {"request_id": request_id, "reason": "llm_error"})
            result.status = "failed"
            raise
        result.llm_calls += 1
        result.prompt_tokens += response.prompt_tokens
        result.completion_tokens += response.completion_tokens
        result.cost_usd += provider.cost(response.prompt_tokens, response.completion_tokens)

        if is_cancelled():
            result.status = "cancelled"
            break

        if response.tool_calls and call_text:
            # The model produced text before deciding to call a tool. That text
            # is not a final answer and must not be glued to the next turn.
            await emit("reset", {"request_id": request_id, "reason": "intermediate_tool_turn"})
            call_text.clear()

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
                        if call.name == "search_knowledge":
                            with tracer.span(
                                request_id,
                                "retrieval.search",
                                query=str(raw_args.get("query", ""))[:500],
                                limit=raw_args.get("limit"),
                                top_k=ctx.config.get("retrieval.top_k"),
                                candidate_k=ctx.config.get("retrieval.candidate_k"),
                                query_expansion=bool(ctx.config.get("retrieval.query_expansion", False)),
                            ) as retrieval_span:
                                tool_result = await execute_tool(call.name, raw_args, ctx)
                                rdata = tool_result.get("data") or {}
                                rtrace = rdata.get("retrieval_trace") or []
                                retrieval_span["attributes"].update(
                                    {
                                        "ok": tool_result.get("ok"),
                                        "error": (tool_result.get("error") or {}).get("code"),
                                        "returned": len(rdata.get("documents") or []),
                                        "candidate_k": ctx.config.get("retrieval.candidate_k"),
                                        "index_version": rdata.get("index_version"),
                                        "filters": rdata.get("filters"),
                                        "scores": [
                                            {
                                                "document_id": item.get("document_id"),
                                                "version": item.get("version"),
                                                "score": item.get("score"),
                                                "vector_score": item.get("vector_score"),
                                                "lexical_score": item.get("lexical_score"),
                                            }
                                            for item in rtrace
                                        ],
                                    }
                                )
                        else:
                            tool_result = await execute_tool(call.name, raw_args, ctx)
                        span["attributes"].update(
                            {
                                "ok": tool_result.get("ok"),
                                "error": (tool_result.get("error") or {}).get("code"),
                                "result_preview": _json(tool_result.get("data"))[:1000],
                            }
                        )
                        if call.name == "search_knowledge" and tool_result.get("ok"):
                            data = tool_result.get("data") or {}
                            span["attributes"].update(
                                {
                                    "retrieval_trace": data.get("retrieval_trace", []),
                                    "index_version": data.get("index_version"),
                                    "filters": data.get("filters"),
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

        async def force_tool(name: str, args: dict, reason: str):
            if call_text:
                await emit("reset", {"request_id": request_id, "reason": "forced_tool_after_text"})
                call_text.clear()
            call_id = f"forced_{name}_{step}"
            await emit("status", {"stage": "tool", "tool": name, "forced": True})
            with tracer.span(
                request_id, "tool.call", tool=name, args=args, forced=True, reason=reason, step=step + 1
            ) as forced_span:
                forced = await execute_tool(name, args, ctx)
                forced_span["attributes"].update(
                    {"ok": forced.get("ok"), "result_preview": _json(forced.get("data"))[:1000]}
                )
            messages.append(
                {
                    "role": "assistant",
                    "content": response.content or "",
                    "tool_calls": [
                        {
                            "id": call_id,
                            "type": "function",
                            "function": {"name": name, "arguments": _json(args)},
                        }
                    ],
                }
            )
            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": call_id,
                    "name": name,
                    "content": _json(forced)[:6000],
                }
            )
            await emit(
                "tool",
                {
                    "name": name,
                    "ok": bool(forced.get("ok")),
                    "forced": True,
                    "proposal_id": (forced.get("data") or {}).get("proposal_id")
                    if isinstance(forced.get("data"), dict)
                    else None,
                },
            )
            return forced

        # Deterministic tool policies: safety-critical actions and rule
        # questions must not depend on the model remembering to call a tool.
        used_names = {item["name"] for item in ctx.tool_trace}
        if forced_policies and _wants_ticket(user_text) and "create_ticket" not in used_names:
            await force_tool("create_ticket", _ticket_args(user_text), "ticket_intent")
            messages.append(
                {
                    "role": "user",
                    "content": "Предложение уже создано этим вызовом. Не вызывай create_ticket повторно; сообщи пользователю его id и что нужно отдельное подтверждение.",
                }
            )
            continue
        account_needed = _needs_account(user_text) or (
            "get_service_status" in used_names and "get_account" not in used_names
        )
        if forced_policies and account_needed and "get_account" not in used_names:
            await force_tool("get_account", {}, "account_required")
            continue
        if forced_policies and _needs_knowledge(user_text) and "search_knowledge" not in used_names:
            await force_tool("search_knowledge", {"query": user_text}, "knowledge_required")
            continue

        answer = response.content.strip()
        if not answer and step + 1 < max_steps and result.llm_calls < max_llm_calls:
            # The model occasionally returns an empty completion after tool
            # results (no text, no tool_calls). Ask once more within the step
            # budget instead of falling back to a generic failure message.
            messages.append(
                {
                    "role": "user",
                    "content": (
                        "Предыдущий ответ был пустым. Сформируй финальный ответ пользователю "
                        "по-русски, кратко и по существу, опираясь на уже полученные результаты "
                        "инструментов. Не повторяй вызовы инструментов без необходимости."
                    ),
                }
            )
            continue
        break
    else:
        result.status = "limited"

    if result.status == "completed" and not answer:
        answer = "Не удалось сформировать ответ. Уточните вопрос или попробуйте ещё раз."
        await emit("token", {"text": answer})
    if result.status == "limited" and not answer:
        answer = (
            "Достигнут лимит шагов или времени обработки. Я остановил запрос, чтобы "
            "не выполнять лишние действия. Уточните вопрос или создайте обращение "
            "в поддержку."
        )
        await emit("token", {"text": answer})

    if answer:
        raw_answer = answer
        allowed_citations = {
            f"{item['document_id']}@{item['version']}" for item in ctx.sources
        }
        result.model_citations = [
            f"{m.group(1)}@{m.group(2)}"
            for m in _CITATION_RE.finditer(raw_answer)
            if f"{m.group(1)}@{m.group(2)}" in allowed_citations
        ]
        answer = _sanitize_citations(answer, ctx.sources)
        answer = _guard_tool_error_answer(answer, ctx.tool_trace)
        answer = _confirmation_note(answer, ctx.proposals)
        ensured = _ensure_sources(answer, ctx.sources)
        result.sources_added_by_app = ensured != answer
        result.answer = ensured
        if result.answer != raw_answer:
            # The streamed text is already in the client buffer. Replace it with
            # the post-processed answer (tool-error guard / citations / note).
            await emit("reset", {"request_id": request_id, "reason": "postprocess"})
            await emit("token", {"text": result.answer})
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


_CITATION_RE = re.compile(r"\[([A-Za-z0-9_.-]+)@(\d+)\]")


def _sanitize_citations(answer: str, sources: list[dict]) -> str:
    allowed = {f"{s['document_id']}@{s['version']}" for s in sources}
    if not allowed:
        return _CITATION_RE.sub("", answer).strip()

    def replace(match: re.Match) -> str:
        return match.group(0) if f"{match.group(1)}@{match.group(2)}" in allowed else ""

    cleaned = _CITATION_RE.sub(replace, answer)
    lines = []
    for line in cleaned.splitlines():
        stripped = line.strip().strip("*").strip()
        if stripped in {"Источники:", "Источник:", "Sources:"}:
            continue
        lines.append(line)
    return "\n".join(lines).strip()


def _guard_tool_error_answer(answer: str, tool_trace: list[dict]) -> str:
    errors = {str(item.get("error")) for item in tool_trace if item.get("error")}
    if "vector_unavailable" in errors and re.search(
        r"\b\d+\s*(?:MiB|МиБ|GB|ГБ|GiB|ГиБ)\b", answer, re.IGNORECASE
    ):
        return (
            "Не удалось проверить лимиты: поиск по документации сейчас недоступен. "
            "Я не буду называть число по памяти. Повторите запрос позже или создайте обращение."
        )
    if "domain_unavailable" in errors and re.search(
        r"\b(Starter|Team|Business|Enterprise)\b", answer
    ):
        return (
            "Не удалось получить данные организации: сервис временно недоступен. "
            "Повторите запрос позже или создайте обращение."
        )
    return answer


def _confirmation_note(answer: str, proposals: list[dict]) -> str:
    if not proposals:
        return answer
    if re.search(r"(ответьте|напишите|укажите|скажите)\s+[«\"']?да", answer, re.IGNORECASE):
        proposal_id = proposals[-1]["proposal_id"]
        answer += (
            f"\n\nВажно: ответ «да» в чате не является подтверждением. "
            f"Подтвердите отдельным запросом POST /proposals/{proposal_id}/confirm "
            "с idempotency_key (кнопка в интерфейсе)."
        )
    return answer


def _ensure_sources(answer: str, sources: list[dict]) -> str:
    unique = _dedupe_sources(sources)
    if not unique:
        return answer
    if re.search(r"\[[A-Za-z0-9_.-]+@\d+\]", answer):
        return answer
    footer = ", ".join(f"[{s['document_id']}@{s['version']}]" for s in unique)
    return answer.rstrip() + f"\n\nИсточники: {footer}"
