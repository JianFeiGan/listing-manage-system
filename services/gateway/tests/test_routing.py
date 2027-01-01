import pytest
from lms_gateway.routing import resolve_upstream
from lms_gateway.settings import GatewaySettings


def _settings() -> GatewaySettings:
    return GatewaySettings(
        jwt_secret="unit-test-secret", identity_url="http://identity:8000",
        product_url="http://product:8000", platform_url="http://platform:8000",
    )


def test_resolve_upstream_routes_by_prefix() -> None:
    s = _settings()
    assert resolve_upstream("/api/v1/spus", s) == "http://product:8000"
    assert resolve_upstream("/api/v1/spus/abc/skus", s) == "http://product:8000"
    assert resolve_upstream("/api/v1/platform-accounts", s) == "http://platform:8000"
    assert resolve_upstream("/api/v1/shops/abc/authorize-url", s) == "http://platform:8000"
    assert resolve_upstream("/api/v1/auth/me", s) == "http://identity:8000"
    assert resolve_upstream("/api/v1/platform/tenants", s) == "http://identity:8000"
    # 前缀必须按路径段匹配，不误吞相似前缀
    assert resolve_upstream("/api/v1/shopsomething", s) == "http://identity:8000"
    assert resolve_upstream("/api/v1/spusx", s) == "http://identity:8000"


@pytest.mark.asyncio
async def test_proxy_forwards_product_and_platform_paths(client, valid_token, upstream) -> None:
    for path, host in (
        ("/api/v1/spus", "product.test"),
        ("/api/v1/categories", "product.test"),
        ("/api/v1/platform-accounts", "platform.test"),
        ("/api/v1/shops/abc/authorize-url", "platform.test"),
        ("/api/v1/auth/me", "identity.test"),
    ):
        r = await client.get(path, headers={"Authorization": f"Bearer {valid_token}"})
        assert r.status_code == 200
        assert upstream.last_request.url.host == host, path
