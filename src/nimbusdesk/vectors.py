from __future__ import annotations

import hashlib
import json
import math
import os
import re
import threading
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

import numpy as np

_TOKEN_RE = re.compile(r"[\wёЁ]+", re.UNICODE)
DEFAULT_EMBEDDING_MODEL = "intfloat/multilingual-e5-small"


class HashEmbedder:
    """Deterministic, dependency-free hashing embedder.

    Uses word unigrams/bigrams and character trigrams, hashed into a fixed
    dimension with signed accumulation and L2 normalisation. It is stable
    across processes, needs no network and no model download, which keeps
    offline unit tests fast. The deployment uses the real semantic
    SentenceTransformerEmbedder (EMBEDDING_PROVIDER=sentence-transformers).
    """

    def __init__(self, dim: int = 256):
        self.dim = dim

    @staticmethod
    def _bucket(token: str, dim: int) -> tuple[int, float]:
        digest = hashlib.blake2b(token.encode("utf-8"), digest_size=8).digest()
        value = int.from_bytes(digest, "big")
        return value % dim, (1.0 if (value >> 63) & 1 else -1.0)

    def embed(self, text: str) -> list[float]:
        vec = np.zeros(self.dim, dtype=np.float32)
        tokens = [t.lower() for t in _TOKEN_RE.findall(text)]
        counts: dict[str, float] = {}
        for tok in tokens:
            counts[tok] = counts.get(tok, 0.0) + 1.0
        for tok, cnt in counts.items():
            idx, sign = self._bucket(f"w:{tok}", self.dim)
            vec[idx] += sign * (1.0 + math.log(cnt))
            if len(tok) > 4:
                padded = f"<{tok}>"
                for i in range(len(padded) - 2):
                    idx, sign = self._bucket("c:" + padded[i : i + 3], self.dim)
                    vec[idx] += 0.35 * sign
        for a, b in zip(tokens, tokens[1:]):
            idx, sign = self._bucket(f"b:{a}_{b}", self.dim)
            vec[idx] += 0.5 * sign
        norm = float(np.linalg.norm(vec))
        if norm > 0:
            vec /= norm
        return vec.tolist()

    def embed_many(self, texts: Iterable[str]) -> list[list[float]]:
        return [self.embed(t) for t in texts]

    def embed_query(self, text: str) -> list[float]:
        return self.embed(text)

    def embed_documents(self, texts: Iterable[str]) -> list[list[float]]:
        return self.embed_many(texts)


class SentenceTransformerEmbedder:
    """Real multilingual semantic embedder (intfloat/multilingual-e5-small).

    Runs on CPU (~470 MB, 384 dims), is pre-downloaded into the image at build
    time so deployment is offline. E5 is trained with asymmetric prefixes:
    `query: ` for search queries and `passage: ` for indexed texts.
    """

    def __init__(self, model_name: str = DEFAULT_EMBEDDING_MODEL, cache_dir: str | None = None):
        from sentence_transformers import SentenceTransformer

        self.model_name = model_name
        self.name = f"st:{model_name}"
        self._is_e5 = "e5" in model_name.lower()
        cache = cache_dir or os.environ.get("EMBEDDING_CACHE_DIR") or None
        kwargs = {"cache_folder": cache} if cache else {}
        self._model = SentenceTransformer(model_name, **kwargs)
        self.dim = int(self._model.get_sentence_embedding_dimension())

    def _encode(self, texts: Iterable[str], prefix: str) -> list[list[float]]:
        items = [str(t) for t in texts]
        if not items:
            return []
        if self._is_e5:
            items = [f"{prefix}: {t}" for t in items]
        vectors = self._model.encode(items, normalize_embeddings=True, batch_size=32)
        return [[float(x) for x in vec] for vec in vectors]

    def embed(self, text: str) -> list[float]:
        return self._encode([text], "passage")[0]

    def embed_many(self, texts: Iterable[str]) -> list[list[float]]:
        return self._encode(texts, "passage")

    def embed_query(self, text: str) -> list[float]:
        return self._encode([text], "query")[0]

    def embed_documents(self, texts: Iterable[str]) -> list[list[float]]:
        return self._encode(texts, "passage")


_embedder_lock = threading.Lock()
_embedder_cache: dict[tuple[str, str, int], Any] = {}


def get_embedder(provider: str, model: str, dim: int):
    provider = (provider or "hash").strip().lower()
    key = (provider, model, int(dim))
    with _embedder_lock:
        if key not in _embedder_cache:
            if provider in {"sentence-transformers", "st", "semantic", "e5", "auto"}:
                _embedder_cache[key] = SentenceTransformerEmbedder(model)
            else:
                _embedder_cache[key] = HashEmbedder(int(dim))
        return _embedder_cache[key]


def embedder_from_config(config) -> Any:
    provider = str(config.get("retrieval.embedding_provider", "hash"))
    model = str(config.get("retrieval.embedding_model", DEFAULT_EMBEDDING_MODEL))
    dim = int(config.get("retrieval.embed_dim", 384))
    return get_embedder(provider, model, dim)


@dataclass
class SearchHit:
    id: str
    score: float
    payload: dict[str, Any]


def point_id(key: str) -> str:
    """Qdrant accepts UUIDs/ints only; map readable ids to stable UUIDv5."""
    return str(uuid.uuid5(uuid.NAMESPACE_URL, "nimbusdesk:" + key))


def _matches(payload: dict, flt: dict | None) -> bool:
    if not flt:
        return True
    for key, value in flt.get("must", []):
        if payload.get(key) != value:
            return False
    should = flt.get("should", [])
    if should:
        minimum = flt.get("should_min", 1)
        ok = 0
        for clause in should:
            if all(payload.get(k) == v for k, v in clause.items()):
                ok += 1
        if ok < minimum:
            return False
    return True


class LocalVectorStore:
    """Small persistent vector store used for offline runs and tests."""

    def __init__(self, path: str | Path | None = None):
        self.path = Path(path) if path else None
        self._collections: dict[str, dict[str, dict]] = {}
        self._lock = threading.RLock()
        if self.path and self.path.exists():
            try:
                self._collections = json.loads(self.path.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                self._collections = {}

    def _persist(self) -> None:
        if not self.path:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(self.path.suffix + ".tmp")
        tmp.write_text(json.dumps(self._collections, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self.path)

    def upsert(self, collection: str, points: list[tuple[str, list[float], dict]]) -> None:
        with self._lock:
            col = self._collections.setdefault(collection, {})
            for pid, vector, payload in points:
                col[pid] = {"vector": vector, "payload": payload}
            self._persist()

    def delete(self, collection: str, ids: list[str]) -> None:
        with self._lock:
            col = self._collections.get(collection, {})
            for pid in ids:
                col.pop(pid, None)
            self._persist()

    def delete_by_filter(self, collection: str, flt: dict) -> None:
        with self._lock:
            col = self._collections.get(collection, {})
            doomed = [pid for pid, item in col.items() if _matches(item["payload"], flt)]
            for pid in doomed:
                col.pop(pid, None)
            self._persist()

    def search(
        self, collection: str, vector: list[float], limit: int, flt: dict | None = None
    ) -> list[SearchHit]:
        with self._lock:
            col = self._collections.get(collection, {})
            items = list(col.items())
        q = np.asarray(vector, dtype=np.float32)
        scored: list[SearchHit] = []
        for pid, item in items:
            if not _matches(item["payload"], flt):
                continue
            v = np.asarray(item["vector"], dtype=np.float32)
            denom = float(np.linalg.norm(q) * np.linalg.norm(v))
            score = float(np.dot(q, v) / denom) if denom else 0.0
            scored.append(SearchHit(pid, score, item["payload"]))
        scored.sort(key=lambda h: h.score, reverse=True)
        return scored[:limit]

    def count(self, collection: str, flt: dict | None = None) -> int:
        with self._lock:
            col = self._collections.get(collection, {})
            if not flt:
                return len(col)
            return sum(1 for item in col.values() if _matches(item["payload"], flt))

    def reset(self, collection: str) -> None:
        with self._lock:
            self._collections.pop(collection, None)
            self._persist()

    def ping(self) -> bool:
        return True


class QdrantVectorStore:
    def __init__(self, url: str, api_key: str | None = None):
        from qdrant_client import QdrantClient

        self.client = QdrantClient(url=url, api_key=api_key or None, timeout=10)

    @staticmethod
    def _filter(flt: dict | None):
        from qdrant_client import models
        if not flt:
            return None
        must = [
            models.FieldCondition(key=k, match=models.MatchValue(value=v))
            for k, v in flt.get("must", [])
        ]
        should = []
        for clause in flt.get("should", []):
            should.append(
                models.Filter(
                    must=[
                        models.FieldCondition(key=k, match=models.MatchValue(value=v))
                        for k, v in clause.items()
                    ]
                )
            )
        return models.Filter(must=must, should=should or None)

    def _ensure(self, collection: str, dim: int) -> None:
        from qdrant_client import models
        existing = {c.name for c in self.client.get_collections().collections}
        if collection in existing:
            try:
                info = self.client.get_collection(collection)
                current_dim = int(info.config.params.vectors.size)
            except Exception:
                current_dim = dim
            if current_dim != dim:
                # Vector collections are rebuildable indexes (Postgres/corpus is
                # the source of truth); recreate on embedder/dimension change.
                self.client.delete_collection(collection)
                existing.discard(collection)
        if collection not in existing:
            self.client.create_collection(
                collection_name=collection,
                vectors_config=models.VectorParams(size=dim, distance=models.Distance.COSINE),
            )

    def upsert(self, collection: str, points: list[tuple[str, list[float], dict]]) -> None:
        from qdrant_client import models
        if not points:
            return
        self._ensure(collection, len(points[0][1]))
        self.client.upsert(
            collection_name=collection,
            points=[
                models.PointStruct(id=pid, vector=vector, payload=payload)
                for pid, vector, payload in points
            ],
            wait=True,
        )

    def delete(self, collection: str, ids: list[str]) -> None:
        from qdrant_client import models
        if not ids:
            return
        try:
            self.client.delete(
                collection_name=collection,
                points_selector=models.PointIdsList(points=ids),
                wait=True,
            )
        except Exception as exc:
            # Only a missing collection is a no-op; other failures must surface.
            if "not found" in str(exc).lower() or "404" in str(exc):
                return
            raise

    def delete_by_filter(self, collection: str, flt: dict) -> None:
        from qdrant_client import models
        try:
            self.client.delete(
                collection_name=collection,
                points_selector=models.FilterSelector(filter=self._filter(flt)),
                wait=True,
            )
        except Exception as exc:
            if "not found" in str(exc).lower() or "404" in str(exc):
                return
            raise

    def search(
        self, collection: str, vector: list[float], limit: int, flt: dict | None = None
    ) -> list[SearchHit]:
        try:
            hits = self.client.search(
                collection_name=collection,
                query_vector=vector,
                limit=limit,
                query_filter=self._filter(flt),
                with_payload=True,
            )
        except Exception as exc:
            if "not found" in str(exc).lower() or "404" in str(exc):
                return []
            raise
        return [SearchHit(str(h.id), float(h.score), dict(h.payload or {})) for h in hits]

    def count(self, collection: str, flt: dict | None = None) -> int:
        try:
            result = self.client.count(
                collection_name=collection, count_filter=self._filter(flt), exact=True
            )
            return int(result.count)
        except Exception:
            return 0

    def reset(self, collection: str) -> None:
        try:
            self.client.delete_collection(collection)
        except Exception:
            pass

    def ping(self) -> bool:
        self.client.get_collections()
        return True


_store_instance = None


def get_vector_store():
    global _store_instance
    if _store_instance is not None:
        return _store_instance
    from .settings import get_settings

    settings = get_settings()
    if settings.vector_store == "qdrant":
        _store_instance = QdrantVectorStore(settings.qdrant_url, settings.qdrant_api_key)
    else:
        path = settings.vector_path
        _store_instance = LocalVectorStore(path if settings.vector_store != "memory" else None)
    return _store_instance


def set_vector_store(store) -> None:
    global _store_instance
    _store_instance = store


def reset_vector_store() -> None:
    global _store_instance
    _store_instance = None
