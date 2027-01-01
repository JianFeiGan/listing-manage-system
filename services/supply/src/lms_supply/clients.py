from __future__ import annotations

from typing import Any
from uuid import UUID

import httpx
from lms_shared.errors import NotFoundError

from lms_supply.errors import SupplyUpstreamError
from lms_supply.settings import SupplySettings


async def _post_resolve(body: dict[str, Any], *, tenant_id: UUID) -> dict[str, Any]:
    """调用 product 内部 SKU 解析接口；网络异常与全部非 2xx 统一归一为 502。"""
    settings = SupplySettings()  # type: ignore[call-arg]
    url = f"{settings.product_url.rstrip('/')}/internal/skus/resolve"
    headers = {
        "X-Internal-Token": settings.internal_api_token or "",
        "X-Tenant-Id": str(tenant_id),
    }
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.post(url, json=body, headers=headers)
    except httpx.HTTPError as exc:
        raise SupplyUpstreamError("商品服务不可用") from exc
    if resp.status_code >= 500:
        raise SupplyUpstreamError("商品服务不可用")
    if not resp.is_success:
        raise SupplyUpstreamError(f"商品服务内部接口返回 {resp.status_code}")
    data: dict[str, Any] = resp.json()
    return data


async def resolve_skus_batch(
    codes: list[str], *, tenant_id: UUID
) -> tuple[dict[str, UUID], list[str]]:
    """批量按 code 解析 SKU；缺失项不抛错，供期初导入逐行容错使用。"""
    data = await _post_resolve({"codes": codes}, tenant_id=tenant_id)
    found = {item["code"]: UUID(item["id"]) for item in data["items"]}
    return found, list(data.get("missing_codes", []))


async def resolve_skus(codes: list[str], *, tenant_id: UUID) -> dict[str, UUID]:
    """按 code 解析 SKU；任一 code 不存在即抛 404。"""
    found, missing = await resolve_skus_batch(codes, tenant_id=tenant_id)
    if missing:
        raise NotFoundError(f"SKU 不存在: {', '.join(missing)}")
    return found


async def ensure_sku_ids_exist(sku_ids: list[UUID], *, tenant_id: UUID) -> None:
    """校验 SKU id 均存在且属于本租户；存在缺失即抛 404。"""
    if not sku_ids:
        return
    data = await _post_resolve({"ids": [str(i) for i in sku_ids]}, tenant_id=tenant_id)
    missing = list(data.get("missing_ids", []))
    if missing:
        raise NotFoundError(f"SKU 不存在: {', '.join(missing)}")
