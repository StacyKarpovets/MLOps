"""Provenance checks for the committed final evaluation/load artifacts.

These tests are skipped if artifacts were removed by `make clean`.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
FINAL_EVAL = ROOT / "artifacts" / "eval" / "final-cloudru"
FINAL_LOAD = ROOT / "artifacts" / "load" / "final-cloudru"
PROMPT_FILES = {
    "baseline": ROOT / "config" / "prompts" / "baseline" / "system.md",
    "candidate": ROOT / "config" / "prompts" / "candidate" / "system.md",
}
SPLIT_FILES = {
    "eval": ROOT / "data" / "cases_eval.jsonl",
    "custom": ROOT / "data" / "cases_custom.jsonl",
    "holdout": ROOT / "data" / "cases_holdout.jsonl",
    "memory": ROOT / "data" / "cases_memory.jsonl",
}


def _final_eval_files() -> list[Path]:
    files = sorted(FINAL_EVAL.glob("*.json")) if FINAL_EVAL.exists() else []
    if not files:
        pytest.skip("final eval artifacts are not present (removed by make clean?)")
    return files


def _load_files() -> list[Path]:
    files = sorted(FINAL_LOAD.glob("*.json")) if FINAL_LOAD.exists() else []
    if not files:
        pytest.skip("final load artifacts are not present (removed by make clean?)")
    return files


def test_final_artifact_cases_sha256_match_issued_data():
    for path in _final_eval_files():
        data = json.loads(path.read_text(encoding="utf-8"))
        split = data["split"]
        expected = hashlib.sha256(SPLIT_FILES[split].read_bytes()).hexdigest()
        assert data["manifest"]["cases_sha256"] == expected, path.name


def test_final_artifact_prompt_version_matches_prompt_file():
    for path in _final_eval_files() + _load_files():
        data = json.loads(path.read_text(encoding="utf-8"))
        manifest = data["manifest"]
        prompt_key = manifest.get("config_version") or data.get("config")
        prompt_sha = hashlib.sha256(PROMPT_FILES[prompt_key].read_bytes()).hexdigest()[:12]
        assert manifest["prompt_version"] == prompt_sha, path.name


def test_final_artifacts_share_one_code_version_and_config_fingerprints():
    versions = set()
    fingerprints: dict[tuple[str, str], set[str]] = {}
    for path in _final_eval_files() + _load_files():
        data = json.loads(path.read_text(encoding="utf-8"))
        manifest = data["manifest"]
        versions.add(manifest["code_version"])
        kind = "load" if "levels" in data else data.get("split", "eval")
        fingerprints.setdefault((manifest["config_version"], kind), set()).add(
            manifest["config_fingerprint"]
        )
        if manifest.get("postprocess"):
            recompute_version = manifest["postprocess"].get("recompute_code_version")
            assert recompute_version and recompute_version != "unknown"
    assert len(versions) == 1
    assert versions != {"unknown"}
    for key, values in fingerprints.items():
        assert len(values) == 1, f"multiple fingerprints for {key}: {values}"


def test_final_artifact_judge_uses_an_independent_model_family():
    for path in _final_eval_files():
        data = json.loads(path.read_text(encoding="utf-8"))
        if not data["metrics"].get("facts", {}).get("den"):
            continue
        judge_model = str(data.get("judge_model") or "")
        agent_model = str(data.get("model") or "")
        assert judge_model and judge_model != agent_model, path.name
        assert not judge_model.lower().startswith("qwen"), path.name


def test_fault_retry_trace_is_reproducible_mock_simulator():
    path = ROOT / "artifacts" / "fault_retry_trace.json"
    if not path.exists():
        pytest.skip("fault retry trace is not present (removed by make clean?)")
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["mode"] == "mock-simulator"
    assert data["fault"] == "llm_429_once"
    assert data["state"] == "completed"
    assert data["done"]["usage"]["cost_rub"] == 0.0
    spans = data["spans"]
    llm_spans = [s for s in spans if s["name"] == "llm.call"]
    assert llm_spans and all(s["attributes"]["provider"] == "mock" for s in llm_spans)
    assert all(s["attributes"]["model"] == "mock" for s in llm_spans)
    assert all(s["attributes"]["retries"] >= 1 for s in llm_spans)
    assert data.get("reproduction") == "python scripts/fault_retry_demo.py"


def test_live_restart_rollback_and_demo_artifacts_are_consistent():
    """Live evidence from Docker/Postgres runs must prove switch/rollback and restarts."""
    rollback = json.loads((ROOT / "artifacts" / "rollback_demo.json").read_text(encoding="utf-8"))
    assert rollback["ok"] is True
    assert [step["config"] for step in rollback["sequence"]] == [
        "baseline",
        "candidate",
        "baseline",
    ]
    assert all(step["config_seen"] == step["config"] for step in rollback["sequence"])
    assert all(step["state"] == "completed" for step in rollback["sequence"])
    messages = rollback["conversation"]["messages"]
    assert len(messages) == 6
    assert [m["role"] for m in messages] == ["user", "assistant"] * 3

    restart = json.loads(
        (ROOT / "artifacts" / "restart_dialogue_demo.json").read_text(encoding="utf-8")
    )
    assert restart["ok"] is True
    assert restart["health_after"]["status"] == "ok"
    assert restart["messages_before"] == restart["messages_after"]
    assert restart["messages_after"]
    assert restart["request_state_after"]["status"] == "completed"

    memory_restart = json.loads(
        (ROOT / "artifacts" / "restart_demo.json").read_text(encoding="utf-8")
    )
    assert memory_restart["ok"] is True
    assert memory_restart["before"]["facts"] == memory_restart["after"]["facts"]
    assert memory_restart["health"]["checks"]["vector_store"]["backend"] == "qdrant"

    demos = json.loads((ROOT / "artifacts" / "demo_traces.json").read_text(encoding="utf-8"))
    traces = demos["traces"]
    assert len(traces) == 5
    for trace_id, spans in traces.items():
        assert any(span.get("name") == "request.run" for span in spans), trace_id
        assert any(span.get("name") == "llm.call" for span in spans), trace_id
    normal = next(
        spans
        for spans in traces.values()
        if any(
            span.get("name") == "tool.call"
            and (span.get("attributes") or {}).get("tool") == "search_knowledge"
            for span in spans
        )
    )
    assert any(span.get("name") == "retrieval.search" for span in normal)
    assert any(
        span.get("name") == "llm.call"
        and (span.get("attributes") or {}).get("prompt_version")
        for spans in traces.values()
        for span in spans
    )


def test_llm_call_metrics_artifact_matches_saved_traces():
    from scripts.trace_metrics import build

    path = ROOT / "artifacts" / "llm_call_metrics.json"
    if not path.exists():
        pytest.skip("llm call metrics artifact is not present")
    summary = json.loads(path.read_text(encoding="utf-8"))
    expected = build(
        [ROOT / "artifacts" / "demo_traces.json", ROOT / "artifacts" / "fault_retry_trace.json"]
    )
    assert summary["overall"] == expected["overall"]
    assert len(summary["sources"]) == len(expected["sources"])
    for actual, exp in zip(summary["sources"], expected["sources"]):
        assert Path(actual["file"]).name == Path(exp["file"]).name
        assert actual["llm_calls"] == exp["llm_calls"]
        assert actual["llm_first_token_ms"] == exp["llm_first_token_ms"]
        assert actual["retries"] == exp["retries"]


def test_final_artifacts_are_clean_runs_without_postprocess_or_stale_notes():
    for path in _final_eval_files() + _load_files():
        data = json.loads(path.read_text(encoding="utf-8"))
        assert "postprocess" not in data, path.name
        for result in data.get("results", []):
            assert "state_completed" in result["checks"], (path.name, result.get("case_id"))
            for note in result.get("notes", []):
                assert "unrecognised" not in note.lower(), (path.name, note)
