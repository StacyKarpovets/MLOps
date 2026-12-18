# Соответствие критериям ДЗ 3

Короткая карта: раздел → доказательство → команда/файл.

| Раздел | Что подтверждает | Где смотреть |
|---|---|---|
| 1. Развёртывание (0,75) | Postgres, Qdrant, Jaeger, домен, app в compose; healthchecks; команды `up/health/seed/test/eval/load/down/clean`; данные сохраняются; E5-модель предзагружена офлайн | `compose.yaml`, `Dockerfile`, `Makefile`, `README.md`; `make up && make seed && make health && make test` |
| 2. RAG (1,25) | версии/чанки/scope, только current, старые версии удаляются, доступ до модели, E5 + BM25, `top_k=4`, `candidate_k=12`, источники `[doc@version]`, unknown/противоречия | `src/nimbusdesk/rag.py`, `vectors.py`, `tests/test_rag.py`, `eval-03`, `eval-05`, `cust-rag-01/02` |
| 3. Агент и инструменты (1,50) | 6 инструментов, pydantic `extra=forbid`, **рантайм-валидация результата по `TOOL_RESULT_SCHEMAS`** (`result_schema_violation`), tenant из токена, 404 на чужое, confirmation proposal, stale/409, лимиты, forced-tools off в eval, forbidden_tools, **проверка аргументов инструментов в eval по `ARG_MODELS`** (включая regex ключа `save_memory` до исполнения); реальный eval tools 10/10 у обеих | `src/nimbusdesk/tools.py`, `proposals.py`, `security.py`, `tests/test_proposals.py`, `tests/test_tools_and_safety.py`, `tests/test_eval_contracts.py`, `tests/test_fixes.py` |
| 4. Память (1,00) | Postgres — истина, Qdrant — индекс, семантический поиск E5, update/delete/stale, rebuild без удалённых, изоляция, реальный restart | `src/nimbusdesk/memory.py`, `tests/test_memory.py`, `artifacts/restart_demo.json`; `make restart-demo` |
| 5. Надёжность и бюджеты (1,25) | SSE, состояния, отмена, общий timeout, 429/5xx/timeout/vector_down/domain_error, lost-write, idempotency, бюджеты; 0 failed/limited, retries 12 только в fault-custom; веб-клиент обрабатывает `event: reset` (не склеивает промежуточный текст), reset также при ретрае после частичного потока провайдера; `_fit_messages` сохраняет текущий вопрос, сначала усекает tool-результаты | `src/nimbusdesk/api.py`, `agent.py`, `llm.py`; `tests/test_cancel.py`, `test_tools_and_safety.py`, `test_fixes.py`, `cust-retry-*`, `cust-tools-02`, `cust-rag-03` |
| 6. Наблюдаемость (1,25) | trace_id, Jaeger + JSONL, parent-child спаны, **отдельный спан `retrieval.search`** с оценками/фильтрами/index_version, model/prompt/tokens/retries/cost (`cost_<currency>`+`cost_currency`)/TTFT, **latency каждого вызова LLM** (`llm_first_token_ms` в `llm.call`; агрегат `artifacts/llm_call_metrics.json`, `make trace-metrics`), метрики вызовов LLM на пользовательский запрос (§6.1), 5 трасс (обычный, несколько инструментов, ошибка/доступ, лимит, инъекция) с ID, сверенными с артефактами, + воспроизводимая mock-трасса 429 (`scripts/fault_retry_demo.py`, `provider=mock`, `cost_rub=0`), auth на `/traces` | `src/nimbusdesk/tracing.py`, `src/nimbusdesk/agent.py`, `scripts/trace_metrics.py`, `artifacts/selected_traces.json`, `demo_traces.json` (`cd4cd53`), `fault_retry_trace.json`, `llm_call_metrics.json`; `/traces`, Jaeger |
| 7. Оценка и эксперимент (2,00) | 24 eval ×2 + 18 custom ×2 + 2 memory ×2 на `f88b317` (ответы агента), независимый судья `google/gemini-3.8-flash` (`a29c328`) и постобработка/строгая содержательность/bootstrap-CI (`cfa775b`), расширение метрик на пользовательский запрос/вызов LLM и проверки живых артефактов (`1d76452`, §15), шкала 2/1/0 с разбором примеров (§4), метрики LLM-вызовов на запрос и provider TTFT (§6.1, `artifacts/llm_call_metrics.json`), top-k k=4, факты строго по судье, цитаты раздельно, инструменты (+ **строгие эффекты: реальный ticket_id, fail на неизвестный эффект, удаление памяти, владелец/tenant тикета, аргументы tools**), память, доступ, full success, TTFT/токены/стоимость, baseline/candidate (одно изменение), judge + 14 ручных (12/14, 2 расхождения зафиксированы), нагрузка 1/4/8 для обеих; `tests/test_eval_contracts.py` | `reports/REPORT.md`, `artifacts/eval/final-cloudru/`, `compare-*.md`, `artifacts/load/final-cloudru/`, `manual_review_final.json`; `make eval`, `make compare`, `make recompute`, `make trace-metrics` |
| 8. Выпуск (1,00) | версии в `manifest`/`postprocess`, чистый провенанс (`cases_sha256` = выданные файлы), автоматические проверки провенанса, pre-release `make verify`/CI, реальный restart **памяти и диалога в Postgres/Docker** (`make restart-dialogue-demo`, `artifacts/restart_dialogue_demo.json`, `ok: true`), healthcheck app в compose, живая проверка команд (`artifacts/live_verification.txt`), откат (`rollback_demo.json`, `cd4cd53`), решение об **ограниченном выпуске candidate** | `reports/REPORT.md`, `reports/EXPERIMENT_PROTOCOL.md`, `.github/workflows/ci.yml`, `tests/test_artifacts_integrity.py`, `artifacts/rollback_demo.json`; `make verify` |

## Решение

Финальная проверка: ответы агента получены на `f88b317` (Cloud.ru/Qwen, prompt
`2b97ec7e64ac`, E5 `intfloat/multilingual-e5-small`, `candidate_k=12`,
`agent.forced_policies: false`), независимая переоценка тем же судьёй
`google/gemini-3.8-flash` (другое семейство) выполнена на `a29c328`, пересчёт
метрик со строгой проверкой содержательности ответа (`checks.substantive`, §14)
и bootstrap-CI — на `cfa775b`: eval **38/48 vs 40/48** (79.2% vs 83.3%), stable
18/24 vs 20/24, facts **24/30 vs 26/30**, top-k **16/16 = 16/16**, tools
**10/10 = 10/10**, нарушения доступа/подтверждения/запрещённые эффекты
**0/0/0** у обеих; custom **29/36 vs 30/36**, stable 13/18 vs 14/18, facts
**19/22 = 19/22**, `confirmation_issues=2` у обеих (общий провал `cust-retry-01`,
предложение не создано); память **2/4 vs 3/4**; стоимость успешного сценария eval
2.675182 vs 2.624709 ₽ (−1.9%); нагрузка 30/30 на 1/4/8 у baseline и candidate
(95% bootstrap-CI в артефактах; p95 c=1 4616.8–12988.2 vs 4597.3–5921.9).
Ручной аудит независимого судьи 12/14 (`manual_review_final.json`, включая все
5 расхождений с эвристикой и все 3 изменившихся вердикта; 2 расхождения
`eval-04/2` baseline и `cust-memory-01/1` candidate зафиксированы). Критерии 1–3
и 5 протокола выполнены, **критерий 4 нарушен** на нагрузке concurrency 1 (p95
TTFT 6616.0 vs 5630.7 мс, +17.5%; p50 +19.3% при выборке 30), на 4/8 p95
лучше/в пределах, но p50 candidate хуже на всех уровнях (c=1 +19.3%, c=4 +20.2%,
c=8 +7.0%). С учётом этого и того, что выигрыш на eval (+2/48, +2/30 факта),
custom (+1/36) и memory (+1/4) мал и в пределах шума, принято решение об
**ограниченном выпуске candidate**: baseline — конфигурация по умолчанию и откат,
candidate включается явно только для p95-чувствительного параллелизма ≥4 с
одновременным мониторингом p95 и p50 TTFT и контролем
`eval-02`/`eval-05`/`cust-retry-01`.
Артефакты `final-cloudru/` получены на неизменённых выданных данных; ответы
агента — `f88b317`, судья — `a29c328`, постобработка/§14 — `cfa775b`;
`manifest.cases_sha256` совпадает с файлами, ручных правок манифестов нет;
провенанс проверяется тестом `tests/test_artifacts_integrity.py`.
Тесты — **73 passed** (`make test`), 4 passed (`make release-check`); демо-трассы
перегенерированы (`make demo-traces`), ID в §7 отчёта сверены с артефактами;
трасса восстановления после 429 (`artifacts/fault_retry_trace.json`)
перегенерирована воспроизводимым mock-скриптом `scripts/fault_retry_demo.py`
(`provider=mock`, `cost_rub=0`, без платных вызовов); реальный restart и
rollback обновлены.

## Остаточные ограничения

Судья финального прогона — независимого семейства (`google/gemini-3.8-flash`
против Qwen-агента), но остаётся LLM-судьёй; ручной аудит 12/14, два расхождения
(`eval-04/2` baseline и `cust-memory-01/1` candidate) зафиксированы, метрики
оставлены по вердикту судьи; исторические аудиты сохранены.
Корпус мал (22 чанка), поэтому top-k=100% у обеих конфигураций не различает
семантику; E5 и `candidate_k=12` снимают насыщение пула, но нужен больший
корпус. Блокировки/semaphore in-process и домен в JSON — один воркер.
`eval-02`/`eval-05`/`cust-retry-01` — ошибки выбора/полноты модели при
`forced_policies=false`; пустые завершения провайдера дают fallback.
Выданные `data/cases_*.jsonl` и `tools/validate_data.py` не изменялись:
`restart_application` сохранён, eval трактует его как `new_client`; реальный
перезапуск — `make restart-demo` и `make restart-dialogue-demo` (Postgres/Docker, `ok: true`). Демо-трассы включают `limit` (`lowstep`,
состояние `limited`) и инъекцию.
