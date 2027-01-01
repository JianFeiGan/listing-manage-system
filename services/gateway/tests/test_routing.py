import pytest
from lms_gateway.routing import resolve_upstream
from lms_gateway.settings import GatewaySettings


def _settings() -> GatewaySettings:
    return GatewaySettings(
        jwt_secret="unit-test-secret", identity_url="http://identity:8000",
        product_url="http://product:8000", platform_url="http://platform:8000",
        supply_url="http://supply:8000",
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


SUPPLY_PATHS = (
    "/api/v1/suppliers",
    "/api/v1/sourcing-offers",
    "/api/v1/purchase-orders",
    "/api/v1/purchase-returns",
    "/api/v1/warehouses",
    "/api/v1/inventory-balances",
    "/api/v1/inventory-ledger",
    "/api/v1/inventory-adjustments",
    "/api/v1/inventory-warnings",
    "/api/v1/inventory-reconciliations",
    "/api/v1/inventory-opening-imports",
    "/api/v1/stock-transfers",
    "/api/v1/stock-counts",
    "/api/v1/logistics-channels",
    "/api/v1/shipments",
)


def test_resolve_upstream_routes_supply_prefixes() -> None:
    s = _settings()
    for path in SUPPLY_PATHS:
        assert resolve_upstream(path, s) == "http://supply:8000", path
        assert resolve_upstream(path + "/abc", s) == "http://supply:8000", path
    # 前缀必须按路径段匹配，不误吞相似前缀
    assert resolve_upstream("/api/v1/suppliersx", s) == "http://identity:8000"


@pytest.mark.asyncio
async def test_proxy_forwards_supply_paths(client, valid_token, upstream) -> None:
    for path, host in (
        ("/api/v1/suppliers", "supply.test"),
        ("/api/v1/purchase-orders/po-1", "supply.test"),
        ("/api/v1/inventory-balances", "supply.test"),
        ("/api/v1/shipments", "supply.test"),
        ("/api/v1/suppliersx", "identity.test"),
    ):
        r = await client.get(path, headers={"Authorization": f"Bearer {valid_token}"})
        assert r.status_code == 200
        assert upstream.last_request.url.host == host, path
