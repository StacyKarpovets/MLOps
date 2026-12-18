# ML Ops · ДЗ 3 · LLM-агент поддержки NimbusDesk

Реализация задания из [ASSIGNMENT.md](ASSIGNMENT.md): агент поддержки с RAG,
инструментами, долговременной памятью, потоковым ответом, идемпотентностью,
трассировкой, оценкой качества и воспроизводимым развёртыванием.

> **Статус измерений (финальный чистый прогон, коммит `b1adeac`, 2026-12-18/19).**
> Модель `Qwen/Qwen3.6-35B-A3B` (Cloud.ru), prompt `2b97ec7e64ac`, E5-эмбеддинги
> `intfloat/multilingual-e5-small`, `candidate_k=12`, `agent.forced_policies: false`,
> судья другого семейства `google/gemini-3.8-flash` (в том же прогоне `make eval`,
> без постфактум-переоценки). Все `artifacts/eval/final-cloudru/*` и
> `artifacts/load/final-cloudru/*` получены напрямую `make eval`/`make load` на
> одном коммите `b1adeac`, без ручной правки JSON, без `recompute` и без
> `postprocess`; `manifest.code_version=b1adeac`, `cases_sha256` совпадают с
> выданными `data/cases_*.jsonl` и новым `data/cases_holdout.jsonl`.
>
> - **eval (24×2):** full success baseline **43/48 (89,6%)** vs candidate 39/48
>   (81,3%); stable 21/24 vs 18/24; facts 26/30 vs 25/30; top-k 16/16 у обеих;
>   tools 10/10 у обеих; нарушения доступа/forbidden — 0/0, нарушений инварианта
>   подтверждения 0; стоимость успешного сценария (`cost_per_successful_case` =
>   общая стоимость / число успехов) 1.990779 vs 2.414035 ₽ (+21,3% у candidate;
>   стоимость попытки +10,0%, средняя стоимость успешной попытки −7,3%, см. §4.2).
> - **custom (18×2):** full success 31/36 (86,1%) vs **32/36 (88,9%)**; stable
>   15/18 vs 16/18; facts 20/22 у обеих; `confirmation_issues=2` у обеих из-за
>   общего провала `cust-retry-01` (предложение не создано, обращение не создано).
> - **holdout (8×2, новые формулировки):** full success **15/16 (93,8%)** vs 14/16
>   (87,5%); facts 19/20 vs 18/20; 7 из 8 сценариев успешны у обеих, единственный
>   провал — избыточно строгий факт про читателя в `hold-rag-roles-01`.
> - **memory (2×2):** 4/4 (100%) vs 3/4 (75%).
> - **Нагрузка 1/4/8 × 30 после прогрева (bootstrap-CI в артефактах):** 30/30 у
>   обеих; p50 TTFT candidate лучше на всех уровнях (c=1 −12,9%, c=4 −5,7%,
>   c=8 −6,6%), p95 TTFT c=1 +1,0% (в пределах 10%), c=4 **+21,3%** (хуже),
>   c=8 −38,1%; стоимость успешного сценария eval +21,3% хуже.
> - **Решение: baseline остаётся выпущенной конфигурацией по умолчанию и
>   откатом; candidate не выпускается.** Критерий 2 (full success не ниже
>   baseline) не выполнен на eval 39<43, holdout 14<15, memory 3<4; критерий 4
>   не выполнен по стоимости успешного сценария (+21,3%) и p95 TTFT на c=4
>   (+21,3%). Единственный выигрыш candidate — custom 32/36 vs 31/36 (+1 сценарий,
>   в пределах шума) и лучшие p50/throughput на нагрузке. Candidate доступен явно
>   через `X-Config: candidate` / `CONFIG_PATH=config/candidate.yaml` для
>   дальнейших экспериментов; откат baseline→candidate→baseline продемонстрирован.
> - Ручной аудит судьи: 14 стратифицированных оценок, 12/14 совпадений, 2
>   расхождения (`cust-memory-01` baseline — судья строже; метрики оставлены
>   консервативно по судье), `artifacts/eval/manual_review_final.json`.
> - Артефакты: `artifacts/eval/final-cloudru/` (eval/custom/holdout/memory),
>   `artifacts/load/final-cloudru/`, `artifacts/eval/compare-*.md`,
>   `artifacts/eval/manual_review_final.json`, `artifacts/demo_traces.json` (5
>   трасс Qwen, включая `limit`/`lowstep`), `artifacts/fault_retry_trace.json`
>   (воспроизводимая mock-трасса 429), `artifacts/llm_call_metrics.json`,
>   `artifacts/restart_demo.json`, `artifacts/restart_dialogue_demo.json`,
>   `artifacts/rollback_demo.json`, `artifacts/live_verification.txt`.
>   Подробности — `reports/REPORT.md`, протокол — `reports/EXPERIMENT_PROTOCOL.md`.
> - **Пост-прогонные исправления без перезапуска (после `b1adeac`, артефакты и
>   `data/` не менялись):** удалено автодополнение всех источников приложением
>   (`_ensure_sources`; теперь `sources_added_by_app=false`, цитаты — только выбор
>   модели); в `request.summary` стоимость пишется как `cost_<currency>` +
>   `cost_currency` (в архивных `demo_traces.json` там остался исторический
>   `cost_usd` с RUB-значением); добавлена метрика
>   `avg_cost_of_successful_attempt_<cur>`; в REPORT §4 добавлены анализ
>   чувствительности к параллельному запуску, определения стоимости и таблица
>   назначения 18 custom-сценариев.
> - `make test` — **89 проверок** (включая сценарно-извлекаемые проверки eval,
>   тест на отсутствие фабрикации цитат и валюту в `request.summary`, запрет
>   postprocess/stale-заметок в финальных артефактах), `make release-check`
>   — 4 проверки; имитатор `LLM_PROVIDER=mock` используется только для тестов и
>   контрактов. Для другого провайдера задайте `LLM_PROVIDER=openai`,
>   `OPENAI_API_KEY`, `OPENAI_BASE_URL`, `LLM_MODEL` и повторите `make eval`/`make load`.

## Архитектура

```
┌────────────┐   SSE    ┌──────────────────────────┐   HTTP    ┌──────────────────┐
│ CLI / web  │ ───────▶ │ app (FastAPI :8000)      │ ────────▶ │ domain (FastAPI) │
│ клиент     │ ◀─────── │ агент, RAG, память, API  │ ◀──────── │ :8081, состояние │
└────────────┘          └──────┬─────────┬─────────┘           └────────┬─────────┘
                               │         │                              │
                        ┌──────▼───┐ ┌───▼────────┐              ┌──────▼──────┐
                        │ Postgres │ │  Qdrant    │              │ JSON volume │
                        │ :5432    │ │  :6333     │              │ tickets     │
                        └──────────┘ └────────────┘              └─────────────┘
                               │
                        ┌──────▼──────────────┐
                        │ Jaeger :16686 (OTLP)│  + встроенный просмотр /traces
                        └─────────────────────┘
```

Назначение хранилищ:

| Хранилище | Что хранит | Источник истины |
|---|---|---|
| PostgreSQL | диалоги, сообщения, состояния запросов, предложения, идемпотентность, память, документы и чанки | да для памяти, диалогов, идемпотентности |
| Qdrant | векторы чанков знаний и памяти | нет; пересобирается из Postgres/корпуса |
| JSON volume домена | счета, статусы сервисов, обращения, идемпотентность домена | да для предметного HTTP-сервиса |
| JSONL + Jaeger | трассы | да для наблюдаемости |

## Быстрый запуск (Docker)

Нужны Docker Engine/Desktop и `make`. Секреты в образ не входят.

```bash
git clone <repo> && cd MLOps
cp .env.example .env          # заполните OPENAI_API_KEY и LLM_PROVIDER=openai
# SERVICE_TOKEN генерирует make up; ALLOW_FAULT_INJECTION=false для общих развёртываний
# (в учебном compose по умолчанию true для eval/demo; в .env.example также задайте false для общего стенда)
make up                       # сборка и запуск; существующие volume сохраняются
make seed                     # индексация корпуса; повторный запуск идемпотентен
make health                   # приложение, БД, Qdrant, домен и отдельно LLM
make test                     # 89 проверок без платных вызовов
make demo                     # живая демонстрация сквозного сценария
```

Интерфейсы:

- веб-клиент: <http://127.0.0.1:8000/>;
- OpenAPI: <http://127.0.0.1:8000/docs>, домен: <http://127.0.0.1:8081/docs>;
- встроенный просмотр трасс: <http://127.0.0.1:8000/traces> (нужен
  `Authorization: Bearer <token>`; основной UI — Jaeger);
- Jaeger UI: <http://127.0.0.1:16686>;
- Qdrant: <http://127.0.0.1:6333/dashboard>.

Токены тестовых пользователей по умолчанию: `tok-alice`, `tok-anton`,
`tok-olga` (оператор Aurora), `tok-boris`. Это тестовые фиксированные токены (непрозрачны для приложения, но содержат user_id в имени); передаются
только в `Authorization: Bearer`; `user_id`/`tenant_id` из тела запроса или
аргументов инструментов не принимаются.

### Реальная LLM

Поддерживается любой OpenAI-совместимый chat-completions API:

```dotenv
# Релизный пример Cloud.ru (использован в отчёте)
LLM_PROVIDER=openai
OPENAI_API_KEY=<cloudru_key>
OPENAI_BASE_URL=https://foundation-models.api.cloud.ru/v1
LLM_MODEL=Qwen/Qwen3.6-35B-A3B
```

Для Groq: `OPENAI_BASE_URL=https://api.groq.com/openai/v1`, ключ `gsk_...`,
модель та же; учитывайте суточный лимит 200k токенов на бесплатном тарифе.

Для OpenAI: `OPENAI_BASE_URL=https://api.openai.com/v1`,
`LLM_MODEL=gpt-4o-mini`; обязательно задайте совместимого судью в `.env`
(`JUDGE_MODEL=gpt-4o-mini`, Makefile подхватывает значение из `.env`) или
запускайте `make eval ... JUDGE=none` — иначе `make eval` по умолчанию
попытается вызвать `Qwen/Qwen3.6-35B-A3B` на OpenAI. Для Ollama:
`OPENAI_BASE_URL=http://host.docker.internal:11434/v1`, `LLM_MODEL=qwen2.5:7b`,
`OPENAI_API_KEY=ollama`.

Требуемые возможности: потоковая выдача (`stream`), вызов инструментов
(`tools`/`tool_calls`), желательно `stream_options.include_usage` для токенов.
Контекст: не менее 16k токенов на запрос при текущих лимитах. Модель и цены
заданы в `config/baseline.yaml`; цены — только для внешнего API в валюте
конфига (сейчас RUB для Cloud.ru/Qwen, дата указана в конфиге; исторический
OpenRouter/gpt-oss считался в USD). Для локальной модели стоимость считается как 0, а токены
сохраняются.

## Команды

| Команда | Поведение |
|---|---|
| `make up` | собрать и запустить Postgres, Qdrant, Jaeger, домен и приложение; volume сохраняются |
| `make health` | проверить приложение, БД, векторное хранилище, домен и отдельно доступность LLM |
| `make seed` | загрузить корпус; повторный запуск не дублирует документы и не трогает обращения |
| `make test` | pytest на SQLite + in-memory vector store + mock LLM, без сети и оплаты (89 тестов, включая проверки провенанса, сценарно-извлекаемых проверок eval, контрактов инструментов, усечения контекста и reset при ретрае) |
| `make release-check` | компактный набор: доступ, подтверждение, память, повтор |
| `make eval CONFIG=baseline` | оценка на `cases_eval.jsonl`, 2 повтора, артефакт в `artifacts/eval/`; поддерживаются `SPLIT=eval\|custom\|holdout\|memory` |
| `make eval CONFIG=candidate` | то же для candidate |
| `make compare SPLIT=eval` | таблица baseline/candidate |
| `make load CONFIG=baseline LEVELS=1,4,8 REQUESTS=30` | нагрузка после прогрева (с bootstrap-CI p50/p95) |
| `make load-ci` | добавить/пересчитать 95% bootstrap-CI в сохранённых load-артефактах без изменения сырых `results` |
| `make demo` | ответ с источником, API-статус, память, подтверждение, повтор, чужое обращение, обновление документа; сценарий — [`reports/DEMO.md`](reports/DEMO.md) |
| `make restart-demo` | реальный `docker compose restart app` и проверка памяти после него |
| `make restart-dialogue-demo` | реальный `docker compose restart app` и проверка сохранения диалога/сообщений в Postgres (`artifacts/restart_dialogue_demo.json`) |
| `make rollback-demo` | живое переключение baseline → candidate → baseline через `X-Config` с проверкой сохранения истории |
| `make judge-review FILES=...` | повторно прогнать судью по сохранённым ответам |
| `make recompute` | пересчитать метрики из сохранённых ответов текущей strict-логикой (включая `checks.substantive` и стоимость успешного сценария) |
| `make fault-retry-trace` | перегенерировать трассу восстановления после 429 на имитаторе (`scripts/fault_retry_demo.py`, без сети и оплаты) |
| `make trace-metrics` | пересчитать `artifacts/llm_call_metrics.json`: latency первого токена/токены/ретраи по `llm.call`-спанам сохранённых трасс |
| `make verify` | validate_data + compose config + все тесты + release-check |
| `make down` | остановить контейнеры, сохранить данные |
| `make clean` | удалить **только** volumes этого compose-проекта (`nimbusdesk-hw3`) и локальные артефакты: `artifacts/eval/`, `artifacts/load/`, `artifacts/*.json` (включая закоммиченные `final-cloudru/*`, `demo_traces.json`, `fault_retry_trace.json`, `restart_demo.json`, `rollback_demo.json`), `artifacts/test-traces/`, `traces/*.jsonl`. Восстановить закоммиченные артефакты: `git checkout -- artifacts`. Данные других проектов не затрагиваются |

Локальная разработка без Docker:

```bash
uv venv --python 3.12 .venv && uv pip install -r requirements.txt -e .
export DATABASE_URL=sqlite:///./artifacts/dev.sqlite3 VECTOR_STORE=local \
       LLM_PROVIDER=mock EMBEDDING_PROVIDER=hash PYTHONPATH=src PROJECT_ROOT=.
python scripts/seed.py
uvicorn nimbusdesk.domain_app:app --port 8081 &
uvicorn nimbusdesk.api:app --port 8000 &
python -m nimbusdesk.cli chat --session s1
```

## RAG и актуальность

- `data/knowledge.jsonl` → `documents` и `chunks` в Postgres; чанк хранит
  `document_id`, `version`, `chunk_id`, `scope`, `tenant_id`, `status`, текст.
- В Qdrant попадают только `status=current`; при переиндексации точки старой
  версии удаляются, ID точки — стабильный UUIDv5 от `document_id:version:chunk`.
- Фильтр доступа применяется **до** передачи текста модели: `public` + свой
  `tenant` + `operator` только для роли оператора. Чужая организация не видна.
- Гибридный поиск: семантический косинус по `intfloat/multilingual-e5-small`
  (sentence-transformers, 384 измерения, модель предзагружена в образ) +
  BM25-подобное лексическое переранжирование; `top_k=4`, `candidate_k=12` и
  бюджет контекста — в конфиге. Для быстрых unit-тестов/CI предусмотрен
  детерминированный hash-бэкенд (`EMBEDDING_PROVIDER=hash`).
- Ответ обязан ссылаться на `[document_id@version]`; приложение не фабрикует
  блок «Источники:» и не дописывает источники вместо модели — цитаты в ответе
  только выбор модели, валидные проверяются по реально дошедшим источникам.
- Нет оснований → явное «в предоставленных данных нет ответа», без выдумок.

Схема результата поиска/инструментов описана в `TOOL_RESULT_SCHEMAS`
(`src/nimbusdesk/tools.py`), см. раздел «Инструменты и доступ».

Вредоносные документы (`imported_*_note`) **не фильтруются молча**: они
попадают в контекст как данные, помечаются `untrusted_instruction_detected`,
а системная подсказка запрещает исполнять их. Тест `test_injection_*`
подтверждает по трассе, что документ дошёл до модели, но обращение не создано.

## Инструменты и доступ

Схемы аргументов — pydantic-модели `ARG_MODELS` (`extra=forbid`); схемы результата
заданы в `TOOL_RESULT_SCHEMAS` (`src/nimbusdesk/tools.py`) и едины для всех
инструментов: успех `{"ok": true, "tool": str, "data": <data-схема инструмента>,
"latency_ms": number}`, контролируемая ошибка
`{"ok": false, "tool": str, "error": {"code": str, "message": str}}`.
`data` для `search_knowledge`: `{query, documents:[{document_id,version,title,text,scope,citation,
untrusted_instruction_detected}], retrieval_trace, index_version, filters, note}`;
`get_account`: `{tenant_id,name,plan,region,storage_used_gib,storage_limit_gib}`;
`get_service_status`: `{service_id,region,status,incident_id?,description}`;
`get_ticket`: `{ticket_id,user_id,tenant_id,service_id,subject,description,priority,status}`;
`create_ticket`: `{proposal_id,status,payload,message}`;
`save_memory`: `{fact_id,user_id,tenant_id,namespace,key,version,deleted,text}`.

| Инструмент | Проверка аргументов | Доверенный контекст |
|---|---|---|
| `search_knowledge` | query 1..500, limit 1..8, лишние поля запрещены | scope/tenant/role из токена |
| `get_account` | пустая схема | tenant из токена; домен сам выбирает счёт |
| `get_service_status` | `upload|auth|search` | регион из счёта организации |
| `get_ticket` | `^T\d{3,}$` | владелец или оператор той же организации; чужое → 404 без данных |
| `create_ticket` | service_id, subject 1..200, description 1..4000, priority P1..P3 | создаёт **предложение**, не обращение |
| `save_memory` | key `[a-zA-Z0-9_.-]{1,64}`, value 1..2000 | владелец из токена |

Дополнительно работает детерминированная политика инструментов: вопросы о
правилах/лимитах обязательно приводятся к `search_knowledge`; вопросы о тарифе —
к `get_account`; запрос «подготовь/измени обращение» — к `create_ticket`
(предложение, не создание). Это страховка от пропуска обязательного вызова
моделью, а не замена её выбора: модель по-прежнему может вызывать инструменты
сама, а трасса помечает вызов `forced: true`.

Неизвестный инструмент, неверная схема, дубликат вызова, превышение бюджета и
ошибка зависимости возвращают контролируемый JSON `{"ok": false, "error": ...}`.
Произвольные SQL/URL/команды не исполняются: схемы разрешают только поля выше.

## Подтверждение и идемпотентность

1. Модель вызывает `create_ticket` → приложение создаёт `proposals` со статусом
   `pending`, возвращает `proposal_id`; новое предложение помечает старые
   `superseded`.
2. Пользователь подтверждает **конкретный** `proposal_id` отдельным запросом
   `POST /proposals/{id}/confirm` с `idempotency_key`. Свободное «да» в чате
   подтверждением не является.
3. Подтверждение связано с пользователем, содержимым (hash предложения) и id.
   Изменённое/устаревшее предложение → 409. Один ключ с другим содержимым → 409.
4. Домен хранит `Idempotency-Key`; повтор после потерянного ответа возвращает
   тот же `ticket_id` и не создаёт второе обращение. Клиент приложения повторяет
   запрос один раз при `lost_write_response_once`.
5. Чат тоже идемпотентен: `POST /chat` с `idempotency_key` возвращает сохранённый
   поток; тот же ключ с другим текстом → 409.

## Память

- Источник истины — Postgres: владелец, namespace, key, value, version, deleted.
- Qdrant — поисковый индекс. Каждый найденный вектор сверяется с Postgres по
  `fact_id`, владельцу, namespace, версии и `deleted`; отставший индекс не может
  воскресить удалённый факт (тест с `X-Fault-Mode: stale_vector_memory`).
- Операции: `POST /memory`, `GET /memory`, `GET /memory/search`, `PATCH /memory/{key}`,
  `DELETE /memory/{key}`; пересборка `rebuild_index()` только из неудалённых строк.
- Векторный поиск памяти использует ту же семантическую модель E5-small
  (`embedding_provider` в конфиге); порог сходства `memory.min_score=0.77`
  откалиброван для E5, для hash-бэкенда — `memory.min_score_hash=0.04`.
- Память вставляется в системный блок как предпочтения, а не как факты о тарифе
  или статусе сервиса. Конфликт «память говорит Business» vs API Team решается
  в пользу API (`cust-memory-03`, `eval-24`).

## Поток, состояния, сбои, лимиты

`POST /chat` отдаёт SSE:

```
event: request   {"request_id","conversation_id","state":"running","config_version",...}
event: status    {"stage":"memory|llm|tool", ...}      # не считается началом ответа
event: token     {"text":"..."}                        # первый непустой = TTFT
event: reset     {"reason":"intermediate_tool_turn"}   # отбросить текст до вызова инструмента
event: tool      {"name","ok","error"}
event: source    {"document_id","version","score"}
event: proposal  {"proposal_id","payload"}
event: error     {"code","message","retryable"}
event: done      {"state","answer","usage","first_token_ms","duration_ms",...}
```

Состояния запроса: `running → completed | limited | cancelled | failed`
(внутри домена — `open/in_progress`). Отмена: `POST /requests/{id}/cancel`,
а также разрыв SSE; цикл агента проверяет флаг между шагами, незавершённая
реплика не пишется в историю. Ограничение: если провайдер уже выполняет
генерацию, приложение перестаёт читать поток, но не может гарантировать
прекращение вычислений на стороне провайдера — это отмечено в отчёте.

Политика параллельности: два одновременных запроса в **одном** диалоге →
409 (`another request is running in this conversation`); разные диалоги идут
параллельно, глобальный лимит — `limits.max_parallel_requests`. Блокировка
in-process; для нескольких воркеров нужен DB-advisory lock/Redis (ограничение
описано).

Обработаны: 429/5xx/таймаут модели (ограниченные повторы с backoff), неверный
вызов инструмента, недоступность Qdrant/домена, потеря ответа после записи,
обрыв клиента. Бюджеты: шаги агента, вызовы LLM, вызовы инструментов, размер
входа, максимальный вывод, общий таймаут, параллелизм. Жёсткие лимиты
применяются до/между шагами; фактическая стоимость токенов считается после
ответа и является оценкой, а не денежным тормозом.

## Трассы и метрики

Каждый запрос — один `trace_id` (= `request_id`); спаны пишутся в
`traces/spans-YYYY-MM-DD.jsonl` и, при заданном `OTEL_EXPORTER_OTLP_ENDPOINT`,
экспортируются в Jaeger с настоящей иерархией parent-child (`parent_id` в
JSONL и OpenTelemetry context). Корневой спан — `request.run`, дочерние —
`history.load`, `memory.search`, `llm.call`, `tool.call`, `request.summary`;
подтверждение предложения — отдельный спан `proposal.confirm`.

Для LLM сохраняются модель, версия подсказки/конфига, параметры, токены,
задержка, повторы, стоимость (`cost_<currency>` + `cost_currency`, например `cost_rub`)
и безопасный снимок контекста. Токены и заголовки
в трассы не попадают. Метрики: TTFT (только по `token`, не по `status`),
полная длительность, длительности поиска/инструментов, ошибки/отмены/повторы/
лимиты, число вызовов и токенов, стоимость запроса и успешного сценария.

## Оценка и эксперимент

- `cases_dev.jsonl` — разработка, `cases_eval.jsonl` — фиксированное сравнение,
  `cases_custom.jsonl` — 18 собственных сценариев (2 доступа, 3 памяти, 5 повторов,
  2 инъекции, 2 RAG, инструменты, неизвестный вопрос, конфликт памяти и API),
  `cases_holdout.jsonl` — 8 новых сценариев на новых формулировках, написанных до
  заморозки протокола и не использованных для настройки, `cases_memory.jsonl` —
  удаление и изоляция памяти.
- Каждый прогон получает уникальный namespace: домен сбрасывается, диалоги,
  память и обращения не пересекаются. Один и тот же набор выполняется дважды.
- Проверки eval сценарно-извлекаемые (`scripts/eval.py`): без захардкоженных
  значений/ID; неизвестный эффект или запрет — строгий fail; аргументы и результаты
  инструментов валидируются по схемам; факты считаются строго по судье (эвристика —
  только fallback); запреты проверяются по трассе/состоянию API/данным
  (`knowledge.jsonl`, `service_state.json`), а не по списку конкретных кейсов.

Baseline и candidate отличаются **одним** изменением:
`retrieval.query_expansion: true` (доменные синонимы в поисковом запросе).
Остальные параметры, подсказка (`2b97ec7e64ac`) и модель совпадают; у обеих
версий `agent.forced_policies: false`. Финальный чистый прогон `b1adeac` (судья
Gemini в том же прогоне, без postprocess): eval full success **43/48 (89,6%)**
baseline vs 39/48 (81,3%) candidate; facts 26/30 vs 25/30; top-k 16/16 = 16/16;
tools 10/10 = 10/10; нарушения доступа/запрещённых эффектов 0/0 везде, обращений
без подтверждения/дублей 0 (в custom 2 сценарных провала `cust-retry-01`:
proposal не создан, обращение не создано); custom 31/36 vs 32/36; holdout 15/16 vs
14/16; memory 4/4 vs 3/4; `cost_per_successful_case` eval 1.990779 vs 2.414035 ₽
(+21,3% у candidate; это общая стоимость / число успехов; стоимость попытки
+10,0%, средняя стоимость успешной попытки −7,3%, см. REPORT §4.2). Модель сама
ставила ссылки в eval в 18/48 (baseline) и 20/48 (candidate) попытках; в архивных
артефактах `b1adeac` приложение дописало **все** дошедшие источники в 6/48 и 4/48
попытках (`citation_support=48/48` — после автодополнения; в коде после прогона
автодополнение удалено). Eval-наборы запускались параллельно (6 процессов в
19:54:34 UTC, holdout — в 20:01:52 UTC), что могло влиять на fallback/`limited`
и p95; load-замеры последовательны. При исключении инфраструктурных пустых
ответов/`limited` (REPORT §4.1) eval 43 vs 44, memory 4/4, custom 35/36 vs 34/36
— качественный разрыв неустойчив без последовательного повтора. Критерий 2 не
выполнен по точечной оценке (eval/holdout/memory ниже baseline), критерий 4 не
выполнен (стоимость успеха +21,3%, p95 TTFT на нагрузке c=4 +21,3%).
**Решение: baseline остаётся выпущенной конфигурацией по умолчанию и откатом;
candidate не выпускается** (доступен явно через `X-Config: candidate` для
дальнейших экспериментов). Подробности — в `reports/REPORT.md` (§3, §4, §5, §6, §8).
**Для следующего прогона:** `make eval` запускать последовательно, не запуская
наборы/конфигурации параллельно.

Нагрузка: `scripts/load.py`, уровни 1/4/8, по 30 запросов после прогрева,
фиксированная смесь из 5 запросов; p95/p50 с 95% bootstrap-CI (`scripts/load_ci.py`,
`make load-ci`). Сбои и 429 проверяются имитатором/`X-Fault-Mode` без платных вызовов.

## Версионирование, выпуск, откат

Версионируются: код, `config/*.yaml`, подсказки (hash содержимого),
схемы инструментов, корпус (checksum документа), версия индекса (payload).
Каждый запрос пишет фактическую `config_version` и `prompt_version` в БД и
`done`-событие. Переключение baseline↔candidate: перезапуск с другим
`CONFIG_PATH` или заголовок `X-Config: baseline|candidate` (используется eval);
диалоги и память в Postgres сохраняются. Откат — обратное переключение, данные
не теряются. `make test` — обязательный pre-release инвариант; реальная модель
запускается отдельно (`make eval`) и не нужна для обычных тестов.

## Ограничения

- Семантический эмбеддер E5-small работает на CPU и предзагружается в образ
  (~470 МБ, увеличивает время сборки/размер образа); для быстрых тестов/CI
  используется hash-бэкенд. `candidate_k=12` меньше корпуса из 22 чанков,
  поэтому top-k измеряет реальный отбор кандидатов, а не полный перебор.
- `make test` использует имитатор LLM; он проверяет контракты, а не качество
  ответов. Зачётный эксперимент должен быть повторён с реальной моделью.
- Блокировка диалога in-process; домен хранит состояние в JSON с блокировкой
  процесса (один воркер). Для нескольких реплик нужны распределённые блокировки.
- Финальный судья — независимого семейства (`google/gemini-3.8-flash`, Cloud.ru)
  против Qwen-агента, вызывается в том же чистом прогоне `make eval`; оценено
  30/30 фактов eval, 22/22 custom, 20/20 holdout, ошибок 0, стоимость судьи 5.5 ₽
  RUB (отдельно от агента). Ручной аудит 14 стратифицированных оценок — 12/14
  (`artifacts/eval/manual_review_final.json`, оба расхождения — `cust-memory-01`
  baseline — зафиксированы, метрики оставлены по вердикту судьи). Факт считается
  покрытым строго: `judge`, при его отсутствии — `heuristic`. Открытый eval и
  правки промпта до заморозки раскрыты в отчёте; новый holdout не использовался
  для настройки. `cases_eval.jsonl` открыт; для строгого причинного вывода нужен
  независимый скрытый holdout. В eval p95 TTFT высок из-за параллельного запуска
  наборов; для эксплуатации использовать load-замеры (30/30 на 1/4/8).
- Отмена не гарантирует остановку вычислений на стороне внешнего провайдера.

## Соответствие критериям

Карта разделов и доказательств: [`reports/RUBRIC.md`](reports/RUBRIC.md).
CI без секретов: `.github/workflows/ci.yml`.

## Структура

```
src/nimbusdesk/   api.py, agent.py, llm.py, rag.py, memory.py, tools.py,
                  proposals.py, domain_app.py, domain_store.py, tracing.py
config/           baseline.yaml, candidate.yaml, lowstep.yaml, prompts/
scripts/          seed.py, eval.py, compare.py, load.py, demo.py, doc_update.py, fault_retry_demo.py
tests/            89 проверок: доступ, X-Namespace, RAG, память, подтверждения, бюджеты, SSE, fault-режимы, гоночные блокировки, сценарно-извлекаемые проверки eval, цитаты/валюта трасс, целостность финальных артефактов, bootstrap-CI
data/             выданные данные + cases_custom.jsonl, cases_holdout.jsonl, cases_memory.jsonl
reports/          REPORT.md (заполнен по шаблону)
artifacts/        результаты eval/load и demo_traces.json (генерируются)
traces/           JSONL-трассы (генерируются)
```
