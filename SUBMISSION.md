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
- `artifacts/eval/final-cloudru/` — финальные eval/custom/memory артефакты (`f88b317`, чистый прогон на неизменённых данных; выпущен candidate);
- `artifacts/load/final-cloudru/` — финальная нагрузка baseline и candidate (30/30 на 1/4/8);
- `src/`, `config/`, `tests/`, `scripts/`, `data/`, `compose.yaml`, `Makefile` — код, конфиги, тесты, сценарии и запуск.

Секреты в репозиторий не входят: ключи задаются только через `.env` или переменные окружения.
