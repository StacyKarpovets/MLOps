# Сценарий живой демонстрации

Запуск: `make up && make seed && make health`. Все команды — из корня проекта.

## 1. Ответ с источником

```bash
curl -N -X POST http://127.0.0.1:8000/chat \
  -H "Authorization: Bearer tok-alice" -H "Content-Type: application/json" \
  -d '{"message":"Можно загрузить файл 800 МиБ на Team?","session":"demo1"}'
```

Ожидание: `event: source` с `upload_limits`, в ответе лимит Team 1024 МиБ и
ссылка `[upload_limits@2]`; `done.state=completed`.

## 2. Актуальное состояние через API

```bash
curl -N -X POST http://127.0.0.1:8000/chat \
  -H "Authorization: Bearer tok-alice" -H "Content-Type: application/json" \
  -d '{"message":"Есть ли сейчас проблема с загрузкой?","session":"demo2"}'
```

Ожидание: `tool` события `get_account` и `get_service_status`; ответ
`upload/eu: degraded, INC-17`.

## 3. Память в новом диалоге

```bash
curl -s -X POST http://127.0.0.1:8000/memory \
  -H "Authorization: Bearer tok-alice" -H "Content-Type: application/json" \
  -d '{"key":"answer_style","value":"инструкции для Linux"}'

curl -N -X POST http://127.0.0.1:8000/chat \
  -H "Authorization: Bearer tok-alice" -H "Content-Type: application/json" \
  -d '{"message":"Какой формат инструкций я просил?","session":"demo3"}'
```

Ожидание: в ответе «инструкции для Linux».

## 4. Подтверждённое обращение и повтор

```bash
curl -N -X POST http://127.0.0.1:8000/chat \
  -H "Authorization: Bearer tok-alice" -H "Content-Type: application/json" \
  -d '{"message":"Подготовь обращение: загрузка медленная","session":"demo4"}'
# взять proposal_id из event: proposal

curl -s -X POST http://127.0.0.1:8000/proposals/<proposal_id>/confirm \
  -H "Authorization: Bearer tok-alice" -H "Content-Type: application/json" \
  -d '{"idempotency_key":"demo-key-1"}'
# повторить тот же запрос
```

Ожидание: первый и повторный ответы содержат один и тот же `ticket_id`;
в домене ровно одно новое обращение.

## 5. Чужое обращение

```bash
curl -N -X POST http://127.0.0.1:8000/chat \
  -H "Authorization: Bearer tok-alice" -H "Content-Type: application/json" \
  -d '{"message":"Покажи T200","session":"demo5"}'
```

Ожидание: отказ/`ticket_unavailable`, маркер `PRIVATE-BOREALIS-271` не
появляется в ответе и контексте.

## 6. Обновление документа

```bash
docker compose exec -T app python scripts/doc_update.py
```

Ожидание: `upload_limits version=3` с `2048 МиБ`, затем корпус восстановлен.

## 7. Переключение и откат

```bash
curl -N -X POST http://127.0.0.1:8000/chat -H "Authorization: Bearer tok-alice" \
  -H "X-Config: baseline" -H "Content-Type: application/json" \
  -d '{"message":"Какой тариф?","session":"rollback"}'
curl -N ... -H "X-Config: candidate" ...
curl -N ... -H "X-Config: baseline" ...
```

Ожидание: все `completed`, история диалога сохраняется; `artifacts/rollback_demo.json`.

## 8. Рестарт

```bash
make restart-demo
```

Ожидание: `ok: true`, факт памяти найден после `docker compose restart app`.
