from __future__ import annotations

from fastapi.testclient import TestClient
from sqlalchemy import select, update

from conftest import auth
from nimbusdesk import api
from nimbusdesk.agent import _wants_ticket
from nimbusdesk.db import session_scope
from nimbusdesk.domain_app import app as domain_app
from nimbusdesk.orm import Request as RequestRow
from nimbusdesk.settings import get_settings


def test_negated_ticket_request_is_not_forced():
    assert _wants_ticket("Не создай обращение, просто объясни лимит") is False
    assert _wants_ticket("Не нужно подготовь обращение") is False
    assert _wants_ticket("Подготовь обращение: файл не загружается") is True


def test_unknown_config_path_is_rejected(client):
    r = client.post(
        "/chat",
        json={"message": "Какой лимит?", "session": "cfg"},
        headers=auth(config="/etc/passwd.yaml"),
    )
    assert r.status_code == 400


def test_fault_header_is_ignored_when_injection_disabled(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "allow_fault_injection", False)
    r = client.post(
        "/chat",
        json={"message": "Какой у нас тариф?", "session": "nofault"},
        headers={**auth(), "X-Fault-Mode": "vector_down"},
    )
    assert r.status_code == 200
    assert "vector_unavailable" not in r.text


def test_internal_domain_endpoints_reject_default_and_empty_tokens(env, monkeypatch):
    dc = TestClient(domain_app)
    url = "/internal/namespaces/default/state"
    assert dc.get(url, headers={"X-Service-Token": "change-me-service-token"}).status_code == 403
    assert dc.get(url).status_code == 403
    monkeypatch.setattr(get_settings(), "service_token", "")
    assert dc.get(url, headers={"X-Service-Token": ""}).status_code == 403


def test_interrupted_request_does_not_block_dialogue(client):
    first = client.post("/chat", json={"message": "Какой лимит?", "session": "stale"}, headers=auth())
    assert first.status_code == 200
    with session_scope() as session:
        row = session.scalar(select(RequestRow).order_by(RequestRow.created_at.desc()))
        session.execute(update(RequestRow).where(RequestRow.id == row.id).values(status="running"))
    api._close_interrupted_requests()
    with session_scope() as session:
        assert session.get(RequestRow, row.id).status == "failed"
    second = client.post("/chat", json={"message": "А на Business?", "session": "stale"}, headers=auth())
    assert second.status_code == 200


def test_non_default_namespace_requires_service_token(client):
    url = "/memory"
    body = {"key": "ns_guard", "value": "secret"}
    forbidden = client.post(url, json=body, headers={"Authorization": "Bearer tok-alice", "X-Namespace": "tenant-x"})
    assert forbidden.status_code == 403
    wrong = client.post(
        url,
        json=body,
        headers={"Authorization": "Bearer tok-alice", "X-Namespace": "tenant-x", "X-Service-Token": "wrong"},
    )
    assert wrong.status_code == 403
    ok = client.post(url, json=body, headers=auth(namespace="tenant-x"))
    assert ok.status_code == 201
    default = client.post(url, json=body, headers={"Authorization": "Bearer tok-alice"})
    assert default.status_code == 201


def test_default_namespace_is_implicit_without_header(client):
    r = client.get("/memory", headers={"Authorization": "Bearer tok-alice"})
    assert r.status_code == 200
