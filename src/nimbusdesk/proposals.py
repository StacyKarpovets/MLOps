from __future__ import annotations

import asyncio
import hashlib
import json
from datetime import datetime, timezone

from sqlalchemy import select

from .db import session_scope
from .orm import IdempotencyRecord, Proposal
from .security import Identity
from .settings import get_settings
from .tools import DomainClient, ToolError, domain_client


class ProposalError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


def _hash(proposal_id: str, payload: dict) -> str:
    raw = proposal_id + "|" + json.dumps(payload, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


_confirm_locks: dict[str, asyncio.Lock] = {}


async def confirm_proposal(
    identity: Identity,
    namespace: str,
    proposal_id: str,
    idempotency_key: str,
    fault: str | None = None,
    client: DomainClient | None = None,
) -> dict:
    lock = _confirm_locks.setdefault(proposal_id, asyncio.Lock())
    async with lock:
        return await _confirm_proposal(
            identity, namespace, proposal_id, idempotency_key, fault=fault, client=client
        )


async def _confirm_proposal(
    identity: Identity,
    namespace: str,
    proposal_id: str,
    idempotency_key: str,
    fault: str | None = None,
    client: DomainClient | None = None,
) -> dict:
    idempotency_key = (idempotency_key or "").strip()
    if not idempotency_key or len(idempotency_key) > 128:
        raise ProposalError(400, "invalid_idempotency_key", "idempotency_key is required (1..128 chars)")
    client = client or domain_client

    with session_scope() as session:
        proposal = session.get(Proposal, proposal_id)
        if proposal is None or proposal.user_id != identity.user_id or proposal.namespace != namespace:
            raise ProposalError(404, "proposal_not_found", "proposal not found")
        request_hash = _hash(proposal.id, proposal.payload)
        existing = session.scalar(
            select(IdempotencyRecord).where(
                IdempotencyRecord.user_id == identity.user_id,
                IdempotencyRecord.namespace == namespace,
                IdempotencyRecord.scope == "create_ticket",
                IdempotencyRecord.key == idempotency_key,
            )
        )
        if existing:
            if existing.request_hash != request_hash:
                raise ProposalError(
                    409, "idempotency_conflict", "idempotency key reused with different content"
                )
            return dict(existing.response)
        if proposal.status == "confirmed":
            raise ProposalError(409, "already_confirmed", "proposal already confirmed")
        if proposal.status != "pending":
            raise ProposalError(409, "stale_proposal", f"proposal is {proposal.status}")
        payload = dict(proposal.payload)

    domain_key = f"{identity.user_id}:{namespace}:{idempotency_key}"
    timeout = 10.0
    status, body = await client.create_ticket(
        identity, namespace, payload, domain_key, timeout, fault
    )
    if status == 502 and isinstance(body, dict) and body.get("detail", {}).get("code") == "lost_write_response":
        # The domain service committed the write before losing the response.
        # Retry with the same idempotency key; it must return the same ticket.
        status, body = await client.create_ticket(
            identity, namespace, payload, domain_key, timeout, None
        )
    if status not in (200, 201):
        detail = body.get("detail", body) if isinstance(body, dict) else body
        raise ProposalError(status if 400 <= status < 600 else 502, "ticket_create_failed", str(detail))

    ticket = body["ticket"]
    response = {
        "proposal_id": proposal_id,
        "ticket_id": ticket["ticket_id"],
        "ticket": ticket,
        "replayed": bool(body.get("replayed")),
        "status": "confirmed",
    }
    with session_scope() as session:
        proposal = session.get(Proposal, proposal_id)
        if proposal is not None:
            proposal.status = "confirmed"
            proposal.ticket_id = ticket["ticket_id"]
            proposal.confirmed_at = datetime.now(timezone.utc)
        session.add(
            IdempotencyRecord(
                user_id=identity.user_id,
                namespace=namespace,
                scope="create_ticket",
                key=idempotency_key,
                request_hash=request_hash,
                response=response,
                resource_id=ticket["ticket_id"],
            )
        )
    return response
