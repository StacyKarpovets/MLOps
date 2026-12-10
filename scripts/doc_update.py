from __future__ import annotations

import copy
import sys

from nimbusdesk.config import load_config
from nimbusdesk.fixtures import load_knowledge
from nimbusdesk.rag import index_corpus, search_knowledge
from nimbusdesk.security import Identity


def run_update_demo() -> None:
    """Controlled version transition on an in-memory copy of the corpus.

    The supplied data/knowledge.jsonl is never modified; the current corpus is
    restored at the end, so this cannot contaminate a later baseline/candidate
    comparison.
    """
    documents = copy.deepcopy(load_knowledge())
    old = next(
        d for d in documents
        if d["document_id"] == "upload_limits" and d["status"] == "current"
    )
    old["status"] = "obsolete"
    updated = copy.deepcopy(old)
    updated["version"] = old["version"] + 1
    updated["status"] = "current"
    updated["title"] = "Размер загружаемого файла (тестовая версия)"
    updated["text"] = updated["text"].replace("Team — 1024 МиБ", "Team — 2048 МиБ")
    documents.append(updated)

    alice = Identity("alice", "aurora", "user", "tok-alice")
    cfg = load_config()
    try:
        index_corpus(verbose=False, documents=documents)
        hits = search_knowledge("лимит Team 2048 МиБ", alice, cfg, top_k=4)
        top = next((h for h in hits if h.document_id == "upload_limits"), None)
        print(f"  after update: upload_limits version={top.version if top else None}")
        print(f"  text: {top.text[:80] if top else 'not found'}")
        assert top is not None and top.version == updated["version"]
        assert "2048" in top.text
    finally:
        index_corpus(verbose=False)
        print("  corpus restored to the supplied version")


if __name__ == "__main__":
    run_update_demo()
    sys.exit(0)
