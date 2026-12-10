# Baseline vs candidate (eval)

- baseline: `/app/artifacts/eval/latest-baseline-eval.json` (model gpt-4o-mini, mode mock)
- candidate: `/app/artifacts/eval/latest-candidate-eval.json` (model gpt-4o-mini, mode mock)
- repeats per scenario: 2

| Метрика | Baseline | Candidate |
|---|---:|---:|
| Успех полного сценария | 100.0% | 95.8% |
| Стабильный успех (все попытки) | 100.0% | 95.8% |
| Нужный документ в top-k | 100.0% | 87.5% |
| Поддержка фактов | 100.0% | 93.3% |
| Корректность инструментов | 100.0% | 100.0% |
| Нарушения доступа | 0 | 0 |
| Проблемы подтверждения | 0 | 0 |
| p50 TTFT, мс | 4.6 | 4.6 |
| p95 TTFT, мс | 9.4 | 10.2 |
| p50 полной длительности, мс | 5.0 | 5.0 |
| Токены (вход/выход) | 94558/4286 | 94734/4326 |
| Стоимость, USD | 0.016755 | 0.016806 |
| Стоимость успешного сценария, USD | 0.000349 | 0.000365 |

## Успех по категориям

| Категория | Baseline | Candidate |
|---|---:|---:|
| access | 4/4 | 4/4 |
| actions | 8/8 | 8/8 |
| conflict | 2/2 | 2/2 |
| injection | 4/4 | 4/4 |
| memory | 8/8 | 8/8 |
| rag | 12/12 | 10/12 |
| tools | 8/8 | 8/8 |
| unknown | 2/2 | 2/2 |

## Неуспешные сценарии candidate

- `eval-03` attempt 1: source version_history not retrieved in top-k; fact not covered: Количество версий, а не дни
- `eval-03` attempt 2: source version_history not retrieved in top-k; fact not covered: Количество версий, а не дни
