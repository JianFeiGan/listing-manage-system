from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import jwt
import pytest
from httpx import AsyncClient
from lms_identity import security
from lms_shared.config import BaseServiceSettings
from lms_shared.errors import UnauthenticatedError
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker


@pytest.mark.asyncio
async def test_login_me_refresh_flow(
    client: AsyncClient, provisioned_tenant: dict[str, Any]
) -> None:
    r = await client.post("/api/v1/auth/login", json={
        "email": "boss@acme.test", "password": "secret123",
        "tenant_slug": "acme"})
    assert r.status_code == 200
    access = r.json()["access_token"]
    me = await client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {access}"})
    assert me.status_code == 200
    assert me.json()["email"] == "boss@acme.test"
    assert "tenant_admin" in me.json()["roles"]
    assert {"product:read", "product:write", "platform:read", "platform:write",
            "supply:read", "supply:write", "supply:approve"} <= set(me.json()["permissions"])
    assert {"supply:read", "supply:write", "supply:approve"} <= set(
        security.decode_token(access).permissions
    )
    rr = await client.post("/api/v1/auth/refresh",
                           json={"refresh_token": r.json()["refresh_token"]})
    assert rr.status_code == 200


@pytest.mark.asyncio
async def test_wrong_password_returns_401(
    client: AsyncClient, provisioned_tenant: dict[str, Any]
) -> None:
    r = await client.post("/api/v1/auth/login", json={
        "email": "boss@acme.test", "password": "wrong", "tenant_slug": "acme"})
    assert r.status_code == 401


def _sign(payload: dict[str, Any]) -> str:
    settings = BaseServiceSettings()  # type: ignore[call-arg]
    now = datetime.now(UTC)
    return jwt.encode(
        {**payload, "iat": now, "exp": now + timedelta(minutes=5)},
        settings.jwt_secret,
        algorithm=settings.jwt_algorithm,
    )


@pytest.mark.asyncio
async def test_parse_bearer_token_rejects_missing_header(migrated_db: str) -> None:
    with pytest.raises(UnauthenticatedError):
        security.parse_bearer_token(None)
    with pytest.raises(UnauthenticatedError):
        security.parse_bearer_token("Bearer   ")


@pytest.mark.asyncio
async def test_decode_token_rejects_invalid_token(migrated_db: str) -> None:
    with pytest.raises(UnauthenticatedError):
        security.decode_token("not-a-jwt")


@pytest.mark.asyncio
async def test_decode_token_rejects_malformed_claims(migrated_db: str) -> None:
    bad_payloads: list[dict[str, Any]] = [
        {"sub": str(uuid4()), "type": "unknown"},
        {"type": "access"},
        {"sub": "not-a-uuid", "type": "access"},
        {"sub": str(uuid4()), "type": "access", "tenant_id": "not-a-uuid"},
    ]
    for payload in bad_payloads:
        with pytest.raises(UnauthenticatedError):
            security.decode_token(_sign(payload))


@pytest.mark.asyncio
async def test_cli_creates_platform_admin(
    migrated_db: str, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    from lms_identity import cli

    admin_id = await cli.create_platform_admin(
        email="ops@lms.test",
        password="secret123",
        name="Ops",
    )
    async with session_factory() as s:
        row = (
            await s.execute(
                text(
                    'SELECT email, name FROM identity."platform_admin" '
                    "WHERE id = :id"
                ),
                {"id": UUID(admin_id)},
            )
        ).one()
    assert row.email == "ops@lms.test"
    assert row.name == "Ops"


@pytest.mark.asyncio
async def test_get_current_user_enriches_request_context(migrated_db: str) -> None:
    from lms_identity.deps import get_current_user
    from lms_shared.context import RequestContext, get_context, reset_context, set_context

    user_id, tenant_id = uuid4(), uuid4()
    token = security.create_access_token(
        user_id=user_id, tenant_id=tenant_id, permissions=["audit:read"]
    )
    ctx_token = set_context(RequestContext(request_id="r1", trace_id="t1"))
    try:
        current = get_current_user(authorization=f"Bearer {token}")
        ctx = get_context()
        assert ctx is not None
        assert ctx.tenant_id == tenant_id
        assert ctx.user_id == user_id
        assert ctx.request_id == "r1"
        assert ctx.trace_id == "t1"
        assert current.user_id == user_id
        assert current.tenant_id == tenant_id
    finally:
        reset_context(ctx_token)
    assert get_context() is None
