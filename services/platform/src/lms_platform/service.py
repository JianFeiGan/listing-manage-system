from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any
from uuid import UUID

from fastapi import Request
from lms_shared.config import BaseServiceSettings
from lms_shared.db import create_engine, create_session_factory
from lms_shared.errors import ConflictError, NotFoundError
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from starlette.datastructures import State

from lms_platform.crypto import get_cipher
from lms_platform.models import Authorization, Credential, PlatformAccount, Shop


def _session_factory_for(state: State) -> async_sessionmaker[AsyncSession]:
    factory: async_sessionmaker[AsyncSession] | None = getattr(state, "session_factory", None)
    if factory is None:
        settings = BaseServiceSettings()  # type: ignore[call-arg]
        engine = create_engine(settings.database_url)
        state.engine = engine
        factory = create_session_factory(engine)
        state.session_factory = factory
    return factory


async def get_session(request: Request) -> AsyncIterator[AsyncSession]:
    factory = _session_factory_for(request.app.state)
    async with factory() as session:
        yield session


async def create_platform_account(
    session: AsyncSession, *, tenant_id: UUID, platform: str, name: str
) -> PlatformAccount:
    account = PlatformAccount(tenant_id=tenant_id, platform=platform, name=name)
    session.add(account)
    await session.commit()
    return account


async def list_platform_accounts(
    session: AsyncSession, *, tenant_id: UUID, page: int, page_size: int
) -> tuple[list[PlatformAccount], int]:
    conditions = [PlatformAccount.tenant_id == tenant_id]
    total = (
        await session.execute(
            select(func.count()).select_from(PlatformAccount).where(*conditions)
        )
    ).scalar_one()
    rows = list(
        (
            await session.execute(
                select(PlatformAccount)
                .where(*conditions)
                .order_by(PlatformAccount.created_at.desc(), PlatformAccount.id.desc())
                .limit(page_size)
                .offset((page - 1) * page_size)
            )
        )
        .scalars()
        .all()
    )
    return rows, int(total)


async def get_platform_account(
    session: AsyncSession, *, tenant_id: UUID, account_id: UUID
) -> PlatformAccount:
    account = (
        await session.execute(
            select(PlatformAccount).where(
                PlatformAccount.tenant_id == tenant_id, PlatformAccount.id == account_id
            )
        )
    ).scalar_one_or_none()
    if account is None:
        raise NotFoundError("平台账号不存在")
    return account


async def update_platform_account(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    account_id: UUID,
    changes: dict[str, Any],
) -> PlatformAccount:
    account = await get_platform_account(
        session, tenant_id=tenant_id, account_id=account_id
    )
    for field, value in changes.items():
        if value is not None:
            setattr(account, field, value)
    await session.commit()
    return account


async def create_shop(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    platform_account_id: UUID,
    external_id: str,
    name: str,
    country: str | None,
    marketplace: str | None,
) -> Shop:
    await get_platform_account(
        session, tenant_id=tenant_id, account_id=platform_account_id
    )
    shop = Shop(
        tenant_id=tenant_id,
        platform_account_id=platform_account_id,
        external_id=external_id,
        name=name,
        country=country,
        marketplace=marketplace,
    )
    session.add(shop)
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise ConflictError("店铺 external_id 已存在") from exc
    return shop


async def list_shops(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    platform_account_id: UUID | None,
    page: int,
    page_size: int,
) -> tuple[list[Shop], int]:
    conditions = [Shop.tenant_id == tenant_id]
    if platform_account_id is not None:
        conditions.append(Shop.platform_account_id == platform_account_id)
    total = (
        await session.execute(select(func.count()).select_from(Shop).where(*conditions))
    ).scalar_one()
    rows = list(
        (
            await session.execute(
                select(Shop)
                .where(*conditions)
                .order_by(Shop.created_at.desc(), Shop.id.desc())
                .limit(page_size)
                .offset((page - 1) * page_size)
            )
        )
        .scalars()
        .all()
    )
    return rows, int(total)


async def get_shop(
    session: AsyncSession, *, tenant_id: UUID, shop_id: UUID
) -> Shop:
    shop = (
        await session.execute(
            select(Shop).where(Shop.tenant_id == tenant_id, Shop.id == shop_id)
        )
    ).scalar_one_or_none()
    if shop is None:
        raise NotFoundError("店铺不存在")
    return shop


async def update_shop(
    session: AsyncSession, *, tenant_id: UUID, shop_id: UUID, changes: dict[str, Any]
) -> Shop:
    shop = await get_shop(session, tenant_id=tenant_id, shop_id=shop_id)
    for field, value in changes.items():
        # name/status 为 NOT NULL 列，显式 null 时忽略；country/marketplace 允许清空
        if value is None and field in ("name", "status"):
            continue
        setattr(shop, field, value)
    await session.commit()
    return shop


async def create_credential(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    platform: str,
    client_id: str,
    client_secret: str,
) -> Credential:
    cipher = get_cipher()
    credential = Credential(
        tenant_id=tenant_id,
        platform=platform,
        client_id_enc=cipher.encrypt(client_id),
        client_secret_enc=cipher.encrypt(client_secret),
    )
    session.add(credential)
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise ConflictError("该平台凭据已存在") from exc
    return credential


async def list_credentials(
    session: AsyncSession, *, tenant_id: UUID
) -> list[Credential]:
    rows = (
        await session.execute(
            select(Credential)
            .where(Credential.tenant_id == tenant_id)
            .order_by(Credential.created_at.asc(), Credential.id.asc())
        )
    ).scalars()
    return list(rows.all())


async def get_credential_by_platform(
    session: AsyncSession, *, tenant_id: UUID, platform: str
) -> Credential | None:
    return (
        await session.execute(
            select(Credential).where(
                Credential.tenant_id == tenant_id,
                Credential.platform == platform,
            )
        )
    ).scalar_one_or_none()


async def get_authorization(
    session: AsyncSession, *, tenant_id: UUID, shop_id: UUID
) -> Authorization | None:
    return (
        await session.execute(
            select(Authorization).where(
                Authorization.tenant_id == tenant_id,
                Authorization.shop_id == shop_id,
            )
        )
    ).scalar_one_or_none()
