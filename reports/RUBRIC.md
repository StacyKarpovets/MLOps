# Соответствие критериям ДЗ 3

Короткая карта: раздел → доказательство → команда/файл.

| Раздел | Что подтверждает | Где смотреть |
|---|---|---|
| 1. Развёртывание (0,75) | Postgres, Qdrant, Jaeger, домен, app в compose; healthchecks; команды `up/health/seed/test/eval/load/down/clean`; данные сохраняются; E5-модель предзагружена офлайн | `compose.yaml`, `Dockerfile`, `Makefile`, `README.md`; `make up && make seed && make health && make test` |
| 2. RAG (1,25) | версии/чанки/scope, только current, старые версии удаляются, доступ до модели, E5 + BM25, `top_k=4`, `candidate_k=12`, источники `[doc@version]`, unknown/противоречия | `src/nimbusdesk/rag.py`, `vectors.py`, `tests/test_rag.py`, `eval-03`, `eval-05`, `cust-rag-01/02` |
| 3. Агент и инструменты (1,50) | 6 инструментов, pydantic `extra=forbid`, **рантайм-валидация результата по `TOOL_RESULT_SCHEMAS`** (`result_schema_violation`), tenant из токена, 404 на чужое, confirmation proposal, stale/409, лимиты, forced-tools off в eval, forbidden_tools, **проверка аргументов инструментов в eval по `ARG_MODELS`**; реальный eval tools 10/10 у обеих | `src/nimbusdesk/tools.py`, `proposals.py`, `security.py`, `tests/test_proposals.py`, `tests/test_tools_and_safety.py`, `tests/test_eval_contracts.py` |
| 4. Память (1,00) | Postgres — истина, Qdrant — индекс, семантический поиск E5, update/delete/stale, rebuild без удалённых, изоляция, реальный restart | `src/nimbusdesk/memory.py`, `tests/test_memory.py`, `artifacts/restart_demo.json`; `make restart-demo` |
| 5. Надёжность и бюджеты (1,25) | SSE, состояния, отмена, общий timeout, 429/5xx/timeout/vector_down/domain_error, lost-write, idempotency, бюджеты; 0 failed/limited, retries 12 только в fault-custom | `src/nimbusdesk/api.py`, `agent.py`, `llm.py`; `tests/test_cancel.py`, `test_tools_and_safety.py`, `cust-retry-*`, `cust-tools-02`, `cust-rag-03` |
| 6. Наблюдаемость (1,25) | trace_id, Jaeger + JSONL, parent-child спаны, **отдельный спан `retrieval.search`** с оценками/фильтрами/index_version, model/prompt/tokens/retries/cost/TTFT, 5 трасс (обычный, несколько инструментов, ошибка/доступ, лимит, инъекция), auth на `/traces` | `src/nimbusdesk/tracing.py`, `src/nimbusdesk/agent.py`, `artifacts/selected_traces.json`, `demo_traces.json` (`cd4cd53`); `/traces`, Jaeger |
| 7. Оценка и эксперимент (2,00) | 24 eval ×2 + 18 custom ×2 + 2 memory ×2 на `f88b317`, top-k k=4, факты строго по судье, цитаты раздельно, инструменты (+ **строгие эффекты: реальный ticket_id, fail на неизвестный эффект, удаление памяти, владелец/tenant тикета, аргументы tools**), память, доступ, full success, TTFT/токены/стоимость, baseline/candidate (одно изменение), judge + 13 ручных (13/13), нагрузка 1/4/8 для обеих; `tests/test_eval_contracts.py` | `reports/REPORT.md`, `artifacts/eval/final-cloudru/`, `compare-*.md`, `artifacts/load/final-cloudru/`, `manual_review_final.json`; `make eval`, `make compare`, `make recompute` |
| 8. Выпуск (1,00) | версии в `manifest`/`postprocess`, чистый провенанс (`cases_sha256` = выданные файлы), автоматические проверки провенанса, pre-release `make verify`/CI, реальный restart **памяти и диалога в Postgres/Docker** (`make restart-dialogue-demo`, `artifacts/restart_dialogue_demo.json`, `ok: true`), healthcheck app в compose, живая проверка команд (`artifacts/live_verification.txt`), откат (`rollback_demo.json`, `cd4cd53`), решение об **ограниченном выпуске candidate** | `reports/REPORT.md`, `reports/EXPERIMENT_PROTOCOL.md`, `.github/workflows/ci.yml`, `tests/test_artifacts_integrity.py`, `artifacts/rollback_demo.json`; `make verify` |

## Решение

Финальная проверка на `f88b317` (Cloud.ru/Qwen, prompt `2b97ec7e64ac`,
E5 `intfloat/multilingual-e5-small`, `candidate_k=12`, `agent.forced_policies:
false`): eval **43/48 vs 44/48** (89.6% vs 91.7%), facts **25/30 vs 26/30**,
top-k **16/16 = 16/16**, tools **10/10 = 10/10**, нарушения доступа/подтверждения/
запрещённые эффекты **0/0/0** у обеих; custom **32/36 = 32/36**, facts
**20/22 = 20/22**, `confirmation_issues=2` у обеих (общий провал `cust-retry-01`,
предложение не создано); память **4/4 = 4/4**; стоимость успешного сценария
2.364 vs 2.386 ₽ (+0.9%); нагрузка 30/30 на 1/4/8 у baseline и candidate.
Ручной аудит Qwen-судьи 13/13 (`manual_review_final.json`, включая `eval-06/1`,
где судья прав, а эвристика ошиблась). Критерии 1–3 и 5 протокола выполнены,
**критерий 4 нарушен** на нагрузке concurrency 1 (p95 TTFT 6616.0 vs 5630.7 мс,
+17.5%; p50 +19.3% при выборке 30), на 4/8 лучше/в пределах. С учётом этого и
того, что выигрыш на eval (+1/48, +1/30 факт) в пределах шума, принято решение
об **ограниченном выпуске candidate**: baseline — конфигурация по умолчанию и
откат, candidate включается явно для параллелизма ≥4 с мониторингом p95 TTFT на
c=1 и контролем `eval-02`/`eval-05`/`cust-retry-01`.
Все артефакты `final-cloudru/` перегенерированы на неизменённых выданных
данных; `manifest.cases_sha256` совпадает с файлами, ручных правок манифестов нет;
провенанс проверяется тестом `tests/test_artifacts_integrity.py`.
Тесты — **58 passed** (`make test`), 4 passed (`make release-check`); демо-трассы
перегенерированы (`make demo-traces`) плюс трасса восстановления после 429
(`artifacts/fault_retry_trace.json`, имитатор), реальный restart и rollback обновлены.

## Остаточные ограничения

Судья финального прогона — Qwen (та же модель, что агент), независимость
ограничена; ручной аудит 13/13 и исторический gpt-oss-аудит 12/13 сохранены.
Корпус мал (22 чанка), поэтому top-k=100% у обеих конфигураций не различает
семантику; E5 и `candidate_k=12` снимают насыщение пула, но нужен больший
корпус. Блокировки/semaphore in-process и домен в JSON — один воркер.
`eval-02`/`eval-05`/`cust-retry-01` — ошибки выбора/полноты модели при
`forced_policies=false`; пустые завершения провайдера дают fallback.
Выданные `data/cases_*.jsonl` и `tools/validate_data.py` не изменялись:
`restart_application` сохранён, eval трактует его как `new_client`; реальный
перезапуск — `make restart-demo` и `make restart-dialogue-demo` (Postgres/Docker, `ok: true`). Демо-трассы включают `limit` (`lowstep`,
состояние `limited`) и инъекцию.
