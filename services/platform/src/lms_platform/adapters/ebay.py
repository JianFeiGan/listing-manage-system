from __future__ import annotations

import base64
from urllib.parse import urlencode

from lms_platform.adapters.base import (
    OAuthToken,
    PlatformCapabilities,
    PlatformCredentials,
    PlatformError,
    ShopIdentity,
    expires_in_to_datetime,
    request_json,
    require_str,
)

# 调研 §2.2.2：eBay 生产授权页与 Token 端点
_AUTHORIZE_URL = "https://auth.ebay.com/oauth2/authorize"
_TOKEN_URL = "https://api.ebay.com/identity/v1/oauth2/token"
# 调研 §2.3.1（spec servers）+ §2.3.2：Identity API getUser
_IDENTITY_USER_URL = "https://apiz.ebay.com/commerce/identity/v1/user/"

# 调研 §2.2.7 已核实的 scope 列表
_SCOPES = " ".join(
    [
        "https://api.ebay.com/oauth/api_scope",
        "https://api.ebay.com/oauth/api_scope/sell.inventory",
        "https://api.ebay.com/oauth/api_scope/sell.account",
        "https://api.ebay.com/oauth/api_scope/sell.fulfillment",
        "https://api.ebay.com/oauth/api_scope/sell.finances",
        "https://api.ebay.com/oauth/api_scope/commerce.identity.readonly",
    ]
)


def _basic_auth_header(credentials: PlatformCredentials) -> str:
    raw = f"{credentials.client_id}:{credentials.client_secret}".encode()
    return "Basic " + base64.b64encode(raw).decode("ascii")


def _parse_ebay_token(data: dict[str, object], platform: str) -> OAuthToken:
    payload: dict[str, object] = data
    access_token = require_str(payload, "access_token", platform)
    refresh = data.get("refresh_token")
    scopes_raw = data.get("scope")
    scopes = tuple(scopes_raw.split()) if isinstance(scopes_raw, str) else ()
    return OAuthToken(
        access_token=access_token,
        # 调研 §2.2.4：refresh 响应通常不返回新的 refresh_token，此处如实为 None，由上层保留旧值
        refresh_token=refresh if isinstance(refresh, str) and refresh else None,
        expires_at=expires_in_to_datetime(data),
        scopes=scopes,
    )


class EbayAdapter:
    """eBay OAuth 2.0 适配器。"""

    platform = "ebay"

    def capabilities(self) -> PlatformCapabilities:
        # 裁定 M1-11：ebay 五项能力均为 True
        return PlatformCapabilities(
            listing=True, orders=True, inventory=True, settlements=True, ads=True
        )

    def authorize_url(
        self, *, state: str, redirect_uri: str, credentials: PlatformCredentials
    ) -> str:
        # 调研 §2.2.3：redirect_uri 值为 RuName（由部署配置传入），非回调 URL 本身
        query = urlencode(
            {
                "client_id": credentials.client_id,
                "redirect_uri": redirect_uri,
                "response_type": "code",
                "scope": _SCOPES,
                "state": state,
            }
        )
        return f"{_AUTHORIZE_URL}?{query}"

    async def exchange_code(
        self, *, code: str, redirect_uri: str, credentials: PlatformCredentials
    ) -> OAuthToken:
        data = await request_json(
            platform=self.platform,
            method="POST",
            url=_TOKEN_URL,
            data={"grant_type": "authorization_code", "code": code, "redirect_uri": redirect_uri},
            headers={
                "Authorization": _basic_auth_header(credentials),
                "Content-Type": "application/x-www-form-urlencoded",
            },
        )
        return _parse_ebay_token(data, self.platform)

    async def refresh_access_token(
        self, *, refresh_token: str, credentials: PlatformCredentials
    ) -> OAuthToken:
        # 调研 §2.2.4：不传 scope 默认沿用原 consent 的 scope 集合
        data = await request_json(
            platform=self.platform,
            method="POST",
            url=_TOKEN_URL,
            data={"grant_type": "refresh_token", "refresh_token": refresh_token},
            headers={
                "Authorization": _basic_auth_header(credentials),
                "Content-Type": "application/x-www-form-urlencoded",
            },
        )
        return _parse_ebay_token(data, self.platform)

    async def fetch_shop(
        self,
        *,
        access_token: str,
        credentials: PlatformCredentials | None = None,
        external_id: str | None = None,
    ) -> ShopIdentity:
        # 调研 §2.3.2：Identity API getUser（字段受 scope 控制）
        # 裁定 M1-16：eBay 账号身份取自已核实的 getUser 响应，credentials / external_id 忽略。
        data = await request_json(
            platform=self.platform,
            method="GET",
            url=_IDENTITY_USER_URL,
            headers={"Authorization": f"Bearer {access_token}"},
        )
        user_id = data.get("userId")
        username = data.get("username")
        external_id = user_id if isinstance(user_id, str) and user_id else username
        if not isinstance(external_id, str) or not external_id:
            raise PlatformError(
                code="SHOP_INFO_INCOMPLETE",
                message="eBay 用户信息缺少 userId/username",
                retryable=False,
            )
        mkt = data.get("registrationMarketplaceId")
        return ShopIdentity(
            external_id=external_id,
            name=username if isinstance(username, str) and username else external_id,
            country=None,
            marketplace=mkt if isinstance(mkt, str) and mkt else None,
        )
