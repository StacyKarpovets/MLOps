from __future__ import annotations

from fastapi import Depends, FastAPI, Header, HTTPException, Query
from pydantic import BaseModel, Field

from .domain_store import DomainError, get_domain_store
from .security import Identity, auth_dependency, namespace_dependency
from .settings import get_settings

app = FastAPI(title="NimbusDesk domain API", version="1.0.0")


def _raise(exc: DomainError):
    raise HTTPException(status_code=exc.status, detail={"code": exc.code, "message": exc.message})


def _service_guard(x_service_token: str | None = Header(default=None, alias="X-Service-Token")):
    if x_service_token != get_settings().service_token:
        raise HTTPException(status_code=403, detail="service token required")


class TicketIn(BaseModel):
    service_id: str
    subject: str = Field(min_length=1, max_length=200)
    description: str = Field(min_length=1, max_length=4000)
    priority: str


@app.get("/health")
def health():
    store = get_domain_store()
    return {
        "status": "ok",
        "service": "domain",
        "namespaces": len(store._namespaces),
        "tickets_default": len(store.list_tickets("default")),
    }


@app.get("/account")
def account(identity: Identity = Depends(auth_dependency), namespace: str = Depends(namespace_dependency)):
    try:
        return get_domain_store().account(namespace, identity.tenant_id)
    except DomainError as exc:
        _raise(exc)


@app.get("/service-status")
def service_status(
    service_id: str = Query(...),
    identity: Identity = Depends(auth_dependency),
    namespace: str = Depends(namespace_dependency),
):
    try:
        return get_domain_store().service_status(namespace, identity.tenant_id, service_id)
    except DomainError as exc:
        _raise(exc)


@app.get("/tickets/{ticket_id}")
def ticket(
    ticket_id: str,
    identity: Identity = Depends(auth_dependency),
    namespace: str = Depends(namespace_dependency),
):
    try:
        return get_domain_store().get_ticket(
            namespace,
            {"user_id": identity.user_id, "tenant_id": identity.tenant_id, "role": identity.role},
            ticket_id,
        )
    except DomainError as exc:
        _raise(exc)


@app.post("/tickets", status_code=201)
def create_ticket(
    payload: TicketIn,
    identity: Identity = Depends(auth_dependency),
    namespace: str = Depends(namespace_dependency),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    x_fault_mode: str | None = Header(default=None, alias="X-Fault-Mode"),
):
    try:
        ticket, replayed = get_domain_store().create_ticket(
            namespace,
            {"user_id": identity.user_id, "tenant_id": identity.tenant_id, "role": identity.role},
            payload.model_dump(),
            idempotency_key or "",
            fault=x_fault_mode,
        )
        return {"ticket": ticket, "replayed": replayed}
    except DomainError as exc:
        _raise(exc)


# --- internal endpoints for seeding, isolated eval and verification -------------

@app.post("/internal/namespaces/{namespace}/reset")
def reset_namespace(namespace: str, _=Depends(_service_guard)):
    get_domain_store().reset(namespace)
    return {"status": "reset", "namespace": namespace}


@app.get("/internal/namespaces/{namespace}/tickets")
def list_tickets(namespace: str, _=Depends(_service_guard)):
    return {"tickets": get_domain_store().list_tickets(namespace)}


@app.get("/internal/namespaces/{namespace}/state")
def namespace_state(namespace: str, _=Depends(_service_guard)):
    return get_domain_store().snapshot(namespace)
