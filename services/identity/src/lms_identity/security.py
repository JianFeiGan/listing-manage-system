from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import jwt
from lms_shared.auth import TokenPayload, decode_token, parse_bearer_token
from lms_shared.config import BaseServiceSettings
from pwdlib import PasswordHash

__all__ = [
    "TokenPayload",
    "create_access_token",
    "create_platform_token",
    "create_refresh_token",
    "decode_token",
    "hash_password",
    "parse_bearer_token",
    "verify_password",
]

_password_hash = PasswordHash.recommended()


def _settings() -> BaseServiceSettings:
    return BaseServiceSettings()  # type: ignore[call-arg]


def hash_password(password: str) -> str:
    return _password_hash.hash(password)


def verify_password(password: str, hashed: str) -> bool:
    return _password_hash.verify(password, hashed)


def _encode(payload: dict[str, Any], *, ttl: timedelta) -> str:
    settings = _settings()
    now = datetime.now(UTC)
    claims = {**payload, "iat": now, "exp": now + ttl}
    return jwt.encode(claims, settings.jwt_secret, algorithm=settings.jwt_algorithm)


def create_access_token(*, user_id: UUID, tenant_id: UUID, permissions: list[str]) -> str:
    settings = _settings()
    return _encode(
        {
            "sub": str(user_id),
            "tenant_id": str(tenant_id),
            "permissions": list(permissions),
            "type": "access",
        },
        ttl=timedelta(minutes=settings.access_token_ttl_minutes),
    )


def create_refresh_token(*, user_id: UUID, tenant_id: UUID) -> str:
    settings = _settings()
    return _encode(
        {"sub": str(user_id), "tenant_id": str(tenant_id), "type": "refresh"},
        ttl=timedelta(days=settings.refresh_token_ttl_days),
    )


def create_platform_token(*, admin_id: UUID) -> str:
    settings = _settings()
    return _encode(
        {"sub": str(admin_id), "scope": "platform", "type": "access"},
        ttl=timedelta(minutes=settings.access_token_ttl_minutes),
    )
