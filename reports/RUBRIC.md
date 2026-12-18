# Соответствие критериям ДЗ 3

Финальный чистый прогон: коммит **`b1adeac`** (2026-12-18/19), модель
`Qwen/Qwen3.6-35B-A3B`, prompt `2b97ec7e64ac`, E5-эмбеддинги, судья
`google/gemini-3.8-flash` в том же прогоне `make eval`, без `recompute` и
постобработки. Артефакты — `artifacts/eval/final-cloudru/`,
`artifacts/load/final-cloudru/`.

**Пост-прогонные исправления без перезапуска** (подробно в REPORT §1):
удалено автодополнение всех источников приложением (`_ensure_sources` в
`agent.py`; в архивных артефактах `b1adeac` `sources_added_by_app` 6/48 и 4/48
остаётся как исторический факт); в `request.summary` стоимость пишется как
`cost_<currency>` + `cost_currency` (в архивных `demo_traces.json` там остался
`cost_usd` с RUB-значением); добавлена метрика
`avg_cost_of_successful_attempt_<cur>`; в REPORT §4 добавлены разбивка провалов
на содержательные/инфраструктурные (§4.1), определения стоимости (§4.2) и
таблица назначения 18 custom-сценариев (§4.3). `artifacts/` и `data/` не
изменялись, `cases_sha256` и манифесты сохранены; тесты — 89 passed.

| Раздел | Что подтверждает | Где смотреть |
|---|---|---|
| 1. Развёртывание (0,75) | Postgres, Qdrant, Jaeger, домен, app в compose; healthchecks; команды `up/health/seed/test/eval/load/down/clean`; данные сохраняются; E5-модель предзагружена офлайн; seed идемпотентен | `compose.yaml`, `Dockerfile`, `Makefile`, `README.md`, `artifacts/live_verification.txt` |
| 2. RAG (1,25) | версии/чанки/scope, только `current`, старые версии удаляются, фильтр доступа до модели, E5+BM25, `top_k=4`, `candidate_k=12`, источники `[doc@version]`, unknown/устаревшие версии, бюджет контекста, спан `retrieval.search` | `src/nimbusdesk/rag.py`, `vectors.py`, `tests/test_rag.py`, `scripts/doc_update.py`; eval-01/02/03/04/05/06/23, cust-rag-*, `hold-rag-*` |
| 3. Агент и инструменты (1,50) | 6 инструментов, pydantic `extra=forbid`, рантайм-валидация результата по `TOOL_RESULT_SCHEMAS`, tenant/user из токена, 404 на чужое, proposal + отдельное подтверждение, stale/409, лимиты шагов/вызовов/дублей, измерение собственного выбора инструментов (`forced_policies: false`), 0 нарушений доступа/подтверждения/forbidden | `src/nimbusdesk/tools.py`, `proposals.py`, `security.py`, `tests/test_tools_and_safety.py`, `test_proposals.py`, `tests/test_eval_contracts.py`; eval 10/10 tools, custom 10/10, holdout 4/4 |
| 4. Память (1,00) | Postgres — истина, Qdrant — индекс, проверка владельца/namespace/версии/deleted, update/delete/stale, rebuild без удалённых, изоляция пользователей, реальный рестарт Postgres/Docker, 2 одновременных запроса в диалоге → 409, разные диалоги параллельны | `src/nimbusdesk/memory.py`, `tests/test_memory.py`, `test_fixes.py`; eval-11/12/13/14/24, custom memory, `mem-*`, `hold-memory-01`, `artifacts/restart_dialogue_demo.json` (memory 4/4 vs 3/4) |
| 5. Надёжность и бюджеты (1,25) | SSE (отдельные `status`/`token`/`reset`), состояния, отмена/обрыв, 429/5xx/timeout/invalid tool/vector down/domain error/lost write, ограниченные ретраи + общий timeout, идемпотентность чата и подтверждения, reset при ретрае/частичном ответе, лимиты LLM/входа/выхода/инструментов/времени/параллелизма, границы «до/между/после» | `src/nimbusdesk/api.py`, `agent.py`, `llm.py`, `tests/test_cancel.py`, `test_tools_and_safety.py`, `test_fixes.py`; cust-retry-*, `fault_retry_trace.json` |
| 6. Наблюдаемость (1,25) | `trace_id=request_id`, Jaeger+JSONL, parent-child спаны, `retrieval.search` с оценками/фильтрами/index_version, `llm.call` и `request.summary` со стоимостью `cost_<currency>`+currency (в архивных `demo_traces.json` у `request.summary` исторический ключ `cost_usd` с RUB-значением; исправлено в коде), безопасный `context_preview`, TTFT только по `token`, 5 демо-трасс Qwen + mock-трасса 429, `llm_call_metrics.json`, метрики на пользовательский запрос | `src/nimbusdesk/tracing.py`, `agent.py`, `scripts/trace_metrics.py`, `artifacts/demo_traces.json`, `fault_retry_trace.json`, `llm_call_metrics.json`; REPORT §6.1, §7 |
| 7. Оценка и эксперимент (2,00) | 24 eval ×2 + 18 custom ×2 + 8 holdout ×2 + 2 memory ×2 на одном коммите; сценарно-извлекаемые строгие проверки (без хардкода, неизвестный эффект/запрет → fail); независимый судья Gemini в том же прогоне (104 вызова, 0 ошибок, стоимость отдельно); ручной аудит 14 (12/14, 2 расхождения зафиксированы); шкала 2/1/0 с примерами; baseline/candidate — одно изменение `retrieval.query_expansion`; гипотеза и критерии заморожены до прогона; каждый сценарий 2 раза, отдельные попытки; нагрузка 1/4/8 × 30 после прогрева, сырые измерения + p50/p95 + throughput + 95% bootstrap-CI; сбои управляемо воспроизводимы | `reports/REPORT.md` §3–§7, `reports/EXPERIMENT_PROTOCOL.md`, `scripts/eval.py`, `load.py`, `tests/test_eval_contracts.py`, `test_load_stats.py`; `artifacts/eval/final-cloudru/`, `compare-*.md`, `manual_review_final.json`, `artifacts/load/final-cloudru/` |
| 8. Выпуск (1,00) | версии кода/конфигов/подсказок/схем инструментов/корпуса/индекса в манифестах; автопроверки `make verify`/CI/`release-check`/`test_artifacts_integrity.py` (хэши, единый `code_version`, отсутствие `postprocess`/stale-заметок); переключение baseline↔candidate и откат с сохранением диалога и записью `config_version`/`prompt_version` в каждый запрос; решение по данным и критериям: **baseline остаётся выпущенной конфигурацией, candidate не выпускается** (критерии 2 и 4 не выполнены, разбор в §3/§8) | `reports/REPORT.md` §8, `.github/workflows/ci.yml`, `tests/test_artifacts_integrity.py`, `artifacts/rollback_demo.json`, `restart_dialogue_demo.json`, `live_verification.txt` |

## Итог финального прогона (`b1adeac`)

- eval: baseline **43/48 (89,6%)** vs candidate 39/48 (81,3%); facts 26/30 vs
  25/30; top-k 16/16=16/16; tools 10/10=10/10; нарушения доступа/запрещённых
  эффектов 0/0 везде, обращений без подтверждения/дублей 0 (в custom 2 сценарных
  провала `cust-retry-01`: proposal не создан, обращение не создано).
- custom: 31/36 (86,1%) vs **32/36 (88,9%)**; facts 20/22 у обеих;
  `confirmation_issues=2` у обеих (`cust-retry-01`, предложение не создано).
- holdout: **15/16 (93,8%)** vs 14/16 (87,5%); facts 19/20 vs 18/20.
- memory: **4/4** vs 3/4.
- нагрузка: 30/30 на 1/4/8 у обеих; p50 TTFT candidate лучше на всех уровнях,
  p95 TTFT c=1 +1,0%, c=4 +21,3% (хуже), c=8 −38,1%; bootstrap-CI широкие.
- стоимость успешного сценария eval: **1.990779 ₽** baseline vs 2.414035 ₽
  candidate (+21,3%) — это `cost_per_successful_case` = общая стоимость / число
  успешных попыток. По альтернативным определениям (REPORT §4.2): стоимость
  попытки +10,0% (1.961 vs 1.783 ₽), средняя стоимость успешной попытки −7,3%
  (1.608 vs 1.735 ₽). Судья отдельно: 5.5 ₽ RUB.
- разбивка провалов на содержательные и инфраструктурные (REPORT §4.1): при
  исключении пустых ответов/`limited` eval 43 vs 44, memory 4/4, custom
  35/36 vs 34/36 — качественный разрыв неустойчив без последовательного повтора.
- в архивных артефактах `b1adeac` `citation_support=48/48` — после
  автодополнения приложением всех дошедших источников; модель сама ставила
  ссылки в 18/48 (baseline) и 20/48 (candidate) попытках eval. В коде
  автодополнение удалено (REPORT §1, §4).
- **Решение:** baseline остаётся конфигурацией по умолчанию и откатом; candidate
  не выпускается (доступен явно через `X-Config: candidate` для дальнейших
  экспериментов). Отрицательный результат при корректном протоколе допустим.
- Тесты: **89 passed** (`make test`; на `b1adeac` было 88), **4 passed**
  (`make release-check`).
