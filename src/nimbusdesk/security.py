from __future__ import annotations

import hmac
import re
from dataclasses import dataclass
from functools import lru_cache

from fastapi import Header, HTTPException

from .fixtures import load_identities
from .settings import get_settings

_NS_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


@dataclass(frozen=True)
class Identity:
    user_id: str
    tenant_id: str
    role: str
    token: str = ""


@lru_cache
def _identities() -> dict[str, dict]:
    return load_identities()


def authenticate(authorization: str | None) -> Identity:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail="missing bearer token")
    token = authorization.split(" ", 1)[1].strip()
    user_id = get_settings().tokens.get(token)
    if not user_id or user_id not in _identities():
        raise HTTPException(status_code=401, detail="invalid token")
    info = _identities()[user_id]
    return Identity(user_id=user_id, tenant_id=info["tenant_id"], role=info["role"], token=token)


def auth_dependency(authorization: str | None = Header(default=None)) -> Identity:
    return authenticate(authorization)


def is_service_token(value: str | None) -> bool:
    expected = get_settings().service_token
    return bool(expected) and value is not None and hmac.compare_digest(value, expected)


def service_guard_ok(value: str | None) -> None:
    if not is_service_token(value):
        raise HTTPException(status_code=403, detail="service token required")


def fault_mode(value: str | None) -> str | None:
    return value if get_settings().allow_fault_injection else None


def validate_namespace(value: str | None) -> str:
    value = (value or "default").strip()
    if not _NS_RE.match(value):
        raise HTTPException(status_code=400, detail="invalid X-Namespace")
    return value


def namespace_dependency(
    x_namespace: str | None = Header(default=None, alias="X-Namespace"),
    x_service_token: str | None = Header(default=None, alias="X-Service-Token"),
) -> str:
    """Ordinary clients are confined to the default namespace.

    Non-default namespaces are an isolation mechanism for evaluation and
    service-to-service runs; they require the shared service token.
    """
    namespace = validate_namespace(x_namespace)
    if namespace != "default" and not is_service_token(x_service_token):
        raise HTTPException(status_code=403, detail="non-default namespace requires service token")
    return namespace
