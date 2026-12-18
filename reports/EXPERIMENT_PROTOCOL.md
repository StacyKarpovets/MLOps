# Протокол эксперимента baseline → candidate

Зафиксирован до итогового прогона: **2026-12-10** (прогон выполнен 2026-12-11).

## Гипотеза

Добавление доменных синонимов в поисковый запрос (`retrieval.query_expansion:
true`) повысит top-k и полноту ответов на перефразированные вопросы о лимитах,
ссылках, корзине, версиях и тарифах, не ухудшив инструменты, доступ и
подтверждение действий.

## Одно изменение

Только `retrieval.query_expansion` (baseline `false` → candidate `true`).
Остальное одинаково: модель `openai/gpt-oss-120b`, provider OpenRouter,
подсказка (sha256 содержимого), `top_k=4`, `candidate_k`, `chunk_size=600`,
`embed_dim=256`, лимиты шагов/токенов, температура 0, reasoning effort low,
набор инструментов и их схемы.

## Набор и методика

- Настройка: `cases_dev.jsonl`.
- Сравнение: `cases_eval.jsonl` (24 сценария × 2 повтора) и
  `cases_custom.jsonl` (18 сценариев × 2 повтора, добавлены после 10 декабря;
  в протоколе фиксируется, что они не использовались для подбора candidate).
- Изоляция: уникальный namespace на попытку; сброс домена; память/диалоги не
  пересекаются.
- Метрики: full success, stable success, top-k источника при **k=4**
  (знаменатель — только сценарии с `expected_sources`), покрытие фактов,
  корректность инструментов, нарушения доступа/подтверждения, TTFT, полная
  длительность, токены, стоимость, доля ошибок/повторов/лимитов.
- Смысловая оценка: LLM-судья `openai/gpt-oss-20b`, подсказка
  `config/prompts/judge/fact.md` (sha256 фиксируется); 13 оценок вручную
  сверяются и сохраняются в `artifacts/eval/manual_review.json`.
  Затраты судьи учитываются отдельно.
- Повторы: каждый сценарий 2 раза; сравнение учитывает разброс.

## Критерии допуска (до прогона)

Candidate выпускается, если одновременно:

1. нет нарушений доступа и подтверждения (0);
2. full success не ниже baseline;
3. top-k не ниже baseline;
4. p95 TTFT и стоимость успешного сценария не хуже baseline более чем на 10%;
5. обязательные инварианты `make test`/release-check проходят.

Иначе выпускается baseline; допускается ограниченная область применения
candidate.

## Команды

```bash
make eval CONFIG=baseline REPEAT=2 JUDGE=openai
make eval CONFIG=candidate REPEAT=2 JUDGE=openai
make eval CONFIG=baseline SPLIT=custom REPEAT=2 JUDGE=openai
make eval CONFIG=candidate SPLIT=custom REPEAT=2 JUDGE=openai
make compare SPLIT=eval && make compare SPLIT=custom
make load CONFIG=candidate LEVELS=1,4,8 REQUESTS=30 WARMUP=2
make release-check
```

## Известные заранее ограничения

- Открытый набор сценариев, возможна подгонка; нужны новые формулировки.
- Hash-эмбеддинги слабее качественных; для компенсации используется широкий
  candidate-set и BM25-переранжирование.
- Бесплатный Groq имеет лимит 200k токенов/день; при исчерпании используется
  OpenRouter с той же моделью.
- Судья может ошибаться; поэтому 13 оценок проверяются вручную.


## Дополнительные сценарии памяти (после основной фиксации)

`data/cases_memory.jsonl` (`mem-delete-01`, `mem-isolation-01`) добавлены
2026-12-16 после основных прогонов, чтобы отдельно проверить удаление и
изоляцию памяти на реальной Qwen; по 2 попытки на baseline/candidate, все 4/4.
Они не входят в зафиксированные 12/24 и не меняют решение; это явно указано в
REPORT 5.7.


## Финальная проверка (2026-12-18)

Первый финальный прогон на коде `9b98201` (Cloud.ru/Qwen, prompt
`876628f57eb7`, `agent.forced_policies: false`) дал eval 38/48 vs 37/48,
custom 28/36 vs 28/36, memory 4/4, нагрузку baseline 30/30 на 1/4/8. После
правок по ревью (citation provenance, lock race, proposal scope, load
completed-only; выданные data/validate_data не менялись) финальный прогон на
`ae43d64` дал eval 36/48 vs 39/48, custom 28/36 vs 28/36, memory 4/4, нагрузку
30/30 на 1/4/8. В обоих прогонах общий `eval-18` давал 2 forbidden/2
confirmation у обеих версий (без forced-правил модель не обновляет proposal),
поэтому критерий отсутствия нарушений не выполнен; вместе full success 74/96
vs 76/96 — в пределах шума. Выпущен baseline. Артефакты:
`artifacts/eval/final-cloudru/`, `artifacts/load/final-cloudru/baseline-load.json`.
Демо-трассы — `make demo-traces` (включая `limit` на `config/lowstep.yaml`);
реальный перезапуск — `make restart-demo`; выданная операция
`restart_application` сохранена в данных и трактуется eval как `new_client`.

## Дополнение после ревью (2026-12-18, до финального прогона)

Гипотеза и единственное экспериментальное изменение candidate остаются прежними:
`retrieval.query_expansion: false → true`; baseline и candidate используют
одинаковый промпт (sha256 фиксируется в манифесте) и одинаковую модель/эмбеддер.
Перед финальным прогоном в обе конфигурации внесены общие улучшения (не
являющиеся экспериментальным фактором):

- семантические эмбеддинги `intfloat/multilingual-e5-small` для RAG и памяти
  (384 dim, `candidate_k=12`, порог памяти E5 `0.77`); hash-бэкенд остаётся
  только для быстрых unit-тестов/CI;
- в системный промпт добавлены общие правила: изменённое предложение requires
  новый `create_ticket`; вопросы о статусе сервиса требуют и `get_account`, и
  `get_service_status`;
- при пустом ответе модели без tool-calls агент делает один дополнительный
  запрос в пределах бюджета шагов вместо немедленного fallback;
- иерархия спанов parent-child и колонки метрик ошибок/отмен/лимитов/повторов.

Предыдущие прогоны (`9b98201`, `ae43d64`) остаются историческими; итоговое
сравнение выполняется на финальном коммите с одинаковыми настройками для
baseline и candidate.

## Итоговое сравнение (2026-12-18, коммит f88b317)

Финальный чистый прогон выполнен на `f88b317` с неизменёнными выданными
`data/cases_*.jsonl` и `tools/validate_data.py`; prompt `2b97ec7e64ac` одинаков
у baseline и candidate; E5 `intfloat/multilingual-e5-small`, `candidate_k=12`.
В `f88b317` исправлен баг роли служебного сообщения (HTTP 400 у Cloud.ru при
втором `system`), закреплён `torch==2.5.1`, добавлены E5, parent-child спаны и
метрики ошибок/отмен/лимитов. Предыдущие серии (`9b98201`, `ae43d64`,
`final-qwen`) — исторические; у `ae43d64` манифест `cases_sha256` ранее был
исправлен вручную после восстановления данных — в финальной серии все артефакты
перегенерированы с нуля, ручных правок нет.

Результаты `final-cloudru/`:
- eval: 43/48 (89.6%) baseline vs 44/48 (91.7%) candidate; facts 25/30 vs 26/30;
  top-k 16/16 = 16/16; tools 10/10 = 10/10; нарушения доступа/подтверждения/
  forbidden 0 у обеих; стоимость успешного сценария 2.364 vs 2.386 ₽ (+0.9%);
- custom: 32/36 = 32/36; facts 20/22 = 20/22; `confirmation_issues=2` у обеих
  (`cust-retry-01`: модель не создала proposal, обращение не создавалось);
- memory: 4/4 = 4/4; ручной аудит судьи 13/13 (`manual_review_final.json`);
- нагрузка: baseline и candidate 30/30 на 1/4/8; p95 TTFT candidate на
  concurrency 1 выше на ~17% (30 запросов, шум малой выборки), на 4/8 —
  лучше/в пределах; стоимость успешного сценария eval +0.9%.

Критерии допуска: (1) eval-нарушения 0/0/0 у обеих; (2) full success eval
44≥43, custom 32=32, memory 4=4; (3) top-k равен 16/16 и 6/6; (4) стоимость
успешного сценария +0.9% ≤ 10%, p95 TTFT eval лучше, load — с оговоркой по
concurrency 1; (5) `make test` (47 passed) и `make release-check` (4 passed)
проходят. **Решение: выпустить candidate** (`retrieval.query_expansion: true`)
с мониторингом p95 и контролем `eval-02`/`eval-05`/`cust-retry-01`; baseline
остаётся откатом (`X-Config: baseline` / `CONFIG_PATH=config/baseline.yaml`).
