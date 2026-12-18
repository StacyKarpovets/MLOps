from __future__ import annotations

from fastapi.testclient import TestClient
from sqlalchemy import select, update

from conftest import auth, chat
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


def test_citation_provenance_is_reported(client):
    response, events = chat(client, "Можно загрузить файл 800 МиБ на Team?", session="cite-meta")
    done = next(e["data"] for e in events if e["event"] == "done")
    citations = done.get("citations")
    assert isinstance(citations, dict)
    assert isinstance(citations.get("model"), list)
    assert isinstance(citations.get("model_cited"), bool)
    assert isinstance(citations.get("sources_added_by_app"), bool)
    assert done["state"] == "completed"


def test_proposals_are_scoped_to_their_conversation(client):
    from nimbusdesk.domain_store import get_domain_store
    from conftest import chat as send_chat

    ns = "prop-scope"
    _, e1 = send_chat(client, "Подготовь обращение: загрузка очень медленная.", session="conv-a", namespace=ns)
    pid_a = next(e["data"]["proposal_id"] for e in e1 if e["event"] == "proposal")
    _, e2 = send_chat(client, "Подготовь обращение: поиск не находит файл.", session="conv-b", namespace=ns)
    pid_b = next(e["data"]["proposal_id"] for e in e2 if e["event"] == "proposal")
    assert pid_a != pid_b
    before = len(get_domain_store().list_tickets(ns))
    # Creating a proposal in another conversation must not supersede conv-a.
    first = client.post(
        f"/proposals/{pid_a}/confirm",
        json={"idempotency_key": "scope-a"},
        headers=auth(namespace=ns),
    )
    assert first.status_code == 200
    assert len(get_domain_store().list_tickets(ns)) == before + 1


def test_concurrent_same_conversation_requests_get_one_409(env):
    import asyncio

    import httpx

    from nimbusdesk import api

    async def run():
        transport = httpx.ASGITransport(app=api.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as ac:
            payload = {"message": "Какой у нас тариф?", "session": "race-session"}
            tasks = [
                ac.post("/chat", json=payload, headers={**auth(), "X-Namespace": "default"})
                for _ in range(2)
            ]
            return await asyncio.gather(*tasks, return_exceptions=True)

    responses = asyncio.run(run())
    statuses = sorted(r.status_code for r in responses if hasattr(r, "status_code"))
    assert statuses == [200, 409]


def test_trace_spans_have_parent_child_hierarchy(client):
    _, events = chat(client, "Какой у нас тариф?", session="trace-tree")
    request_id = next(e["data"]["request_id"] for e in events if e["event"] == "request")
    spans = client.get(f"/traces/{request_id}", headers=auth()).json()["spans"]
    roots = [s for s in spans if not s.get("parent_id")]
    assert len(roots) == 1
    assert roots[0]["name"] == "request.run"
    root_id = roots[0]["span_id"]
    children = {s["name"] for s in spans if s.get("parent_id") == root_id}
    assert {"history.load", "memory.search", "llm.call", "request.summary"} <= children
    assert all(s["parent_id"] == root_id for s in spans if s["name"] == "tool.call")


def test_retrieval_search_span_is_child_of_search_tool_call(client):
    _, events = chat(client, "Можно загрузить файл 800 МиБ на Team?", session="trace-retrieval")
    request_id = next(e["data"]["request_id"] for e in events if e["event"] == "request")
    spans = client.get(f"/traces/{request_id}", headers=auth()).json()["spans"]
    tool_span = next(
        s for s in spans
        if s["name"] == "tool.call" and s["attributes"].get("tool") == "search_knowledge"
    )
    retrieval = next(s for s in spans if s["name"] == "retrieval.search")
    assert retrieval["parent_id"] == tool_span["span_id"]
    attrs = retrieval["attributes"]
    assert attrs["ok"] is True
    assert attrs["index_version"]
    assert isinstance(attrs["scores"], list) and attrs["scores"]
    assert attrs["filters"]["tenant_id"] == "aurora"
    assert attrs["query_expansion"] is False


def test_llm_trace_cost_uses_configured_currency(client):
    _, events = chat(client, "Какой у нас тариф?", session="trace-cost-currency")
    request_id = next(e["data"]["request_id"] for e in events if e["event"] == "request")
    spans = client.get(f"/traces/{request_id}", headers=auth()).json()["spans"]
    llm_spans = [s for s in spans if s["name"] == "llm.call"]
    assert llm_spans
    attrs = llm_spans[0]["attributes"]
    assert attrs["cost_currency"] == "RUB"
    assert "cost_rub" in attrs
    assert "cost_usd" not in attrs
    summary = next(s for s in spans if s["name"] == "request.summary")
    summary_attrs = summary["attributes"]
    assert summary_attrs["cost_currency"] == "RUB"
    assert "cost_rub" in summary_attrs
    assert "cost_usd" not in summary_attrs


def test_app_does_not_fabricate_citations_for_uncited_answer(env, tmp_path):
    import asyncio

    from nimbusdesk.agent import run_agent
    from nimbusdesk.config import load_config
    from nimbusdesk.llm import BaseProvider, LLMResponse, ToolCall
    from nimbusdesk.security import Identity
    from nimbusdesk.tracing import Tracer

    class SearchThenNoCitationProvider(BaseProvider):
        name = "citation-test"

        def __init__(self, config):
            self.config = config
            self.calls = 0

        async def complete(
            self, messages, tools, on_delta=None, max_output_tokens=800, temperature=0.0, fault=None
        ):
            self.calls += 1
            if self.calls == 1:
                return LLMResponse(
                    content="",
                    model="fake",
                    tool_calls=[
                        ToolCall(
                            id="call-1",
                            name="search_knowledge",
                            arguments='{"query": "upload limit Team"}',
                        )
                    ],
                    prompt_tokens=1,
                    completion_tokens=1,
                )
            return LLMResponse(
                content="Лимит Team — 1024 МиБ.",
                model="fake",
                prompt_tokens=1,
                completion_tokens=1,
            )

    cfg = load_config()
    identity = Identity("alice", "aurora", "user", "tok-alice")

    async def scenario():
        async def emit(event, data):
            return None

        return await run_agent(
            request_id="req-citation-postprocess-test",
            identity=identity,
            namespace="citation-postprocess",
            user_text="Можно загрузить файл 800 МиБ на Team?",
            history=[],
            config=cfg,
            provider=SearchThenNoCitationProvider(cfg),
            tracer=Tracer(tmp_path / "citation-traces"),
            emit=emit,
            is_cancelled=lambda: False,
        )

    result = asyncio.run(scenario())
    assert result.status == "completed"
    assert result.sources, "search_knowledge should retrieve context chunks"
    assert result.answer == "Лимит Team — 1024 МиБ."
    assert "Источники:" not in result.answer
    assert result.sources_added_by_app is False
    assert result.model_citations == []


def test_fit_messages_preserves_current_question_and_truncates_tool_payload():
    from nimbusdesk.agent import _fit_messages

    system = {"role": "system", "content": "s" * 6000}
    history = [
        {"role": "user", "content": "old question " * 400},
        {"role": "assistant", "content": "old answer"},
    ]
    current = {"role": "user", "content": "текущий вопрос пользователя"}
    tool = {"role": "tool", "name": "search_knowledge", "content": "x" * 6000}
    fitted = _fit_messages([system, *history, current, tool], max_chars=12000)
    contents = [m.get("content", "") for m in fitted]
    assert "текущий вопрос пользователя" in contents
    assert "old question " * 400 not in contents
    assert any("[truncated]" in c and len(c) <= 4100 for c in contents)
    assert sum(len(c) for c in contents) <= 12000


def test_memory_tool_rejects_invalid_key():
    import asyncio

    from nimbusdesk.config import load_config
    from nimbusdesk.security import Identity
    from nimbusdesk.tools import ToolContext, execute_tool

    ctx = ToolContext(
        identity=Identity("alice", "aurora", "user", "tok-alice"),
        namespace="tool-ns",
        config=load_config(),
        request_id="req-memory-key-test",
    )
    result = asyncio.run(execute_tool("save_memory", {"key": "bad key!", "value": "x"}, ctx))
    assert result["ok"] is False and result["error"]["code"] == "invalid_arguments"


def test_partial_provider_stream_resets_before_retry(env, monkeypatch):
    import asyncio

    from nimbusdesk.config import load_config
    from nimbusdesk.llm import LLMError, LLMResponse, OpenAIProvider
    from nimbusdesk.settings import get_settings

    monkeypatch.setattr(get_settings(), "openai_api_key", "test-key")
    cfg = load_config()
    cfg.data["agent"]["retry_base_delay_s"] = 0.0
    provider = OpenAIProvider(cfg)
    calls = {"n": 0}
    events = []

    async def fake_stream_once(client, messages, tools, on_delta, *args, **kwargs):
        calls["n"] += 1
        if calls["n"] == 1:
            await on_delta("partial ")
            raise LLMError("http_500", "simulated mid-stream failure", retryable=True)
        await on_delta("final")
        return LLMResponse(content="final", model="fake", prompt_tokens=1, completion_tokens=1)

    async def on_delta(text):
        events.append(("token", text))

    async def on_reset():
        events.append(("reset", ""))

    provider.on_reset = on_reset
    monkeypatch.setattr(provider, "_stream_once", fake_stream_once)
    response = asyncio.run(
        provider.complete([{"role": "user", "content": "hi"}], [], on_delta=on_delta)
    )
    assert response.content == "final"
    assert calls["n"] == 2
    assert events == [("token", "partial "), ("reset", ""), ("token", "final")]
