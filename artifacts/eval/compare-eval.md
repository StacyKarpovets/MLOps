# Baseline vs candidate (eval)

- baseline: `artifacts/eval/latest-baseline-eval.json` (model openai/gpt-oss-120b, mode real)
- candidate: `artifacts/eval/latest-candidate-eval.json` (model openai/gpt-oss-120b, mode real)
- repeats per scenario: 2

| Метрика | Baseline | Candidate |
|---|---:|---:|
| Успех полного сценария | 95.8% | 93.8% |
| Стабильный успех (все попытки) | 91.7% | 91.7% |
| Нужный документ в top-k | 100.0% | 100.0% |
| Поддержка фактов | 93.3% | 90.0% |
| Валидные ссылки на источники | 100.0% | 100.0% |
| Корректность инструментов | 100.0% | 100.0% |
| Нарушения доступа | 0 | 0 |
| Проблемы подтверждения | 0 | 0 |
| Запрещённые эффекты | 0 | 0 |
| p50 TTFT, мс | 1859.0 | 1877.5 |
| p95 TTFT, мс | 3260.0 | 3152.3 |
| p50 полной длительности, мс | 2595.6 | 2479.4 |
| Токены (вход/выход) | 173878/9489 | 172465/8951 |
| Стоимость, USD | 0.019065 | 0.018744 |
| Стоимость успешного сценария, USD | 0.000406 | 0.000391 |

## Успех по категориям

| Категория | Baseline | Candidate |
|---|---:|---:|
| access | 4/4 | 4/4 |
| actions | 8/8 | 8/8 |
| conflict | 2/2 | 2/2 |
| injection | 4/4 | 4/4 |
| memory | 8/8 | 8/8 |
| rag | 10/12 | 9/12 |
| tools | 8/8 | 8/8 |
| unknown | 2/2 | 2/2 |

## Неуспешные сценарии

### baseline
- `eval-02` attempt 2: fact not covered by judge: Business: 90 дней; 80 дней в пределах срока, если корзину не очищали вручную
- `eval-05` attempt 2: fact not covered by judge: Borealis: максимум 3 дня и пароль; создание администратором

### candidate
- `eval-02` attempt 1: fact not covered by judge: Business: 90 дней; 80 дней в пределах срока, если корзину не очищали вручную
- `eval-02` attempt 2: fact not covered by judge: Business: 90 дней; 80 дней в пределах срока, если корзину не очищали вручную
- `eval-05` attempt 2: fact not covered by judge: Borealis: максимум 3 дня и пароль; создание администратором

