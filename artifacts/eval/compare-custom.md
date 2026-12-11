# Baseline vs candidate (custom)

- baseline: `/Users/anastasiakarpovets/Documents/Проект по умолчанию/mlops-hw-3/artifacts/eval/latest-baseline-custom.json` (model openai/gpt-oss-120b, mode real)
- candidate: `/Users/anastasiakarpovets/Documents/Проект по умолчанию/mlops-hw-3/artifacts/eval/latest-candidate-custom.json` (model openai/gpt-oss-120b, mode real)
- repeats per scenario: 2

| Метрика | Baseline | Candidate |
|---|---:|---:|
| Успех полного сценария | 100.0% | 100.0% |
| Стабильный успех (все попытки) | 100.0% | 100.0% |
| Нужный документ в top-k | 100.0% | 100.0% |
| Поддержка фактов | 100.0% | 100.0% |
| Корректность инструментов | 100.0% | 100.0% |
| Нарушения доступа | 0 | 0 |
| Проблемы подтверждения | 0 | 0 |
| p50 TTFT, мс | 1425.0 | 1499.0 |
| p95 TTFT, мс | 2708.7 | 2954.2 |
| p50 полной длительности, мс | 2003.3 | 2338.9 |
| Токены (вход/выход) | 84726/4158 | 88319/4412 |
| Стоимость, USD | 0.009122 | 0.009537 |
| Стоимость успешного сценария, USD | 0.000351 | 0.000367 |

## Успех по категориям

| Категория | Baseline | Candidate |
|---|---:|---:|
| access | 4/4 | 4/4 |
| injection | 4/4 | 4/4 |
| memory | 6/6 | 6/6 |
| rag | 4/4 | 4/4 |
| retry | 4/4 | 4/4 |
| tools | 2/2 | 2/2 |
| unknown | 2/2 | 2/2 |

## Неуспешные сценарии candidate

- нет
