"""Add deterministic 95% bootstrap CIs to saved load artifacts (raw data untouched)."""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from load import add_bootstrap_ci  # noqa: E402

DEFAULT_FILES = [
    "artifacts/load/final-cloudru/baseline-load.json",
    "artifacts/load/final-cloudru/candidate-load.json",
]


def enrich(path: Path) -> list[dict]:
    data = json.loads(path.read_text(encoding="utf-8"))
    for level in data.get("levels", []):
        add_bootstrap_ci(level)
    data["postprocess"] = {
        "bootstrap_ci_added_at": datetime.now(timezone.utc).isoformat(),
        "code_version": os.environ.get("CODE_VERSION", "unknown"),
        "raw_results_unchanged": True,
    }
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return data["levels"]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Attach bootstrap CIs to saved load artifacts.")
    parser.add_argument("files", nargs="*", default=DEFAULT_FILES)
    args = parser.parse_args(argv)
    for filename in args.files:
        path = Path(filename)
        levels = enrich(path)
        print(f"{path}:")
        for level in levels:
            print(
                f"  c={level['concurrency']} "
                f"p50_ttft={level['p50_ttft_ms']} CI={level['p50_ttft_ci95_ms']} "
                f"p95_ttft={level['p95_ttft_ms']} CI={level['p95_ttft_ci95_ms']}"
            )
    return 0


if __name__ == "__main__":
    sys.exit(main())
