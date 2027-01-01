from __future__ import annotations

from collections.abc import Callable
from uuid import uuid4

from httpx import AsyncClient

AuthFactory = Callable[..., dict[str, str]]


async def test_account_shop_crud_and_cross_tenant_404(
    client: AsyncClient, make_auth: AuthFactory
) -> None:
    tid1 = uuid4()
    tid2 = uuid4()
    h1 = make_auth(tid1)
    h2 = make_auth(tid2)

    r = await client.post(
        "/api/v1/platform-accounts",
        json={"platform": "amazon", "name": "AM-主账号"},
        headers=h1,
    )
    assert r.status_code == 201
    account = r.json()
    assert account["platform"] == "amazon"
    assert account["name"] == "AM-主账号"
    assert account["status"] == "active"

    listing = await client.get("/api/v1/platform-accounts?page=1&page_size=10", headers=h1)
    assert listing.status_code == 200
    body = listing.json()
    assert body["total"] == 1 and body["page"] == 1 and body["page_size"] == 10
    assert [item["id"] for item in body["items"]] == [account["id"]]

    detail = await client.get(f"/api/v1/platform-accounts/{account['id']}", headers=h1)
    assert detail.status_code == 200 and detail.json()["name"] == "AM-主账号"

    updated = await client.patch(
        f"/api/v1/platform-accounts/{account['id']}",
        json={"name": "AM-改名", "status": "disabled"},
        headers=h1,
    )
    assert updated.status_code == 200
    assert updated.json()["name"] == "AM-改名" and updated.json()["status"] == "disabled"

    r_shop = await client.post(
        "/api/v1/shops",
        json={
            "platform_account_id": account["id"],
            "external_id": "EXT-US-1",
            "name": "美国店",
            "country": "US",
            "marketplace": "ATVPDKIKX0DER",
        },
        headers=h1,
    )
    assert r_shop.status_code == 201
    shop = r_shop.json()
    assert shop["status"] == "pending" and shop["country"] == "US"
    assert shop["platform_account_id"] == account["id"]

    shops = await client.get(
        f"/api/v1/shops?platform_account_id={account['id']}", headers=h1
    )
    assert shops.status_code == 200 and shops.json()["total"] == 1

    shop_detail = await client.get(f"/api/v1/shops/{shop['id']}", headers=h1)
    assert shop_detail.status_code == 200 and shop_detail.json()["external_id"] == "EXT-US-1"

    shop_updated = await client.patch(
        f"/api/v1/shops/{shop['id']}",
        json={"name": "美国旗舰店", "country": "CA", "status": "active"},
        headers=h1,
    )
    assert shop_updated.status_code == 200
    assert shop_updated.json()["name"] == "美国旗舰店"
    assert shop_updated.json()["country"] == "CA"
    assert shop_updated.json()["status"] == "active"

    # 显式把可空字段置回 null
    cleared = await client.patch(
        f"/api/v1/shops/{shop['id']}",
        json={"country": None, "marketplace": None},
        headers=h1,
    )
    assert cleared.status_code == 200
    assert cleared.json()["country"] is None and cleared.json()["marketplace"] is None

    # 账号不存在时创建店铺返回 404
    missing_account = await client.post(
        "/api/v1/shops",
        json={
            "platform_account_id": str(uuid4()),
            "external_id": "NOPE",
            "name": "不存在账号的店铺",
        },
        headers=h1,
    )
    assert missing_account.status_code == 404

    # 跨租户访问一律 404，列表互不可见
    assert (
        await client.get(f"/api/v1/platform-accounts/{account['id']}", headers=h2)
    ).status_code == 404
    assert (
        await client.patch(
            f"/api/v1/platform-accounts/{account['id']}",
            json={"name": "越权"},
            headers=h2,
        )
    ).status_code == 404
    assert (await client.get(f"/api/v1/shops/{shop['id']}", headers=h2)).status_code == 404
    assert (
        await client.patch(
            f"/api/v1/shops/{shop['id']}",
            json={"name": "越权"},
            headers=h2,
        )
    ).status_code == 404
    cross_shop = await client.post(
        "/api/v1/shops",
        json={
            "platform_account_id": account["id"],
            "external_id": "CROSS",
            "name": "跨租户店铺",
        },
        headers=h2,
    )
    assert cross_shop.status_code == 404
    assert (await client.get("/api/v1/platform-accounts", headers=h2)).json()["total"] == 0
    assert (await client.get("/api/v1/shops", headers=h2)).json()["total"] == 0


async def test_duplicate_shop_external_id_409(
    client: AsyncClient, make_auth: AuthFactory
) -> None:
    h = make_auth(uuid4())

    async def _account(name: str) -> dict[str, object]:
        resp = await client.post(
            "/api/v1/platform-accounts",
            json={"platform": "ebay", "name": name},
            headers=h,
        )
        assert resp.status_code == 201
        return resp.json()

    a1 = await _account("EB-1")
    a2 = await _account("EB-2")
    payload = {"external_id": "DUP-1", "name": "重复店铺"}
    r1 = await client.post(
        "/api/v1/shops",
        json={"platform_account_id": a1["id"], **payload},
        headers=h,
    )
    assert r1.status_code == 201
    r_dup = await client.post(
        "/api/v1/shops",
        json={"platform_account_id": a1["id"], **payload},
        headers=h,
    )
    assert r_dup.status_code == 409
    assert r_dup.json()["code"] == "CONFLICT"

    # 不同账号下允许相同 external_id
    r_other = await client.post(
        "/api/v1/shops",
        json={"platform_account_id": a2["id"], **payload},
        headers=h,
    )
    assert r_other.status_code == 201


async def test_missing_permission_returns_403(
    client: AsyncClient, make_auth: AuthFactory
) -> None:
    tid = uuid4()
    read_only = make_auth(tid, ("platform:read",))
    write_only = make_auth(tid, ("platform:write",))

    assert (
        await client.post(
            "/api/v1/platform-accounts",
            json={"platform": "temu", "name": "X"},
            headers=read_only,
        )
    ).status_code == 403
    assert (await client.get("/api/v1/platform-accounts", headers=write_only)).status_code == 403
    assert (
        await client.post(
            "/api/v1/shops",
            json={"platform_account_id": str(uuid4()), "external_id": "E", "name": "S"},
            headers=read_only,
        )
    ).status_code == 403
    assert (await client.get("/api/v1/shops", headers=write_only)).status_code == 403
    assert (
        await client.post(
            "/api/v1/platform-credentials",
            json={"platform": "temu", "client_id": "c", "client_secret": "s"},
            headers=read_only,
        )
    ).status_code == 403
    assert (
        await client.get("/api/v1/platform-credentials", headers=write_only)
    ).status_code == 403

    # 未携带 token 返回 401
    assert (await client.get("/api/v1/platform-accounts")).status_code == 401


async def test_invalid_platform_returns_422(
    client: AsyncClient, make_auth: AuthFactory
) -> None:
    h = make_auth(uuid4())
    r = await client.post(
        "/api/v1/platform-accounts",
        json={"platform": "unknown_mkt", "name": "X"},
        headers=h,
    )
    assert r.status_code == 422
    assert "detail" in r.json()
