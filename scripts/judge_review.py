"""Re-run the LLM judge over saved answers (no agent calls).

Fills null judgments, records errors and recomputes judge coverage. This keeps
the agent results unchanged while making the semantic metric auditable.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time
from pathlib import Path

import httpx

from nimbusdesk.settings import PROJECT_ROOT, get_settings

PROMPT_PATH = PROJECT_ROOT / "config/prompts/judge/fact.md"


def parse_bool(text: str) -> bool | None:
    try:
        data = json.loads(text[text.find("{"): text.rfind("}") + 1])
        value = data.get("covered")
        return bool(value) if isinstance(value, bool) else None
    except Exception:
        return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("files", nargs="+")
    parser.add_argument("--model", default=None)
    parser.add_argument("--price-in-per-mtok", type=float, default=0.0)
    parser.add_argument("--price-out-per-mtok", type=float, default=0.0)
    parser.add_argument("--currency", default="")
    args = parser.parse_args(argv)
    settings = get_settings()
    args.model = args.model or settings.judge_model
    base = (settings.judge_base_url or settings.openai_base_url).rstrip("/")
    key = settings.judge_api_key or settings.openai_api_key
    if not key:
        raise SystemExit("judge API key is not configured")
    prompt = PROMPT_PATH.read_text(encoding="utf-8")
    sha = hashlib.sha256(prompt.encode("utf-8")).hexdigest()[:12]

    for filename in args.files:
        path = Path(filename)
        data = json.loads(path.read_text(encoding="utf-8"))
        calls = errors = 0
        tokens_in = tokens_out = 0
        for result in data.get("results", []):
            answer = "\n".join(result.get("answers") or [])
            for fact in result.get("facts", []):
                calls += 1
                body = {
                    "model": args.model,
                    "messages": [
                        {"role": "user", "content": prompt + f"\nФАКТ: {fact['fact']}\nОТВЕТ: {answer[:3000]}\nJSON:"}
                    ],
                    "temperature": 0,
                    "max_tokens": 2000,
                }
                verdict = None
                last_error = None
                for attempt in range(3):
                    try:
                        response = httpx.post(
                            f"{base}/chat/completions",
                            headers={"Authorization": f"Bearer {key}"},
                            json=body,
                            timeout=60,
                        )
                        if response.status_code != 200:
                            last_error = f"http_{response.status_code}: {response.text[:200]}"
                            time.sleep(2 + attempt * 3)
                            continue
                        body_json = response.json()
                        usage = body_json.get("usage") or {}
                        tokens_in += int(usage.get("prompt_tokens", 0) or 0)
                        tokens_out += int(usage.get("completion_tokens", 0) or 0)
                        content = body_json["choices"][0]["message"].get("content") or ""
                        verdict = parse_bool(content)
                        if verdict is not None:
                            break
                        last_error = "unparseable_json"
                    except Exception as exc:
                        last_error = f"{type(exc).__name__}: {exc}"
                        time.sleep(1)
                fact["judge"] = verdict
                fact["judge_error"] = last_error if verdict is None else None
                fact["effective"] = bool(verdict if verdict is not None else fact.get("heuristic"))
                if verdict is None:
                    errors += 1
                time.sleep(0.5)
        metrics = data.setdefault("metrics", {})
        facts = [f for r in data["results"] for f in r.get("facts", [])]
        evaluated = [f for f in facts if f.get("judge") is not None]
        metrics["judge_evaluated"] = {"num": len(evaluated), "den": len(facts)}
        metrics["judge_errors"] = errors
        metrics["judge_calls"] = calls
        metrics["judge_disagree_heuristic"] = sum(
            1 for f in evaluated if f.get("heuristic") != f.get("judge")
        )
        metrics["facts"] = {
            "num": sum(1 for f in facts if f.get("effective", f.get("heuristic") or f.get("judge"))),
            "den": len(facts),
            "rate": round(
                sum(1 for f in facts if f.get("effective", f.get("heuristic") or f.get("judge"))) / len(facts), 4
            )
            if facts
            else None,
        }
        data["judge_model"] = args.model
        data["judge_prompt_sha"] = sha
        data["judge_calls"] = calls
        data["judge_tokens"] = {"prompt": tokens_in, "completion": tokens_out}
        currency = args.currency or ("RUB" if args.price_in_per_mtok else "USD")
        data[f"judge_cost_{currency.lower()}"] = round(
            tokens_in / 1e6 * args.price_in_per_mtok + tokens_out / 1e6 * args.price_out_per_mtok, 4
        )
        data["judge_cost_currency"] = currency
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"{path}: calls={calls} evaluated={len(evaluated)}/{len(facts)} errors={errors} model={args.model}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
