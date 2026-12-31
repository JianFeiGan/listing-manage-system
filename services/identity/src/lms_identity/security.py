from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import jwt
from lms_shared.config import BaseServiceSettings
from lms_shared.errors import UnauthenticatedError
from pwdlib import PasswordHash

_password_hash = PasswordHash.recommended()
_VALID_TYPES = {"access", "refresh"}


def _settings() -> BaseServiceSettings:
    return BaseServiceSettings()  # type: ignore[call-arg]


def hash_password(password: str) -> str:
    return _password_hash.hash(password)


def verify_password(password: str, hashed: str) -> bool:
    return _password_hash.verify(password, hashed)


@dataclass(frozen=True)
class TokenPayload:
    sub: UUID
    type: str
    tenant_id: UUID | None = None
    permissions: list[str] = field(default_factory=list)
    scope: str | None = None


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


def parse_bearer_token(authorization: str | None) -> str:
    if authorization is None or not authorization.startswith("Bearer "):
        raise UnauthenticatedError("缺少认证令牌")
    token = authorization[len("Bearer ") :].strip()
    if not token:
        raise UnauthenticatedError("缺少认证令牌")
    return token


def decode_token(token: str) -> TokenPayload:
    settings = _settings()
    try:
        raw: dict[str, Any] = jwt.decode(
            token, settings.jwt_secret, algorithms=[settings.jwt_algorithm]
        )
    except jwt.PyJWTError as exc:
        raise UnauthenticatedError("token 无效或已过期") from exc

    sub_raw = raw.get("sub")
    token_type = raw.get("type")
    if not isinstance(sub_raw, str) or token_type not in _VALID_TYPES:
        raise UnauthenticatedError("token 无效或已过期")
    try:
        sub = UUID(sub_raw)
    except ValueError as exc:
        raise UnauthenticatedError("token 无效或已过期") from exc

    tenant_id: UUID | None = None
    tenant_raw = raw.get("tenant_id")
    if tenant_raw is not None:
        try:
            tenant_id = UUID(str(tenant_raw))
        except ValueError as exc:
            raise UnauthenticatedError("token 无效或已过期") from exc

    permissions_raw = raw.get("permissions")
    permissions = (
        [str(item) for item in permissions_raw] if isinstance(permissions_raw, list) else []
    )
    scope_raw = raw.get("scope")
    scope = scope_raw if isinstance(scope_raw, str) else None
    return TokenPayload(
        sub=sub,
        type=str(token_type),
        tenant_id=tenant_id,
        permissions=permissions,
        scope=scope,
    )
