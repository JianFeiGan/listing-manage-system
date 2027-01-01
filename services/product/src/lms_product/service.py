from __future__ import annotations

from collections.abc import AsyncIterator
from uuid import UUID

from fastapi import Request
from lms_shared.config import BaseServiceSettings
from lms_shared.db import create_engine, create_session_factory
from lms_shared.errors import NotFoundError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from starlette.datastructures import State

from lms_product.models import Attribute, Category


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


async def _ensure_category_exists(
    session: AsyncSession, *, tenant_id: UUID, category_id: UUID
) -> None:
    """类目不存在（含跨租户）时抛 404。"""
    exists = (
        await session.execute(
            select(Category.id).where(
                Category.tenant_id == tenant_id, Category.id == category_id
            )
        )
    ).scalar_one_or_none()
    if exists is None:
        raise NotFoundError("类目不存在")


async def create_category(
    session: AsyncSession, *, tenant_id: UUID, name: str, parent_id: UUID | None
) -> Category:
    """创建类目：根节点 path 即 name，子节点 path 为 父 path/name。"""
    path = name
    if parent_id is not None:
        parent = (
            await session.execute(
                select(Category).where(
                    Category.tenant_id == tenant_id, Category.id == parent_id
                )
            )
        ).scalar_one_or_none()
        if parent is None:
            raise NotFoundError("父类目不存在")
        path = f"{parent.path}/{name}"
    category = Category(tenant_id=tenant_id, name=name, parent_id=parent_id, path=path)
    session.add(category)
    await session.commit()
    return category


async def list_categories(session: AsyncSession, *, tenant_id: UUID) -> list[Category]:
    rows = (
        await session.execute(
            select(Category)
            .where(Category.tenant_id == tenant_id)
            .order_by(Category.path.asc(), Category.id.asc())
        )
    ).scalars().all()
    return list(rows)


async def create_attribute(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    category_id: UUID,
    name: str,
    attr_type: str,
    required: bool,
) -> Attribute:
    await _ensure_category_exists(session, tenant_id=tenant_id, category_id=category_id)
    attribute = Attribute(
        tenant_id=tenant_id,
        category_id=category_id,
        name=name,
        type=attr_type,
        required=required,
    )
    session.add(attribute)
    await session.commit()
    return attribute


async def list_attributes(
    session: AsyncSession, *, tenant_id: UUID, category_id: UUID
) -> list[Attribute]:
    await _ensure_category_exists(session, tenant_id=tenant_id, category_id=category_id)
    rows = (
        await session.execute(
            select(Attribute)
            .where(Attribute.tenant_id == tenant_id, Attribute.category_id == category_id)
            .order_by(Attribute.created_at.asc(), Attribute.id.asc())
        )
    ).scalars().all()
    return list(rows)
