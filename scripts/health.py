from __future__ import annotations

import json
import sys

import httpx

from nimbusdesk.settings import get_settings


def main() -> int:
    settings = get_settings()
    result = {"app": None, "domain": None}
    ok = True
    try:
        result["app"] = httpx.get("http://127.0.0.1:8000/health", timeout=5).json()
        ok = ok and result["app"].get("status") == "ok"
    except Exception as exc:
        result["app"] = {"status": "error", "error": str(exc)}
        ok = False
    try:
        result["domain"] = httpx.get(f"{settings.domain_api_url}/health", timeout=5).json()
    except Exception as exc:
        result["domain"] = {"status": "error", "error": str(exc)}
        ok = False
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if result["app"] and result["app"].get("checks", {}).get("llm", {}).get("status") == "not_configured":
        print("LLM is configured for a real provider but OPENAI_API_KEY is empty.")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
