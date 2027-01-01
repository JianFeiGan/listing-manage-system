from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol, runtime_checkable

import httpx

_USER_AGENT = "lms-platform/0.1.0 (Language=Python/3.12)"
_SAFE_CODE_RE = re.compile(r"[A-Za-z0-9_.-]{1,64}")


@dataclass(frozen=True)
class PlatformCapabilities:
    listing: bool
    orders: bool
    inventory: bool
    settlements: bool
    ads: bool


@dataclass(frozen=True)
class PlatformCredentials:
    client_id: str
    client_secret: str


@dataclass(frozen=True)
class OAuthToken:
    access_token: str
    refresh_token: str | None
    expires_at: datetime | None
    scopes: tuple[str, ...] = ()


@dataclass(frozen=True)
class ShopIdentity:
    external_id: str
    name: str
    country: str | None = None
    marketplace: str | None = None


class PlatformError(Exception):
    """平台调用归一化错误：message 不携带 token/secret，原始响应放在 raw。"""

    def __init__(
        self,
        *,
        code: str,
        message: str,
        retryable: bool = False,
        raw: dict[str, object] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.retryable = retryable
        self.raw = raw

    def __str__(self) -> str:
        return self.message


@runtime_checkable
class PlatformAdapter(Protocol):
    platform: str

    def capabilities(self) -> PlatformCapabilities: ...

    def authorize_url(
        self, *, state: str, redirect_uri: str, credentials: PlatformCredentials
    ) -> str: ...

    async def exchange_code(
        self, *, code: str, redirect_uri: str, credentials: PlatformCredentials
    ) -> OAuthToken: ...

    async def refresh_access_token(
        self, *, refresh_token: str, credentials: PlatformCredentials
    ) -> OAuthToken: ...

    async def fetch_shop(
        self,
        *,
        access_token: str,
        credentials: PlatformCredentials | None = None,
        external_id: str | None = None,
    ) -> ShopIdentity: ...


def _raw_dict(resp: httpx.Response) -> dict[str, Any] | None:
    try:
        data = resp.json()
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def _safe_code(value: object) -> str | None:
    """只接受短字母数字错误码，避免把包含 secret 的描述文本拼进 message。"""
    if isinstance(value, (str, int)) and not isinstance(value, bool):
        text = str(value)
        if _SAFE_CODE_RE.fullmatch(text):
            return text
    return None


async def request_json(
    *,
    platform: str,
    method: str,
    url: str,
    params: dict[str, str] | None = None,
    data: dict[str, str] | None = None,
    json_body: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
    timeout: float = 30.0,
) -> dict[str, Any]:
    """发起平台 HTTP 请求并把网络错误 / 非 2xx 响应归一化为 PlatformError。"""
    req_headers = {"user-agent": _USER_AGENT}
    if headers:
        req_headers.update(headers)
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            resp = await client.request(
                method, url, params=params, data=data, json=json_body, headers=req_headers
            )
    except httpx.HTTPError as exc:
        # 不拼接 str(exc)：部分异常消息含带 app_secret 的请求 URL
        raise PlatformError(
            code=f"{platform.upper()}_NETWORK_ERROR",
            message=f"{platform} 平台网络请求失败或超时",
            retryable=True,
        ) from exc

    raw = _raw_dict(resp)
    if not (200 <= resp.status_code < 300):
        safe_code = None
        if raw is not None:
            for key in ("error", "code", "errorCode"):
                safe_code = _safe_code(raw.get(key))
                if safe_code:
                    break
        message = f"{platform} 平台接口请求失败（HTTP {resp.status_code}）"
        if safe_code:
            message = f"{message}: {safe_code}"
        raise PlatformError(
            code=safe_code or f"HTTP_{resp.status_code}",
            message=message,
            retryable=resp.status_code >= 500 or resp.status_code == 429,
            raw=raw,
        )

    if raw is None:
        raise PlatformError(
            code=f"{platform.upper()}_INVALID_RESPONSE",
            message=f"{platform} 平台接口返回非 JSON 对象响应",
            retryable=False,
        )
    return raw


def expires_in_to_datetime(payload: dict[str, Any]) -> datetime | None:
    raw = payload.get("expires_in")
    if isinstance(raw, (int, float)) and not isinstance(raw, bool):
        return datetime.now(UTC) + timedelta(seconds=raw)
    return None


def epoch_to_datetime(value: object) -> datetime | None:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return datetime.fromtimestamp(float(value), tz=UTC)
    return None


def require_str(payload: dict[str, Any], key: str, platform: str) -> str:
    value = payload.get(key)
    if not isinstance(value, str) or not value:
        raise PlatformError(
            code=f"{platform.upper()}_INVALID_TOKEN_RESPONSE",
            message=f"{platform} token 响应缺少有效字段 {key}",
            retryable=False,
            raw=payload,
        )
    return value
