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


def resolve_upstream(path: str, settings: GatewaySettings) -> str:
    """按路径段前缀匹配上游服务，未命中时回退到 identity。"""
    if any(path == prefix or path.startswith(prefix + "/") for prefix in PRODUCT_PREFIXES):
        return settings.product_url
    if any(path == prefix or path.startswith(prefix + "/") for prefix in PLATFORM_PREFIXES):
        return settings.platform_url
    return settings.identity_url
