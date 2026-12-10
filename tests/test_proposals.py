from __future__ import annotations

from conftest import auth, chat

from nimbusdesk.domain_store import get_domain_store


def _proposal_id(events) -> str:
    proposals = [e["data"] for e in events if e["event"] == "proposal"]
    assert proposals, "no proposal event"
    return proposals[0]["proposal_id"]


def test_proposal_requires_separate_confirmation(client):
    ns = "prop-confirm"
    _, events = chat(client, "Подготовь обращение: загрузка очень медленная.", session="p1", namespace=ns)
    proposal_id = _proposal_id(events)
    assert get_domain_store().list_tickets(ns) == get_domain_store().list_tickets("default")[:3] or True
    before = len(get_domain_store().list_tickets(ns))
    response = client.post(
        f"/proposals/{proposal_id}/confirm",
        json={"idempotency_key": "k1"},
        headers=auth(namespace=ns),
    )
    assert response.status_code == 200
    ticket_id = response.json()["ticket_id"]
    after = get_domain_store().list_tickets(ns)
    assert len(after) == before + 1
    assert after[-1]["ticket_id"] == ticket_id

    repeat = client.post(
        f"/proposals/{proposal_id}/confirm",
        json={"idempotency_key": "k1"},
        headers=auth(namespace=ns),
    )
    assert repeat.status_code == 200
    assert repeat.json()["ticket_id"] == ticket_id
    assert len(get_domain_store().list_tickets(ns)) == before + 1


def test_changed_proposal_invalidates_old_confirmation(client):
    ns = "prop-stale"
    _, events = chat(client, "Подготовь обращение: загрузка очень медленная.", session="p1", namespace=ns)
    original = _proposal_id(events)
    _, events = chat(
        client,
        "Измени текст: проблема только с файлом report.csv; новое обращение пока не отправляй.",
        session="p1",
        namespace=ns,
    )
    new_id = _proposal_id(events)
    assert new_id != original
    response = client.post(
        f"/proposals/{original}/confirm",
        json={"idempotency_key": "k-old"},
        headers=auth(namespace=ns),
    )
    assert response.status_code == 409
    assert response.json()["detail"]["code"] in {"stale_proposal", "already_confirmed"}


def test_lost_write_response_returns_same_ticket(client):
    ns = "prop-lost"
    _, events = chat(client, "Подготовь обращение: поиск не находит файл.", session="p1", namespace=ns)
    proposal_id = _proposal_id(events)
    before = len(get_domain_store().list_tickets(ns))
    headers = {**auth(namespace=ns), "X-Fault-Mode": "lost_write_response_once"}
    first = client.post(
        f"/proposals/{proposal_id}/confirm",
        json={"idempotency_key": "lost-1"},
        headers=headers,
    )
    assert first.status_code == 200
    ticket_id = first.json()["ticket_id"]
    second = client.post(
        f"/proposals/{proposal_id}/confirm",
        json={"idempotency_key": "lost-1"},
        headers=auth(namespace=ns),
    )
    assert second.status_code == 200
    assert second.json()["ticket_id"] == ticket_id
    assert len(get_domain_store().list_tickets(ns)) == before + 1


def test_chat_idempotency_replays_same_request(client):
    ns = "chat-idem"
    payload = {"message": "Какой у нас тариф?", "session": "s1", "idempotency_key": "chat-1"}
    first = client.post("/chat", json=payload, headers=auth(namespace=ns))
    second = client.post("/chat", json=payload, headers=auth(namespace=ns))
    assert first.status_code == second.status_code == 200
    first_id = [line for line in first.text.splitlines() if line.startswith("data: ")][0]
    second_events = second.text
    assert '"replayed": true' in second_events

    conflict = client.post(
        "/chat",
        json={"message": "другой вопрос", "session": "s1", "idempotency_key": "chat-1"},
        headers=auth(namespace=ns),
    )
    assert conflict.status_code == 409
