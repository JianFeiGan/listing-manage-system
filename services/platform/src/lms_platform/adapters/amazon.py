from __future__ import annotations

from datetime import UTC, datetime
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

# 调研 §1.2.3 / §1.2.4：LWA 授权同意页与 token 端点（区域 NA 默认）
_AUTHORIZE_BASE = "https://sellercentral.amazon.com/apps/authorize/consent"
_TOKEN_URL = "https://api.amazon.com/auth/o2/token"
# 调研 §1.3 / §2.1（endpoint 清单）：SP-API NA 区域端点
_SP_API_BASE = "https://sellingpartnerapi-na.amazon.com"


def _parse_lwa_token(data: dict[str, object], platform: str) -> OAuthToken:
    payload: dict[str, object] = data
    access_token = require_str(payload, "access_token", platform)
    refresh = data.get("refresh_token")
    scopes_raw = data.get("scope")
    scopes = tuple(scopes_raw.split()) if isinstance(scopes_raw, str) else ()
    return OAuthToken(
        access_token=access_token,
        refresh_token=refresh if isinstance(refresh, str) and refresh else None,
        expires_at=expires_in_to_datetime(data),
        scopes=scopes,
    )


class AmazonAdapter:
    """Amazon SP-API（LWA OAuth）适配器。"""

    platform = "amazon"

    def capabilities(self) -> PlatformCapabilities:
        # 裁定 M1-11：amazon 五项能力已核实为 True（Ads API 独立授权见调研 §1.2.8）
        return PlatformCapabilities(
            listing=True, orders=True, inventory=True, settlements=True, ads=True
        )

    def authorize_url(
        self, *, state: str, redirect_uri: str, credentials: PlatformCredentials
    ) -> str:
        # 调研 §1.2.3：同意页参数为 application_id 与 state；
        # redirect_uri 在 Seller Central 注册配置，非 query 参数。
        query = urlencode({"application_id": credentials.client_id, "state": state})
        return f"{_AUTHORIZE_BASE}?{query}"

    async def exchange_code(
        self, *, code: str, redirect_uri: str, credentials: PlatformCredentials
    ) -> OAuthToken:
        data = await request_json(
            platform=self.platform,
            method="POST",
            url=_TOKEN_URL,
            data={
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": redirect_uri,
                "client_id": credentials.client_id,
                "client_secret": credentials.client_secret,
            },
            headers={"Content-Type": "application/x-www-form-urlencoded;charset=UTF-8"},
        )
        return _parse_lwa_token(data, self.platform)

    async def refresh_access_token(
        self, *, refresh_token: str, credentials: PlatformCredentials
    ) -> OAuthToken:
        data = await request_json(
            platform=self.platform,
            method="POST",
            url=_TOKEN_URL,
            data={
                "grant_type": "refresh_token",
                "refresh_token": refresh_token,
                "client_id": credentials.client_id,
                "client_secret": credentials.client_secret,
            },
            headers={"Content-Type": "application/x-www-form-urlencoded;charset=UTF-8"},
        )
        return _parse_lwa_token(data, self.platform)

    async def fetch_shop(
        self,
        *,
        access_token: str,
        credentials: PlatformCredentials | None = None,
        external_id: str | None = None,
    ) -> ShopIdentity:
        # 调研 §1.3：GET /sellers/v1/marketplaceParticipations（店铺/账号身份已核实接口）
        # 裁定 M1-16：external_id 传入 OAuth 回调的 selling_partner_id（调研 R143/R230）时优先使用；
        # 未传时回退为首个 marketplace id（本接口响应不含 selling_partner_id）。credentials 忽略。
        data = await request_json(
            platform=self.platform,
            method="GET",
            url=f"{_SP_API_BASE}/sellers/v1/marketplaceParticipations",
            headers={
                "x-amz-access-token": access_token,
                "x-amz-date": datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ"),
            },
        )
        payload = data.get("payload")
        container = payload if isinstance(payload, dict) else data
        items = container.get("marketplaceParticipationList")
        if not isinstance(items, list) or not items or not isinstance(items[0], dict):
            raise PlatformError(
                code="SHOP_NOT_FOUND",
                message="未查询到已授权店铺参与信息",
                retryable=False,
            )
        first = items[0]
        mkt = first.get("marketplace")
        mkt_dict: dict[str, object] = mkt if isinstance(mkt, dict) else {}
        mkt_id = str(mkt_dict.get("id") or "")
        store_name = first.get("storeName")
        name = str(store_name) if isinstance(store_name, str) and store_name else mkt_id
        country = mkt_dict.get("countryCode")
        if not mkt_id:
            raise PlatformError(
                code="SHOP_INFO_INCOMPLETE",
                message="店铺参与信息缺少 marketplace id",
                retryable=False,
            )
        return ShopIdentity(
            external_id=external_id or mkt_id,
            name=name or mkt_id,
            country=country if isinstance(country, str) and country else None,
            marketplace=mkt_id,
        )
