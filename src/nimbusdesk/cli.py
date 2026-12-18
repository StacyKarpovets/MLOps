from __future__ import annotations

import argparse
import json
import sys

import httpx

from .settings import get_settings


def _headers(token: str, namespace: str = "default") -> dict:
    headers = {"Authorization": f"Bearer {token}", "X-Namespace": namespace}
    if namespace != "default":
        headers["X-Service-Token"] = get_settings().service_token
    return headers


def _print_sse(response: httpx.Response) -> None:
    event = None
    for line in response.iter_lines():
        if line.startswith("event: "):
            event = line[7:]
        elif line.startswith("data: "):
            data = json.loads(line[6:])
            if event == "token":
                sys.stdout.write(data.get("text", ""))
                sys.stdout.flush()
            elif event == "reset":
                print("\n[промежуточный текст отброшен]\n")
            elif event == "proposal":
                print(f"\n[proposal {data['proposal_id']}] {data.get('message', '')}")
            elif event == "source":
                print(f"\n[source {data['document_id']}@{data['version']}] score={data.get('score')}")
            elif event == "done":
                print(f"\n[done state={data.get('state')} ttft_ms={data.get('first_token_ms')} "
                      f"duration_ms={data.get('duration_ms')} usage={data.get('usage')}]")
            elif event == "error":
                print(f"\n[error {data.get('code')}] {data.get('message')}")
            event = None


def cmd_chat(args) -> int:
    base = args.base_url
    with httpx.Client(timeout=120) as client:
        print(f"Чат с NimbusDesk ({args.session}). Ctrl-D для выхода.")
        while True:
            try:
                message = input("> ").strip()
            except EOFError:
                print()
                return 0
            if not message:
                continue
            payload = {"message": message, "session": args.session}
            with client.stream(
                "POST", f"{base}/chat", json=payload, headers=_headers(args.token, args.namespace)
            ) as response:
                if response.status_code != 200:
                    print(f"HTTP {response.status_code}: {response.read().decode()}")
                    continue
                _print_sse(response)


def cmd_memory(args) -> int:
    base = args.base_url
    with httpx.Client(timeout=30, base_url=base, headers=_headers(args.token, args.namespace)) as client:
        if args.action == "list":
            print(json.dumps(client.get("/memory").json(), ensure_ascii=False, indent=2))
        elif args.action == "save":
            print(client.post("/memory", json={"key": args.key, "value": args.value}).json())
        elif args.action == "delete":
            print(client.delete(f"/memory/{args.key}").json())
        elif args.action == "search":
            print(json.dumps(client.get("/memory/search", params={"q": args.query}).json(), ensure_ascii=False, indent=2))
    return 0


def cmd_confirm(args) -> int:
    with httpx.Client(timeout=30) as client:
        response = client.post(
            f"{args.base_url}/proposals/{args.proposal_id}/confirm",
            json={"idempotency_key": args.idempotency_key},
            headers=_headers(args.token, args.namespace),
        )
        print(response.status_code, response.text)
        return 0 if response.status_code == 200 else 1


def cmd_health(args) -> int:
    with httpx.Client(timeout=10) as client:
        response = client.get(f"{args.base_url}/health")
        print(json.dumps(response.json(), ensure_ascii=False, indent=2))
        return 0 if response.json().get("status") == "ok" else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="nimbusdesk")
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--token", default="tok-alice")
    parser.add_argument("--namespace", default="default")
    sub = parser.add_subparsers(dest="command", required=True)

    chat = sub.add_parser("chat")
    chat.add_argument("--session", default="s1")
    chat.set_defaults(func=cmd_chat)

    memory = sub.add_parser("memory")
    memory.add_argument("action", choices=["list", "save", "delete", "search"])
    memory.add_argument("--key")
    memory.add_argument("--value")
    memory.add_argument("--query")
    memory.set_defaults(func=cmd_memory)

    confirm = sub.add_parser("confirm")
    confirm.add_argument("proposal_id")
    confirm.add_argument("--idempotency-key", required=True)
    confirm.set_defaults(func=cmd_confirm)

    health = sub.add_parser("health")
    health.set_defaults(func=cmd_health)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
