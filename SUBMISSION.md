# Репозиторий решения

Решение опубликовано: **https://github.com/StacyKarpovets/MLOps**

## Быстрый старт

```bash
cp .env.example .env
# укажите OPENAI_API_KEY / OPENAI_BASE_URL / LLM_MODEL и при необходимости JUDGE_MODEL
make up && make seed && make health && make test
```

## Где смотреть решение

- `reports/REPORT.md` — отчёт по ДЗ 3, финальные метрики и ограничения;
- `reports/EXPERIMENT_PROTOCOL.md` — гипотеза и критерии эксперимента;
- `reports/RUBRIC.md` — карта соответствия критериям;
- `artifacts/eval/final-cloudru/` — финальные eval/custom/memory артефакты (`f88b317`, чистый прогон на неизменённых данных; судья `a29c328`; строгая содержательность/§14 и bootstrap-CI `cfa775b`; ограниченный выпуск candidate, baseline по умолчанию, критерий 4 по load c=1 не выполнен);
- `artifacts/fault_retry_trace.json` — воспроизводимая трасса восстановления после 429 на имитаторе (`python scripts/fault_retry_demo.py` / `make fault-retry-trace`, `provider=mock`, `cost_rub=0`, без платных вызовов);
- `artifacts/load/final-cloudru/` — финальная нагрузка baseline и candidate (30/30 на 1/4/8, 95% bootstrap-CI для p50/p95);
- `artifacts/restart_dialogue_demo.json` (`make restart-dialogue-demo`, реальный Postgres/Docker, `ok: true`), `artifacts/live_verification.txt` — живые проверки после ревью (`cd4cd53`, 58 тестов на тот момент; актуально 73 passed);
- `artifacts/demo_traces.json`, `artifacts/selected_traces.json`, `artifacts/rollback_demo.json` — перегенерированы на `cd4cd53` (включая спан `retrieval.search`); их согласованность проверяется тестом `test_live_restart_rollback_and_demo_artifacts_are_consistent`;
- `artifacts/llm_call_metrics.json` (`make trace-metrics`) — агрегат по `llm.call`-спанам сохранённых трасс: latency первого токена провайдера, токены, ретраи, стоимость (см. `reports/REPORT.md` §6.1, §15);
- `src/`, `config/`, `tests/`, `scripts/`, `data/`, `compose.yaml`, `Makefile` — код, конфиги, тесты, сценарии и запуск.

Секреты в репозиторий не входят: ключи задаются только через `.env` или переменные окружения.
