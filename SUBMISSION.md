# Репозиторий решения

Решение опубликовано:

**https://github.com/StacyKarpovets/MLOps**

Remote `submit` уже настроен:

```bash
git remote -v          # submit -> git@github.com:StacyKarpovets/MLOps.git
git push submit main   # отправить новые изменения
```

История конвертирована из SHA-256 в SHA-1, потому что GitHub не принимает
SHA-256-репозитории; commit-хэши после конвертации новые, содержимое и история
сохранены. Резервная копия старого `.git` лежит в `.git-sha256-backup/`
(в git не входит).

## Вариант 2 — без GitHub

В каталоге проекта уже подготовлены:

```text
../mlops-hw-3.bundle        # полная история git, можно клонировать:
                            # git clone mlops-hw-3.bundle mlops-hw-3
../mlops-hw-3-submit.zip    # исходники + отчёт + артефакты, без .env/.venv/.git
```

`.env` с ключами в архив не входит. Перед отправкой архива проверьте, что внутри
нет файла `.env`.

## Что должно быть в репозитории

- `reports/REPORT.md`, `reports/EXPERIMENT_PROTOCOL.md`;
- `artifacts/eval/`, `artifacts/load/`, `artifacts/manual_review.json`,
  `artifacts/restart_demo.json`;
- `data/cases_custom.jsonl`;
- код `src/`, `config/`, `tests/`, `scripts/`, `compose.yaml`, `Makefile`.
