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
| Валидные ссылки на источники | 100.0% | 100.0% |
| Корректность инструментов | 100.0% | 100.0% |
| Нарушения доступа | 0 | 0 |
| Проблемы подтверждения | 0 | 0 |
| p50 TTFT, мс | 1725.1 | 1656.6 |
| p95 TTFT, мс | 2933.2 | 2525.8 |
| p50 полной длительности, мс | 2421.0 | 2391.4 |
| Токены (вход/выход) | 119923/5940 | 120875/5422 |
| Стоимость, USD | 0.012931 | 0.012831 |
| Стоимость успешного сценария, USD | 0.000359 | 0.000356 |

## Успех по категориям

| Категория | Baseline | Candidate |
|---|---:|---:|
| access | 4/4 | 4/4 |
| injection | 4/4 | 4/4 |
| memory | 6/6 | 6/6 |
| rag | 6/6 | 6/6 |
| retry | 10/10 | 10/10 |
| tools | 4/4 | 4/4 |
| unknown | 2/2 | 2/2 |

## Неуспешные сценарии candidate

- нет
