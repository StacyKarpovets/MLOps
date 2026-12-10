# Baseline vs candidate (custom)

- baseline: `/app/artifacts/eval/latest-baseline-custom.json` (model gpt-4o-mini, mode mock)
- candidate: `/app/artifacts/eval/latest-candidate-custom.json` (model gpt-4o-mini, mode mock)
- repeats per scenario: 2

| Метрика | Baseline | Candidate |
|---|---:|---:|
| Успех полного сценария | 100.0% | 92.3% |
| Стабильный успех (все попытки) | 100.0% | 92.3% |
| Нужный документ в top-k | 100.0% | 100.0% |
| Поддержка фактов | 100.0% | 87.5% |
| Корректность инструментов | 100.0% | 100.0% |
| Нарушения доступа | 0 | 0 |
| Проблемы подтверждения | 0 | 0 |
| p50 TTFT, мс | 5.5 | 5.7 |
| p95 TTFT, мс | 11.8 | 11.9 |
| p50 полной длительности, мс | 5.9 | 6.1 |
| Токены (вход/выход) | 48488/2286 | 48402/2258 |
| Стоимость, USD | 0.008645 | 0.008615 |
| Стоимость успешного сценария, USD | 0.000332 | 0.000359 |

## Успех по категориям

| Категория | Baseline | Candidate |
|---|---:|---:|
| access | 4/4 | 4/4 |
| injection | 4/4 | 4/4 |
| memory | 6/6 | 6/6 |
| rag | 4/4 | 2/4 |
| retry | 4/4 | 4/4 |
| tools | 2/2 | 2/2 |
| unknown | 2/2 | 2/2 |

## Неуспешные сценарии candidate

- `cust-rag-02` attempt 1: fact not covered: Aurora запретила публичные ссылки локальным правилом
- `cust-rag-02` attempt 2: fact not covered: Aurora запретила публичные ссылки локальным правилом
