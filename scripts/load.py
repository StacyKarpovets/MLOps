from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import random
import statistics
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx

from nimbusdesk.config import load_config

from nimbusdesk.settings import get_settings

MIX = [
    "Пройдёт ли один файл 1025 МиБ на Team?",
    "Какой у нас сейчас тариф?",
    "Есть ли сейчас проблема с загрузкой?",
    "Сколько дней хранится корзина на Team?",
    "Проверь статус моего обращения T100.",
]


def _p(values: list[float], q: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, int(round(q * (len(ordered) - 1)))))
    return round(ordered[index], 1)


def _bootstrap_ci(
    values: list[float], q: float, samples: int = 2000, seed: int = 42
) -> list[float] | None:
    """Deterministic percentile bootstrap CI for a nearest-rank quantile."""
    if not values:
        return None
    rng = random.Random(seed)
    n = len(values)
    stats: list[float] = []
    for _ in range(samples):
        resample = [values[rng.randrange(n)] for _ in range(n)]
        stats.append(_p(resample, q) or 0.0)
    stats.sort()
    low = stats[int(0.025 * (samples - 1))]
    high = stats[int(0.975 * (samples - 1))]
    return [round(low, 1), round(high, 1)]


def add_bootstrap_ci(level: dict, samples: int = 2000) -> dict:
    """Attach deterministic 95% bootstrap CIs for p50/p95 TTFT and total latency."""
    results = level.get("results") or []
    ttfts = [r["ttft_ms"] for r in results if r.get("ttft_ms") is not None]
    totals = [r["total_ms"] for r in results if r.get("total_ms") is not None]
    seed = 42 + int(level.get("concurrency", 1))
    level["p50_ttft_ci95_ms"] = _bootstrap_ci(ttfts, 0.5, samples=samples, seed=seed)
    level["p95_ttft_ci95_ms"] = _bootstrap_ci(ttfts, 0.95, samples=samples, seed=seed)
    level["p50_total_ci95_ms"] = _bootstrap_ci(totals, 0.5, samples=samples, seed=seed)
    level["p95_total_ci95_ms"] = _bootstrap_ci(totals, 0.95, samples=samples, seed=seed)
    level["bootstrap_ci"] = {"samples": samples, "seed": seed, "method": "percentile"}
    return level


async def one_request(
    client: httpx.AsyncClient,
    base_url: str,
    token: str,
    namespace: str,
    config: str,
    session: str,
    message: str,
    index: int,
    currency: str = "USD",
) -> dict:
    headers = {
        "Authorization": f"Bearer {token}",
        "X-Namespace": namespace,
        "X-Config": config,
    }
    if namespace != "default":
        headers["X-Service-Token"] = get_settings().service_token
    started = time.monotonic()
    first_token_ms = None
    done = None
    error = None
    http_status = 0
    try:
        async with client.stream(
            "POST",
            f"{base_url}/chat",
            json={"message": message, "session": session},
            headers=headers,
            timeout=120,
        ) as response:
            http_status = response.status_code
            if response.status_code != 200:
                body = (await response.aread()).decode(errors="replace")
                error = f"http_{response.status_code}:{body[:200]}"
            else:
                event = None
                async for line in response.aiter_lines():
                    if line.startswith("event: "):
                        event = line[7:]
                    elif line.startswith("data: "):
                        data = json.loads(line[6:])
                        if event == "token" and data.get("text") and first_token_ms is None:
                            first_token_ms = (time.monotonic() - started) * 1000
                        elif event == "done":
                            done = data
                        elif event == "error":
                            error = f"{data.get('code')}:{data.get('message')}"
                        event = None
    except Exception as exc:
        error = f"{type(exc).__name__}: {exc}"
    total_ms = (time.monotonic() - started) * 1000
    state = (done or {}).get("state")
    success = http_status == 200 and state == "completed" and not error
    usage = (done or {}).get("usage") or {}
    return {
        "index": index,
        "session": session,
        "message": message,
        "http_status": http_status,
        "state": state,
        "success": success,
        "error": error,
        "ttft_ms": round(first_token_ms, 1) if first_token_ms else None,
        "total_ms": round(total_ms, 1),
        "prompt_tokens": usage.get("prompt_tokens", 0),
        "completion_tokens": usage.get("completion_tokens", 0),
        f"cost_{currency.lower()}": usage.get(
            f"cost_{currency.lower()}", usage.get("cost_usd", 0.0)
        ),
    }


async def level_run(
    base_url: str,
    token: str,
    namespace: str,
    config: str,
    concurrency: int,
    requests: int,
    run_id: str,
    currency: str = "USD",
) -> dict:
    semaphore = asyncio.Semaphore(concurrency)
    async with httpx.AsyncClient() as client:
        async def worker(index: int):
            async with semaphore:
                return await one_request(
                    client,
                    base_url,
                    token,
                    namespace,
                    config,
                    f"load-{run_id}-{concurrency}-{index}",
                    MIX[index % len(MIX)],
                    index,
                    currency,
                )

        started = time.monotonic()
        results = await asyncio.gather(*(worker(i) for i in range(requests)))
        wall = time.monotonic() - started

    ttfts = [r["ttft_ms"] for r in results if r["ttft_ms"] is not None]
    totals = [r["total_ms"] for r in results]
    successes = [r for r in results if r["success"]]
    level = {
        "concurrency": concurrency,
        "requests": requests,
        "successes": len(successes),
        "errors": len(results) - len(successes),
        "error_codes": sorted({r["error"] for r in results if r["error"]}),
        "wall_s": round(wall, 2),
        "throughput_rps": round(requests / wall, 3) if wall else None,
        "p50_ttft_ms": _p(ttfts, 0.5),
        "p95_ttft_ms": _p(ttfts, 0.95),
        "p50_total_ms": _p(totals, 0.5),
        "p95_total_ms": _p(totals, 0.95),
        "prompt_tokens": sum(r["prompt_tokens"] for r in results),
        "completion_tokens": sum(r["completion_tokens"] for r in results),
        **{f"cost_{currency.lower()}": round(sum(r[f"cost_{currency.lower()}"] for r in results), 6)},
        "cost_currency": currency,
        "results": results,
    }
    return add_bootstrap_ci(level)


async def main_async(args) -> dict:
    settings = get_settings()
    config = load_config(f"config/{args.config}.yaml")
    currency = str(config.get("model.price_currency", "USD"))
    admin_headers = {"X-Service-Token": settings.service_token}
    run_id = hashlib.sha256(str(time.time()).encode()).hexdigest()[:8]
    namespace = f"load_{run_id}"
    async with httpx.AsyncClient(timeout=10) as client:
        await client.post(
            f"{settings.domain_api_url}/internal/namespaces/{namespace}/reset",
            headers=admin_headers,
        )
    token = args.token
    if token not in settings.tokens:
        raise SystemExit(f"token {token} is not in USER_TOKENS")

    # Warmup is explicitly excluded from the measurements.
    async with httpx.AsyncClient() as client:
        for i in range(args.warmup):
            await one_request(
                client,
                args.base_url,
                token,
                namespace,
                args.config,
                f"warm-{run_id}-{i}",
                MIX[0],
                i,
                currency,
            )

    levels = [int(x) for x in args.levels.split(",")]
    measurements = []
    for concurrency in levels:
        result = await level_run(
            args.base_url, token, namespace, args.config, concurrency, args.requests, run_id, currency
        )
        measurements.append(result)
        print(
            f"c={concurrency}: success={result['successes']}/{result['requests']} "
            f"p50_ttft={result['p50_ttft_ms']} p95_ttft={result['p95_ttft_ms']} "
            f"rps={result['throughput_rps']}"
        )
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "manifest": {
            "code_version": os.environ.get("CODE_VERSION", "unknown"),
            "config_version": config.version,
            "config_fingerprint": config.fingerprint(),
            "prompt_version": config.prompt_version,
            "model": config.get("model.name"),
            "provider": config.get("model.provider"),
            "pricing": {
                "input_per_mtok": config.get("model.price_input_per_mtok"),
                "output_per_mtok": config.get("model.price_output_per_mtok"),
                "currency": config.get("model.price_currency"),
                "date": config.get("model.price_date"),
            },
            "retrieval": config.get("retrieval"),
            "agent": config.get("agent"),
        },
        "config": args.config,
        "mode": "mock" if settings.llm_provider == "mock" else "real",
        "model": settings.llm_model,
        "namespace": namespace,
        "warmup_requests": args.warmup,
        "mix": MIX,
        "levels": measurements,
        "cost_currency": currency,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Load test the NimbusDesk agent.")
    parser.add_argument("--config", default="baseline", choices=["baseline", "candidate"])
    parser.add_argument("--levels", default="1,4,8")
    parser.add_argument("--requests", type=int, default=30)
    parser.add_argument("--warmup", type=int, default=2)
    parser.add_argument("--token", default="tok-alice")
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--out", default=None)
    args = parser.parse_args(argv)

    output = asyncio.run(main_async(args))
    out_path = Path(
        args.out
        or get_settings().artifacts
        / "load"
        / f"{args.config}-{datetime.now().strftime('%Y%m%d-%H%M%S')}.json"
    )
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(output, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Saved: {out_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
