from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from types import ModuleType
from typing import Any
from urllib.parse import parse_qs, urlsplit
from uuid import UUID, uuid4

import jwt
import pytest
import respx
from httpx import AsyncClient, Response
from lms_platform.crypto import TokenCipher
from lms_shared.db import set_tenant
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

AuthFactory = Callable[..., dict[str, str]]


def _oauth_module() -> ModuleType:
    # 延迟导入：避免 collection 阶段把 ORM 模型注册进共享 Base.metadata
    from lms_platform import oauth

    return oauth


def _cipher() -> TokenCipher:
    from lms_platform.settings import PlatformSettings

    return TokenCipher(PlatformSettings().credential_encryption_key)  # type: ignore[call-arg]


async def _setup_shop(
    client: AsyncClient,
    make_auth: AuthFactory,
    tid: UUID,
    *,
    platform: str = "amazon",
    client_id: str = "cid-oauth-1",
    client_secret: str = "secret-oauth-1",
) -> tuple[dict[str, Any], dict[str, str]]:
    h = make_auth(tid)
    r_acc = await client.post(
        "/api/v1/platform-accounts",
        json={"platform": platform, "name": "授权测试账号"},
        headers=h,
    )
    assert r_acc.status_code == 201
    r_shop = await client.post(
        "/api/v1/shops",
        json={
            "platform_account_id": r_acc.json()["id"],
            "external_id": f"ext-{uuid4().hex[:8]}",
            "name": "授权测试店铺",
        },
        headers=h,
    )
    assert r_shop.status_code == 201
    r_cred = await client.post(
        "/api/v1/platform-credentials",
        json={
            "platform": platform,
            "client_id": client_id,
            "client_secret": client_secret,
        },
        headers=h,
    )
    assert r_cred.status_code == 201
    return r_shop.json(), h


def _make_state(
    *,
    tenant_id: UUID,
    shop_id: UUID,
    exp_delta: timedelta = timedelta(minutes=10),
    secret: str | None = None,
) -> str:
    from lms_platform.settings import PlatformSettings

    settings = PlatformSettings()  # type: ignore[call-arg]
    now = datetime.now(UTC)
    claims = {
        "shop_id": str(shop_id),
        "tenant_id": str(tenant_id),
        "nonce": uuid4().hex,
        "iat": now,
        "exp": now + exp_delta,
    }
    return jwt.encode(claims, secret or settings.jwt_secret, algorithm=settings.jwt_algorithm)


async def _fetch_auth_row(
    session_factory: async_sessionmaker[AsyncSession], tid: UUID, shop_id: UUID
) -> Any:
    async with session_factory() as s:
        await set_tenant(s, tid)
        return (
            await s.execute(
                text(
                    "SELECT access_token_enc, refresh_token_enc, expires_at, status, last_error "
                    "FROM platform.authorization "
                    "WHERE tenant_id = :tid AND shop_id = :sid"
                ),
                {"tid": str(tid), "sid": str(shop_id)},
            )
        ).one_or_none()


async def test_authorize_url_returns_state_and_client_id(
    client: AsyncClient, make_auth: AuthFactory
) -> None:
    from lms_platform.settings import PlatformSettings

    tid = uuid4()
    shop, h = await _setup_shop(client, make_auth, tid)
    r = await client.get(f"/api/v1/shops/{shop['id']}/authorize-url", headers=h)
    assert r.status_code == 200
    body = r.json()
    assert "application_id=cid-oauth-1" in body["authorize_url"]
    assert body["state"]

    settings = PlatformSettings()  # type: ignore[call-arg]
    claims = jwt.decode(
        body["state"], settings.jwt_secret, algorithms=[settings.jwt_algorithm]
    )
    assert claims["shop_id"] == shop["id"]
    assert claims["tenant_id"] == str(tid)
    assert claims["exp"] - int(datetime.now(UTC).timestamp()) <= 601


async def test_build_authorize_url_without_credential_404(
    client: AsyncClient, make_auth: AuthFactory
) -> None:
    tid = uuid4()
    h = make_auth(tid)
    r_acc = await client.post(
        "/api/v1/platform-accounts",
        json={"platform": "amazon", "name": "无凭据账号"},
        headers=h,
    )
    r_shop = await client.post(
        "/api/v1/shops",
        json={
            "platform_account_id": r_acc.json()["id"],
            "external_id": "nocred-1",
            "name": "无凭据店铺",
        },
        headers=h,
    )
    r = await client.get(f"/api/v1/shops/{r_shop.json()['id']}/authorize-url", headers=h)
    assert r.status_code == 404
    assert r.json()["message"] == "平台凭据未配置"


async def test_complete_authorization_stores_encrypted_tokens(
    client: AsyncClient,
    make_auth: AuthFactory,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    tid = uuid4()
    shop, h = await _setup_shop(client, make_auth, tid)
    shop_id = shop["id"]
    r_url = await client.get(f"/api/v1/shops/{shop_id}/authorize-url", headers=h)
    state = r_url.json()["state"]

    access_token = "amz-access-plain-1"
    refresh_token = "amz-refresh-plain-1"
    with respx.mock() as router:
        router.post("https://api.amazon.com/auth/o2/token").mock(
            return_value=Response(
                200,
                json={
                    "access_token": access_token,
                    "refresh_token": refresh_token,
                    "expires_in": 3600,
                    "token_type": "bearer",
                },
            )
        )
        r = await client.post(
            f"/api/v1/shops/{shop_id}/authorize",
            json={"code": "spapi_oauth_code_1", "state": state},
            headers=h,
        )
        assert r.status_code == 200
        body = r.json()
        assert body["shop_id"] == shop_id
        assert body["status"] == "active"
        assert body["expires_at"] is not None
        assert "access_token" not in body and "refresh_token" not in body
        assert access_token not in r.text and refresh_token not in r.text

        # 同一 shop 再次授权走更新而非插入新行
        r2 = await client.post(
            f"/api/v1/shops/{shop_id}/authorize",
            json={"code": "spapi_oauth_code_2", "state": state},
            headers=h,
        )
        assert r2.status_code == 200

    cipher = _cipher()
    row = await _fetch_auth_row(session_factory, tid, UUID(shop_id))
    assert row is not None
    assert row.access_token_enc != access_token
    assert row.refresh_token_enc != refresh_token
    assert cipher.decrypt(row.access_token_enc) == access_token
    assert cipher.decrypt(row.refresh_token_enc) == refresh_token
    assert row.status == "active" and row.last_error is None


async def test_complete_authorization_rejects_bad_state(
    client: AsyncClient, make_auth: AuthFactory
) -> None:
    tid = uuid4()
    other_tid = uuid4()
    shop, h = await _setup_shop(client, make_auth, tid)
    shop_id = UUID(shop["id"])

    bad_states = [
        "not-a-jwt",
        _make_state(
            tenant_id=tid,
            shop_id=shop_id,
            secret="wrong-secret-key-for-testing-only-32bytes!",
        ),
        _make_state(tenant_id=tid, shop_id=shop_id, exp_delta=timedelta(minutes=-5)),
        _make_state(tenant_id=tid, shop_id=uuid4()),
        _make_state(tenant_id=other_tid, shop_id=shop_id),
    ]
    with respx.mock(assert_all_called=False) as router:
        route = router.post("https://api.amazon.com/auth/o2/token").mock(
            return_value=Response(200, json={"access_token": "x", "expires_in": 3600})
        )
        for state in bad_states:
            r = await client.post(
                f"/api/v1/shops/{shop_id}/authorize",
                json={"code": "any-code", "state": state},
                headers=h,
            )
            assert r.status_code == 409
            assert r.json()["code"] == "CONFLICT"
        assert not route.called


async def test_complete_authorization_direct_service(
    session_factory: async_sessionmaker[AsyncSession],
    client: AsyncClient,
    make_auth: AuthFactory,
) -> None:
    oauth = _oauth_module()
    tid = uuid4()
    shop, _ = await _setup_shop(client, make_auth, tid, platform="ebay", client_id="eb-cid")
    shop_id = UUID(shop["id"])

    with respx.mock() as router:
        router.post("https://api.ebay.com/identity/v1/oauth2/token").mock(
            return_value=Response(
                200,
                json={
                    "access_token": "eb-direct-at",
                    "refresh_token": "eb-direct-rt",
                    "expires_in": 7200,
                },
            )
        )
        async with session_factory() as s:
            await set_tenant(s, tid)
            auth = await oauth.complete_authorization(
                s,
                tenant_id=tid,
                shop_id=shop_id,
                code="ebay-code",
                state=_make_state(tenant_id=tid, shop_id=shop_id),
            )
            assert auth.status == "active"
            assert auth.shop_id == shop_id

    assert _cipher().decrypt(auth.access_token_enc) == "eb-direct-at"


async def test_get_valid_access_token_refreshes_when_expiring(
    client: AsyncClient,
    make_auth: AuthFactory,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    oauth = _oauth_module()
    tid = uuid4()
    # eBay refresh 响应不返回新 refresh_token，应保留旧 refresh_token
    shop, _ = await _setup_shop(client, make_auth, tid, platform="ebay", client_id="eb-cid")
    shop_id = UUID(shop["id"])

    with respx.mock() as router:
        router.post("https://api.ebay.com/identity/v1/oauth2/token").mock(
            return_value=Response(
                200,
                json={
                    "access_token": "eb-old-at",
                    "refresh_token": "eb-old-rt",
                    "expires_in": 3600,
                },
            )
        )
        async with session_factory() as s:
            await set_tenant(s, tid)
            await oauth.complete_authorization(
                s,
                tenant_id=tid,
                shop_id=shop_id,
                code="c1",
                state=_make_state(tenant_id=tid, shop_id=shop_id),
            )
            # 把 expires_at 改为 now + 30s（小于 skew 300s）；commit 后需重设事务级租户上下文
            await set_tenant(s, tid)
            res = await s.execute(
                text(
                    "UPDATE platform.authorization "
                    "SET expires_at = :exp WHERE shop_id = :sid"
                ),
                {"exp": datetime.now(UTC) + timedelta(seconds=30), "sid": str(shop_id)},
            )
            assert res.rowcount == 1
            await s.commit()

    with respx.mock() as router:
        route = router.post("https://api.ebay.com/identity/v1/oauth2/token").mock(
            return_value=Response(
                200,
                json={"access_token": "eb-new-at", "expires_in": 7200},
            )
        )
        async with session_factory() as s:
            await set_tenant(s, tid)
            token = await oauth.get_valid_access_token(s, tenant_id=tid, shop_id=shop_id)
        assert token == "eb-new-at"
        assert route.called

    row = await _fetch_auth_row(session_factory, tid, shop_id)
    assert row is not None
    cipher = _cipher()
    assert cipher.decrypt(row.access_token_enc) == "eb-new-at"
    assert cipher.decrypt(row.refresh_token_enc) == "eb-old-rt"
    assert row.expires_at > datetime.now(UTC) + timedelta(minutes=100)


async def test_get_valid_access_token_returns_cached_token_when_fresh(
    client: AsyncClient,
    make_auth: AuthFactory,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    oauth = _oauth_module()
    tid = uuid4()
    shop, _ = await _setup_shop(client, make_auth, tid)
    shop_id = UUID(shop["id"])

    with respx.mock() as router:
        router.post("https://api.amazon.com/auth/o2/token").mock(
            return_value=Response(
                200,
                json={
                    "access_token": "cached-amz-at",
                    "refresh_token": "cached-amz-rt",
                    "expires_in": 3600,
                },
            )
        )
        async with session_factory() as s:
            await set_tenant(s, tid)
            await oauth.complete_authorization(
                s,
                tenant_id=tid,
                shop_id=shop_id,
                code="c-fresh",
                state=_make_state(tenant_id=tid, shop_id=shop_id),
            )

    # 不注册任何 mock：若误触发刷新，respx 会直接报错
    with respx.mock():
        async with session_factory() as s:
            await set_tenant(s, tid)
            token = await oauth.get_valid_access_token(s, tenant_id=tid, shop_id=shop_id)
    assert token == "cached-amz-at"


async def test_get_valid_access_token_unauthorized_shop_409(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    from lms_shared.errors import ConflictError

    oauth = _oauth_module()
    tid = uuid4()
    async with session_factory() as s:
        await set_tenant(s, tid)
        with pytest.raises(ConflictError):
            await oauth.get_valid_access_token(s, tenant_id=tid, shop_id=uuid4())


async def test_refresh_failure_marks_authorization_invalid(
    client: AsyncClient,
    make_auth: AuthFactory,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    from lms_shared.errors import ConflictError

    oauth = _oauth_module()
    assert issubclass(oauth.UpstreamError, Exception)
    assert oauth.UpstreamError.code == "UPSTREAM_ERROR"
    assert oauth.UpstreamError.status_code == 502

    tid = uuid4()
    shop, h = await _setup_shop(client, make_auth, tid)
    shop_id = UUID(shop["id"])

    with respx.mock() as router:
        router.post("https://api.amazon.com/auth/o2/token").mock(
            return_value=Response(
                200,
                json={
                    "access_token": "amz-at-before-fail",
                    "refresh_token": "amz-rt-before-fail",
                    "expires_in": 3600,
                },
            )
        )
        r = await client.post(
            f"/api/v1/shops/{shop_id}/authorize",
            json={"code": "ok-code", "state": _make_state(tenant_id=tid, shop_id=shop_id)},
            headers=h,
        )
        assert r.status_code == 200

    # 1) HTTP 强制刷新：平台返回 400 → 502 UPSTREAM_ERROR，且不泄露平台原始响应细节
    long_detail = "sensitive-platform-detail-" + "x" * 600
    with respx.mock() as router:
        router.post("https://api.amazon.com/auth/o2/token").mock(
            return_value=Response(
                400,
                json={"error": "invalid_grant", "error_description": long_detail},
            )
        )
        resp = await client.post(f"/api/v1/shops/{shop_id}/authorize/refresh", headers=h)
        assert resp.status_code == 502
        assert resp.json()["code"] == "UPSTREAM_ERROR"
        assert long_detail not in resp.text and "sensitive-platform-detail" not in resp.text

    row = await _fetch_auth_row(session_factory, tid, shop_id)
    assert row is not None
    assert row.status == "invalid"
    assert row.last_error and len(row.last_error) <= 500

    # 2) status=invalid 后 get_valid_access_token 抛 409 ConflictError
    async with session_factory() as s:
        await set_tenant(s, tid)
        with pytest.raises(ConflictError):
            await oauth.get_valid_access_token(s, tenant_id=tid, shop_id=shop_id)


async def test_refresh_failure_service_truncates_last_error(
    client: AsyncClient,
    make_auth: AuthFactory,
    session_factory: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from lms_platform.adapters import PlatformError, registry

    oauth = _oauth_module()
    tid = uuid4()
    shop, h = await _setup_shop(client, make_auth, tid, platform="amazon")
    shop_id = UUID(shop["id"])

    with respx.mock() as router:
        router.post("https://api.amazon.com/auth/o2/token").mock(
            return_value=Response(
                200,
                json={
                    "access_token": "at-1",
                    "refresh_token": "rt-1",
                    "expires_in": 30,
                },
            )
        )
        r = await client.post(
            f"/api/v1/shops/{shop_id}/authorize",
            json={"code": "c", "state": _make_state(tenant_id=tid, shop_id=shop_id)},
            headers=h,
        )
        assert r.status_code == 200

    long_msg = "平台刷新失败详情" * 120

    async def _fail_refresh(**kwargs: Any) -> Any:
        raise PlatformError(code="REFRESH_FAILED", message=long_msg, retryable=False)

    monkeypatch.setattr(registry.get_adapter("amazon"), "refresh_access_token", _fail_refresh)

    # 过期临近（expires_in=30s < skew 300s）时 get_valid_access_token 自动刷新失败
    async with session_factory() as s:
        await set_tenant(s, tid)
        with pytest.raises(oauth.UpstreamError) as exc_info:
            await oauth.get_valid_access_token(s, tenant_id=tid, shop_id=shop_id)
        assert exc_info.value.status_code == 502
        assert exc_info.value.message == "平台授权刷新失败"
        assert long_msg not in exc_info.value.message

    row = await _fetch_auth_row(session_factory, tid, shop_id)
    assert row is not None and row.status == "invalid"
    assert row.last_error is not None and len(row.last_error) <= 500


async def test_temu_refresh_authorization_marks_invalid(
    client: AsyncClient,
    make_auth: AuthFactory,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    # 裁定 M1-10：Temu 无 refresh token，refresh_authorization 走统一失败分支
    tid = uuid4()
    shop, h = await _setup_shop(client, make_auth, tid, platform="temu")
    shop_id = UUID(shop["id"])

    with respx.mock() as router:
        router.post("https://openapi-b-us.temu.com/openapi/router").mock(
            return_value=Response(
                200,
                json={
                    "result": {
                        "accessToken": "temu-at-1",
                        "mallId": "mall-1",
                        "expiredTime": int((datetime.now(UTC) + timedelta(hours=2)).timestamp()),
                    }
                },
            )
        )
        r = await client.post(
            f"/api/v1/shops/{shop_id}/authorize",
            json={"code": "temu-auth-code", "state": _make_state(tenant_id=tid, shop_id=shop_id)},
            headers=h,
        )
        assert r.status_code == 200
        assert r.json()["status"] == "active"

    resp = await client.post(f"/api/v1/shops/{shop_id}/authorize/refresh", headers=h)
    assert resp.status_code == 502 and resp.json()["code"] == "UPSTREAM_ERROR"

    row = await _fetch_auth_row(session_factory, tid, shop_id)
    assert row is not None and row.status == "invalid"
    assert row.last_error and "refresh" in row.last_error


async def test_authorize_requires_write_permission_403(
    client: AsyncClient, make_auth: AuthFactory
) -> None:
    tid = uuid4()
    shop, h = await _setup_shop(client, make_auth, tid)
    shop_id = shop["id"]
    read_only = make_auth(tid, ("platform:read",))

    assert (
        await client.get(f"/api/v1/shops/{shop_id}/authorize-url", headers=read_only)
    ).status_code == 403
    assert (
        await client.post(
            f"/api/v1/shops/{shop_id}/authorize",
            json={"code": "c", "state": "s"},
            headers=read_only,
        )
    ).status_code == 403
    assert (
        await client.post(f"/api/v1/shops/{shop_id}/authorize/refresh", headers=read_only)
    ).status_code == 403
    assert (
        await client.get(f"/api/v1/shops/{shop_id}/authorize-url", headers=h)
    ).status_code == 200


async def test_authorize_url_cross_tenant_404(
    client: AsyncClient, make_auth: AuthFactory
) -> None:
    tid_a = uuid4()
    tid_b = uuid4()
    shop_a, _ = await _setup_shop(client, make_auth, tid_a)
    h_b = make_auth(tid_b)

    r = await client.get(f"/api/v1/shops/{shop_a['id']}/authorize-url", headers=h_b)
    assert r.status_code == 404
    r2 = await client.post(f"/api/v1/shops/{shop_a['id']}/authorize/refresh", headers=h_b)
    assert r2.status_code == 404  # 跨租户店铺一律 404

    # 跨租户 complete_authorization：state 内 tenant_id 与当前用户 tenant_id 不一致 → 409
    state_a = _make_state(tenant_id=tid_a, shop_id=UUID(shop_a["id"]))
    r3 = await client.post(
        f"/api/v1/shops/{shop_a['id']}/authorize",
        json={"code": "c", "state": state_a},
        headers=h_b,
    )
    assert r3.status_code == 409


async def test_refresh_shop_without_authorization_409(
    client: AsyncClient, make_auth: AuthFactory
) -> None:
    tid = uuid4()
    shop, h = await _setup_shop(client, make_auth, tid)
    r = await client.post(f"/api/v1/shops/{shop['id']}/authorize/refresh", headers=h)
    assert r.status_code == 409
    assert r.json()["code"] == "CONFLICT"


async def test_complete_authorization_exchange_failure_returns_502_upstream_error(
    client: AsyncClient,
    make_auth: AuthFactory,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    tid = uuid4()
    client_secret = "exchange-fail-client-secret-001"
    shop, h = await _setup_shop(client, make_auth, tid, client_secret=client_secret)
    shop_id = shop["id"]

    r_url = await client.get(f"/api/v1/shops/{shop_id}/authorize-url", headers=h)
    assert r_url.status_code == 200
    state = r_url.json()["state"]

    with respx.mock() as router:
        router.post("https://api.amazon.com/auth/o2/token").mock(
            return_value=Response(
                400,
                json={
                    "error": "invalid_grant",
                    "error_description": f"bad code secret={client_secret}",
                },
            )
        )
        r = await client.post(
            f"/api/v1/shops/{shop_id}/authorize",
            json={"code": "expired-code", "state": state},
            headers=h,
        )
    assert r.status_code == 502
    assert r.json()["code"] == "UPSTREAM_ERROR"
    assert r.json()["message"] == "平台授权码换取 token 失败"
    assert client_secret not in r.text

    # 异常发生在首次 commit 前：DB 中该 shop 无 status=active 的 authorization 记录
    async with session_factory() as s:
        await set_tenant(s, tid)
        row = (
            await s.execute(
                text(
                    "SELECT status FROM platform.authorization "
                    "WHERE tenant_id = :tid AND shop_id = :sid"
                ),
                {"tid": str(tid), "sid": shop_id},
            )
        ).one_or_none()
    assert row is None or row.status != "active"


async def test_ebay_authorize_and_exchange_use_ebay_ru_name_override(
    client: AsyncClient,
    make_auth: AuthFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("OAUTH_REDIRECT_URI", "https://app.example.com/api/v1/oauth/callback")
    monkeypatch.setenv("EBAY_OAUTH_REDIRECT_URI", "RuName-Override-123")
    _oauth_module()

    tid = uuid4()
    shop, h = await _setup_shop(client, make_auth, tid, platform="ebay", client_id="eb-cid")
    shop_id = shop["id"]

    r_url = await client.get(f"/api/v1/shops/{shop_id}/authorize-url", headers=h)
    assert r_url.status_code == 200
    body = r_url.json()
    query = parse_qs(urlsplit(body["authorize_url"]).query)
    assert query["redirect_uri"] == ["RuName-Override-123"]
    state = body["state"]

    with respx.mock() as router:
        route = router.post("https://api.ebay.com/identity/v1/oauth2/token").mock(
            return_value=Response(
                200,
                json={
                    "access_token": "eb-at-1",
                    "refresh_token": "eb-rt-1",
                    "expires_in": 7200,
                    "token_type": "Bearer",
                },
            )
        )
        r = await client.post(
            f"/api/v1/shops/{shop_id}/authorize",
            json={"code": "c1", "state": state},
            headers=h,
        )
        assert r.status_code == 200
        form = parse_qs(route.calls.last.request.content.decode())
        assert form["redirect_uri"] == ["RuName-Override-123"]


async def test_amazon_exchange_ignores_ebay_ru_name_override(
    client: AsyncClient,
    make_auth: AuthFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("OAUTH_REDIRECT_URI", "https://app.example.com/api/v1/oauth/callback")
    monkeypatch.setenv("EBAY_OAUTH_REDIRECT_URI", "RuName-Override-123")
    _oauth_module()

    tid = uuid4()
    shop, h = await _setup_shop(client, make_auth, tid, platform="amazon", client_id="amz-cid")
    shop_id = shop["id"]

    r_url = await client.get(f"/api/v1/shops/{shop_id}/authorize-url", headers=h)
    assert r_url.status_code == 200
    state = r_url.json()["state"]

    with respx.mock() as router:
        route = router.post("https://api.amazon.com/auth/o2/token").mock(
            return_value=Response(
                200,
                json={
                    "access_token": "amz-at-1",
                    "refresh_token": "amz-rt-1",
                    "expires_in": 3600,
                    "token_type": "bearer",
                },
            )
        )
        r = await client.post(
            f"/api/v1/shops/{shop_id}/authorize",
            json={"code": "c1", "state": state},
            headers=h,
        )
        assert r.status_code == 200
        form = parse_qs(route.calls.last.request.content.decode())
        assert form["redirect_uri"] == ["https://app.example.com/api/v1/oauth/callback"]


async def test_ebay_redirect_uri_falls_back_to_oauth_redirect_uri_when_unset(
    client: AsyncClient,
    make_auth: AuthFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("EBAY_OAUTH_REDIRECT_URI", raising=False)
    monkeypatch.setenv("OAUTH_REDIRECT_URI", "https://app.example.com/fallback-cb")
    _oauth_module()

    tid = uuid4()
    shop, h = await _setup_shop(client, make_auth, tid, platform="ebay", client_id="eb-cid")
    r_url = await client.get(f"/api/v1/shops/{shop['id']}/authorize-url", headers=h)
    assert r_url.status_code == 200
    query = parse_qs(urlsplit(r_url.json()["authorize_url"]).query)
    assert query["redirect_uri"] == ["https://app.example.com/fallback-cb"]


async def test_complete_authorization_unique_conflict_returns_409(
    client: AsyncClient,
    make_auth: AuthFactory,
    session_factory: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    oauth = _oauth_module()
    tid = uuid4()
    shop, h = await _setup_shop(client, make_auth, tid)
    shop_id = shop["id"]
    state = (await client.get(f"/api/v1/shops/{shop_id}/authorize-url", headers=h)).json()[
        "state"
    ]
    access_token = "conflict-access-token-secret"
    refresh_token = "conflict-refresh-token-secret"
    with respx.mock() as router:
        router.post("https://api.amazon.com/auth/o2/token").mock(
            return_value=Response(
                200,
                json={
                    "access_token": access_token,
                    "refresh_token": refresh_token,
                    "expires_in": 3600,
                    "token_type": "bearer",
                },
            )
        )
        r1 = await client.post(
            f"/api/v1/shops/{shop_id}/authorize",
            json={"code": "code-1", "state": state},
            headers=h,
        )
        assert r1.status_code == 200

        # 模拟并发首次授权：另一请求已先落库，本请求查不到授权行而走插入，命中唯一约束
        async def _no_authorization(*args: Any, **kwargs: Any) -> None:
            return None

        monkeypatch.setattr(oauth.service, "get_authorization", _no_authorization)
        r2 = await client.post(
            f"/api/v1/shops/{shop_id}/authorize",
            json={"code": "code-2", "state": state},
            headers=h,
        )
    assert r2.status_code == 409
    assert r2.json() == {
        "code": "CONFLICT",
        "message": "店铺授权已存在或并发更新冲突",
    }
    assert access_token not in r2.text and refresh_token not in r2.text
    row = await _fetch_auth_row(session_factory, tid, UUID(shop_id))
    assert row is not None and row.status == "active"
    assert _cipher().decrypt(row.access_token_enc) == access_token
