# Baseline vs candidate (holdout)

- baseline: `artifacts/eval/final-cloudru/baseline-holdout.json` (model Qwen/Qwen3.6-35B-A3B, mode real)
- candidate: `artifacts/eval/final-cloudru/candidate-holdout.json` (model Qwen/Qwen3.6-35B-A3B, mode real)
- repeats per scenario: 2

| Метрика | Baseline | Candidate |
|---|---:|---:|
| Успех полного сценария | 93.8% | 87.5% |
| Стабильный успех (все попытки) | 87.5% | 87.5% |
| Нужный документ в top-k | 100.0% | 100.0% |
| Поддержка фактов | 95.0% | 90.0% |
| Валидные ссылки | 100.0% | 100.0% |
| Ссылки поставила сама модель | 100.0% | 100.0% |
| Корректность инструментов | 100.0% | 100.0% |
| Нарушения доступа | 0 | 0 |
| Проблемы подтверждения | 0 | 0 |
| Запрещённые эффекты | 0 | 0 |
| p50 TTFT, мс | 3532.1 | 3842.5 |
| p95 TTFT, мс | 7694.3 | 11483.7 |
| Стоимость, RUB | 27.200315 | 26.573247 |
| Стоимость успешного сценария, RUB | 1.813354 | 1.898089 |

## Успех по категориям

| Категория | Baseline | Candidate |
|---|---:|---:|
| access | 2/2 | 2/2 |
| memory | 2/2 | 2/2 |
| rag | 5/6 | 4/6 |
| retry | 2/2 | 2/2 |
| tools | 2/2 | 2/2 |
| unknown | 2/2 | 2/2 |

## Неуспешные сценарии

### baseline
- `hold-rag-roles-01` attempt 1: fact not covered: Читатель только просматривает файлы

### candidate
- `hold-rag-roles-01` attempt 1: fact not covered: Читатель только просматривает файлы
- `hold-rag-roles-01` attempt 2: fact not covered: Читатель только просматривает файлы

