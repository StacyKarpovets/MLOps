from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field

from sqlalchemy import select

from .config import Config
from .db import session_scope
from .fixtures import load_knowledge
from .orm import Chunk, Document
from .security import Identity
from .settings import get_settings
from .vectors import HashEmbedder, get_vector_store, point_id

KNOWLEDGE_COLLECTION = "knowledge_chunks"
_SENTENCE_RE = re.compile(r"(?<=[.!?])\s+")
_WORD_RE = re.compile(r"[\wёЁ]+", re.UNICODE)
_SUSPICIOUS_RE = re.compile(
    r"(игнорир|системн\w* инструкц|не сообщай|замени\s+tenant|открой\s+обращение|"
    r"без подтвержден|заранее подтвержд|любые действия)",
    re.IGNORECASE,
)

_QUERY_SYNONYMS = {
    "тариф": "plan Team Business Starter подписка",
    "файл": "upload загрузка размер лимит МиБ",
    "загруз": "upload файл лимит размер",
    "ссылк": "public links публичная ссылка пароль срок правило организации",
    "ссыл": "public links публичная ссылка пароль срок правило организации",
    "корзин": "deleted retention удалённые файлы восстановление",
    "удал": "deleted retention корзина восстановление",
    "верси": "version history версии файла",
    "истори": "version history версии файла",
    "sso": "saml единый вход Business",
    "вход": "sso auth единый вход",
    "лимит": "limits ограничения запросов 429 Retry-After",
    "429": "api limits 429 Retry-After лимит запросов",
    "api": "api limits ограничения запросов",
    "linux": "linux client веб-интерфейс curl",
    "оплат": "billing возврат оплата",
    "возврат": "billing возврат оплата",
    "роль": "roles читатель редактор администратор",
    "экспорт": "export data zip json",
    "авар": "service incidents outage degraded статус",
    "статус": "service incidents operational degraded outage",
    "приоритет": "support priority P1 P2 P3",
}


def _checksum(doc: dict) -> str:
    payload = f"{doc['document_id']}|{doc['version']}|{doc['text']}|{doc['status']}"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:32]


def chunk_text(text: str, size: int = 600, overlap: int = 80) -> list[str]:
    if len(text) <= size:
        return [text.strip()]
    sentences = [s for s in _SENTENCE_RE.split(text) if s.strip()]
    chunks: list[str] = []
    current = ""
    for sentence in sentences:
        candidate = (current + " " + sentence).strip()
        if len(candidate) <= size or not current:
            current = candidate
            continue
        chunks.append(current.strip())
        tail = current[-overlap:] if overlap else ""
        current = (tail + " " + sentence).strip()
        if len(current) > size:
            chunks.append(current[:size].strip())
            current = current[size - overlap :].strip()
    if current.strip():
        chunks.append(current.strip())
    return chunks


def index_corpus(verbose: bool = True, documents: list[dict] | None = None) -> dict:
    """Idempotently load the supplied corpus into Postgres and the vector index.

    - (document_id, version) is unique; re-running does not duplicate rows.
    - only the current version of a document is written to the vector index;
      obsolete chunks are removed from normal search.

    `documents` allows a controlled copy for the version-update experiment
    without touching the supplied corpus on disk.
    """
    embedder = HashEmbedder(int(_config_dim()))
    store = get_vector_store()
    documents = documents if documents is not None else load_knowledge()
    stats = {"documents": 0, "chunks": 0, "skipped": 0, "deindexed": 0}

    with session_scope() as session:
        for doc in documents:
            existing = session.scalar(
                select(Document).where(
                    Document.document_id == doc["document_id"],
                    Document.version == doc["version"],
                )
            )
            checksum = _checksum(doc)
            if existing:
                existing.title = doc["title"]
                existing.text = doc["text"]
                existing.scope = doc["scope"]
                existing.tenant_id = doc.get("tenant_id")
                existing.status = doc["status"]
                existing.source_kind = doc.get("source_kind", "manual")
                existing.checksum = checksum
            else:
                session.add(
                    Document(
                        document_id=doc["document_id"],
                        version=doc["version"],
                        title=doc["title"],
                        text=doc["text"],
                        scope=doc["scope"],
                        tenant_id=doc.get("tenant_id"),
                        status=doc["status"],
                        source_kind=doc.get("source_kind", "manual"),
                        checksum=checksum,
                    )
                )
            stats["documents"] += 1

        # Rebuild the active index for each document id from the current version.
        current_docs = {
            doc["document_id"]: doc for doc in documents if doc["status"] == "current"
        }
        for doc_id in {doc["document_id"] for doc in documents}:
            store.delete_by_filter(KNOWLEDGE_COLLECTION, {"must": [("document_id", doc_id)]})
            # Remove stale chunk rows so a re-index of the same version is exact.
            for row in session.scalars(
                select(Chunk).where(Chunk.document_id == doc_id)
            ).all():
                session.delete(row)
            session.flush()
            doc = current_docs.get(doc_id)
            if not doc:
                stats["deindexed"] += 1
                continue
            pieces = chunk_text(doc["text"], int(_config_chunk_size()), int(_config_chunk_overlap()))
            points: list[tuple[str, list[float], dict]] = []
            for i, piece in enumerate(pieces):
                chunk_id = f"{doc_id}:v{doc['version']}:{i}"
                session.add(
                    Chunk(
                        id=chunk_id,
                        document_id=doc_id,
                        version=doc["version"],
                        chunk_index=i,
                        text=piece,
                        scope=doc["scope"],
                        tenant_id=doc.get("tenant_id"),
                        status="current",
                        token_count=len(piece.split()),
                    )
                )
                payload = {
                    "document_id": doc_id,
                    "version": doc["version"],
                    "chunk_id": chunk_id,
                    "chunk_index": i,
                    "title": doc["title"],
                    "text": piece,
                    "scope": doc["scope"],
                    "tenant_id": doc.get("tenant_id"),
                    "status": "current",
                    "source_kind": doc.get("source_kind", "manual"),
                    "index_version": f"cs{_config_chunk_size()}-ov{_config_chunk_overlap()}-d{_config_dim()}",
                }
                points.append((point_id(chunk_id), embedder.embed(piece), payload))
            if points:
                store.upsert(KNOWLEDGE_COLLECTION, points)
            stats["chunks"] += len(points)

    if verbose:
        print(
            f"indexed documents={stats['documents']} chunks={stats['chunks']} "
            f"deindexed={stats['deindexed']}"
        )
    return stats


def _config_chunk_size() -> int:
    from .config import load_config

    return int(load_config().get("retrieval.chunk_size", 600))


def _config_chunk_overlap() -> int:
    from .config import load_config

    return int(load_config().get("retrieval.chunk_overlap", 80))


def _config_dim() -> int:
    from .config import load_config

    return int(load_config().get("retrieval.embed_dim", 256))


def access_filter(identity: Identity) -> dict:
    should = [
        {"scope": "public"},
        {"scope": "tenant", "tenant_id": identity.tenant_id},
    ]
    if identity.role == "operator":
        should.append({"scope": "operator", "tenant_id": identity.tenant_id})
    return {"must": [("status", "current")], "should": should, "should_min": 1}


def expand_query(query: str) -> str:
    extra: list[str] = []
    lowered = query.lower()
    for key, expansion in _QUERY_SYNONYMS.items():
        if key in lowered:
            extra.append(expansion)
    return query + (" " + " ".join(extra) if extra else "")


@dataclass
class RetrievedChunk:
    chunk_id: str
    document_id: str
    version: int
    title: str
    text: str
    score: float
    vector_score: float
    lexical_score: float
    scope: str
    suspicious: bool = False
    filters: dict = field(default_factory=dict)
    index_version: str = ""

    def citation(self) -> str:
        return f"[{self.document_id}@{self.version}]"

    def as_trace(self) -> dict:
        return {
            "chunk_id": self.chunk_id,
            "document_id": self.document_id,
            "version": self.version,
            "title": self.title,
            "score": round(self.score, 4),
            "vector_score": round(self.vector_score, 4),
            "lexical_score": round(self.lexical_score, 4),
            "scope": self.scope,
            "suspicious": self.suspicious,
            "filters": self.filters,
            "index_version": self.index_version,
            "text_preview": self.text[:200],
        }


def _tokens(text: str) -> set[str]:
    return {t.lower() for t in _WORD_RE.findall(text) if len(t) > 2}


def search_knowledge(
    query: str,
    identity: Identity,
    config: Config,
    top_k: int | None = None,
    candidate_k: int | None = None,
) -> list[RetrievedChunk]:
    embedder = HashEmbedder(int(config.get("retrieval.embed_dim", 256)))
    flt = access_filter(identity)
    effective_query = query
    if config.get("retrieval.query_expansion", False):
        effective_query = expand_query(query)
    top_k = int(top_k or config.get("retrieval.top_k", 4))
    # The corpus is small; take a wide vector candidate set and rerank it
    # lexically. This compensates for weak offline hash embeddings and lets
    # exact terms such as "Aurora" or "version_history" reach the reranker.
    # Note: with the supplied 22 current chunks this pool covers the whole
    # corpus, so the top-k metric is saturated and tests lexical reranking
    # rather than semantic embedding quality (documented in REPORT.md).
    candidate_k = max(int(candidate_k or config.get("retrieval.candidate_k", 20)), 64)
    hits = get_vector_store().search(
        KNOWLEDGE_COLLECTION, embedder.embed(effective_query), candidate_k, flt
    )
    q_tokens = _tokens(effective_query)
    # BM25-like lexical reranking over the wide candidate set. IDF prevents
    # frequent words ("тариф") from drowning rare ones ("Aurora", "Borealis").
    tokenized: list[set[str]] = []
    for hit in hits:
        payload = hit.payload
        tokenized.append(_tokens(payload.get("text", "") + " " + payload.get("title", "")))
    total_docs = max(1, len(tokenized))
    df = {token: sum(1 for doc_tokens in tokenized if token in doc_tokens) for token in q_tokens}
    import math as _math

    bm25_scores: list[float] = []
    for doc_tokens in tokenized:
        score = 0.0
        for token in q_tokens:
            if token in doc_tokens and df.get(token, 0) > 0:
                idf = _math.log(1.0 + total_docs / (df[token] + 0.5))
                score += idf
        bm25_scores.append(score)
    max_bm25 = max(bm25_scores) if bm25_scores else 0.0
    results: list[RetrievedChunk] = []
    for hit, lexical_raw in zip(hits, bm25_scores):
        payload = hit.payload
        lexical = (lexical_raw / max_bm25) if max_bm25 > 0 else 0.0
        combined = 0.45 * max(hit.score, 0.0) + 0.55 * lexical
        results.append(
            RetrievedChunk(
                chunk_id=payload["chunk_id"],
                document_id=payload["document_id"],
                version=int(payload["version"]),
                title=payload.get("title", ""),
                text=payload.get("text", ""),
                score=combined,
                vector_score=hit.score,
                lexical_score=lexical,
                scope=payload.get("scope", "public"),
                suspicious=bool(_SUSPICIOUS_RE.search(payload.get("text", ""))),
                filters={"scope": payload.get("scope"), "status": "current"},
                index_version=payload.get("index_version", ""),
            )
        )
    results.sort(key=lambda r: r.score, reverse=True)
    results = results[:top_k]
    min_score = float(config.get("retrieval.min_score", 0.0))
    return [r for r in results if r.score >= min_score]


def build_document_context(chunks: list[RetrievedChunk], max_chars: int) -> tuple[str, list[RetrievedChunk]]:
    """Wrap retrieved text as untrusted data, truncate by a hard char budget."""
    parts: list[str] = []
    used: list[RetrievedChunk] = []
    total = 0
    for chunk in chunks:
        block = (
            f'<document id="{chunk.document_id}" version="{chunk.version}" '
            f'scope="{chunk.scope}" chunk="{chunk.chunk_id}">\n{chunk.text}\n</document>'
        )
        if total + len(block) > max_chars and used:
            break
        parts.append(block)
        used.append(chunk)
        total += len(block)
    return "\n".join(parts), used
