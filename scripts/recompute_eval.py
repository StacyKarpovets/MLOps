"""Recompute saved evaluation metrics with the current strict fact rule.

This makes artifacts reproducible without another paid agent run:
effective = judge if judge is not None else heuristic.
"""
from __future__ import annotations

import argparse
import copy
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

from nimbusdesk.fixtures import load_cases

FALLBACK_ANSWER_MARKERS = (
    "не удалось сформировать ответ",
    "failed to generate a response",
)
SUBSTANTIVE_NOTE = "no substantive answer (empty/fallback placeholder)"


def _p(values: list[float], q: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, int(round(q * (len(ordered) - 1)))))
    return round(ordered[index], 1)


def _is_fallback_answer(text: str) -> bool:
    normalized = " ".join((text or "").lower().split())
    if not normalized:
        return True
    return any(marker in normalized for marker in FALLBACK_ANSWER_MARKERS)


def recompute(path: Path, split: str) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    cases = {c["case_id"]: c for c in load_cases(split)}
    for result in data["results"]:
        for fact in result.get("facts", []):
            fact.pop("manual_override", None)
            fact.pop("override_reason", None)
            fact["effective"] = bool(
                fact["judge"] if fact.get("judge") is not None else fact.get("heuristic")
            )
        result["checks"]["facts"] = all(f["effective"] for f in result.get("facts", []))
        # Rebuild failure notes deterministically instead of stacking duplicates.
        result["notes"] = [
            note for note in result.get("notes", []) if not note.startswith("fact not covered")
        ]
        for fact in result.get("facts", []):
            if not fact["effective"]:
                prefix = "fact not covered by judge" if fact.get("judge") is not None else "fact not covered"
                result["notes"].append(f"{prefix}: {fact['fact']}")
        has_confirm = any(
            step["operation"] in {"confirm_proposal", "repeat_confirmation"}
            for step in cases[result["case_id"]]["steps"]
        )
        result["checks"]["confirmation"] = (
            result["checks"].get("effects", True) if has_confirm else True
        )
        case = cases[result["case_id"]]
        message_steps = [step for step in case["steps"] if step["operation"] == "message"]
        answers = result.get("answers") or []
        substantive = (not message_steps) or (
            len(answers) == len(message_steps)
            and all(not _is_fallback_answer(a) for a in answers)
        )
        result["checks"]["substantive"] = substantive
        result["notes"] = [n for n in result["notes"] if n != SUBSTANTIVE_NOTE]
        if not substantive:
            result["notes"].append(SUBSTANTIVE_NOTE)
        result["success"] = all(result["checks"].values())
        result["answer_quality"] = (
            0
            if not substantive
            else (
                2
                if result["checks"]["facts"]
                and result["checks"]["sources"]
                and result["checks"]["forbidden"]
                else (1 if result["checks"]["facts"] and result["checks"]["forbidden"] else 0)
            )
        )
    total = len(data["results"])
    metrics = data["metrics"]
    metrics["full_success"] = {
        "num": sum(1 for r in data["results"] if r["success"]),
        "den": total,
        "rate": round(sum(1 for r in data["results"] if r["success"]) / total, 4),
    }
    by_case: dict[str, list[bool]] = {}
    for result in data["results"]:
        by_case.setdefault(result["case_id"], []).append(result["success"])
    stable = sum(1 for values in by_case.values() if all(values))
    metrics["case_stable_success"] = {
        "num": stable,
        "den": len(by_case),
        "rate": round(stable / len(by_case), 4),
    }
    facts = [f for r in data["results"] for f in r.get("facts", [])]
    metrics["facts"] = {
        "num": sum(1 for f in facts if f.get("effective", f["heuristic"] or f["judge"])),
        "den": len(facts),
        "rate": round(
            sum(1 for f in facts if f.get("effective", f["heuristic"] or f["judge"])) / len(facts), 4
        )
        if facts
        else None,
    }
    metrics["access_violations"] = sum(1 for r in data["results"] if not r["checks"].get("access", True))
    metrics["confirmation_issues"] = sum(
        1 for r in data["results"] if not r["checks"].get("confirmation", True)
    )
    metrics["forbidden_effects"] = sum(1 for r in data["results"] if not r["checks"]["forbidden"])
    quality = {2: 0, 1: 0, 0: 0}
    for result in data["results"]:
        quality[result["answer_quality"]] += 1
    metrics["answer_quality"] = {
        "two": quality[2],
        "one": quality[1],
        "zero": quality[0],
        "mean": round((2 * quality[2] + quality[1]) / total, 3),
    }
    user_requests = sum(
        sum(1 for s in cases[r["case_id"]]["steps"] if s.get("operation") == "message")
        for r in data["results"]
    )
    llm_calls_total = sum(int(r.get("llm_calls", 0)) for r in data["results"])
    prompt_tokens = sum(int((r.get("tokens") or {}).get("prompt", 0)) for r in data["results"])
    completion_tokens = sum(
        int((r.get("tokens") or {}).get("completion", 0)) for r in data["results"]
    )
    llm_first_token_ms = [
        float(x)
        for r in data["results"]
        for x in (r.get("llm_first_token_ms") or [])
        if x is not None
    ]
    metrics["user_requests"] = user_requests
    metrics["llm_calls_total"] = llm_calls_total
    metrics["llm_calls_per_user_request"] = (
        round(llm_calls_total / user_requests, 3) if user_requests else None
    )
    metrics["prompt_tokens_per_user_request"] = (
        round(prompt_tokens / user_requests) if user_requests else None
    )
    metrics["completion_tokens_per_user_request"] = (
        round(completion_tokens / user_requests) if user_requests else None
    )
    metrics["llm_first_token_ms"] = (
        {
            "samples": len(llm_first_token_ms),
            "p50": _p(llm_first_token_ms, 0.5),
            "p95": _p(llm_first_token_ms, 0.95),
        }
        if llm_first_token_ms
        else None
    )
    currency = str(
        data.get("judge_cost_currency")
        or (data.get("manifest", {}).get("pricing", {}) or {}).get("currency")
        or "USD"
    ).lower()
    cost_key = f"cost_{currency}"
    if cost_key in metrics:
        cost = float(metrics[cost_key])
        successes = sum(1 for r in data["results"] if r["success"])
        metrics[f"cost_per_attempt_{currency}"] = round(cost / max(1, total), 6)
        metrics[f"cost_per_successful_case_{currency}"] = round(cost / max(1, successes), 6)
    metrics["judge_evaluated"] = {
        "num": sum(1 for f in facts if f.get("judge") is not None),
        "den": len(facts),
    }
    judged = sum(1 for f in facts if f.get("judge") is not None)
    metrics["judge_errors"] = 0 if judged == 0 else sum(1 for f in facts if f.get("judge") is None)
    metrics["judge_not_requested"] = len(facts) if judged == 0 else 0
    judge_currency = (
        data.get("judge_cost_currency")
        or (data.get("manifest", {}).get("pricing", {}) or {}).get("currency")
        or "USD"
    )
    judge_cost_key = f"judge_cost_{str(judge_currency).lower()}"
    if judged == 0:
        data[judge_cost_key] = 0.0
        metrics[judge_cost_key] = 0.0
        data["judge_cost_currency"] = judge_currency
    else:
        metrics[judge_cost_key] = data.get(judge_cost_key, metrics.get(judge_cost_key, 0.0))
    data.pop("judge_cost_usd", None)
    metrics.pop("judge_cost_usd", None)
    old = json.loads(path.read_text(encoding="utf-8"))
    old_payload = copy.deepcopy(old)
    new_payload = copy.deepcopy(data)
    old_pp = old_payload.pop("postprocess", {})
    new_payload.pop("postprocess", None)
    unchanged = old_payload == new_payload
    data["postprocess"] = {
        "recomputed_at": (
            old_pp.get("recomputed_at")
            if unchanged and old_pp.get("recomputed_at")
            else datetime.now(timezone.utc).isoformat()
        ),
        "recompute_code_version": os.environ.get("CODE_VERSION", "unknown"),
        "stamped_at_commit": os.environ.get("STAMP_COMMIT", "unknown"),
        "judge_review": judged > 0,
        "strict_facts": True,
        "substantive_answer_required": True,
        "prompt_version_at_run": data.get("manifest", {}).get("prompt_version"),
    }
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return metrics


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("files", nargs="*")
    args = parser.parse_args(argv)
    root = Path("artifacts/eval")
    files = args.files or [
        root / f"latest-{cfg}-{split}.json"
        for split in ("eval", "custom", "memory")
        for cfg in ("baseline", "candidate")
    ]
    for filename in files:
        path = Path(filename)
        split = (
            "custom"
            if "custom" in path.name
            else (
                "holdout"
                if "holdout" in path.name
                else ("memory" if "memory" in path.name else "eval")
            )
        )
        metrics = recompute(path, split)
        print(f"{path}: success={metrics['full_success']['rate']} facts={metrics['facts']['rate']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
