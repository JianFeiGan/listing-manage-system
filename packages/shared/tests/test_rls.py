from collections.abc import Iterator
from uuid import uuid4

import pytest
from lms_shared.db import create_engine, create_session_factory, set_tenant
from sqlalchemy import text
from testcontainers.postgres import PostgresContainer


@pytest.fixture(scope="module")
def pg_url() -> Iterator[str]:
    with PostgresContainer("postgres:16-alpine") as pg:
        yield pg.get_connection_url().replace("postgresql+psycopg2", "postgresql+asyncpg")


@pytest.mark.asyncio
async def test_rls_filters_other_tenant_rows(pg_url: str) -> None:
    tenant_a, tenant_b = uuid4(), uuid4()
    engine = create_engine(pg_url)
    async with engine.begin() as conn:
        await conn.execute(text("CREATE SCHEMA demo"))
        await conn.execute(
            text(
                "CREATE TABLE demo.item ("
                "id uuid PRIMARY KEY, tenant_id uuid NOT NULL, name text NOT NULL)"
            )
        )
        await conn.execute(text("ALTER TABLE demo.item ENABLE ROW LEVEL SECURITY"))
        await conn.execute(text(
            "CREATE POLICY tenant_isolation ON demo.item "
            "USING (tenant_id = current_setting('app.tenant_id')::uuid)"
        ))
        await conn.execute(
            text(
                "INSERT INTO demo.item VALUES "
                "(gen_random_uuid(), :a, 'a'), (gen_random_uuid(), :b, 'b')"
            ),
            {"a": str(tenant_a), "b": str(tenant_b)},
        )
        await conn.execute(text("CREATE ROLE app_user NOLOGIN"))
        await conn.execute(text("GRANT USAGE ON SCHEMA demo TO app_user"))
        await conn.execute(text("GRANT SELECT ON demo.item TO app_user"))

    factory = create_session_factory(engine)
    async with factory() as session:
        await set_tenant(session, tenant_a)
        await session.execute(text("SET ROLE app_user"))
        rows = (await session.execute(text("SELECT name FROM demo.item"))).scalars().all()
        assert rows == ["a"]
    await engine.dispose()
