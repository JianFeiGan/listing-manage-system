from __future__ import annotations

import hashlib
import hmac
import time
from typing import Any
from urllib.parse import urlencode

from lms_platform.adapters.base import (
    OAuthToken,
    PlatformCapabilities,
    PlatformCredentials,
    PlatformError,
    ShopIdentity,
    epoch_to_datetime,
    request_json,
    require_str,
)

# 调研 §3.2：ROW 卖家授权入口与 token 端点（单一 auth host）
_AUTHORIZE_URL = "https://services.tiktokshop.com/open/authorize"
_TOKEN_GET_URL = "https://auth.tiktok-shops.com/api/v2/token/get"
_TOKEN_REFRESH_URL = "https://auth.tiktok-shops.com/api/v2/token/refresh"
# 调研 §3.2 基础域名 + §3.3 Get Authorized Shops
_SHOPS_PATH = "/authorization/202309/shops"
_SHOPS_URL = f"https://open-api.tiktokglobalshop.com{_SHOPS_PATH}"


def _unwrap_data(payload: dict[str, Any], platform: str) -> dict[str, Any]:
    """兼容 TikTok Open API 业务信封 {code, data, message} 与文档直列字段两种结构。"""
    code = payload.get("code")
    if code is not None and not isinstance(code, bool) and str(code) != "0":
        # 业务失败（含 HTTP 200 但业务码非 0 的情形）
        raise PlatformError(
            code=f"{platform.upper()}_{code}",
            message=f"{platform} 平台业务错误（code={code}）",
            retryable=False,
            raw=payload,
        )
    inner = payload.get("data")
    if isinstance(inner, dict):
        return inner
    return payload


def _parse_tt_token(raw: dict[str, Any], platform: str) -> OAuthToken:
    data = _unwrap_data(raw, platform)
    access_token = require_str(data, "access_token", platform)
    refresh = data.get("refresh_token")
    # 调研 §3.2：access_token_expire_in 为 Unix 时间戳
    expires_at = epoch_to_datetime(data.get("access_token_expire_in"))
    scopes_raw = data.get("granted_scopes")
    if isinstance(scopes_raw, list):
        scopes = tuple(str(s) for s in scopes_raw)
    elif isinstance(scopes_raw, str):
        scopes = tuple(s for s in scopes_raw.replace(",", " ").split() if s)
    else:
        scopes = ()
    return OAuthToken(
        access_token=access_token,
        refresh_token=refresh if isinstance(refresh, str) and refresh else None,
        expires_at=expires_at,
        scopes=scopes,
    )


def _shops_query_sign(*, client_id: str, client_secret: str, timestamp: str) -> str:
    """调研 §3.2 R1099 / 裁定 M1-16：HMAC-SHA256 签名（GET 无 body，公共参数 app_key/timestamp）。

    待签串 = app_secret + path + 按 key 升序拼接的 key+value（不含 sign/access_token）+ app_secret；
    hexdigest 的 hex 编码格式调研未逐字摘录（按通行小写 hex 实现）。
    """
    message = (
        client_secret
        + _SHOPS_PATH
        + f"app_key{client_id}timestamp{timestamp}"
        + client_secret
    )
    return hmac.new(client_secret.encode(), message.encode(), hashlib.sha256).hexdigest()


class TikTokShopAdapter:
    """TikTok Shop Open Platform OAuth 适配器（credentials.client_id 对应 app_key）。"""

    platform = "tiktok_shop"

    def capabilities(self) -> PlatformCapabilities:
        # 裁定 M1-11 / 调研 §3.3：Open API 无广告类目，ads=False，其余 True
        return PlatformCapabilities(
            listing=True, orders=True, inventory=True, settlements=True, ads=False
        )

    def authorize_url(
        self, *, state: str, redirect_uri: str, credentials: PlatformCredentials
    ) -> str:
        # 裁定 M1-16 / 调研 §3.2 R1088：Seller/Partner 授权入口已核实参数名为 service_id，
        # 不是 app_key（service_id 与 app_key 值是否恒等调研未核实）；
        # redirect_uri 在 Partner Center 预先配置，不进入 query。
        query = urlencode({"service_id": credentials.client_id, "state": state})
        return f"{_AUTHORIZE_URL}?{query}"

    async def exchange_code(
        self, *, code: str, redirect_uri: str, credentials: PlatformCredentials
    ) -> OAuthToken:
        # 调研 §3.2：GET /api/v2/token/get，grant_type 必须写 authorized_code
        raw = await request_json(
            platform=self.platform,
            method="GET",
            url=_TOKEN_GET_URL,
            params={
                "app_key": credentials.client_id,
                "app_secret": credentials.client_secret,
                "auth_code": code,
                "grant_type": "authorized_code",
            },
        )
        return _parse_tt_token(raw, self.platform)

    async def refresh_access_token(
        self, *, refresh_token: str, credentials: PlatformCredentials
    ) -> OAuthToken:
        # 调研 §3.2：GET /api/v2/token/refresh
        raw = await request_json(
            platform=self.platform,
            method="GET",
            url=_TOKEN_REFRESH_URL,
            params={
                "app_key": credentials.client_id,
                "app_secret": credentials.client_secret,
                "refresh_token": refresh_token,
                "grant_type": "refresh_token",
            },
        )
        return _parse_tt_token(raw, self.platform)

    async def fetch_shop(
        self,
        *,
        access_token: str,
        credentials: PlatformCredentials | None = None,
        external_id: str | None = None,
    ) -> ShopIdentity:
        # 调研 §3.3：Get Authorized Shops（GET /authorization/202309/shops）已核实。
        # 裁定 M1-16：缺签名凭据时不发请求；有凭据时按 §3.2 R1099 带 app_key/timestamp/sign。
        # external_id 对 TikTok 不适用（店铺 id 取自接口响应），忽略。
        if credentials is None:
            raise PlatformError(
                code="MISSING_CREDENTIALS",
                message="TikTok Shop 店铺查询需要签名凭据",
                retryable=False,
            )
        timestamp = str(int(time.time()))
        sign = _shops_query_sign(
            client_id=credentials.client_id,
            client_secret=credentials.client_secret,
            timestamp=timestamp,
        )
        raw = await request_json(
            platform=self.platform,
            method="GET",
            url=_SHOPS_URL,
            params={
                "app_key": credentials.client_id,
                "timestamp": timestamp,
                "sign": sign,
            },
            headers={"x-tts-access-token": access_token, "content-type": "application/json"},
        )
        data = _unwrap_data(raw, self.platform)
        shops = data.get("shops")
        if not isinstance(shops, list) or not shops or not isinstance(shops[0], dict):
            raise PlatformError(
                code="SHOP_NOT_FOUND",
                message="未查询到已授权 TikTok Shop 店铺",
                retryable=False,
            )
        first = shops[0]
        shop_id = first.get("id")
        if shop_id is None or not str(shop_id):
            raise PlatformError(
                code="SHOP_INFO_INCOMPLETE",
                message="TikTok Shop 店铺信息缺少 id",
                retryable=False,
            )
        name = first.get("name")
        region = first.get("region")
        return ShopIdentity(
            external_id=str(shop_id),
            name=str(name) if isinstance(name, str) and name else str(shop_id),
            country=region if isinstance(region, str) and region else None,
            marketplace=None,
        )
