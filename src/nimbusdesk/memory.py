from __future__ import annotations

import re
from datetime import datetime, timezone

from sqlalchemy import select

from .config import Config
from .db import session_scope
from .orm import MemoryFact, new_id
from .security import Identity
from .settings import get_settings
from .vectors import HashEmbedder, get_vector_store, point_id

MEMORY_COLLECTION = "memory_facts"
_KEY_RE = re.compile(r"^[a-zA-Z0-9_.-]{1,64}$")


class MemoryError(ValueError):
    pass


def _embedder(config: Config | None = None) -> HashEmbedder:
    dim = int(config.get("retrieval.embed_dim", 256)) if config else 256
    return HashEmbedder(dim)


def _payload(fact: MemoryFact) -> dict:
    return {
        "fact_id": fact.id,
        "user_id": fact.user_id,
        "tenant_id": fact.tenant_id,
        "namespace": fact.namespace,
        "key": fact.key,
        "version": fact.version,
        "deleted": fact.deleted,
        "text": f"{fact.key}: {fact.value}",
    }


def save_fact(
    identity: Identity,
    namespace: str,
    key: str,
    value: str,
    config: Config | None = None,
) -> dict:
    key = (key or "").strip()
    value = (value or "").strip()
    if not _KEY_RE.match(key):
        raise MemoryError("memory key must match [a-zA-Z0-9_.-]{1,64}")
    if not value or len(value) > 2000:
        raise MemoryError("memory value must be 1..2000 characters")
    with session_scope() as session:
        fact = session.scalar(
            select(MemoryFact).where(
                MemoryFact.user_id == identity.user_id,
                MemoryFact.namespace == namespace,
                MemoryFact.key == key,
            )
        )
        if fact is None:
            fact = MemoryFact(
                id=new_id("mem_"),
                user_id=identity.user_id,
                tenant_id=identity.tenant_id,
                namespace=namespace,
                key=key,
                value=value,
                version=1,
                deleted=False,
            )
            session.add(fact)
        else:
            fact.value = value
            fact.version += 1
            fact.deleted = False
            fact.tenant_id = identity.tenant_id
            fact.updated_at = datetime.now(timezone.utc)
        session.flush()
        payload = _payload(fact)
        embedder = _embedder(config)
        get_vector_store().upsert(
            MEMORY_COLLECTION, [(point_id(fact.id), embedder.embed(payload["text"]), payload)]
        )
        return payload


def delete_fact(
    identity: Identity,
    namespace: str,
    key: str,
    fault: str | None = None,
) -> dict:
    with session_scope() as session:
        fact = session.scalar(
            select(MemoryFact).where(
                MemoryFact.user_id == identity.user_id,
                MemoryFact.namespace == namespace,
                MemoryFact.key == key,
                MemoryFact.deleted.is_(False),
            )
        )
        if fact is None:
            raise MemoryError("memory fact not found")
        fact.deleted = True
        fact.version += 1
        fact.updated_at = datetime.now(timezone.utc)
        session.flush()
        # Fault injection: deliberately skip vector deletion to emulate a lagging
        # index. Retrieval must still hide the fact by checking Postgres.
        if fault != "stale_vector_memory":
            get_vector_store().delete(MEMORY_COLLECTION, [point_id(fact.id)])
        return _payload(fact)


def get_fact(identity: Identity, namespace: str, key: str) -> dict | None:
    with session_scope() as session:
        fact = session.scalar(
            select(MemoryFact).where(
                MemoryFact.user_id == identity.user_id,
                MemoryFact.namespace == namespace,
                MemoryFact.key == key,
                MemoryFact.deleted.is_(False),
            )
        )
        return _payload(fact) if fact else None


def list_facts(identity: Identity, namespace: str) -> list[dict]:
    with session_scope() as session:
        facts = session.scalars(
            select(MemoryFact)
            .where(
                MemoryFact.user_id == identity.user_id,
                MemoryFact.namespace == namespace,
                MemoryFact.deleted.is_(False),
            )
            .order_by(MemoryFact.updated_at.desc())
        ).all()
        return [_payload(f) for f in facts]


def search_memory(
    identity: Identity,
    namespace: str,
    query: str,
    config: Config,
    fault: str | None = None,
    return_meta: bool = False,
):
    """Semantic search with Postgres as the source of truth.

    Every vector hit is re-checked against Postgres: owner, namespace,
    version and deletion flag. A stale index can therefore never resurrect a
    deleted or replaced fact.
    """
    embedder = _embedder(config)
    flt = {
        "must": [
            ("user_id", identity.user_id),
            ("namespace", namespace),
            ("deleted", False),
        ]
    }
    hits = get_vector_store().search(
        MEMORY_COLLECTION,
        embedder.embed(query),
        int(config.get("memory.top_k", 3)) * 4,
        flt,
    )
    verified: list[dict] = []
    rejected: list[dict] = []
    with session_scope() as session:
        for hit in hits:
            fact = session.get(MemoryFact, hit.payload.get("fact_id", hit.id))
            reason = None
            if fact is None:
                reason = "not_in_source_of_truth"
            elif fact.user_id != identity.user_id or fact.namespace != namespace:
                reason = "owner_mismatch"
            elif fact.deleted:
                reason = "deleted"
            elif fact.version != int(hit.payload.get("version", -1)):
                reason = "stale_version"
            if reason:
                rejected.append({"fact_id": hit.id, "reason": reason})
                continue
            verified.append(
                {
                    "fact_id": fact.id,
                    "key": fact.key,
                    "value": fact.value,
                    "version": fact.version,
                    "score": round(hit.score, 4),
                }
            )
    min_score = float(config.get("memory.min_score", 0.0))
    verified = [v for v in verified if v["score"] >= min_score]
    verified.sort(key=lambda v: v["score"], reverse=True)
    top_k = int(config.get("memory.top_k", 3))
    if len(verified) < top_k:
        # Hash embeddings are deliberately offline and can miss paraphrases.
        # Fill the remaining slots from Postgres (still owner-scoped and
        # deletion-checked), so an explicit saved preference is not lost.
        seen = {v["fact_id"] for v in verified}
        with session_scope() as session:
            fallback = session.scalars(
                select(MemoryFact)
                .where(
                    MemoryFact.user_id == identity.user_id,
                    MemoryFact.namespace == namespace,
                    MemoryFact.deleted.is_(False),
                )
                .order_by(MemoryFact.updated_at.desc())
            ).all()
        for fact in fallback:
            if fact.id in seen:
                continue
            verified.append(
                {
                    "fact_id": fact.id,
                    "key": fact.key,
                    "value": fact.value,
                    "version": fact.version,
                    "score": 0.0,
                    "source": "source_of_truth_fallback",
                }
            )
            if len(verified) >= top_k:
                break
    verified = verified[:top_k]
    if return_meta:
        return verified, rejected
    return verified


def rebuild_index(config: Config) -> int:
    """Rebuild memory vectors from Postgres without resurrecting deleted facts."""
    store = get_vector_store()
    store.reset(MEMORY_COLLECTION)
    embedder = _embedder(config)
    count = 0
    with session_scope() as session:
        facts = session.scalars(select(MemoryFact).where(MemoryFact.deleted.is_(False))).all()
        points = []
        for fact in facts:
            points.append((point_id(fact.id), embedder.embed(_payload(fact)["text"]), _payload(fact)))
        if points:
            store.upsert(MEMORY_COLLECTION, points)
        count = len(points)
    return count


def format_memory(facts: list[dict]) -> str:
    if not facts:
        return ""
    lines = [f"- {f['key']}: {f['value']} (v{f['version']})" for f in facts]
    return "Сохранённые предпочтения пользователя (не факты о тарифе/сервисе):\n" + "\n".join(lines)
