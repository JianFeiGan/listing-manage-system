from __future__ import annotations

from collections.abc import AsyncIterator

from fastapi import Request
from lms_shared.config import BaseServiceSettings
from lms_shared.db import create_engine, create_session_factory
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from starlette.datastructures import State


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
