# Репозиторий решения

Решение опубликовано: **https://github.com/StacyKarpovets/MLOps**

## Быстрый старт

```bash
cp .env.example .env
# укажите OPENAI_API_KEY / OPENAI_BASE_URL / LLM_MODEL, при необходимости JUDGE_MODEL и JUDGE_PRICE_*
make up && make seed && make health && make test
```

## Где смотреть решение

- `reports/REPORT.md` — отчёт по ДЗ 3 (финальные метрики, разбор ошибок, решение);
- `reports/EXPERIMENT_PROTOCOL.md` — замороженный до прогона протокол и критерии;
- `reports/RUBRIC.md` — карта соответствия критериям;
- `reports/DEMO.md` — сценарий живой демонстрации;
- `artifacts/eval/final-cloudru/` — финальные eval/custom/holdout/memory артефакты
  одного чистого прогона на коммите `b1adeac` (Qwen/Cloud.ru, E5, prompt
  `2b97ec7e64ac`, судья `google/gemini-3.8-flash` в том же прогоне, без
  `postprocess`; `manifest.code_version=b1adeac`, `cases_sha256` совпадают с
  файлами);
- `artifacts/load/final-cloudru/` — нагрузка 1/4/8 × 30 после прогрева для
  baseline и candidate с 95% bootstrap-CI;
- `artifacts/eval/manual_review_final.json` — ручной аудит 14 оценок судьи
  (12/14, 2 расхождения зафиксированы);
- `artifacts/demo_traces.json`, `selected_traces.json`, `fault_retry_trace.json`,
  `llm_call_metrics.json`, `restart_demo.json`, `restart_dialogue_demo.json`,
  `rollback_demo.json`, `live_verification.txt` — трассы, метрики и живые
  доказательства на `b1adeac`;
- `data/cases_custom.jsonl` (18 сценариев), `data/cases_holdout.jsonl`
  (8 новых сценариев на новых формулировках), `data/cases_memory.jsonl`;
- `src/`, `config/`, `tests/` (89 проверок), `scripts/`, `compose.yaml`,
  `Makefile` — код, конфигурации, тесты и запуск.

## Решение о выпуске

Baseline (`retrieval.query_expansion: false`) остаётся конфигурацией по умолчанию
и откатом; candidate (`retrieval.query_expansion: true`) **не выпускается**:
на финальном чистом прогоне baseline лучше по eval (43/48 vs 39/48), holdout
(15/16 vs 14/16) и memory (4/4 vs 3/4), а стоимость успешного сценария eval и
p95 TTFT на нагрузке c=4 у candidate хуже более чем на 10%. Candidate доступен
явно через `X-Config: candidate` / `CONFIG_PATH=config/candidate.yaml` для
дальнейших экспериментов.

Секреты в репозиторий не входят: ключи задаются только через `.env` или
переменные окружения.
