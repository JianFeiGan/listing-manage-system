import os
from typing import Any
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from lms_identity.deps import CurrentUser, require_permission
from lms_shared.db import create_engine, create_session_factory, set_tenant
from lms_shared.errors import PermissionDeniedError
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

ACME_PASSWORD = "secret123"

ROLE_BODY: dict[str, Any] = {
    "code": "viewer",
    "name": "Viewer",
    "permissions": ["audit:read"],
}


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def _login(client: AsyncClient, *, email: str, password: str, tenant_slug: str) -> str:
    r = await client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": password, "tenant_slug": tenant_slug},
    )
    assert r.status_code == 200, r.text
    return str(r.json()["access_token"])


async def _provision_globex(client: AsyncClient, platform_token: str) -> str:
    r = await client.post(
        "/api/v1/platform/tenants",
        headers=_auth(platform_token),
        json={
            "tenant_name": "Globex",
            "tenant_slug": "globex",
            "admin_email": "boss@globex.test",
            "admin_password": ACME_PASSWORD,
            "admin_name": "Globex Boss",
        },
    )
    assert r.status_code == 201, r.text
    return str(r.json()["tenant_id"])


def test_require_permission_checks_token_claims_only() -> None:
    user = CurrentUser(user_id=uuid4(), tenant_id=uuid4(), permissions=("audit:read",))
    assert require_permission("audit:read")(user) is user
    with pytest.raises(PermissionDeniedError):
        require_permission("role:manage")(user)


@pytest.mark.asyncio
async def test_member_without_permission_gets_403(
    client: AsyncClient, admin_token: str, member_token: str
) -> None:
    r = await client.post(
        "/api/v1/roles",
        headers=_auth(member_token),
        json={"code": "viewer", "name": "Viewer", "permissions": ["audit:read"]},
    )
    assert r.status_code == 403


@pytest.mark.asyncio
async def test_audit_logs_are_tenant_scoped(
    client: AsyncClient, admin_token: str
) -> None:
    r = await client.get("/api/v1/audit-logs", headers=_auth(admin_token))
    assert r.status_code == 200
    items = r.json()["items"]
    assert items
    assert all(item["tenant_id"] for item in items)


@pytest.mark.asyncio
async def test_audit_logs_require_authentication(client: AsyncClient) -> None:
    r = await client.get("/api/v1/audit-logs")
    assert r.status_code == 401
    r = await client.get("/api/v1/audit-logs", headers=_auth("not-a-jwt"))
    assert r.status_code == 401


@pytest.mark.asyncio
async def test_refresh_token_cannot_call_business_api(
    client: AsyncClient, provisioned_tenant: dict[str, Any]
) -> None:
    r = await client.post(
        "/api/v1/auth/login",
        json={
            "email": "boss@acme.test",
            "password": ACME_PASSWORD,
            "tenant_slug": "acme",
        },
    )
    refresh = r.json()["refresh_token"]
    denied = await client.get("/api/v1/audit-logs", headers=_auth(str(refresh)))
    assert denied.status_code == 401


@pytest.mark.asyncio
async def test_role_member_flow_is_audited(
    client: AsyncClient, admin_token: str
) -> None:
    created_role = await client.post(
        "/api/v1/roles", headers=_auth(admin_token), json=ROLE_BODY
    )
    assert created_role.status_code == 201, created_role.text
    role = created_role.json()
    UUID(role["id"])
    assert role["code"] == "viewer"
    assert role["name"] == "Viewer"
    assert role["permissions"] == ["audit:read"]

    created_member = await client.post(
        "/api/v1/members",
        headers=_auth(admin_token),
        json={"email": "new@acme.test", "name": "New", "password": ACME_PASSWORD},
    )
    assert created_member.status_code == 201, created_member.text
    member = created_member.json()
    assert member["email"] == "new@acme.test"
    assert member["name"] == "New"

    updated = await client.put(
        f"/api/v1/members/{member['user_id']}/roles",
        headers=_auth(admin_token),
        json={"role_codes": ["viewer"]},
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["role_codes"] == ["viewer"]

    logs = await client.get("/api/v1/audit-logs", headers=_auth(admin_token))
    assert logs.status_code == 200
    actions = {item["action"] for item in logs.json()["items"]}
    assert {"role.created", "member.created", "member.roles_updated", "auth.login"} <= actions


@pytest.mark.asyncio
async def test_member_can_use_granted_permission(
    client: AsyncClient, admin_token: str, member_token: str
) -> None:
    denied = await client.get("/api/v1/audit-logs", headers=_auth(member_token))
    assert denied.status_code == 403
    me = await client.get("/api/v1/auth/me", headers=_auth(member_token))
    assert me.status_code == 200
    user_id = me.json()["user_id"]

    for code, permission in (("auditor", "audit:read"), ("viewer", "role:manage")):
        r = await client.post(
            "/api/v1/roles",
            headers=_auth(admin_token),
            json={"code": code, "name": code, "permissions": [permission]},
        )
        assert r.status_code == 201, r.text
    grant = await client.put(
        f"/api/v1/members/{user_id}/roles",
        headers=_auth(admin_token),
        json={"role_codes": ["auditor"]},
    )
    assert grant.status_code == 200, grant.text

    access = await _login(
        client, email="staff@acme.test", password=ACME_PASSWORD, tenant_slug="acme"
    )
    allowed = await client.get("/api/v1/audit-logs", headers=_auth(access))
    assert allowed.status_code == 200
    # 只有 audit:read，没有 role:manage
    still_denied = await client.post("/api/v1/roles", headers=_auth(access), json={
        "code": "other", "name": "Other", "permissions": []})
    assert still_denied.status_code == 403


@pytest.mark.asyncio
async def test_duplicate_role_code_returns_409(client: AsyncClient, admin_token: str) -> None:
    r = await client.post("/api/v1/roles", headers=_auth(admin_token), json=ROLE_BODY)
    assert r.status_code == 201
    dup = await client.post("/api/v1/roles", headers=_auth(admin_token), json=ROLE_BODY)
    assert dup.status_code == 409


@pytest.mark.asyncio
async def test_role_with_unknown_permission_returns_404(
    client: AsyncClient, admin_token: str
) -> None:
    r = await client.post(
        "/api/v1/roles",
        headers=_auth(admin_token),
        json={"code": "bad", "name": "Bad", "permissions": ["no:such"]},
    )
    assert r.status_code == 404


@pytest.mark.asyncio
async def test_create_member_twice_returns_409(client: AsyncClient, admin_token: str) -> None:
    body = {"email": "dup@acme.test", "name": "Dup", "password": ACME_PASSWORD}
    r = await client.post("/api/v1/members", headers=_auth(admin_token), json=body)
    assert r.status_code == 201
    dup = await client.post("/api/v1/members", headers=_auth(admin_token), json=body)
    assert dup.status_code == 409


@pytest.mark.asyncio
async def test_create_member_rejects_existing_email_across_tenants(
    client: AsyncClient, admin_token: str, platform_token: str
) -> None:
    """他租户已存在的邮箱不可被静默复用/挂接（防跨租户账号预劫持），返回 409 且不回显用户信息。"""
    await _provision_globex(client, platform_token)
    globex_token = await _login(
        client, email="boss@globex.test", password=ACME_PASSWORD, tenant_slug="globex"
    )
    conflict = await client.post(
        "/api/v1/members",
        headers=_auth(globex_token),
        json={
            "email": "boss@acme.test",
            "name": "Ignored",
            "password": "other-password",
        },
    )
    assert conflict.status_code == 409
    assert conflict.json()["code"] == "CONFLICT"
    # 未被挂接到 globex 租户
    denied = await client.post(
        "/api/v1/auth/login",
        json={
            "email": "boss@acme.test",
            "password": ACME_PASSWORD,
            "tenant_slug": "globex",
        },
    )
    assert denied.status_code == 401


@pytest.mark.asyncio
async def test_role_create_cannot_grant_permissions_beyond_actor(
    client: AsyncClient, admin_token: str, member_token: str
) -> None:
    """仅有 role:manage 的成员不能创建包含越权权限的角色。"""
    await client.post(
        "/api/v1/roles",
        headers=_auth(admin_token),
        json={"code": "role_manager", "name": "Role Manager", "permissions": ["role:manage"]},
    )
    me = await client.get("/api/v1/auth/me", headers=_auth(member_token))
    grant = await client.put(
        f"/api/v1/members/{me.json()['user_id']}/roles",
        headers=_auth(admin_token),
        json={"role_codes": ["role_manager"]},
    )
    assert grant.status_code == 200, grant.text
    actor_token = await _login(
        client, email="staff@acme.test", password=ACME_PASSWORD, tenant_slug="acme"
    )
    escalated = await client.post(
        "/api/v1/roles",
        headers=_auth(actor_token),
        json={"code": "sneaky", "name": "Sneaky", "permissions": ["role:manage", "audit:read"]},
    )
    assert escalated.status_code == 403
    allowed = await client.post(
        "/api/v1/roles",
        headers=_auth(actor_token),
        json={"code": "ok", "name": "Ok", "permissions": ["role:manage"]},
    )
    assert allowed.status_code == 201, allowed.text


@pytest.mark.asyncio
async def test_role_assign_cannot_assign_roles_with_permissions_beyond_actor(
    client: AsyncClient, admin_token: str, member_token: str
) -> None:
    """仅有 role:manage 的成员不能把含越权权限的角色分配给他人。"""
    for code, perms in (("role_manager", ["role:manage"]), ("auditor", ["audit:read"])):
        r = await client.post(
            "/api/v1/roles",
            headers=_auth(admin_token),
            json={"code": code, "name": code, "permissions": perms},
        )
        assert r.status_code == 201, r.text
    created = await client.post(
        "/api/v1/members",
        headers=_auth(admin_token),
        json={"email": "target@acme.test", "name": "Target", "password": ACME_PASSWORD},
    )
    assert created.status_code == 201
    target_id = created.json()["user_id"]
    me = await client.get("/api/v1/auth/me", headers=_auth(member_token))
    actor_id = me.json()["user_id"]
    grant = await client.put(
        f"/api/v1/members/{actor_id}/roles",
        headers=_auth(admin_token),
        json={"role_codes": ["role_manager"]},
    )
    assert grant.status_code == 200
    actor_token = await _login(
        client, email="staff@acme.test", password=ACME_PASSWORD, tenant_slug="acme"
    )
    escalated = await client.put(
        f"/api/v1/members/{target_id}/roles",
        headers=_auth(actor_token),
        json={"role_codes": ["auditor"]},
    )
    assert escalated.status_code == 403
    allowed = await client.put(
        f"/api/v1/members/{target_id}/roles",
        headers=_auth(actor_token),
        json={"role_codes": ["role_manager"]},
    )
    assert allowed.status_code == 200, allowed.text


@pytest.mark.asyncio
async def test_update_member_roles_rejects_unknown_member_or_role(
    client: AsyncClient, admin_token: str
) -> None:
    unknown_member = await client.put(
        f"/api/v1/members/{uuid4()}/roles",
        headers=_auth(admin_token),
        json={"role_codes": []},
    )
    assert unknown_member.status_code == 404
    created = await client.post(
        "/api/v1/members",
        headers=_auth(admin_token),
        json={"email": "x@acme.test", "name": "X", "password": ACME_PASSWORD},
    )
    assert created.status_code == 201
    unknown_role = await client.put(
        f"/api/v1/members/{created.json()['user_id']}/roles",
        headers=_auth(admin_token),
        json={"role_codes": ["missing"]},
    )
    assert unknown_role.status_code == 404


@pytest.mark.asyncio
async def test_audit_logs_pagination(client: AsyncClient, admin_token: str) -> None:
    for code in ("r1", "r2", "r3"):
        r = await client.post(
            "/api/v1/roles",
            headers=_auth(admin_token),
            json={"code": code, "name": code, "permissions": []},
        )
        assert r.status_code == 201, r.text
    first = await client.get(
        "/api/v1/audit-logs", headers=_auth(admin_token), params={"page": 1, "page_size": 2}
    )
    assert first.status_code == 200
    body = first.json()
    assert body["page"] == 1
    assert body["page_size"] == 2
    assert len(body["items"]) == 2
    assert body["total"] >= 4
    tenant_id = body["items"][0]["tenant_id"]
    assert all(item["tenant_id"] == tenant_id for item in body["items"])
    second = await client.get(
        "/api/v1/audit-logs", headers=_auth(admin_token), params={"page": 2, "page_size": 2}
    )
    assert second.status_code == 200
    assert {i["id"] for i in first.json()["items"]}.isdisjoint(
        {i["id"] for i in second.json()["items"]}
    )
    invalid = await client.get(
        "/api/v1/audit-logs", headers=_auth(admin_token), params={"page": 0, "page_size": 2}
    )
    assert invalid.status_code == 422


@pytest.mark.asyncio
async def test_audit_logs_do_not_leak_across_tenants(
    client: AsyncClient, admin_token: str, platform_token: str
) -> None:
    acme = await client.get("/api/v1/auth/me", headers=_auth(admin_token))
    acme_tenant = acme.json()["tenant_id"]
    created = await client.post("/api/v1/roles", headers=_auth(admin_token), json=ROLE_BODY)
    assert created.status_code == 201

    globex_tenant = await _provision_globex(client, platform_token)
    assert globex_tenant != acme_tenant
    globex_token = await _login(
        client, email="boss@globex.test", password=ACME_PASSWORD, tenant_slug="globex"
    )

    acme_logs = await client.get("/api/v1/audit-logs", headers=_auth(admin_token))
    assert acme_logs.status_code == 200
    assert all(item["tenant_id"] == acme_tenant for item in acme_logs.json()["items"])

    globex_logs = await client.get("/api/v1/audit-logs", headers=_auth(globex_token))
    assert globex_logs.status_code == 200
    items = globex_logs.json()["items"]
    assert items
    assert all(item["tenant_id"] == globex_tenant for item in items)
    assert all(item["tenant_id"] != acme_tenant for item in items)


@pytest.mark.asyncio
async def test_rls_fails_closed_without_tenant_context(
    client: AsyncClient, admin_token: str, migrated_db: str
) -> None:
    """受限角色未设置租户上下文时看不到任何租户数据，设置后才可见。"""
    created = await client.post("/api/v1/roles", headers=_auth(admin_token), json=ROLE_BODY)
    assert created.status_code == 201
    me = await client.get("/api/v1/auth/me", headers=_auth(admin_token))
    tenant_id = me.json()["tenant_id"]

    engine = create_engine(os.environ["DATABASE_URL"])
    try:
        async with engine.connect() as conn:
            hidden = (
                await conn.execute(text("SELECT count(*) FROM identity.audit_log"))
            ).scalar_one()
            assert hidden == 0
            await conn.execute(
                text("SELECT set_config('app.tenant_id', :tid, true)"),
                {"tid": tenant_id},
            )
            visible = (
                await conn.execute(text("SELECT count(*) FROM identity.audit_log"))
            ).scalar_one()
            assert visible > 0
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_service_layer_under_rls(
    client: AsyncClient,
    admin_token: str,
    provisioned_tenant: dict[str, Any],
    migrated_db: str,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """受限角色直连服务层：每个事务显式 set_tenant，commit 后需重新设置。"""
    # 延迟导入：避免 collection 阶段把 identity 模型注册进共享 Base.metadata
    from lms_identity import service

    tenant_id = UUID(provisioned_tenant["tenant_id"])
    async with session_factory() as admin_session:
        admin_id: UUID = (
            await admin_session.execute(text("SELECT user_id FROM identity.tenant_member"))
        ).scalar_one()

    engine = create_engine(os.environ["DATABASE_URL"])
    factory = create_session_factory(engine)
    try:
        async with factory() as s:
            await set_tenant(s, tenant_id)
            role, permissions = await service.create_role(
                s,
                tenant_id=tenant_id,
                actor_id=admin_id,
                actor_permissions=["role:manage", "audit:read"],
                code="svc",
                name="Svc",
                permissions=["audit:read"],
            )
            assert role.code == "svc"
            assert permissions == ["audit:read"]

        async with factory() as s:
            await set_tenant(s, tenant_id)
            member = await service.create_member(
                s,
                tenant_id=tenant_id,
                actor_id=admin_id,
                email="svc@acme.test",
                name="Svc",
                password=ACME_PASSWORD,
            )
            assert member.email == "svc@acme.test"

        async with factory() as s:
            await set_tenant(s, tenant_id)
            codes = await service.set_member_roles(
                s,
                tenant_id=tenant_id,
                actor_id=admin_id,
                actor_permissions=["role:manage", "audit:read"],
                user_id=member.id,
                role_codes=["svc"],
            )
            assert codes == ["svc"]

        async with factory() as s:
            await set_tenant(s, tenant_id)
            rows, total = await service.list_audit_logs(
                s, tenant_id=tenant_id, page=1, page_size=5
            )
            assert total >= 3
            assert len(rows) <= 5
            profile = await service.get_me(s, user_id=member.id, tenant_id=tenant_id)
            assert profile.roles == ["svc"]
            token = await service.issue_access_token(
                s, user_id=member.id, tenant_id=tenant_id
            )
            assert token

        async with factory() as s:
            result = await service.login(
                s, email="svc@acme.test", password=ACME_PASSWORD, tenant_slug="acme"
            )
            assert result.permissions == ["audit:read"]
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_pooled_connection_empty_tenant_setting_is_fail_closed(
    client: AsyncClient, provisioned_tenant: dict[str, Any], migrated_db: str
) -> None:
    """池化连接复用后事务级 app.tenant_id 为空串：RLS 必须 NULLIF 后返回 0 行而非 uuid 转换报错。"""
    # 延迟导入：避免 collection 阶段把 identity 模型注册进共享 Base.metadata
    from lms_identity.models import Role

    app_url = os.environ["DATABASE_URL"]
    engine = create_async_engine(app_url)  # 默认连接池（非 NullPool），模拟连接复用
    factory = create_session_factory(engine)
    try:
        tenant_id = UUID(provisioned_tenant["tenant_id"])
        async with factory() as s:
            await set_tenant(s, tenant_id)
            await s.commit()
        # 新会话复用同一池化连接：事务级 app.tenant_id 已失效，current_setting 返回空串
        async with factory() as s:
            roles = list((await s.execute(select(Role))).scalars().all())
        assert roles == []
    finally:
        await engine.dispose()
