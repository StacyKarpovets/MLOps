# Baseline vs candidate (memory)

- baseline: `artifacts/eval/final-cloudru/baseline-memory.json` (model Qwen/Qwen3.6-35B-A3B, mode real)
- candidate: `artifacts/eval/final-cloudru/candidate-memory.json` (model Qwen/Qwen3.6-35B-A3B, mode real)
- repeats per scenario: 2

| Метрика | Baseline | Candidate |
|---|---:|---:|
| Успех полного сценария | 100.0% | 75.0% |
| Стабильный успех (все попытки) | 100.0% | 50.0% |
| Нужный документ в top-k | n/a | n/a |
| Поддержка фактов | n/a | n/a |
| Валидные ссылки | 100.0% | 100.0% |
| Ссылки поставила сама модель | 100.0% | 100.0% |
| Корректность инструментов | n/a | n/a |
| Нарушения доступа | 0 | 0 |
| Проблемы подтверждения | 0 | 0 |
| Запрещённые эффекты | 0 | 0 |
| p50 TTFT, мс | 4380.9 | 31821.0 |
| p95 TTFT, мс | 14197.5 | 33101.0 |
| Стоимость, RUB | 4.166910 | 13.959972 |
| Стоимость успешного сценария, RUB | 1.041727 | 4.653324 |

## Успех по категориям

| Категория | Baseline | Candidate |
|---|---:|---:|
| memory | 4/4 | 3/4 |

## Неуспешные сценарии

### baseline
- нет

### candidate
- `mem-delete-01` attempt 1: no substantive answer (empty/fallback placeholder)

