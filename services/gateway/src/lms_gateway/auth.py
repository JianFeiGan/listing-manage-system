from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

import jwt
from lms_shared.errors import UnauthenticatedError

from lms_gateway.settings import GatewaySettings

PUBLIC_PATHS = {
    "/api/v1/auth/login",
    "/api/v1/auth/refresh",
    "/api/v1/platform/auth/login",
    "/healthz",
    "/readyz",
}

PLATFORM_SCOPE = "platform"


@dataclass(frozen=True)
class TokenPayload:
    sub: UUID
    type: str
    tenant_id: UUID | None = None
    permissions: list[str] = field(default_factory=list)
    scope: str | None = None


def parse_bearer_token(authorization: str | None) -> str:
    if authorization is None or not authorization.startswith("Bearer "):
        raise UnauthenticatedError("缺少认证令牌")
    token = authorization[len("Bearer ") :].strip()
    if not token:
        raise UnauthenticatedError("缺少认证令牌")
    return token


def verify_token(
    authorization: str | None, settings: GatewaySettings | None = None
) -> TokenPayload:
    """校验 Bearer JWT；缺失、过期或签名错误均抛出 401 UnauthenticatedError。"""
    token = parse_bearer_token(authorization)
    cfg = settings or GatewaySettings()  # type: ignore[call-arg]
    try:
        raw: dict[str, Any] = jwt.decode(
            token, cfg.jwt_secret, algorithms=[cfg.jwt_algorithm]
        )
    except jwt.PyJWTError as exc:
        raise UnauthenticatedError("token 无效或已过期") from exc

    sub_raw = raw.get("sub")
    token_type = raw.get("type")
    # 受保护路径只接受 access token，refresh token 不得透传
    if not isinstance(sub_raw, str) or token_type != "access":
        raise UnauthenticatedError("token 无效或已过期")
    try:
        sub = UUID(sub_raw)
    except ValueError as exc:
        raise UnauthenticatedError("token 无效或已过期") from exc

    scope_raw = raw.get("scope")
    scope = scope_raw if isinstance(scope_raw, str) else None

    tenant_id: UUID | None = None
    tenant_raw = raw.get("tenant_id")
    if tenant_raw is not None:
        try:
            tenant_id = UUID(str(tenant_raw))
        except ValueError as exc:
            raise UnauthenticatedError("token 无效或已过期") from exc
    # 租户 token 必须携带合法 tenant_id；平台 token 无 tenant_id
    if scope != PLATFORM_SCOPE and tenant_id is None:
        raise UnauthenticatedError("token 无效或已过期")

    permissions_raw = raw.get("permissions")
    permissions = (
        [str(item) for item in permissions_raw] if isinstance(permissions_raw, list) else []
    )
    return TokenPayload(
        sub=sub,
        type=str(token_type),
        tenant_id=tenant_id,
        permissions=permissions,
        scope=scope,
    )
