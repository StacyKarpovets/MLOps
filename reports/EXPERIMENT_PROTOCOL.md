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
  `config/prompts/judge/fact.md` (sha256 фиксируется); 12 оценок вручную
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
- Судья может ошибаться; поэтому 12 оценок проверяются вручную.
