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
        result["success"] = all(result["checks"].values())
        result["answer_quality"] = (
            2
            if result["checks"]["facts"]
            and result["checks"]["sources"]
            and result["checks"]["forbidden"]
            else (1 if result["checks"]["facts"] and result["checks"]["forbidden"] else 0)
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
        for split in ("eval", "custom")
        for cfg in ("baseline", "candidate")
    ]
    for filename in files:
        path = Path(filename)
        split = "custom" if "custom" in path.name else "eval"
        metrics = recompute(path, split)
        print(f"{path}: success={metrics['full_success']['rate']} facts={metrics['facts']['rate']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
