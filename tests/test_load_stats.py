"""Bootstrap confidence intervals for load-test latency quantiles."""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from load import _bootstrap_ci, add_bootstrap_ci  # noqa: E402


def test_bootstrap_ci_is_deterministic_and_ordered():
    values = [float(v) for v in [1200, 1300, 1400, 1500, 1600, 1700, 1800, 2500, 3100, 4200]]
    first = _bootstrap_ci(values, 0.95, samples=300, seed=42)
    second = _bootstrap_ci(values, 0.95, samples=300, seed=42)
    assert first == second
    assert first is not None and len(first) == 2
    assert first[0] <= first[1]
    assert _bootstrap_ci([], 0.5) is None


def test_add_bootstrap_ci_attaches_fields_without_touching_raw_results():
    results = [
        {"ttft_ms": 1000.0 + i * 50, "total_ms": 2000.0 + i * 70}
        for i in range(30)
    ]
    level = {
        "concurrency": 4,
        "p50_ttft_ms": 1725.0,
        "p95_ttft_ms": 2450.0,
        "p50_total_ms": 3015.0,
        "p95_total_ms": 4030.0,
        "results": results,
    }
    before = [dict(r) for r in results]
    enriched = add_bootstrap_ci(level, samples=200)
    assert enriched["results"] == before
    for key in (
        "p50_ttft_ci95_ms",
        "p95_ttft_ci95_ms",
        "p50_total_ci95_ms",
        "p95_total_ci95_ms",
    ):
        assert key in enriched and len(enriched[key]) == 2
        assert enriched[key][0] <= enriched[key][1]
    assert enriched["bootstrap_ci"]["samples"] == 200
    assert enriched["bootstrap_ci"]["seed"] == 46


def test_final_load_artifacts_have_consistent_bootstrap_ci():
    load_dir = ROOT / "artifacts" / "load" / "final-cloudru"
    paths = sorted(load_dir.glob("*.json"))
    assert paths
    for path in paths:
        data = json.loads(path.read_text(encoding="utf-8"))
        for level in data["levels"]:
            for key in ("p50_ttft_ci95_ms", "p95_ttft_ci95_ms"):
                assert key in level, (path.name, level["concurrency"])
                low, high = level[key]
                assert low <= high
            # Raw measurements are unchanged and reproducible.
            ttfts = [r["ttft_ms"] for r in level["results"] if r.get("ttft_ms") is not None]
            seed = 42 + int(level["concurrency"])
            assert level["p50_ttft_ci95_ms"] == _bootstrap_ci(
                ttfts, 0.5, samples=level["bootstrap_ci"]["samples"], seed=seed
            )
            assert level["p95_ttft_ci95_ms"] == _bootstrap_ci(
                ttfts, 0.95, samples=level["bootstrap_ci"]["samples"], seed=seed
            )
