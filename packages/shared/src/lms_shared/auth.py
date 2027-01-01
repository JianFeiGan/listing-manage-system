from __future__ import annotations

import hmac
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from typing import Annotated, Any
from uuid import UUID

import jwt
from fastapi import Depends, Header

from lms_shared.config import BaseServiceSettings
from lms_shared.context import get_context, set_context
from lms_shared.errors import PermissionDeniedError, UnauthenticatedError

_VALID_TYPES = {"access", "refresh"}


def _settings() -> BaseServiceSettings:
    return BaseServiceSettings()  # type: ignore[call-arg]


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


@dataclass(frozen=True)
class CurrentUser:
    """当前请求的租户用户（来自访问令牌 claim，不查库）。"""

    user_id: UUID
    tenant_id: UUID
    permissions: tuple[str, ...]

    def has_permission(self, code: str) -> bool:
        return code in self.permissions


def get_current_user(
    authorization: Annotated[str | None, Header()] = None,
) -> CurrentUser:
    """解析 Bearer 访问令牌并构建当前用户；拒绝刷新令牌与平台令牌。"""
    payload = decode_token(parse_bearer_token(authorization))
    if payload.type != "access" or payload.scope is not None or payload.tenant_id is None:
        raise UnauthenticatedError("需要有效的访问令牌")
    current = CurrentUser(
        user_id=payload.sub,
        tenant_id=payload.tenant_id,
        permissions=tuple(payload.permissions),
    )
    # 把认证后的租户/用户写入请求上下文（中间件请求结束时重置回 None）
    ctx = get_context()
    if ctx is not None:
        set_context(replace(ctx, tenant_id=current.tenant_id, user_id=current.user_id))
    return current


def require_permission(code: str) -> Callable[[CurrentUser], CurrentUser]:
    """生成权限依赖：仅校验令牌 permissions claim，不调用 identity。"""

    def _check(current: Annotated[CurrentUser, Depends(get_current_user)]) -> CurrentUser:
        if not current.has_permission(code):
            raise PermissionDeniedError(f"缺少权限: {code}")
        return current

    return _check


def require_internal_token(
    x_internal_token: Annotated[str | None, Header()] = None,
) -> None:
    """内部接口令牌依赖：未配置、缺失或不匹配一律 401（无 dev 旁路）。"""
    expected = _settings().internal_api_token
    if (
        not expected
        or not x_internal_token
        or not hmac.compare_digest(
            x_internal_token.encode("utf-8"), expected.encode("utf-8")
        )
    ):
        raise UnauthenticatedError("内部接口令牌无效")
