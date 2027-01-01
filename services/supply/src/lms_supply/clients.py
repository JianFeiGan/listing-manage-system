from __future__ import annotations

from typing import Any
from uuid import UUID

import httpx
from lms_shared.errors import NotFoundError

from lms_supply.errors import SupplyUpstreamError
from lms_supply.settings import SupplySettings

# product 内部解析接口单次最多 500 个 SKU（SkuResolveRequest 校验上限）
_RESOLVE_BATCH_SIZE = 500


def _chunk[T](items: list[T]) -> list[list[T]]:
    """按单次上限 500 分片；空列表返回一个空批次，保持既有的单次空请求行为。"""
    if not items:
        return [[]]
    return [
        items[start : start + _RESOLVE_BATCH_SIZE]
        for start in range(0, len(items), _RESOLVE_BATCH_SIZE)
    ]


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
    """批量按 code 解析 SKU；缺失项不抛错，供期初导入逐行容错使用。

    超过 500 条时按批串行调用 product 内部接口并合并结果；任一子批次失败整单报错。
    """
    found: dict[str, UUID] = {}
    missing: list[str] = []
    for batch in _chunk(codes):
        data = await _post_resolve({"codes": batch}, tenant_id=tenant_id)
        found.update({item["code"]: UUID(item["id"]) for item in data["items"]})
        missing.extend(data.get("missing_codes", []))
    return found, missing


async def resolve_skus(codes: list[str], *, tenant_id: UUID) -> dict[str, UUID]:
    """按 code 解析 SKU；任一 code 不存在即抛 404。"""
    found, missing = await resolve_skus_batch(codes, tenant_id=tenant_id)
    if missing:
        raise NotFoundError(f"SKU 不存在: {', '.join(missing)}")
    return found


async def ensure_sku_ids_exist(sku_ids: list[UUID], *, tenant_id: UUID) -> None:
    """校验 SKU id 均存在且属于本租户；存在缺失即抛 404。

    超过 500 条时按批串行调用 product 内部接口并合并缺失集合。
    """
    if not sku_ids:
        return
    missing: list[str] = []
    for batch in _chunk(sku_ids):
        data = await _post_resolve(
            {"ids": [str(sku_id) for sku_id in batch]}, tenant_id=tenant_id
        )
        missing.extend(data.get("missing_ids", []))
    if missing:
        raise NotFoundError(f"SKU 不存在: {', '.join(missing)}")
