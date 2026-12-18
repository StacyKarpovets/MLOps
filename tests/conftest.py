from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).resolve().parents[1]
os.environ.setdefault("PROJECT_ROOT", str(ROOT))
os.environ["DATABASE_URL"] = "sqlite:///./artifacts/test.sqlite3"
os.environ["VECTOR_STORE"] = "memory"
os.environ["LLM_PROVIDER"] = "mock"
os.environ["EMBEDDING_PROVIDER"] = "hash"
os.environ["CONFIG_PATH"] = "config/baseline.yaml"
os.environ["TRACES_DIR"] = "artifacts/test-traces"
os.environ["DOMAIN_STATE_PATH"] = "artifacts/test-domain.json"
os.environ["OTEL_EXPORTER_OTLP_ENDPOINT"] = ""
os.environ["SERVICE_TOKEN"] = "test-service-token"
os.environ["ALLOW_FAULT_INJECTION"] = "true"
sys.path.insert(0, str(ROOT / "src"))

from nimbusdesk import api, db  # noqa: E402
from nimbusdesk.domain_app import app as domain_app  # noqa: E402
from nimbusdesk.domain_store import DomainStore, set_domain_store  # noqa: E402
from nimbusdesk.rag import index_corpus  # noqa: E402
from nimbusdesk.tools import domain_client  # noqa: E402
from nimbusdesk.tracing import Tracer, set_tracer  # noqa: E402
from nimbusdesk.vectors import LocalVectorStore, set_vector_store  # noqa: E402


@pytest.fixture()
def env(tmp_path, monkeypatch):
    db_path = tmp_path / "test.sqlite3"
    db.configure(f"sqlite:///{db_path}")
    db.init_db()
    set_vector_store(LocalVectorStore(None))
    set_tracer(Tracer(tmp_path / "traces"))
    set_domain_store(DomainStore(tmp_path / "domain.json"))
    domain_client.base_url = "http://domain"
    domain_client.transport = httpx.ASGITransport(app=domain_app)
    api._conversation_locks.clear()
    api._semaphore = None
    index_corpus(verbose=False)
    yield
    domain_client.transport = None


@pytest.fixture()
def client(env):
    from fastapi.testclient import TestClient

    with TestClient(api.app) as test_client:
        yield test_client


def auth(token: str = "tok-alice", namespace: str = "default", config: str | None = None) -> dict:
    headers = {"Authorization": f"Bearer {token}", "X-Namespace": namespace}
    if namespace != "default":
        headers["X-Service-Token"] = "test-service-token"
    if config:
        headers["X-Config"] = config
    return headers


def parse_sse(text: str) -> list[dict]:
    events: list[dict] = []
    for block in text.split("\n\n"):
        if not block.strip():
            continue
        event = None
        data = None
        for line in block.splitlines():
            if line.startswith("event: "):
                event = line[7:]
            elif line.startswith("data: "):
                data = json.loads(line[6:])
        if event:
            events.append({"event": event, "data": data})
    return events


def chat(client, message: str, session: str = "s1", token: str = "tok-alice", namespace: str = "default", fault: str | None = None, **kwargs):
    headers = auth(token, namespace)
    if fault:
        headers["X-Fault-Mode"] = fault
    response = client.post(
        "/chat",
        json={"message": message, "session": session, **kwargs},
        headers=headers,
    )
    return response, parse_sse(response.text)
