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

Финальная проверка на `ae43d64` (Cloud.ru/Qwen, финальный prompt,
`agent.forced_policies: false`): eval 36/48 vs 39/48, факты 20/30 vs 25/30;
custom 28/36 vs 28/36; память 4/4; нагрузка baseline 30/30 на 1/4/8; ручной
аудит Qwen-судьи 13/13 (`manual_review_final.json`); демо-трассы
перегенерированы на финальном конфиге (`make demo-traces`). Метрика цитат
разделена (`citation_support` после автодополнения vs `model_citation_support`
и число автодополнений); top-k насыщен (`candidate_k=64` покрывает 22 чанка).
Предыдущий прогон `9b98201` дал 38/48 vs 37/48 (обратный порядок); вместе
74/96 vs 76/96. Критерий отсутствия нарушений подтверждения не выполнен ни
одной версией (общий `eval-18`), поэтому консервативно выпущен **baseline**.
Тесты — 46 passed (`make test`), 4 passed (`make release-check`); артефакты —
`artifacts/eval/final-cloudru/`, `artifacts/load/final-cloudru/`.

## Остаточные ограничения

Память на hash-эмбеддингах не находит парафразы без общих слов; качественный
эмбеддер в зачётном прогоне не подключался. Top-k при пуле 64 на 22 чанках
насыщен и проверяет лексический реранк. Судья финального прогона — Qwen (та же
модель, что агент), независимость ограничена. Выданные `data/cases_*.jsonl` и
`tools/validate_data.py` не изменялись: `restart_application` в них сохранён,
eval трактует его как `new_client`; реальный перезапуск — `make restart-demo`.
Демо-трассы включают `limit` (`lowstep`, состояние `limited`).
