import asyncio
from collections.abc import Iterator
from uuid import uuid4

import pytest
from lms_shared.db import (
    assert_rls_role,
    create_engine,
    create_session_factory,
    set_tenant,
)
from sqlalchemy import text
from sqlalchemy.engine import make_url
from testcontainers.community.postgres import PostgresContainer

TENANT_A, TENANT_B = uuid4(), uuid4()
APP_LOGIN = "app_login"
APP_PASSWORD = "app_login_pw"
APP_MEMBER = "app_member"
APP_MEMBER_PASSWORD = "app_member_pw"


async def _prepare_schema(pg_url: str) -> None:
    engine = create_engine(pg_url, enforce_rls_role=False)
    async with engine.begin() as conn:
        await conn.execute(text("CREATE SCHEMA demo"))
        await conn.execute(
            text(
                "CREATE TABLE demo.item ("
                "id uuid PRIMARY KEY, tenant_id uuid NOT NULL, name text NOT NULL)"
            )
        )
        await conn.execute(text("ALTER TABLE demo.item ENABLE ROW LEVEL SECURITY"))
        await conn.execute(text("ALTER TABLE demo.item FORCE ROW LEVEL SECURITY"))
        await conn.execute(text(
            "CREATE POLICY tenant_isolation ON demo.item "
            "USING (tenant_id = current_setting('app.tenant_id')::uuid)"
        ))
        await conn.execute(
            text(
                "INSERT INTO demo.item VALUES "
                "(gen_random_uuid(), :a, 'a'), (gen_random_uuid(), :b, 'b')"
            ),
            {"a": str(TENANT_A), "b": str(TENANT_B)},
        )
        await conn.execute(
            text("CREATE ROLE app_login LOGIN PASSWORD 'app_login_pw'")
        )
        await conn.execute(text("GRANT USAGE ON SCHEMA demo TO app_login"))
        await conn.execute(text("GRANT SELECT ON demo.item TO app_login"))
        await conn.execute(
            text("CREATE ROLE app_member LOGIN PASSWORD 'app_member_pw'")
        )
        grant_sql = (
            await conn.execute(
                text("SELECT format('GRANT %I TO app_member', current_user)")
            )
        ).scalar_one()
        await conn.execute(text(grant_sql))
    await engine.dispose()


@pytest.fixture(scope="module")
def pg_url() -> Iterator[str]:
    with PostgresContainer("postgres:16-alpine") as pg:
        url = pg.get_connection_url().replace("postgresql+psycopg2", "postgresql+asyncpg")
        asyncio.run(_prepare_schema(url))
        yield url


def _role_url(pg_url: str, username: str, password: str) -> str:
    return make_url(pg_url).set(
        username=username, password=password
    ).render_as_string(hide_password=False)


def _login_url(pg_url: str) -> str:
    return _role_url(pg_url, APP_LOGIN, APP_PASSWORD)


@pytest.mark.asyncio
async def test_rls_filters_other_tenant_rows(pg_url: str) -> None:
    engine = create_engine(_login_url(pg_url))
    factory = create_session_factory(engine)
    async with factory() as session:
        await set_tenant(session, TENANT_A)
        rows = (await session.execute(text("SELECT name FROM demo.item"))).scalars().all()
        assert rows == ["a"]
        await set_tenant(session, TENANT_B)
        rows = (await session.execute(text("SELECT name FROM demo.item"))).scalars().all()
        assert rows == ["b"]
    await engine.dispose()


@pytest.mark.asyncio
async def test_assert_rls_role_rejects_superuser(pg_url: str) -> None:
    engine = create_engine(pg_url, enforce_rls_role=False)
    factory = create_session_factory(engine)
    superuser = make_url(pg_url).username
    async with factory() as session:
        with pytest.raises(RuntimeError, match=superuser):
            await assert_rls_role(session)
    await engine.dispose()


@pytest.mark.asyncio
async def test_connect_rejects_superuser_role(pg_url: str) -> None:
    superuser = make_url(pg_url).username
    engine = create_engine(pg_url)
    with pytest.raises(RuntimeError, match=superuser):
        async with engine.connect():
            pass
    await engine.dispose()


@pytest.mark.asyncio
async def test_connect_rejects_role_member_of_superuser(pg_url: str) -> None:
    superuser = make_url(pg_url).username
    engine = create_engine(_role_url(pg_url, APP_MEMBER, APP_MEMBER_PASSWORD))
    with pytest.raises(RuntimeError, match=superuser):
        async with engine.connect():
            pass
    await engine.dispose()


@pytest.mark.asyncio
async def test_assert_rls_role_allows_limited_role(pg_url: str) -> None:
    engine = create_engine(_login_url(pg_url))
    factory = create_session_factory(engine)
    async with factory() as session:
        await assert_rls_role(session)  # 不抛异常即通过
    await engine.dispose()
