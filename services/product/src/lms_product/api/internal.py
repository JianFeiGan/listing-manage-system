from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header
from lms_shared.auth import require_internal_token
from lms_shared.db import set_tenant
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from lms_product import service
from lms_product.models import Sku
from lms_product.schemas import ResolvedSku, SkuResolveRequest, SkuResolveResponse

router = APIRouter(tags=["internal"])


def _unique_in_order(values: list[str]) -> list[str]:
    """去重并保持首次出现顺序。"""
    seen: set[str] = set()
    result: list[str] = []
    for value in values:
        if value not in seen:
            seen.add(value)
            result.append(value)
    return result


@router.post(
    "/internal/skus/resolve",
    response_model=SkuResolveResponse,
    dependencies=[Depends(require_internal_token)],
)
async def resolve_skus(
    body: SkuResolveRequest,
    x_tenant_id: Annotated[UUID, Header()],
    session: Annotated[AsyncSession, Depends(service.get_session)],
) -> SkuResolveResponse:
    """内部接口：按租户解析 SKU code / id，供内部服务调用。"""
    await set_tenant(session, x_tenant_id)
    codes = body.codes or []
    ids = body.ids or []
    conditions = []
    if codes:
        conditions.append(Sku.code.in_(codes))
    if ids:
        conditions.append(Sku.id.in_(ids))
    rows = list(
        (
            await session.execute(
                select(Sku)
                .where(Sku.tenant_id == x_tenant_id, or_(*conditions))
                .order_by(Sku.code.asc(), Sku.id.asc())
            )
        )
        .scalars()
        .all()
    )
    found_codes = {row.code for row in rows}
    found_ids = {str(row.id) for row in rows}
    return SkuResolveResponse(
        items=[
            ResolvedSku(id=str(row.id), code=row.code, status=row.status) for row in rows
        ],
        missing_codes=[code for code in _unique_in_order(codes) if code not in found_codes],
        missing_ids=[
            item_id
            for item_id in _unique_in_order([str(item) for item in ids])
            if item_id not in found_ids
        ],
    )
