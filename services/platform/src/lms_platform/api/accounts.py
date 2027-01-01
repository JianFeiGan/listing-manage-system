from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from lms_shared.auth import CurrentUser, require_permission
from lms_shared.db import set_tenant
from sqlalchemy.ext.asyncio import AsyncSession

from lms_platform import service
from lms_platform.schemas import (
    CredentialCreate,
    CredentialResponse,
    PlatformAccountCreate,
    PlatformAccountListResponse,
    PlatformAccountResponse,
    PlatformAccountUpdate,
    ShopCreate,
    ShopListResponse,
    ShopResponse,
    ShopUpdate,
)

router = APIRouter(prefix="/api/v1", tags=["accounts"])


@router.post(
    "/platform-accounts", response_model=PlatformAccountResponse, status_code=201
)
async def create_platform_account(
    body: PlatformAccountCreate,
    session: Annotated[AsyncSession, Depends(service.get_session)],
    current: Annotated[CurrentUser, Depends(require_permission("platform:write"))],
) -> PlatformAccountResponse:
    await set_tenant(session, current.tenant_id)
    account = await service.create_platform_account(
        session,
        tenant_id=current.tenant_id,
        platform=body.platform,
        name=body.name,
    )
    return PlatformAccountResponse.model_validate(account)


@router.get("/platform-accounts", response_model=PlatformAccountListResponse)
async def list_platform_accounts(
    session: Annotated[AsyncSession, Depends(service.get_session)],
    current: Annotated[CurrentUser, Depends(require_permission("platform:read"))],
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 20,
) -> PlatformAccountListResponse:
    await set_tenant(session, current.tenant_id)
    rows, total = await service.list_platform_accounts(
        session, tenant_id=current.tenant_id, page=page, page_size=page_size
    )
    return PlatformAccountListResponse(
        items=[PlatformAccountResponse.model_validate(row) for row in rows],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.get("/platform-accounts/{account_id}", response_model=PlatformAccountResponse)
async def get_platform_account(
    account_id: UUID,
    session: Annotated[AsyncSession, Depends(service.get_session)],
    current: Annotated[CurrentUser, Depends(require_permission("platform:read"))],
) -> PlatformAccountResponse:
    await set_tenant(session, current.tenant_id)
    account = await service.get_platform_account(
        session, tenant_id=current.tenant_id, account_id=account_id
    )
    return PlatformAccountResponse.model_validate(account)


@router.patch("/platform-accounts/{account_id}", response_model=PlatformAccountResponse)
async def update_platform_account(
    account_id: UUID,
    body: PlatformAccountUpdate,
    session: Annotated[AsyncSession, Depends(service.get_session)],
    current: Annotated[CurrentUser, Depends(require_permission("platform:write"))],
) -> PlatformAccountResponse:
    await set_tenant(session, current.tenant_id)
    account = await service.update_platform_account(
        session,
        tenant_id=current.tenant_id,
        account_id=account_id,
        changes=body.model_dump(exclude_unset=True),
    )
    return PlatformAccountResponse.model_validate(account)


@router.post("/shops", response_model=ShopResponse, status_code=201)
async def create_shop(
    body: ShopCreate,
    session: Annotated[AsyncSession, Depends(service.get_session)],
    current: Annotated[CurrentUser, Depends(require_permission("platform:write"))],
) -> ShopResponse:
    await set_tenant(session, current.tenant_id)
    shop = await service.create_shop(
        session,
        tenant_id=current.tenant_id,
        platform_account_id=body.platform_account_id,
        external_id=body.external_id,
        name=body.name,
        country=body.country,
        marketplace=body.marketplace,
    )
    return ShopResponse.model_validate(shop)


@router.get("/shops", response_model=ShopListResponse)
async def list_shops(
    session: Annotated[AsyncSession, Depends(service.get_session)],
    current: Annotated[CurrentUser, Depends(require_permission("platform:read"))],
    platform_account_id: Annotated[UUID | None, Query()] = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 20,
) -> ShopListResponse:
    await set_tenant(session, current.tenant_id)
    rows, total = await service.list_shops(
        session,
        tenant_id=current.tenant_id,
        platform_account_id=platform_account_id,
        page=page,
        page_size=page_size,
    )
    return ShopListResponse(
        items=[ShopResponse.model_validate(row) for row in rows],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.get("/shops/{shop_id}", response_model=ShopResponse)
async def get_shop(
    shop_id: UUID,
    session: Annotated[AsyncSession, Depends(service.get_session)],
    current: Annotated[CurrentUser, Depends(require_permission("platform:read"))],
) -> ShopResponse:
    await set_tenant(session, current.tenant_id)
    shop = await service.get_shop(session, tenant_id=current.tenant_id, shop_id=shop_id)
    return ShopResponse.model_validate(shop)


@router.patch("/shops/{shop_id}", response_model=ShopResponse)
async def update_shop(
    shop_id: UUID,
    body: ShopUpdate,
    session: Annotated[AsyncSession, Depends(service.get_session)],
    current: Annotated[CurrentUser, Depends(require_permission("platform:write"))],
) -> ShopResponse:
    await set_tenant(session, current.tenant_id)
    shop = await service.update_shop(
        session,
        tenant_id=current.tenant_id,
        shop_id=shop_id,
        changes=body.model_dump(exclude_unset=True),
    )
    return ShopResponse.model_validate(shop)


@router.post(
    "/platform-credentials", response_model=CredentialResponse, status_code=201
)
async def create_credential(
    body: CredentialCreate,
    session: Annotated[AsyncSession, Depends(service.get_session)],
    current: Annotated[CurrentUser, Depends(require_permission("platform:write"))],
) -> CredentialResponse:
    await set_tenant(session, current.tenant_id)
    credential = await service.create_credential(
        session,
        tenant_id=current.tenant_id,
        platform=body.platform,
        client_id=body.client_id,
        client_secret=body.client_secret,
    )
    return CredentialResponse.model_validate(credential)


@router.get("/platform-credentials", response_model=list[CredentialResponse])
async def list_credentials(
    session: Annotated[AsyncSession, Depends(service.get_session)],
    current: Annotated[CurrentUser, Depends(require_permission("platform:read"))],
) -> list[CredentialResponse]:
    await set_tenant(session, current.tenant_id)
    rows = await service.list_credentials(session, tenant_id=current.tenant_id)
    return [CredentialResponse.model_validate(row) for row in rows]
