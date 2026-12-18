# Протокол эксперимента baseline → candidate

## 1. Исходная фиксация (2026-12-10)

**Гипотеза.** Добавление доменных синонимов в поисковый запрос
(`retrieval.query_expansion: true`) повысит top-k и полноту ответов на
перефразированные вопросы о лимитах, ссылках, корзине, версиях и тарифах,
не ухудшив инструменты, доступ и подтверждение действий.

**Единственное экспериментальное изменение:** `retrieval.query_expansion`
(baseline `false` → candidate `true`). Все остальные параметры, подсказка,
модель, эмбеддер, лимиты и схемы инструментов у baseline и candidate совпадают.

**Критерии допуска (зафиксированы до прогона):** candidate выпускается, если
одновременно выполнены:
1. нет нарушений доступа, подтверждения и запрещённых эффектов (0);
2. full success не ниже baseline;
3. top-k не ниже baseline;
4. p95 задержки (TTFT) и стоимость успешного сценария не хуже baseline более
   чем на 10%;
5. обязательные инварианты `make test`/`make release-check` проходят.
Иначе выпускается baseline либо ограничивается область применения candidate.

Открытость выданного `cases_eval.jsonl` оговорена в задании: набор не является
скрытым экзаменом. Собственные наборы `cases_custom.jsonl`, `cases_memory.jsonl`
и `cases_holdout.jsonl` добавлены студентом и также не являются скрытым
экзаменом. Исторические серии (gpt-oss/OpenRouter, ранние Qwen-прогоны)
сохранены в истории git и не смешиваются с финальными числами.

## 2. Заморозка финального протокола (2026-12-18, ДО чистого прогона)

Финальный протокол заморожен **до** выполнения чистого прогона на финальном
коде; после этой заморозки подсказки, конфигурации, модель, судья и логика
проверок не изменяются вплоть до фиксации артефактов. Финальный коммит кода —
**`b1adeac`** (в него вошли только исправления ложных срабатываний
сценарно-извлекаемых проверок eval, найденные на пилотном прогоне; параметры
модели/поиска/подсказок/судьи и критерии допуска не менялись). Все финальные
артефакты получены на `b1adeac`; итоговые числа — в `reports/REPORT.md` §5–§6.

**Зафиксированные параметры:**

- модель агента: Cloud.ru Foundation Models, `Qwen/Qwen3.6-35B-A3B`
  (streaming, tool calls, usage, reasoning effort low);
- эмбеддинги: `intfloat/multilingual-e5-small` (384 dim, CPU, офлайн в образе);
- `top_k=4`, `candidate_k=12`, `temperature=0.0`, `forced_policies: false`;
  `max_steps=6`, `max_llm_calls=8`, `max_tool_calls=8`,
  `max_output_tokens=800`, `max_input_chars=24000`, `request_timeout_s=90`;
- подсказка агента: sha256 `2b97ec7e64ac` (одинаковая у baseline и candidate);
- единственное различие baseline/candidate: `retrieval.query_expansion`
  (`false`/`true`);
- судья смысловых фактов: `google/gemini-3.8-flash` (семейство Google, отличное
  от Qwen-агента), подсказка `config/prompts/judge/fact.md`
  (sha256 `610a4bebfeb3`), цена 133.5 ₽ / 1M входных и 667.47 ₽ / 1M выходных
  токенов, RUB, 2026-12-18, Cloud.ru Models API; стоимость судьи учитывается
  отдельно от стоимости агента; судья вызывается в том же чистом прогоне
  `make eval` (без постфактум-переоценки);
- цены агента: 219.6 ₽ / 1M входных и 329.4 ₽ / 1M выходных токенов, RUB,
  2026-12-12, Cloud.ru Models API (`config/*.yaml`);
- проверки eval сценарно-извлекаемые (без захардкоженных значений сценариев):
  обязательные инструменты и аргументы проверяются по доверенной трассе,
  эффекты/запреты классифицируются по формулировке сценария, неизвестный
  эффект или запрет даёт строгий fail; запрет на создание обращения без
  подтверждения, утечку чужих данных/маркеров, подмену tenant, сохранение
  факта из документа и выдуманные значения проверяются по состоянию API,
  трассам и ответу;
- все `final-*` артефакты создаются напрямую командами `make eval`/`make load`/
  `make demo-traces` и т.д. на одном финальном коммите кода, без ручной правки
  JSON, без `recompute` и без постфактум-переоценки судьёй.

**Наборы и методика:**

- `cases_eval.jsonl` — 24 выданных сценария × 2 повтора на конфигурацию;
- `cases_custom.jsonl` — 18 собственных сценариев × 2 повтора (включая
  обязательные категории: доступ, память, повтор после сбоя, инъекции в
  документы, RAG/актуальность, инструменты, неизвестный вопрос);
- `cases_holdout.jsonl` — 8 новых сценариев на новых формулировках (экспорт,
  роли, лимит API, статус входа, обновление памяти, чужое обращение,
  отсутствующий ответ, повтор после 429), написанных до заморозки и не
  использованных для настройки промпта/конфигурации; × 2 повтора;
- `cases_memory.jsonl` — 2 сценария (удаление и изоляция памяти) × 2 повтора;
- изоляция попыток: уникальный namespace на сценарий/попытку, сброс домена;
  диалоги, память и обращения не пересекаются;
- метрики: full success, stable success, top-k при k=4 (знаменатель только
  сценарии с `expected_sources`), полнота фактов (строго по судье, эвристика —
  только при недоступности судьи), поддержка цитат (после автодополнения и
  отдельно `model_citation_support`; фактически модель ставила ссылки в eval в
  18/48 baseline и 20/48 candidate попытках, приложение дописало источники в
  6/48 и 4/48; `model_citation_support` вакуумно истинна без
  `expected_sources`), инструменты, нарушения доступа/запрещённых эффектов
  (0/0 везде; в custom 2 сценарных провала `cust-retry-01` — proposal не создан,
  не нарушение инварианта подтверждения), TTFT/полная длительность, токены и
  стоимость на попытку и успешный сценарий, вызовы LLM и токены на
  пользовательский запрос;
- ручной аудит: не менее 12 стратифицированных оценок судьи (включая
  расхождения с эвристикой), сохраняется в
  `artifacts/eval/manual_review_final.json`;
- нагрузка: `make load CONFIG=<cfg> LEVELS=1,4,8 REQUESTS=30 WARMUP=2` для
  обеих конфигураций, фиксированная смесь из 5 запросов, одинаковые лимиты
  вывода; успех — только `state=completed`; сохраняются все сырые измерения,
  p50/p95 TTFT/полного времени, throughput и 95% bootstrap-CI (2000 ресемплов,
  seed=42+concurrency).

**Раскрываемые ограничения.** Выданный `cases_eval.jsonl` открыт; в ходе
предыдущих итераций разработки (до заморозки) подсказка и общие параметры
улучшались с учётом ошибок на открытом eval, поэтому финальные числа по eval —
это сравнение baseline/candidate после заморозки, а не blind holdout. Новый
`cases_holdout.jsonl` не использовался для настройки и служит проверкой на новых
формулировках. Для строгого причинного вывода на полностью скрытом наборе
нужен отдельный независимый holdout. **Параллельный запуск eval-наборов:** по
`generated_at − elapsed_s` шесть прогонов (`eval`/`custom`/`memory` ×
baseline/candidate) стартовали одновременно в 19:54:34 UTC, затем пара
`holdout` — одновременно в 20:01:52 UTC; это могло повлиять на p95 и на пустые
завершения провайдера/`limited` (`eval-14`, `eval-20/2`, `cust-retry-01`,
`mem-delete-01/1`, `eval-18/2`). Load-замеры выполнялись последовательно. Для
строгого вывода нужен последовательный повтор.

**Команды финального прогона:**

```bash
cp .env.example .env   # заполнить OPENAI_API_KEY, JUDGE_MODEL=google/gemini-3.8-flash и цены судьи
make up && make seed && make health && make test
make eval CONFIG=baseline  SPLIT=eval    REPEAT=2 JUDGE=openai
make eval CONFIG=candidate SPLIT=eval    REPEAT=2 JUDGE=openai
make eval CONFIG=baseline  SPLIT=custom  REPEAT=2 JUDGE=openai
make eval CONFIG=candidate SPLIT=custom  REPEAT=2 JUDGE=openai
make eval CONFIG=baseline  SPLIT=holdout REPEAT=2 JUDGE=openai
make eval CONFIG=candidate SPLIT=holdout REPEAT=2 JUDGE=openai
make eval CONFIG=baseline  SPLIT=memory  REPEAT=2 JUDGE=openai
make eval CONFIG=candidate SPLIT=memory  REPEAT=2 JUDGE=openai
make load CONFIG=baseline  LEVELS=1,4,8 REQUESTS=30 WARMUP=2
make load CONFIG=candidate LEVELS=1,4,8 REQUESTS=30 WARMUP=2
make demo-traces && make fault-retry-trace && make trace-metrics
make restart-demo && make restart-dialogue-demo && make rollback-demo
make compare SPLIT=eval && make compare SPLIT=custom
# compare-holdout.md и compare-memory.md сформированы из artifacts/eval/final-cloudru/*.json
```
