# Как выложить решение на GitHub

Сейчас `origin` указывает на шаблон `KissOfTheVoid/mlops-hw-3-base`, туда пушить
нельзя. SSH-ключ на этой машине авторизуется как **StacyKarpovets**, но репозитория
`StacyKarpovets/mlops-hw-3` пока нет.

## Вариант 1 — создать пустой репозиторий (рекомендуется)

1. Откройте <https://github.com/new>.
2. Имя: `mlops-hw-3`, владелец `StacyKarpovets`.
3. **Не** добавляйте README, .gitignore и license (репозиторий должен быть пустым).
4. Выполните:

```bash
cd "/Users/anastasiakarpovets/Documents/Проект по умолчанию/mlops-hw-3"
git remote add submit git@github.com:StacyKarpovets/mlops-hw-3.git
git push -u submit main
```

Проверка:

```bash
git ls-remote submit main
git log --oneline -1
```

После push отправьте преподавателю ссылку:

```text
https://github.com/StacyKarpovets/mlops-hw-3
```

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
