from __future__ import annotations

from collections.abc import Callable
from uuid import uuid4

from httpx import AsyncClient

AuthFactory = Callable[..., dict[str, str]]


async def test_create_category_tree_and_list(
    client: AsyncClient, make_auth: AuthFactory
) -> None:
    tid = uuid4()
    h = make_auth(tid)
    r = await client.post("/api/v1/categories", json={"name": "Electronics"}, headers=h)
    assert r.status_code == 201
    root = r.json()
    assert root["path"] == "Electronics" and root["parent_id"] is None
    r2 = await client.post(
        "/api/v1/categories",
        json={"name": "Phones", "parent_id": root["id"]},
        headers=h,
    )
    assert r2.status_code == 201 and r2.json()["path"] == "Electronics/Phones"
    listing = await client.get("/api/v1/categories", headers=h)
    assert [c["name"] for c in listing.json()] == ["Electronics", "Phones"]


async def test_create_category_path_at_500_chars_succeeds(
    client: AsyncClient, make_auth: AuthFactory
) -> None:
    h = make_auth(uuid4())
    root = (
        await client.post("/api/v1/categories", json={"name": "r" * 200}, headers=h)
    ).json()
    child = (
        await client.post(
            "/api/v1/categories",
            json={"name": "c" * 98, "parent_id": root["id"]},
            headers=h,
        )
    ).json()
    assert len(child["path"]) == 299
    r = await client.post(
        "/api/v1/categories",
        json={"name": "g" * 200, "parent_id": child["id"]},
        headers=h,
    )
    assert r.status_code == 201
    assert len(r.json()["path"]) == 500


async def test_create_category_path_over_500_chars_returns_422(
    client: AsyncClient, make_auth: AuthFactory
) -> None:
    h = make_auth(uuid4())
    root = (
        await client.post("/api/v1/categories", json={"name": "r" * 200}, headers=h)
    ).json()
    child = (
        await client.post(
            "/api/v1/categories",
            json={"name": "c" * 99, "parent_id": root["id"]},
            headers=h,
        )
    ).json()
    assert len(child["path"]) == 300
    r = await client.post(
        "/api/v1/categories",
        json={"name": "g" * 200, "parent_id": child["id"]},
        headers=h,
    )
    assert r.status_code == 422
    assert r.json() == {
        "code": "CATEGORY_PATH_TOO_LONG",
        "message": "类目路径长度超过 500 字符限制",
    }
    listing = await client.get("/api/v1/categories", headers=h)
    assert [c["name"] for c in listing.json()] == ["r" * 200, "c" * 99]


async def test_create_category_unknown_parent_404(
    client: AsyncClient, make_auth: AuthFactory
) -> None:
    r = await client.post(
        "/api/v1/categories",
        json={"name": "X", "parent_id": str(uuid4())},
        headers=make_auth(uuid4()),
    )
    assert r.status_code == 404


async def test_missing_permission_returns_403(
    client: AsyncClient, make_auth: AuthFactory
) -> None:
    r = await client.post(
        "/api/v1/categories",
        json={"name": "X"},
        headers=make_auth(uuid4(), ("product:read",)),
    )
    assert r.status_code == 403


async def test_categories_are_tenant_isolated(
    client: AsyncClient, make_auth: AuthFactory
) -> None:
    await client.post("/api/v1/categories", json={"name": "A"}, headers=make_auth(uuid4()))
    r = await client.get("/api/v1/categories", headers=make_auth(uuid4()))
    assert r.json() == []


async def test_attributes_create_and_list(
    client: AsyncClient, make_auth: AuthFactory
) -> None:
    h = make_auth(uuid4())
    cat = (await client.post("/api/v1/categories", json={"name": "C"}, headers=h)).json()
    r = await client.post(
        f"/api/v1/categories/{cat['id']}/attributes",
        json={"name": "Color", "type": "select", "required": True},
        headers=h,
    )
    assert r.status_code == 201 and r.json()["required"] is True
    listing = await client.get(f"/api/v1/categories/{cat['id']}/attributes", headers=h)
    assert len(listing.json()) == 1


async def test_create_attribute_unknown_category_404(
    client: AsyncClient, make_auth: AuthFactory
) -> None:
    h = make_auth(uuid4())
    r = await client.post(
        f"/api/v1/categories/{uuid4()}/attributes",
        json={"name": "Color", "type": "text"},
        headers=h,
    )
    assert r.status_code == 404
