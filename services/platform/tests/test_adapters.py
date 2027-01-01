from __future__ import annotations

import hashlib
import hmac
import json
import logging
from datetime import UTC, datetime
from urllib.parse import parse_qs, urlsplit

import pytest
import respx
from httpx import Response
from lms_platform.adapters import (
    AmazonAdapter,
    EbayAdapter,
    PlatformAdapter,
    PlatformCredentials,
    PlatformError,
    TemuAdapter,
    TikTokShopAdapter,
    get_adapter,
)
from lms_platform.adapters.registry import SUPPORTED_PLATFORMS

CREDENTIALS = PlatformCredentials(client_id="cid-amz-123", client_secret="secret-amz-xyz")


def _query(url: str) -> dict[str, list[str]]:
    return parse_qs(urlsplit(url).query)


def test_registry_returns_adapter_for_each_supported_platform() -> None:
    assert SUPPORTED_PLATFORMS == ("amazon", "ebay", "tiktok_shop", "temu")
    expected_types = {
        "amazon": AmazonAdapter,
        "ebay": EbayAdapter,
        "tiktok_shop": TikTokShopAdapter,
        "temu": TemuAdapter,
    }
    for code in SUPPORTED_PLATFORMS:
        adapter: PlatformAdapter = get_adapter(code)
        assert isinstance(adapter, PlatformAdapter)
        assert isinstance(adapter, expected_types[code])
        assert adapter.platform == code
    with pytest.raises((KeyError, ValueError)):
        get_adapter("unknown_platform")


def test_capabilities_match_verified_research() -> None:
    assert get_adapter("amazon").capabilities().ads is True
    assert get_adapter("ebay").capabilities().settlements is True
    tt_caps = get_adapter("tiktok_shop").capabilities()
    assert (tt_caps.listing, tt_caps.orders, tt_caps.inventory, tt_caps.settlements) == (
        True,
        True,
        True,
        True,
    )
    assert tt_caps.ads is False
    temu_caps = get_adapter("temu").capabilities()
    assert temu_caps.settlements is False and temu_caps.ads is True


# --- Amazon ---


def test_amazon_authorize_url_contains_expected_params() -> None:
    # 调研 §1.2.3：SP-API 同意页参数为 application_id 与 state（redirect_uri 非 query 参数）
    url = AmazonAdapter().authorize_url(
        state="st-amz-1", redirect_uri="https://app.example/cb", credentials=CREDENTIALS
    )
    parts = urlsplit(url)
    q = _query(url)
    assert f"{parts.scheme}://{parts.netloc}{parts.path}" == (
        "https://sellercentral.amazon.com/apps/authorize/consent"
    )
    assert q["application_id"] == ["cid-amz-123"] and q["state"] == ["st-amz-1"]


async def test_amazon_exchange_code_posts_and_parses_token() -> None:
    with respx.mock() as router:
        route = router.post("https://api.amazon.com/auth/o2/token").mock(
            return_value=Response(
                200,
                json={
                    "access_token": "amz-at-1",
                    "refresh_token": "amz-rt-1",
                    "token_type": "bearer",
                    "expires_in": 3600,
                },
            )
        )
        token = await AmazonAdapter().exchange_code(
            code="amz-code", redirect_uri="https://app.example/cb", credentials=CREDENTIALS
        )
        assert route.called
        body = parse_qs(route.calls.last.request.content.decode())
        assert body["grant_type"] == ["authorization_code"]
        assert body["code"] == ["amz-code"]
        assert body["client_id"] == ["cid-amz-123"] and body["client_secret"] == ["secret-amz-xyz"]
        assert token.access_token == "amz-at-1" and token.refresh_token == "amz-rt-1"
        assert token.expires_at is not None and token.expires_at > datetime.now(UTC)


async def test_amazon_refresh_access_token() -> None:
    with respx.mock() as router:
        route = router.post("https://api.amazon.com/auth/o2/token").mock(
            return_value=Response(
                200, json={"access_token": "amz-at-2", "token_type": "bearer", "expires_in": 3600}
            )
        )
        token = await AmazonAdapter().refresh_access_token(
            refresh_token="amz-rt-1", credentials=CREDENTIALS
        )
        body = parse_qs(route.calls.last.request.content.decode())
        assert body["grant_type"] == ["refresh_token"] and body["refresh_token"] == ["amz-rt-1"]
        assert token.access_token == "amz-at-2"


async def test_amazon_fetch_shop_uses_verified_sellers_endpoint() -> None:
    with respx.mock() as router:
        route = router.get(
            "https://sellingpartnerapi-na.amazon.com/sellers/v1/marketplaceParticipations"
        ).mock(
            return_value=Response(
                200,
                json={
                    "payload": {
                        "marketplaceParticipationList": [
                            {
                                "marketplace": {"id": "ATVPDKIKX0DER", "countryCode": "US"},
                                "storeName": "AMZ US Store",
                            }
                        ]
                    }
                },
            )
        )
        shop = await AmazonAdapter().fetch_shop(access_token="amz-at-1")
        assert route.calls.last.request.headers["x-amz-access-token"] == "amz-at-1"
        assert shop.name == "AMZ US Store" and shop.country == "US"
        assert shop.marketplace == "ATVPDKIKX0DER"


async def test_amazon_fetch_shop_uses_external_id_when_given() -> None:
    with respx.mock() as router:
        route = router.get(
            "https://sellingpartnerapi-na.amazon.com/sellers/v1/marketplaceParticipations"
        ).mock(
            return_value=Response(
                200,
                json={
                    "payload": {
                        "marketplaceParticipationList": [
                            {
                                "marketplace": {"id": "ATVPDKIKX0DER", "countryCode": "US"},
                                "storeName": "AMZ US Store",
                            }
                        ]
                    }
                },
            )
        )
        shop = await AmazonAdapter().fetch_shop(
            access_token="amz-at-1",
            credentials=CREDENTIALS,
            external_id="A1SELLER123",
        )
        assert route.called
        assert shop.external_id == "A1SELLER123"
        assert shop.marketplace == "ATVPDKIKX0DER"


# --- eBay ---


def test_ebay_authorize_url_contains_expected_params() -> None:
    url = EbayAdapter().authorize_url(
        state="st-eb-1", redirect_uri="RuName-123", credentials=CREDENTIALS
    )
    parts = urlsplit(url)
    q = _query(url)
    assert f"{parts.scheme}://{parts.netloc}{parts.path}" == (
        "https://auth.ebay.com/oauth2/authorize"
    )
    assert q["client_id"] == ["cid-amz-123"] and q["redirect_uri"] == ["RuName-123"]
    assert q["response_type"] == ["code"] and q["state"] == ["st-eb-1"]
    assert q["scope"][0]


async def test_ebay_exchange_code_posts_and_parses_token() -> None:
    with respx.mock() as router:
        route = router.post("https://api.ebay.com/identity/v1/oauth2/token").mock(
            return_value=Response(
                200,
                json={
                    "access_token": "eb-at-1",
                    "refresh_token": "eb-rt-1",
                    "expires_in": 7200,
                    "token_type": "User Access Token",
                },
            )
        )
        token = await EbayAdapter().exchange_code(
            code="eb-code", redirect_uri="RuName-123", credentials=CREDENTIALS
        )
        req = route.calls.last.request
        assert req.headers["Authorization"].startswith("Basic ")
        body = parse_qs(req.content.decode())
        assert body["grant_type"] == ["authorization_code"]
        assert body["code"] == ["eb-code"] and body["redirect_uri"] == ["RuName-123"]
        assert token.access_token == "eb-at-1" and token.refresh_token == "eb-rt-1"


async def test_ebay_refresh_access_token() -> None:
    with respx.mock() as router:
        route = router.post("https://api.ebay.com/identity/v1/oauth2/token").mock(
            return_value=Response(
                200,
                json={
                    "access_token": "eb-at-2",
                    "expires_in": 7200,
                    "token_type": "User Access Token",
                },
            )
        )
        token = await EbayAdapter().refresh_access_token(
            refresh_token="eb-rt-1", credentials=CREDENTIALS
        )
        body = parse_qs(route.calls.last.request.content.decode())
        assert body["grant_type"] == ["refresh_token"] and body["refresh_token"] == ["eb-rt-1"]
        assert token.access_token == "eb-at-2"


async def test_ebay_fetch_shop_uses_verified_identity_endpoint() -> None:
    with respx.mock() as router:
        route = router.get("https://apiz.ebay.com/commerce/identity/v1/user/").mock(
            return_value=Response(
                200,
                json={
                    "userId": "ebay-user-99",
                    "username": "seller_eb",
                    "registrationMarketplaceId": "EBAY_US",
                },
            )
        )
        shop = await EbayAdapter().fetch_shop(access_token="eb-at-1")
        assert route.calls.last.request.headers["Authorization"] == "Bearer eb-at-1"
        assert shop.external_id == "ebay-user-99" and shop.name == "seller_eb"
        assert shop.marketplace == "EBAY_US"


# --- TikTok Shop ---


def test_tiktok_shop_authorize_url_contains_expected_params() -> None:
    url = TikTokShopAdapter().authorize_url(
        state="st-tt-1", redirect_uri="https://app.example/cb", credentials=CREDENTIALS
    )
    parts = urlsplit(url)
    q = _query(url)
    assert f"{parts.scheme}://{parts.netloc}{parts.path}" == (
        "https://services.tiktokshop.com/open/authorize"
    )
    assert q["service_id"] == [CREDENTIALS.client_id] and q["state"] == ["st-tt-1"]
    assert "app_key" not in q
    assert "redirect_uri" not in q


async def test_tiktok_shop_exchange_code_posts_and_parses_token() -> None:
    # 调研 §3.2：GET 请求且 grant_type 必须为 authorized_code
    with respx.mock() as router:
        route = router.get("https://auth.tiktok-shops.com/api/v2/token/get").mock(
            return_value=Response(
                200,
                json={
                    "code": 0,
                    "message": "Success",
                    "data": {
                        "access_token": "tt-at-1",
                        "refresh_token": "tt-rt-1",
                        "access_token_expire_in": 1893456000,
                        "granted_scopes": ["scope.a", "scope.b"],
                    },
                },
            )
        )
        token = await TikTokShopAdapter().exchange_code(
            code="tt-auth-code", redirect_uri="https://app.example/cb", credentials=CREDENTIALS
        )
        q = _query(str(route.calls.last.request.url))
        assert q["grant_type"] == ["authorized_code"] and q["auth_code"] == ["tt-auth-code"]
        assert q["app_key"] == ["cid-amz-123"] and q["app_secret"] == ["secret-amz-xyz"]
        assert token.access_token == "tt-at-1" and token.refresh_token == "tt-rt-1"
        assert token.expires_at == datetime.fromtimestamp(1893456000, tz=UTC)
        assert token.scopes == ("scope.a", "scope.b")


async def test_tiktok_shop_refresh_access_token() -> None:
    with respx.mock() as router:
        route = router.get("https://auth.tiktok-shops.com/api/v2/token/refresh").mock(
            return_value=Response(
                200,
                json={
                    "access_token": "tt-at-2",
                    "refresh_token": "tt-rt-2",
                    "access_token_expire_in": 1893456000,
                },
            )
        )
        token = await TikTokShopAdapter().refresh_access_token(
            refresh_token="tt-rt-1", credentials=CREDENTIALS
        )
        q = _query(str(route.calls.last.request.url))
        assert q["grant_type"] == ["refresh_token"] and q["refresh_token"] == ["tt-rt-1"]
        assert token.access_token == "tt-at-2" and token.refresh_token == "tt-rt-2"


async def test_tiktok_token_requests_do_not_log_credentials() -> None:
    # 回归：httpx INFO 请求日志会把 query 中的 app_secret/auth_code/refresh_token 写进日志
    from lms_shared.logging import configure_logging

    client_secret = "tt-secret-do-not-log"
    auth_code = "tt-auth-code-do-not-log"
    refresh_token = "tt-refresh-token-do-not-log"
    creds = PlatformCredentials(client_id="tt-app-key", client_secret=client_secret)
    records: list[str] = []

    class _Capture(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            records.append(self.format(record))

    root = logging.getLogger()
    httpx_logger = logging.getLogger("httpx")
    httpcore_logger = logging.getLogger("httpcore")
    prev_handlers = root.handlers[:]
    prev_level = root.level
    prev_httpx = httpx_logger.level
    prev_httpcore = httpcore_logger.level
    try:
        # configure_logging 会清空 root handlers，必须先调用再挂临时捕获 handler
        configure_logging("test")
        root.addHandler(_Capture())
        with respx.mock() as router:
            router.get("https://auth.tiktok-shops.com/api/v2/token/get").mock(
                return_value=Response(
                    200,
                    json={
                        "code": 0,
                        "data": {
                            "access_token": "tt-at-1",
                            "refresh_token": "tt-rt-new",
                            "access_token_expire_in": 1893456000,
                        },
                    },
                )
            )
            router.get("https://auth.tiktok-shops.com/api/v2/token/refresh").mock(
                return_value=Response(
                    200,
                    json={
                        "access_token": "tt-at-2",
                        "refresh_token": "tt-rt-2",
                        "access_token_expire_in": 1893456000,
                    },
                )
            )
            adapter = TikTokShopAdapter()
            await adapter.exchange_code(
                code=auth_code, redirect_uri="https://app.example/cb", credentials=creds
            )
            await adapter.refresh_access_token(refresh_token=refresh_token, credentials=creds)
    finally:
        root.handlers[:] = prev_handlers
        root.setLevel(prev_level)
        httpx_logger.setLevel(prev_httpx)
        httpcore_logger.setLevel(prev_httpcore)

    joined = "\n".join(records)
    assert client_secret not in joined
    assert auth_code not in joined
    assert refresh_token not in joined


async def test_tiktok_shop_fetch_shop_uses_verified_authorized_shops_endpoint() -> None:
    creds = PlatformCredentials(client_id="tt-app-key", client_secret="tt-app-secret")
    with respx.mock() as router:
        route = router.get("https://open-api.tiktokglobalshop.com/authorization/202309/shops").mock(
            return_value=Response(
                200,
                json={
                    "code": 0,
                    "data": {"shops": [{"id": "tt-shop-1", "name": "TT 美国店", "region": "US"}]},
                },
            )
        )
        shop = await TikTokShopAdapter().fetch_shop(access_token="tt-at-1", credentials=creds)
        request = route.calls.last.request
        assert request.headers["x-tts-access-token"] == "tt-at-1"
        assert request.headers["content-type"] == "application/json"
        q = _query(str(request.url))
        assert q["app_key"] == ["tt-app-key"]
        timestamp = q["timestamp"][0]
        assert len(timestamp) == 10 and timestamp.isdigit()
        # 测试内独立按调研 §3.2 R1099 计算期望签名，不复用实现
        msg = (
            creds.client_secret
            + "/authorization/202309/shops"
            + f"app_key{creds.client_id}timestamp{timestamp}"
            + creds.client_secret
        )
        expected_sign = hmac.new(
            creds.client_secret.encode(), msg.encode(), hashlib.sha256
        ).hexdigest()
        assert q["sign"] == [expected_sign]
        assert shop.external_id == "tt-shop-1" and shop.name == "TT 美国店" and shop.country == "US"


async def test_tiktok_shop_fetch_shop_without_credentials_raises_missing_credentials() -> None:
    with respx.mock(assert_all_called=False) as router:
        route = router.get(
            "https://open-api.tiktokglobalshop.com/authorization/202309/shops"
        ).mock(return_value=Response(200, json={"code": 0, "data": {"shops": []}}))
        with pytest.raises(PlatformError) as exc_info:
            await TikTokShopAdapter().fetch_shop(access_token="tt-at-1")
        assert exc_info.value.code == "MISSING_CREDENTIALS"
        assert exc_info.value.retryable is False
        assert route.called is False


# --- Temu ---


def test_temu_authorize_url_contains_expected_params() -> None:
    url = TemuAdapter().authorize_url(
        state="st-temu-1", redirect_uri="https://app.example/cb", credentials=CREDENTIALS
    )
    parts = urlsplit(url)
    q = _query(url)
    assert parts.netloc == "seller.temu.com" and parts.path.endswith("/client-manage/authorization")
    assert q["appKey"] == ["cid-amz-123"]
    assert q["redirect_uri"] == ["https://app.example/cb"] and q["state"] == ["st-temu-1"]


async def test_temu_exchange_code_posts_and_parses_token() -> None:
    with respx.mock() as router:
        route = router.post("https://openapi-b-us.temu.com/openapi/router").mock(
            return_value=Response(
                200,
                json={
                    "result": {
                        "accessToken": "temu-at-1",
                        "mallId": "mall-1001",
                        "expiredTime": 1893456000,
                        "apiScopeList": ["bg.order.list.v2.get"],
                    }
                },
            )
        )
        token = await TemuAdapter().exchange_code(
            code="temu-code-1", redirect_uri="https://app.example/cb", credentials=CREDENTIALS
        )
        payload = json.loads(route.calls.last.request.content)
        assert payload["type"] == "bg.open.accesstoken.create"
        assert payload["app_key"] == "cid-amz-123" and payload["code"] == "temu-code-1"
        assert payload["access_token"] == "temu-code-1" and payload["data_type"] == "JSON"
        unsigned = {k: str(v) for k, v in payload.items() if k != "sign"}
        raw_sign = (
            "secret-amz-xyz"
            + "".join(k + unsigned[k] for k in sorted(unsigned))
            + "secret-amz-xyz"
        )
        assert payload["sign"] == hashlib.md5(raw_sign.encode()).hexdigest().upper()
        assert token.access_token == "temu-at-1" and token.refresh_token is None
        assert token.expires_at == datetime.fromtimestamp(1893456000, tz=UTC)
        assert token.scopes == ("bg.order.list.v2.get",)


async def test_temu_refresh_access_token() -> None:
    # 裁定 M1-10 / 调研 §4.2、§5.1：Temu 可核实范围内无 refresh token 机制
    with pytest.raises(PlatformError) as exc_info:
        await TemuAdapter().refresh_access_token(
            refresh_token="any-rt", credentials=CREDENTIALS
        )
    assert exc_info.value.code == "UNSUPPORTED_REFRESH"
    assert exc_info.value.retryable is False


async def test_temu_fetch_shop_unverified() -> None:
    with pytest.raises(PlatformError) as exc_info:
        await TemuAdapter().fetch_shop(access_token="temu-at-1")
    assert exc_info.value.code == "SHOP_INFO_UNVERIFIED"
    assert exc_info.value.retryable is False


# --- 错误归一化（全平台参数化） ---


def _mock_error_for(
    router: respx.MockRouter, code: str, status: int, body: dict[str, object]
) -> None:
    if code == "amazon":
        router.post("https://api.amazon.com/auth/o2/token").mock(
            return_value=Response(status, json=body)
        )
    elif code == "ebay":
        router.post("https://api.ebay.com/identity/v1/oauth2/token").mock(
            return_value=Response(status, json=body)
        )
    elif code == "tiktok_shop":
        router.get("https://auth.tiktok-shops.com/api/v2/token/refresh").mock(
            return_value=Response(status, json=body)
        )
    elif code == "temu":
        router.post("https://openapi-b-us.temu.com/openapi/router").mock(
            return_value=Response(status, json=body)
        )


@pytest.mark.parametrize("code", SUPPORTED_PLATFORMS)
async def test_platform_error_from_4xx_is_not_retryable(code: str) -> None:
    with respx.mock() as router:
        _mock_error_for(
            router,
            code,
            400,
            {"error": "invalid_client", "error_description": "bad secret-amz-xyz"},
        )
        adapter = get_adapter(code)
        with pytest.raises(PlatformError) as exc_info:
            if code == "temu":
                await adapter.exchange_code(
                    code="c", redirect_uri="r", credentials=CREDENTIALS
                )
            else:
                await adapter.refresh_access_token(
                    refresh_token="refresh-token-secret-value", credentials=CREDENTIALS
                )
        err = exc_info.value
        assert err.retryable is False
        assert "secret-amz-xyz" not in err.message and "secret-amz-xyz" not in str(err)
        assert "refresh-token-secret-value" not in err.message
        assert err.raw is not None


@pytest.mark.parametrize("code", SUPPORTED_PLATFORMS)
async def test_platform_error_from_5xx_is_retryable(code: str) -> None:
    with respx.mock() as router:
        _mock_error_for(router, code, 503, {"error": "service_unavailable"})
        adapter = get_adapter(code)
        with pytest.raises(PlatformError) as exc_info:
            if code == "temu":
                await adapter.exchange_code(
                    code="c", redirect_uri="r", credentials=CREDENTIALS
                )
            else:
                await adapter.refresh_access_token(
                    refresh_token="refresh-token-secret-value", credentials=CREDENTIALS
                )
        assert exc_info.value.retryable is True


@pytest.mark.parametrize("code", SUPPORTED_PLATFORMS)
async def test_platform_error_from_429_is_retryable(code: str) -> None:
    with respx.mock() as router:
        _mock_error_for(router, code, 429, {"error": "rate_limited"})
        adapter = get_adapter(code)
        with pytest.raises(PlatformError) as exc_info:
            if code == "temu":
                await adapter.exchange_code(
                    code="c", redirect_uri="r", credentials=CREDENTIALS
                )
            else:
                await adapter.refresh_access_token(
                    refresh_token="refresh-token-secret-value", credentials=CREDENTIALS
                )
        assert exc_info.value.retryable is True


async def test_network_timeout_is_retryable() -> None:
    with respx.mock() as router:
        from httpx import ReadTimeout

        router.post("https://api.amazon.com/auth/o2/token").mock(
            side_effect=ReadTimeout("timed out")
        )
        with pytest.raises(PlatformError) as exc_info:
            await AmazonAdapter().exchange_code(
                code="c", redirect_uri="r", credentials=CREDENTIALS
            )
        assert exc_info.value.retryable is True
