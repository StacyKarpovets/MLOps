"""Recount tool-selection quality without deterministic forced calls.

Reads saved eval artifacts and checks, per attempt, whether every required
tool was chosen by the model itself (not injected by the forced policy).
Usage: python scripts/tool_audit.py artifacts/eval/latest-baseline-eval.json [...]
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path


def load_required(cases_path: Path) -> dict[str, list[str]]:
    required: dict[str, list[str]] = {}
    for line in cases_path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        case = json.loads(line)
        names: list[str] = []
        for step in case.get("steps", []):
            names.extend(step.get("required_tools", []))
        if names:
            required[case["case_id"]] = names
    return required


def audit(artifact: Path, cases_path: Path) -> dict:
    data = json.loads(artifact.read_text(encoding="utf-8"))
    required = load_required(cases_path)
    total = with_policy = model_only = forced_attempts = 0
    for result in data.get("results", []):
        names = required.get(result["case_id"])
        if not names:
            continue
        total += 1
        calls = [t for t in (result.get("tools") or []) if isinstance(t, dict) and t.get("ok")]
        by_model = {t["name"] for t in calls if not t.get("forced")}
        by_any = {t["name"] for t in calls}
        if all(n in by_any for n in names):
            with_policy += 1
        if all(n in by_model for n in names):
            model_only += 1
        if any(t.get("forced") for t in calls):
            forced_attempts += 1
    return {
        "artifact": str(artifact),
        "attempts_with_required_tools": total,
        "tools_ok_as_reported": with_policy,
        "tools_ok_model_only": model_only,
        "attempts_with_forced_calls": forced_attempts,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("artifacts", nargs="+")
    parser.add_argument("--cases", default="data/cases_eval.jsonl")
    args = parser.parse_args()
    for path in args.artifacts:
        print(json.dumps(audit(Path(path), Path(args.cases)), ensure_ascii=False))


if __name__ == "__main__":
    main()
