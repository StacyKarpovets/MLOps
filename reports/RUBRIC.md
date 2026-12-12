# Соответствие критериям ДЗ 3

Короткая карта: раздел → доказательство → команда/файл.

| Раздел | Что подтверждает | Где смотреть |
|---|---|---|
| 1. Развёртывание (0,75) | Postgres, Qdrant, Jaeger, домен, app в compose; healthchecks; команды `up/health/seed/test/eval/load/down/clean`; данные сохраняются | `compose.yaml`, `Makefile`, `README.md`; `make up && make seed && make health && make test` |
| 2. RAG (1,25) | версии/чанки/scope, только current, старые версии удаляются, доступ до модели, top-k=4, источники `[doc@version]`, unknown/противоречия | `src/nimbusdesk/rag.py`, `tests/test_rag.py`, `eval-03`, `eval-05`, `cust-rag-01/02` |
| 3. Агент и инструменты (1,50) | 6 инструментов, pydantic `extra=forbid`, tenant из токена, 404 на чужое, confirmation proposal, stale/409, лимиты, forced-tools, forbidden_tools | `src/nimbusdesk/tools.py`, `proposals.py`, `security.py`, `tests/test_proposals.py`, `tests/test_tools_and_safety.py` |
| 4. Память (1,00) | Postgres — истина, Qdrant — индекс, update/delete/stale, rebuild без удалённых, изоляция, реальный restart | `src/nimbusdesk/memory.py`, `tests/test_memory.py`, `artifacts/restart_demo.json`; `make restart-demo` |
| 5. Надёжность и бюджеты (1,25) | SSE, состояния, отмена, общий timeout, 429/5xx/timeout/vector_down/domain_error, lost-write, idempotency, бюджеты | `src/nimbusdesk/api.py`, `agent.py`, `llm.py`; `tests/test_cancel.py`, `test_tools_and_safety.py`, `cust-retry-*`, `cust-tools-02`, `cust-rag-03` |
| 6. Наблюдаемость (1,25) | trace_id, Jaeger + JSONL, model/prompt/tokens/retries/cost/TTFT, 4 трассы, auth на `/traces` | `src/nimbusdesk/tracing.py`, `artifacts/selected_traces.json`, `demo_traces.json`; `/traces`, Jaeger |
| 7. Оценка и эксперимент (2,00) | 24 eval ×2 + 18 custom ×2, top-k k=4, факты строго по судье, цитаты, инструменты, память, доступ, full success, TTFT/токены/стоимость, baseline/candidate, judge + 13 ручных | `reports/REPORT.md`, `artifacts/eval/compare-*.md`, `latest-*.json`, `manual_review.json`; `make eval`, `make compare`, `make judge-review`, `make recompute` |
| 8. Выпуск (1,00) | версии в `manifest`/`postprocess`, pre-release `make verify`/CI, реальный restart, откат, обоснованное решение baseline | `reports/REPORT.md`, `reports/EXPERIMENT_PROTOCOL.md`, `.github/workflows/ci.yml`, `artifacts/rollback_demo.json`; `make verify` |

## Решение

Release evidence (final prompt, Qwen): baseline 43/48, candidate 40/48; historical
gpt-oss run: 46/48 vs 46/48. Candidate не улучшил качество, поэтому выпущен
**baseline**; нагрузка baseline на Qwen — 30/30 на 1/4/8. Candidate остаётся экспериментальной веткой.

## Остаточное ограничение

Основные ответы получены на `prompt_version=6d691417`; после них добавлены
правила про запрет подтверждения словом «да» и отказ от чисел при ошибке
инструмента. Пост-фикс spot-check на новых промптах: baseline 4/5,
candidate 5/5 (`artifacts/eval/latest-*-spot.json`). Для полного перепрогона
нужен ещё один дневной лимит Groq или другой ключ; на оценку это не влияет,
поскольку артефакт фиксирует `prompt_version_at_run`.
