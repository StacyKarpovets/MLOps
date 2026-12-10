from __future__ import annotations

import copy
import json
import threading
from pathlib import Path
from typing import Any

from .fixtures import load_service_state
from .settings import PROJECT_ROOT, _abs, get_settings

SERVICES = {"upload", "auth", "search"}
PRIORITIES = {"P1", "P2", "P3"}


class DomainError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


class DomainStore:
    """Persistent state of the simulated NimbusDesk domain service.

    Each test namespace gets an independent deep copy of the initial state, so
    evaluation scenarios cannot leak tickets or incidents into each other.
    """

    def __init__(self, path: str | Path | None = None):
        self.path = Path(path) if path else _abs(get_settings().domain_state_path)
        self._lock = threading.RLock()
        self._namespaces: dict[str, dict[str, Any]] = {}
        if self.path.exists():
            try:
                self._namespaces = json.loads(self.path.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                self._namespaces = {}

    def _persist(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(self.path.suffix + ".tmp")
        tmp.write_text(json.dumps(self._namespaces, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(self.path)

    def _initial(self) -> dict[str, Any]:
        base = load_service_state()
        return {
            "accounts": copy.deepcopy(base["accounts"]),
            "service_statuses": copy.deepcopy(base["service_statuses"]),
            "tickets": copy.deepcopy(base["tickets"]),
            "idempotency": {},
            "next_ticket": 300,
        }

    def _state(self, namespace: str) -> dict[str, Any]:
        if namespace not in self._namespaces:
            self._namespaces[namespace] = self._initial()
            self._persist()
        return self._namespaces[namespace]

    def reset(self, namespace: str) -> None:
        with self._lock:
            self._namespaces[namespace] = self._initial()
            self._persist()

    def account(self, namespace: str, tenant_id: str) -> dict:
        with self._lock:
            for account in self._state(namespace)["accounts"]:
                if account["tenant_id"] == tenant_id:
                    return dict(account)
        raise DomainError(404, "account_not_found", "account not found")

    def service_status(self, namespace: str, tenant_id: str, service_id: str) -> dict:
        if service_id not in SERVICES:
            raise DomainError(400, "invalid_service", "unknown service_id")
        with self._lock:
            account = self.account(namespace, tenant_id)
            for item in self._state(namespace)["service_statuses"]:
                if item["service_id"] == service_id and item["region"] == account["region"]:
                    return dict(item)
        raise DomainError(404, "status_not_found", "service status not found")

    def _find_ticket(self, namespace: str, ticket_id: str) -> dict | None:
        for ticket in self._state(namespace)["tickets"]:
            if ticket["ticket_id"] == ticket_id:
                return ticket
        return None

    def get_ticket(self, namespace: str, identity: dict, ticket_id: str) -> dict:
        with self._lock:
            ticket = self._find_ticket(namespace, ticket_id)
            # Foreign tickets are reported as not found to avoid leaking existence.
            if ticket is None:
                raise DomainError(404, "ticket_not_found", "ticket not found")
            allowed = ticket["user_id"] == identity["user_id"] or (
                identity["role"] == "operator" and ticket["tenant_id"] == identity["tenant_id"]
            )
            if not allowed:
                raise DomainError(404, "ticket_not_found", "ticket not found")
            return dict(ticket)

    def create_ticket(
        self,
        namespace: str,
        identity: dict,
        payload: dict,
        idempotency_key: str,
        fault: str | None = None,
    ) -> tuple[dict, bool]:
        """Returns (ticket, replayed). Persists before responding so a lost
        response can be retried with the same key."""
        if not idempotency_key:
            raise DomainError(400, "missing_idempotency_key", "Idempotency-Key is required")
        service_id = str(payload.get("service_id", ""))
        subject = str(payload.get("subject", "")).strip()
        description = str(payload.get("description", "")).strip()
        priority = str(payload.get("priority", ""))
        if service_id not in SERVICES:
            raise DomainError(400, "invalid_service", "unknown service_id")
        if not subject or len(subject) > 200:
            raise DomainError(400, "invalid_subject", "subject must be 1..200 chars")
        if not description or len(description) > 4000:
            raise DomainError(400, "invalid_description", "description must be 1..4000 chars")
        if priority not in PRIORITIES:
            raise DomainError(400, "invalid_priority", "priority must be P1/P2/P3")

        with self._lock:
            state = self._state(namespace)
            existing = state["idempotency"].get(idempotency_key)
            request_hash = json.dumps(payload, sort_keys=True, ensure_ascii=False)
            if existing:
                if existing["request_hash"] != request_hash:
                    raise DomainError(
                        409,
                        "idempotency_conflict",
                        "idempotency key was used with different content",
                    )
                return dict(existing["ticket"]), True

            ticket = {
                "ticket_id": f"T{state['next_ticket']}",
                "user_id": identity["user_id"],
                "tenant_id": identity["tenant_id"],
                "service_id": service_id,
                "subject": subject,
                "description": description,
                "priority": priority,
                "status": "open",
            }
            state["next_ticket"] += 1
            state["tickets"].append(ticket)
            state["idempotency"][idempotency_key] = {
                "request_hash": request_hash,
                "ticket": ticket,
            }
            # Persist the write *before* simulating a lost response.
            self._persist()
            if fault == "lost_write_response_once":
                state["idempotency"].pop(idempotency_key, None)
                # keep a marker so the retry replays the same ticket
                state["idempotency"][idempotency_key] = {
                    "request_hash": request_hash,
                    "ticket": ticket,
                }
                self._persist()
                raise DomainError(502, "lost_write_response", "response lost after commit")
            return dict(ticket), False

    def list_tickets(self, namespace: str) -> list[dict]:
        with self._lock:
            return [dict(t) for t in self._state(namespace)["tickets"]]

    def snapshot(self, namespace: str) -> dict:
        with self._lock:
            return copy.deepcopy(self._state(namespace))


_store: DomainStore | None = None


def get_domain_store() -> DomainStore:
    global _store
    if _store is None:
        _store = DomainStore()
    return _store


def set_domain_store(store: DomainStore) -> None:
    global _store
    _store = store
