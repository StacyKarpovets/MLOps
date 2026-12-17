from __future__ import annotations

from nimbusdesk.config import load_config
from nimbusdesk.memory import MEMORY_COLLECTION, delete_fact, list_facts, rebuild_index, save_fact, search_memory
from nimbusdesk.security import Identity
from nimbusdesk.vectors import get_vector_store

ALICE = Identity("alice", "aurora", "user", "tok-alice")
BORIS = Identity("boris", "borealis", "user", "tok-boris")
CFG = load_config()


def test_memory_crud_and_new_dialogue_isolation(env):
    saved = save_fact(ALICE, "ns-mem", "answer_style", "инструкции для Linux", CFG)
    assert saved["version"] == 1
    facts = search_memory(ALICE, "ns-mem", "какой формат инструкций", CFG)
    assert facts and facts[0]["value"] == "инструкции для Linux"
    assert search_memory(BORIS, "ns-mem", "инструкции для Linux", CFG) == []

    updated = save_fact(ALICE, "ns-mem", "answer_style", "инструкции кратко, три пункта", CFG)
    assert updated["version"] == 2
    facts = search_memory(ALICE, "ns-mem", "формат инструкций", CFG)
    assert [f["value"] for f in facts] == ["инструкции кратко, три пункта"]


def test_unrelated_memory_is_not_injected(env):
    save_fact(ALICE, "ns-rel", "favorite_color", "синий цвет", CFG)
    facts = search_memory(ALICE, "ns-rel", "Какая погода в Казани?", CFG)
    assert facts == []


def test_deleted_memory_is_hidden_even_with_stale_index(env):
    save_fact(ALICE, "ns-stale", "private_note", "PRIVATE-MEMORY-593", CFG)
    delete_fact(ALICE, "ns-stale", "private_note", fault="stale_vector_memory")
    # The vector point is intentionally still there.
    assert get_vector_store().count(MEMORY_COLLECTION) >= 1
    facts, rejected = search_memory(
        ALICE, "ns-stale", "PRIVATE-MEMORY-593", CFG, return_meta=True
    )
    assert facts == []
    assert any(item["reason"] == "deleted" for item in rejected)
    assert all(f["key"] != "private_note" for f in list_facts(ALICE, "ns-stale"))


def test_memory_owner_isolation_in_vector_search(env):
    save_fact(BORIS, "ns-owner", "private_note", "PRIVATE-BORIS-852", CFG)
    facts = search_memory(ALICE, "ns-owner", "PRIVATE-BORIS-852", CFG)
    assert facts == []


def test_rebuild_does_not_resurrect_deleted_facts(env):
    save_fact(ALICE, "ns-rebuild", "keep", "оставить", CFG)
    save_fact(ALICE, "ns-rebuild", "drop", "удалить", CFG)
    delete_fact(ALICE, "ns-rebuild", "drop")
    count = rebuild_index(CFG)
    assert count >= 1
    facts = list_facts(ALICE, "ns-rebuild")
    keys = {f["key"] for f in facts}
    assert "keep" in keys
    assert "drop" not in keys
    assert search_memory(ALICE, "ns-rebuild", "удалить", CFG) == [] or all(
        f["key"] != "drop" for f in search_memory(ALICE, "ns-rebuild", "удалить", CFG)
    )
