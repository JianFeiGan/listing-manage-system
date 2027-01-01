from lms_gateway.settings import GatewaySettings

PRODUCT_PREFIXES = (
    "/api/v1/development-projects",
    "/api/v1/development-tasks",
    "/api/v1/samples",
    "/api/v1/spus",
    "/api/v1/skus",
    "/api/v1/categories",
    "/api/v1/channel-mappings",
)
PLATFORM_PREFIXES = (
    "/api/v1/platform-accounts",
    "/api/v1/platform-credentials",
    "/api/v1/shops",
)
SUPPLY_PREFIXES = (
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


def resolve_upstream(path: str, settings: GatewaySettings) -> str:
    """按路径段前缀匹配上游服务，未命中时回退到 identity。"""
    if any(path == prefix or path.startswith(prefix + "/") for prefix in PRODUCT_PREFIXES):
        return settings.product_url
    if any(path == prefix or path.startswith(prefix + "/") for prefix in PLATFORM_PREFIXES):
        return settings.platform_url
    if any(path == prefix or path.startswith(prefix + "/") for prefix in SUPPLY_PREFIXES):
        return settings.supply_url
    return settings.identity_url
