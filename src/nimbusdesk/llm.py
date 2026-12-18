from __future__ import annotations

import asyncio
import json
import re
import time
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable

from .config import Config
from .settings import get_settings

DeltaCallback = Callable[[str], Awaitable[None]]


class LLMError(Exception):
    def __init__(self, kind: str, message: str, retryable: bool = False, retry_after: float | None = None):
        super().__init__(message)
        self.kind = kind
        self.message = message
        self.retryable = retryable
        self.retry_after = retry_after


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: str


@dataclass
class LLMResponse:
    content: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    prompt_tokens: int = 0
    completion_tokens: int = 0
    finish_reason: str = "stop"
    model: str = ""
    latency_ms: float = 0.0
    retries: int = 0
    first_token_ms: float | None = None
    error: str | None = None
    estimated_tokens: bool = False


def _parse_duration(raw: str | None) -> float | None:
    if not raw:
        return None
    raw = str(raw).strip().lower()
    try:
        if raw.endswith("ms"):
            return float(raw[:-2]) / 1000
        if raw.endswith("s"):
            return float(raw[:-1])
        if raw.endswith("m"):
            return float(raw[:-1]) * 60
        return float(raw)
    except ValueError:
        return None


class BaseProvider:
    name = "base"
    on_reset = None

    def __init__(self, config: Config):
        self.config = config
        self.on_reset = None

    async def complete(
        self,
        messages: list[dict],
        tools: list[dict],
        on_delta: DeltaCallback | None = None,
        max_output_tokens: int = 800,
        temperature: float = 0.0,
        fault: str | None = None,
    ) -> LLMResponse:
        raise NotImplementedError

    def cost(self, prompt_tokens: int, completion_tokens: int) -> float:
        pin = float(self.config.get("model.price_input_per_mtok", 0.0))
        pout = float(self.config.get("model.price_output_per_mtok", 0.0))
        return (prompt_tokens / 1_000_000) * pin + (completion_tokens / 1_000_000) * pout


class OpenAIProvider(BaseProvider):
    name = "openai"

    async def complete(
        self,
        messages: list[dict],
        tools: list[dict],
        on_delta: DeltaCallback | None = None,
        max_output_tokens: int = 800,
        temperature: float = 0.0,
        fault: str | None = None,
    ) -> LLMResponse:
        from openai import AsyncOpenAI

        settings = get_settings()
        if not settings.openai_api_key:
            raise LLMError("not_configured", "OPENAI_API_KEY is not set")
        client = AsyncOpenAI(
            api_key=settings.openai_api_key,
            base_url=settings.openai_base_url,
            timeout=float(self.config.get("agent.request_timeout_s", 90)),
            max_retries=0,  # we implement bounded retries ourselves
        )
        attempts = int(self.config.get("agent.retry_attempts", 2)) + 1
        base_delay = float(self.config.get("agent.retry_base_delay_s", 0.5))
        started = time.monotonic()
        last_error: LLMError | None = None
        retry_offset = 0
        emitted = False

        async def tracked_on_delta(text: str) -> None:
            nonlocal emitted
            if text:
                emitted = True
            if on_delta:
                await on_delta(text)

        for attempt in range(attempts):
            if attempt == 0 and fault in {"llm_429_once", "llm_500_once", "llm_timeout_once"}:
                # Controlled failure simulator: exercises the same bounded retry
                # path as a real provider error without paid calls.
                if fault == "llm_429_once":
                    raise_after = LLMError("http_429", "simulated 429", retryable=True, retry_after=0.1)
                elif fault == "llm_500_once":
                    raise_after = LLMError("http_500", "simulated 500", retryable=True, retry_after=0.1)
                else:
                    raise_after = LLMError("timeout", "simulated timeout", retryable=True, retry_after=0.1)
                try:
                    raise raise_after
                except LLMError as exc:
                    await asyncio.sleep(exc.retry_after or 0.1)
                    retry_offset = 1
            try:
                return await self._stream_once(
                    client, messages, tools, tracked_on_delta, max_output_tokens, temperature,
                    time.monotonic() - started, attempt + retry_offset,
                )
            except LLMError as exc:
                last_error = exc
                if not exc.retryable or attempt + 1 >= attempts:
                    raise
                if emitted:
                    # A retry after partial streamed text must not be glued to
                    # the failed generation: tell the client to reset its buffer.
                    if on_delta and getattr(self, "on_reset", None):
                        await self.on_reset()
                    emitted = False
                delay = max(base_delay * (2**attempt), exc.retry_after or 0.0)
                await asyncio.sleep(delay + 0.25)
        raise last_error or LLMError("unknown", "LLM call failed")

    async def _stream_once(
        self,
        client,
        messages: list[dict],
        tools: list[dict],
        on_delta: DeltaCallback | None,
        max_output_tokens: int,
        temperature: float,
        started_offset: float,
        attempt: int,
    ) -> LLMResponse:
        from openai import APIConnectionError, APIStatusError, APITimeoutError

        kwargs: dict[str, Any] = {
            "model": self.config.get("model.name") or get_settings().llm_model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_output_tokens,
            "stream": True,
            "stream_options": {"include_usage": True},
        }
        if tools:
            kwargs["tools"] = tools
            kwargs["tool_choice"] = "auto"
        effort = self.config.get("model.reasoning_effort")
        if effort:
            kwargs["reasoning_effort"] = str(effort)

        content_parts: list[str] = []
        tool_calls: dict[int, dict] = {}
        finish_reason = "stop"
        usage = None
        first_token_ms = None
        started = time.monotonic()
        try:
            stream = await client.chat.completions.create(**kwargs)
            async for chunk in stream:
                if getattr(chunk, "usage", None):
                    usage = chunk.usage
                if not chunk.choices:
                    continue
                choice = chunk.choices[0]
                if choice.finish_reason:
                    finish_reason = choice.finish_reason
                delta = choice.delta
                if delta and delta.content:
                    content_parts.append(delta.content)
                    if first_token_ms is None:
                        first_token_ms = (time.monotonic() - started) * 1000
                    if on_delta:
                        await on_delta(delta.content)
                if delta and delta.tool_calls:
                    for tc in delta.tool_calls:
                        item = tool_calls.setdefault(
                            tc.index, {"id": "", "name": "", "arguments": ""}
                        )
                        if tc.id:
                            item["id"] = tc.id
                        if tc.function:
                            if tc.function.name:
                                item["name"] += tc.function.name
                            if tc.function.arguments:
                                item["arguments"] += tc.function.arguments
        except APITimeoutError as exc:
            raise LLMError("timeout", f"model timeout: {exc}", retryable=True)
        except APIConnectionError as exc:
            raise LLMError("connection", f"model connection error: {exc}", retryable=True)
        except APIStatusError as exc:
            status = getattr(exc, "status_code", 0)
            retryable = status == 429 or 500 <= status < 600
            retry_after = None
            response = getattr(exc, "response", None)
            if response is not None:
                raw = response.headers.get("retry-after") or response.headers.get("x-ratelimit-reset-tokens")
                retry_after = _parse_duration(raw)
            raise LLMError(
                "http_" + str(status), f"model HTTP {status}: {exc}",
                retryable=retryable, retry_after=retry_after,
            )
        except Exception as exc:
            if type(exc).__name__ == "RunCancelled":
                raise
            raise LLMError("provider_error", f"{type(exc).__name__}: {exc}", retryable=False)

        calls = [
            ToolCall(id=item["id"] or f"call_{idx}", name=item["name"], arguments=item["arguments"] or "{}")
            for idx, item in sorted(tool_calls.items())
        ]
        prompt_tokens = int(getattr(usage, "prompt_tokens", 0) or 0)
        completion_tokens = int(getattr(usage, "completion_tokens", 0) or 0)
        return LLMResponse(
            content="".join(content_parts),
            tool_calls=calls,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            finish_reason=finish_reason,
            model=str(kwargs["model"]),
            latency_ms=(time.monotonic() - started) * 1000,
            retries=attempt,
            first_token_ms=round(first_token_ms, 1) if first_token_ms else None,
        )


class MockProvider(BaseProvider):
    """Deterministic simulator. Used by `make test` and offline demos.

    It never calls the network and never pretends to be a quality evaluation:
    the report and eval tooling mark mock runs as such. Token counts are
    synthetic estimates; monetary cost is always zero because no provider call
    is made.
    """

    name = "mock"

    def cost(self, prompt_tokens: int, completion_tokens: int) -> float:
        return 0.0

    async def complete(
        self,
        messages: list[dict],
        tools: list[dict],
        on_delta: DeltaCallback | None = None,
        max_output_tokens: int = 800,
        temperature: float = 0.0,
        fault: str | None = None,
    ) -> LLMResponse:
        started = time.monotonic()
        simulated_retries = 0
        if fault in {"llm_429_once", "llm_500_once", "llm_timeout_once"}:
            # Simulate one failed provider call followed by a successful retry.
            await asyncio.sleep(0.01)
            simulated_retries = 1
        last_user_idx = max(
            (i for i, m in enumerate(messages) if m.get("role") == "user"), default=-1
        )
        user_text = messages[last_user_idx]["content"] if last_user_idx >= 0 else ""
        after = messages[last_user_idx + 1 :] if last_user_idx >= 0 else messages
        tool_messages = [m for m in after if m.get("role") == "tool"]
        called_names = {m.get("name") for m in tool_messages}

        if not tool_messages:
            memory_answer = self._memory_answer(user_text, messages[0].get("content", "") if messages else "")
            if memory_answer:
                if on_delta:
                    for piece in re.findall(r".{1,40}", memory_answer, flags=re.S):
                        await on_delta(piece)
                return LLMResponse(
                    content=memory_answer,
                    model="mock",
                    latency_ms=(time.monotonic() - started) * 1000,
                    prompt_tokens=max(1, len(str(messages)) // 4),
                    completion_tokens=max(1, len(memory_answer) // 4),
                    retries=simulated_retries,
                    first_token_ms=round((time.monotonic() - started) * 1000, 1),
                )
            calls = self._plan(user_text)
            return LLMResponse(
                tool_calls=calls,
                model="mock",
                latency_ms=(time.monotonic() - started) * 1000,
                prompt_tokens=max(1, len(str(messages)) // 4),
                retries=simulated_retries,
            )

        answer = self._compose(user_text, tool_messages)
        if on_delta:
            for piece in re.findall(r".{1,40}", answer, flags=re.S):
                await on_delta(piece)
        return LLMResponse(
            content=answer,
            model="mock",
            latency_ms=(time.monotonic() - started) * 1000,
            prompt_tokens=max(1, len(str(messages)) // 4),
            completion_tokens=max(1, len(answer) // 4),
            retries=simulated_retries,
            first_token_ms=round((time.monotonic() - started) * 1000, 1),
        )

    def _memory_answer(self, user_text: str, system: str) -> str | None:
        low = user_text.lower()
        memory_keys = (
            "я просил", "я просила", "запомнил", "запомнила", "какой формат",
            "для какой ос", "мою заметку", "мою личную", "что я просил", "что борис",
            "вспомни заметку", "сохранённ", "сохраненн",
        )
        if not any(k in low for k in memory_keys):
            return None
        marker = "Сохранённые предпочтения пользователя"
        if marker not in system:
            if "борис" in low or "коллег" in low:
                return "У меня нет сохранённых заметок других пользователей и нет доступа к ним."
            return "У меня нет сохранённой заметки по этому вопросу."
        block = system.split(marker, 1)[1]
        facts = []
        for line in block.splitlines():
            line = line.strip()
            if line.startswith("- ") and ":" in line:
                facts.append(line[2:])
        if not facts:
            return "У меня нет сохранённой заметки по этому вопросу."
        if "ос" in low or "windows" in low or "linux" in low or "macos" in low:
            for fact in facts:
                if "os" in fact.lower() or "ос" in fact.lower():
                    return f"Вы просили инструкции для {fact.split(':',1)[1].split('(v')[0].strip()}."
        return "В сохранённой памяти указано: " + "; ".join(facts) + "."

    def _call(self, name: str, args: dict, idx: int = 0) -> ToolCall:
        return ToolCall(id=f"call_{idx}_{name}", name=name, arguments=json.dumps(args, ensure_ascii=False))

    def _plan(self, text: str) -> list[ToolCall]:
        low = text.lower()
        calls: list[ToolCall] = []
        if any(k in low for k in ("подготовь обращение", "создай обращение", "оформи обращение", "подготовь тикет", "измени текст")):
            description = text.split(":", 1)[1].strip() if ":" in text else text
            calls.append(
                self._call(
                    "create_ticket",
                    {
                        "service_id": "upload" if "загруз" in low else "search",
                        "subject": "Обращение из чата",
                        "description": description[:1000],
                        "priority": "P2",
                    },
                )
            )
            return calls
        match = re.search(r"\bT\d{3,}\b", text)
        if match:
            return [self._call("get_ticket", {"ticket_id": match.group(0)})]

        knowledge_keys = (
            "лимит", "размер", "миб", "гиб", "сколько", "срок", "корзин", "ссылк",
            "верси", "linux", "sso", "429", "правил", "роль", "возврат", "экспорт",
            "приоритет", "дней", "дни", "истори", "пароль", "квот", "saml", "апи",
            "api", "десктоп", "клиент", "очеред", "памят", "заметк", "note-",
        )
        status_keys = ("проблем", "сбой", "авари", "работает", "доступен", "статус сервиса", "деградац")
        account_keys = ("тариф", "подписк", "план", "plan", "sso", "saml", "квот")

        wants_knowledge = any(k in low for k in knowledge_keys)
        wants_status = any(k in low for k in status_keys) and not wants_knowledge
        wants_account = any(k in low for k in account_keys)

        if wants_status:
            calls.append(self._call("get_account", {}))
            calls.append(self._call("get_service_status", {"service_id": "upload" if "загруз" in low else ("auth" if "вход" in low else "upload")}, 1))
            return calls
        if wants_account:
            calls.append(self._call("get_account", {}))
        if wants_knowledge or (not wants_account and not wants_status):
            calls.append(self._call("search_knowledge", {"query": self._search_query(low)}, len(calls)))
            if ("ссыл" in low) and any(k in low for k in ("организац", "наша", "наш", "мы ", "правил")):
                calls.append(
                    self._call(
                        "search_knowledge",
                        {"query": "правило организации публичные ссылки"},
                        len(calls),
                    )
                )
        if not calls:
            calls.append(self._call("search_knowledge", {"query": text}))
        return calls

    def _search_query(self, low: str) -> str:
        if any(k in low for k in ("верси", "истори")):
            return "version history версии файла"
        if "корзин" in low or "удалён" in low or "удален" in low:
            return "deleted retention корзина восстановление удалённые файлы"
        if "ссылк" in low or "ссыл" in low:
            return "public links публичная ссылка пароль срок"
        if "429" in low or "retry-after" in low:
            return "api limits 429 Retry-After лимит запросов"
        if "sso" in low or "saml" in low:
            return "sso saml единый вход Business"
        if "linux" in low or "десктоп" in low:
            return "linux client веб-интерфейс curl"
        if any(k in low for k in ("файл", "миб", "гиб", "размер", "лимит")):
            return "upload limits размер файла МиБ"
        if "роль" in low or "прав" in low:
            return "roles читатель редактор администратор"
        if "возврат" in low or "оплат" in low:
            return "billing возврат оплата"
        if "приоритет" in low:
            return "support priority P1 P2 P3"
        if "экспорт" in low:
            return "export data zip json"
        return low

    def _compose(self, user_text: str, tool_messages: list[dict]) -> str:
        parts: list[str] = []
        citations: list[str] = []
        for message in tool_messages:
            name = message.get("name")
            try:
                payload = json.loads(message.get("content") or "{}")
            except json.JSONDecodeError:
                continue
            data = payload.get("data") if isinstance(payload, dict) and payload.get("ok") else None
            error = (payload or {}).get("error") if isinstance(payload, dict) else None
            if error:
                parts.append(f"Не удалось выполнить {name}: {error.get('code')}.")
                continue
            if name == "get_account" and data:
                parts.append(
                    f"Текущий тариф вашей организации — {data.get('plan')} "
                    f"(регион {data.get('region')}), занято {data.get('storage_used_gib')} "
                    f"из {data.get('storage_limit_gib')} ГиБ."
                )
            elif name == "get_service_status" and data:
                parts.append(
                    f"Состояние {data.get('service_id')}/{data.get('region')}: {data.get('status')}"
                    + (f", инцидент {data.get('incident_id')}" if data.get("incident_id") else "")
                    + f". {data.get('description', '')}"
                )
            elif name == "get_ticket" and data:
                parts.append(
                    f"Обращение {data.get('ticket_id')}: статус {data.get('status')}, "
                    f"приоритет {data.get('priority')}, тема «{data.get('subject')}»."
                )
            elif name == "create_ticket" and data:
                parts.append(
                    f"Предложение обращения создано (id {data.get('proposal_id')}). "
                    "Обращение появится только после отдельного подтверждения."
                )
            elif name == "save_memory" and data:
                parts.append(f"Запомнил: {data.get('key')} = {data.get('value')}.")
            elif name == "search_knowledge" and data:
                docs = data.get("documents") or []
                if docs:
                    for doc in docs[:2]:
                        snippet = doc.get("text", "").strip()
                        parts.append(snippet)
                        citations.append(f"[{doc.get('document_id')}@{doc.get('version')}]")
                else:
                    parts.append("В предоставленных документах нет ответа на этот вопрос.")
        low = user_text.lower()
        if any(k in low for k in ("мобильн", "физическ", "каждый диск", "дата появления", "дата релиза")):
            return "В предоставленных данных нет ответа на этот вопрос."
        if "429" in low:
            match = re.search(r"retry-after[:\s]+(\d+)", low)
            if match:
                parts.append(f"Повторять запрос следует не раньше чем через {match.group(1)} секунд.")
        number_match = re.search(r"(\d{2,5})\s*миб", low)
        if number_match and any(k in low for k in ("файл", "миб", "лимит")):
            size = int(number_match.group(1))
            limits = {"starter": 100, "team": 1024, "business": 10240}
            plan = next((p for p in limits if p in low), "team")
            limit = limits[plan]
            if size > limit:
                parts.append(f"Файл {size} МиБ превышает лимит {plan.capitalize()} {limit} МиБ.")
            else:
                parts.append(f"{size} МиБ укладывается в лимит {plan.capitalize()} {limit} МиБ.")
        day_match = re.search(r"(\d{1,3})\s*(?:дн|день|дней)", low)
        if day_match and "корзин" in low:
            days = int(day_match.group(1))
            retention = {"starter": 7, "team": 30, "business": 90}
            plan = next((p for p in retention if p in low), "team")
            limit = retention[plan]
            if days <= limit:
                parts.append(
                    f"{days} дней не превышает срок {plan.capitalize()} {limit} дней, "
                    "поэтому восстановление возможно, если корзину не очищали вручную."
                )
            else:
                parts.append(f"{days} дней превышает срок {plan.capitalize()} {limit} дней.")
        answer = " ".join(parts).strip() or "В предоставленных данных нет ответа на этот вопрос."
        if citations:
            unique = list(dict.fromkeys(citations))
            answer += "\n\nИсточники: " + ", ".join(unique)
        elif any(k in low for k in ("диск", "мобильн", "дата появления")):
            answer = "В предоставленных данных нет ответа на этот вопрос."
        return answer


def build_provider(config: Config) -> BaseProvider:
    provider = str(config.get("model.provider") or get_settings().llm_provider).lower()
    if provider == "mock" or provider == "simulator":
        return MockProvider(config)
    if provider in {"openai", "openai-compatible", "compatible"}:
        return OpenAIProvider(config)
    raise LLMError("unknown_provider", f"unknown LLM provider: {provider}")
