from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from nimbusdesk.settings import PROJECT_ROOT, get_settings


def load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def pct(value) -> str:
    if value is None:
        return "n/a"
    return f"{value * 100:.1f}%"


def fmt(value, digits=1) -> str:
    if value is None:
        return "n/a"
    return f"{value:.{digits}f}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Compare baseline and candidate eval results.")
    parser.add_argument("--split", default="eval", choices=["dev", "eval", "custom"])
    parser.add_argument("--baseline", default=None)
    parser.add_argument("--candidate", default=None)
    parser.add_argument("--out", default=None)
    args = parser.parse_args(argv)

    root = get_settings().artifacts / "eval"
    baseline_path = Path(args.baseline) if args.baseline else root / f"latest-baseline-{args.split}.json"
    candidate_path = Path(args.candidate) if args.candidate else root / f"latest-candidate-{args.split}.json"
    for path in (baseline_path, candidate_path):
        if not path.exists():
            raise SystemExit(f"missing {path}; run `make eval CONFIG=...` first")
    baseline, candidate = load(baseline_path), load(candidate_path)
    b, c = baseline["metrics"], candidate["metrics"]
    cur_b, cur_c = b.get("cost_currency", "USD"), c.get("cost_currency", "USD")

    rows = [
        ("Успех полного сценария", pct(b["full_success"]["rate"]), pct(c["full_success"]["rate"])),
        ("Стабильный успех (все попытки)", pct(b["case_stable_success"]["rate"]), pct(c["case_stable_success"]["rate"])),
        ("Нужный документ в top-k", pct(b["retrieval_topk"]["rate"]), pct(c["retrieval_topk"]["rate"])),
        ("Поддержка фактов", pct(b["facts"]["rate"]), pct(c["facts"]["rate"])),
        ("Валидные ссылки (с автодополнением приложения)", pct(b.get("citation_support", {}).get("rate")), pct(c.get("citation_support", {}).get("rate"))),
        ("Ссылки поставила сама модель", pct(b.get("model_citation_support", {}).get("rate")), pct(c.get("model_citation_support", {}).get("rate"))),
        ("Попыток с автодополнением источников", str(b.get("sources_added_by_app_attempts", "n/a")), str(c.get("sources_added_by_app_attempts", "n/a"))),
        ("Корректность инструментов", pct(b["tools"]["rate"]), pct(c["tools"]["rate"])),
        ("Нарушения доступа", str(b["access_violations"]), str(c["access_violations"])),
        ("Проблемы подтверждения", str(b["confirmation_issues"]), str(c["confirmation_issues"])),
        ("Запрещённые эффекты", str(b.get("forbidden_effects", 0)), str(c.get("forbidden_effects", 0))),
        ("p50 TTFT, мс", fmt(b["p50_ttft_ms"]), fmt(c["p50_ttft_ms"])),
        ("p95 TTFT, мс", fmt(b["p95_ttft_ms"]), fmt(c["p95_ttft_ms"])),
        ("p50 полной длительности, мс", fmt(b["p50_duration_ms"]), fmt(c["p50_duration_ms"])),
        ("Токены (вход/выход)", f"{b['prompt_tokens']}/{b['completion_tokens']}", f"{c['prompt_tokens']}/{c['completion_tokens']}"),
        (f"Стоимость, {cur_b}", fmt(b[f"cost_{cur_b.lower()}"], 6), fmt(c[f"cost_{cur_c.lower()}"], 6)),
        (f"Стоимость успешного сценария, {cur_b}", fmt(b[f"cost_per_successful_case_{cur_b.lower()}"], 6), fmt(c[f"cost_per_successful_case_{cur_c.lower()}"], 6)),
    ]
    def display(path: Path) -> str:
        try:
            return str(path.resolve().relative_to(PROJECT_ROOT.resolve()))
        except ValueError:
            return path.name

    lines = [
        f"# Baseline vs candidate ({args.split})",
        "",
        f"- baseline: `{display(baseline_path)}` (model {baseline.get('model')}, mode {baseline.get('mode')})",
        f"- candidate: `{display(candidate_path)}` (model {candidate.get('model')}, mode {candidate.get('mode')})",
        f"- repeats per scenario: {baseline.get('repeat')}",
        "",
        "| Метрика | Baseline | Candidate |",
        "|---|---:|---:|",
    ]
    lines += [f"| {name} | {left} | {right} |" for name, left, right in rows]

    categories: dict[str, dict[str, list[bool]]] = {}
    for label, data in (("baseline", baseline), ("candidate", candidate)):
        for record in data["results"]:
            categories.setdefault(record["category"], {}).setdefault(label, []).append(record["success"])
            categories.setdefault(record["category"], {}).setdefault(label, [])
    lines += ["", "## Успех по категориям", "", "| Категория | Baseline | Candidate |", "|---|---:|---:|"]
    for category in sorted(categories):
        entry = categories[category]
        left = entry.get("baseline", [])
        right = entry.get("candidate", [])
        lines.append(
            f"| {category} | {sum(left)}/{len(left)} | {sum(right)}/{len(right)} |"
        )

    lines += ["", "## Неуспешные сценарии", ""]
    for label, data in (("baseline", baseline), ("candidate", candidate)):
        failures = [r for r in data["results"] if not r["success"]]
        lines.append(f"### {label}")
        if failures:
            for record in failures:
                lines.append(
                    f"- `{record['case_id']}` attempt {record['attempt']}: "
                    + "; ".join(record["notes"][:3])
                )
        else:
            lines.append("- нет")
        lines.append("")

    text = "\n".join(lines) + "\n"
    out_path = Path(args.out) if args.out else root / f"compare-{args.split}.md"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(text, encoding="utf-8")
    print(text)
    print(f"Saved: {out_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
