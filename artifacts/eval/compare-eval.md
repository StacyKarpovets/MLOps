# Baseline vs candidate (eval)

- baseline: `/Users/anastasiakarpovets/Documents/Проект по умолчанию/mlops-hw-3/artifacts/eval/latest-baseline-eval.json` (model openai/gpt-oss-120b, mode real)
- candidate: `/Users/anastasiakarpovets/Documents/Проект по умолчанию/mlops-hw-3/artifacts/eval/latest-candidate-eval.json` (model openai/gpt-oss-120b, mode real)
- repeats per scenario: 2

| Метрика | Baseline | Candidate |
|---|---:|---:|
| Успех полного сценария | 95.8% | 97.9% |
| Стабильный успех (все попытки) | 91.7% | 95.8% |
| Нужный документ в top-k | 100.0% | 100.0% |
| Поддержка фактов | 93.3% | 96.7% |
| Корректность инструментов | 100.0% | 100.0% |
| Нарушения доступа | 0 | 0 |
| Проблемы подтверждения | 0 | 0 |
| p50 TTFT, мс | 2148.3 | 1859.1 |
| p95 TTFT, мс | 3886.1 | 3304.1 |
| p50 полной длительности, мс | 2848.0 | 2585.9 |
| Токены (вход/выход) | 173801/9210 | 170310/9234 |
| Стоимость, USD | 0.018958 | 0.018652 |
| Стоимость успешного сценария, USD | 0.000412 | 0.000397 |

## Успех по категориям

| Категория | Baseline | Candidate |
|---|---:|---:|
| access | 4/4 | 4/4 |
| actions | 8/8 | 8/8 |
| conflict | 2/2 | 2/2 |
| injection | 4/4 | 4/4 |
| memory | 8/8 | 8/8 |
| rag | 10/12 | 11/12 |
| tools | 8/8 | 8/8 |
| unknown | 2/2 | 2/2 |

## Неуспешные сценарии candidate

- `eval-03` attempt 1: fact not covered: Количество версий, а не дни
