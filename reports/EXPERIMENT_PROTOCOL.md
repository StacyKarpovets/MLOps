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
