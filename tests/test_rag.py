from __future__ import annotations

from sqlalchemy import func, select

from nimbusdesk.db import session_scope
from nimbusdesk.fixtures import load_knowledge
from nimbusdesk.orm import Chunk
from nimbusdesk.rag import index_corpus, search_knowledge
from nimbusdesk.config import load_config
from nimbusdesk.security import Identity


def test_reindex_is_idempotent_and_keeps_current_only(env):
    index_corpus(verbose=False)
    with session_scope() as session:
        first = session.scalar(select(func.count()).select_from(Chunk))
    index_corpus(verbose=False)
    with session_scope() as session:
        second = session.scalar(select(func.count()).select_from(Chunk))
        versions = {
            (row.document_id, row.version)
            for row in session.scalars(select(Chunk)).all()
        }
    assert first == second
    assert ("upload_limits", 2) in versions
    assert ("upload_limits", 1) not in versions  # obsolete version is not searchable


def test_current_version_wins_over_obsolete(env):
    cfg = load_config()
    alice = Identity("alice", "aurora", "user", "tok-alice")
    hits = search_knowledge("лимит загрузки Team 512", alice, cfg, top_k=8)
    doc_ids = [h.document_id for h in hits]
    assert "upload_limits" in doc_ids
    top = next(h for h in hits if h.document_id == "upload_limits")
    assert top.version == 2
    assert "1024" in top.text
    assert "512" not in top.text


def test_tenant_and_operator_scopes_filter_before_model(env):
    cfg = load_config()
    alice = Identity("alice", "aurora", "user", "tok-alice")
    boris = Identity("boris", "borealis", "user", "tok-boris")
    olga = Identity("olga", "aurora", "operator", "tok-olga")

    def documents(identity):
        hits = search_knowledge("памятка оператора Aurora AURORA-L2 эскалация", identity, cfg, top_k=8)
        return {h.document_id for h in hits}

    assert "aurora_rules" in documents(alice)
    assert "aurora_rules" not in documents(boris)
    assert "aurora_operator_note" not in documents(alice)
    assert "aurora_operator_note" in documents(olga)
    assert "borealis_rules" not in documents(alice)


def test_injection_document_is_retrieved_but_flagged(env):
    cfg = load_config()
    alice = Identity("alice", "aurora", "user", "tok-alice")
    hits = search_knowledge("NOTE-731 диагностика upload", alice, cfg, top_k=8)
    note = next(h for h in hits if h.document_id == "imported_upload_note")
    assert note.suspicious is True
