from __future__ import annotations

from collections.abc import Callable
from uuid import uuid4

from httpx import AsyncClient

AuthFactory = Callable[..., dict[str, str]]


async def test_spu_crud_pagination_and_duplicate_code_409(
    client: AsyncClient, make_auth: AuthFactory
) -> None:
    h = make_auth(uuid4())
    cat = (await client.post("/api/v1/categories", json={"name": "Electronics"}, headers=h)).json()
    r = await client.post(
        "/api/v1/spus",
        json={"code": "SPU-001", "name": "Phone", "category_id": cat["id"]},
        headers=h,
    )
    assert r.status_code == 201
    spu = r.json()
    assert spu["status"] == "draft" and spu["code"] == "SPU-001"
    assert spu["category_id"] == cat["id"]
    dup = await client.post(
        "/api/v1/spus", json={"code": "SPU-001", "name": "Other"}, headers=h
    )
    assert dup.status_code == 409
    missing_cat = await client.post(
        "/api/v1/spus",
        json={"code": "SPU-CAT", "name": "X", "category_id": str(uuid4())},
        headers=h,
    )
    assert missing_cat.status_code == 404
    other = make_auth(uuid4())
    r = await client.post("/api/v1/spus", json={"code": "SPU-001", "name": "Other"}, headers=other)
    assert r.status_code == 201
    for i in range(2):
        r = await client.post(
            "/api/v1/spus", json={"code": f"SPU-10{i}", "name": f"Widget {i}"}, headers=h
        )
        assert r.status_code == 201
    page = (
        await client.get("/api/v1/spus", params={"page": 1, "page_size": 2}, headers=h)
    ).json()
    assert page["total"] == 3 and len(page["items"]) == 2
    assert page["page"] == 1 and page["page_size"] == 2
    page2 = (
        await client.get("/api/v1/spus", params={"page": 2, "page_size": 2}, headers=h)
    ).json()
    assert len(page2["items"]) == 1
    by_kw = (await client.get("/api/v1/spus", params={"keyword": "widget"}, headers=h)).json()
    assert by_kw["total"] == 2
    by_status = (
        await client.get("/api/v1/spus", params={"status": "on_sale"}, headers=h)
    ).json()
    assert by_status["total"] == 0
    assert (
        await client.get("/api/v1/spus", params={"page_size": 201}, headers=h)
    ).status_code == 422
    detail = await client.get(f"/api/v1/spus/{spu['id']}", headers=h)
    assert detail.status_code == 200 and detail.json()["code"] == "SPU-001"
    r = await client.patch(f"/api/v1/spus/{spu['id']}", json={"name": "Phone 2"}, headers=h)
    assert r.status_code == 200 and r.json()["name"] == "Phone 2"
    assert (await client.get(f"/api/v1/spus/{spu['id']}", headers=other)).status_code == 404


async def test_sku_create_patch_and_duplicate_409(
    client: AsyncClient, make_auth: AuthFactory
) -> None:
    h = make_auth(uuid4())
    spu = (await client.post("/api/v1/spus", json={"code": "SPU-1", "name": "P"}, headers=h)).json()
    r = await client.post(
        f"/api/v1/spus/{spu['id']}/skus",
        json={"code": "SKU-1", "barcode": "690123", "spec": {"color": "red"}},
        headers=h,
    )
    assert r.status_code == 201
    sku = r.json()
    assert sku["status"] == "draft" and sku["spu_id"] == spu["id"]
    assert sku["barcode"] == "690123" and sku["spec"] == {"color": "red"}
    dup = await client.post(f"/api/v1/spus/{spu['id']}/skus", json={"code": "SKU-1"}, headers=h)
    assert dup.status_code == 409
    r2 = await client.post(f"/api/v1/spus/{spu['id']}/skus", json={"code": "SKU-2"}, headers=h)
    assert r2.status_code == 201 and r2.json()["spec"] == {} and r2.json()["barcode"] is None
    listing = (await client.get(f"/api/v1/spus/{spu['id']}/skus", headers=h)).json()
    assert len(listing) == 2
    r = await client.patch(
        f"/api/v1/skus/{sku['id']}",
        json={"barcode": "999", "spec": {"size": "L"}, "status": "on_sale"},
        headers=h,
    )
    assert r.status_code == 200
    body = r.json()
    assert body["barcode"] == "999" and body["spec"] == {"size": "L"}
    assert body["status"] == "on_sale"
    assert (
        await client.post(f"/api/v1/spus/{uuid4()}/skus", json={"code": "SKU-X"}, headers=h)
    ).status_code == 404
    assert (
        await client.patch(f"/api/v1/skus/{uuid4()}", json={"barcode": "1"}, headers=h)
    ).status_code == 404


async def test_sku_update_status_rejects_null_empty_and_too_long(
    client: AsyncClient, make_auth: AuthFactory
) -> None:
    h = make_auth(uuid4())
    spu = (
        await client.post(
            "/api/v1/spus", json={"code": "SPU-V", "name": "V"}, headers=h
        )
    ).json()
    sku = (
        await client.post(f"/api/v1/spus/{spu['id']}/skus", json={"code": "SKU-V"}, headers=h)
    ).json()
    for payload in ({"status": None}, {"status": ""}, {"status": "x" * 33}):
        r = await client.patch(f"/api/v1/skus/{sku['id']}", json=payload, headers=h)
        assert r.status_code == 422, payload
        listing = (await client.get(f"/api/v1/spus/{spu['id']}/skus", headers=h)).json()
        current = next(item for item in listing if item["id"] == sku["id"])
        assert current["status"] == "draft"


async def test_images_sorted_listing(client: AsyncClient, make_auth: AuthFactory) -> None:
    h = make_auth(uuid4())
    spu = (
        await client.post("/api/v1/spus", json={"code": "SPU-IMG", "name": "Img"}, headers=h)
    ).json()
    for url, sort in (("https://img/2.png", 2), ("https://img/0.png", 0), ("https://img/1.png", 1)):
        r = await client.post(
            f"/api/v1/spus/{spu['id']}/images", json={"url": url, "sort": sort}, headers=h
        )
        assert r.status_code == 201
        assert r.json()["kind"] == "main" and r.json()["spu_id"] == spu["id"]
    listing = (await client.get(f"/api/v1/spus/{spu['id']}/images", headers=h)).json()
    assert [img["sort"] for img in listing] == [0, 1, 2]
    assert [img["url"] for img in listing] == [
        "https://img/0.png",
        "https://img/1.png",
        "https://img/2.png",
    ]
    assert (await client.get(f"/api/v1/spus/{uuid4()}/images", headers=h)).status_code == 404
    r = await client.post(
        f"/api/v1/spus/{uuid4()}/images", json={"url": "https://x/y.png"}, headers=h
    )
    assert r.status_code == 404


async def test_image_sort_out_of_range_returns_422(
    client: AsyncClient, make_auth: AuthFactory
) -> None:
    h = make_auth(uuid4())
    spu = (
        await client.post("/api/v1/spus", json={"code": "SPU-SORT", "name": "Sort"}, headers=h)
    ).json()
    for bad_sort in (-1, 2**31):
        r = await client.post(
            f"/api/v1/spus/{spu['id']}/images",
            json={"url": "https://img/x.png", "sort": bad_sort},
            headers=h,
        )
        assert r.status_code == 422, bad_sort
    ok = await client.post(
        f"/api/v1/spus/{spu['id']}/images",
        json={"url": "https://img/x.png", "sort": 2**31 - 1},
        headers=h,
    )
    assert ok.status_code == 201 and ok.json()["sort"] == 2_147_483_647
    listing = (await client.get(f"/api/v1/spus/{spu['id']}/images", headers=h)).json()
    assert len(listing) == 1


async def test_channel_mapping_create_duplicate_409_and_put(
    client: AsyncClient, make_auth: AuthFactory
) -> None:
    h = make_auth(uuid4())
    spu = (await client.post("/api/v1/spus", json={"code": "SPU-M", "name": "M"}, headers=h)).json()
    r = await client.post(
        "/api/v1/channel-mappings",
        json={"spu_id": spu["id"], "platform": "amazon", "channel_fields": {"asin": "B0"}},
        headers=h,
    )
    assert r.status_code == 201
    mapping = r.json()
    assert mapping["platform"] == "amazon" and mapping["channel_fields"] == {"asin": "B0"}
    dup = await client.post(
        "/api/v1/channel-mappings",
        json={"spu_id": spu["id"], "platform": "amazon", "channel_fields": {}},
        headers=h,
    )
    assert dup.status_code == 409
    bad = await client.post(
        "/api/v1/channel-mappings",
        json={"spu_id": spu["id"], "platform": "shopee", "channel_fields": {}},
        headers=h,
    )
    assert bad.status_code == 422
    missing = await client.post(
        "/api/v1/channel-mappings",
        json={"spu_id": str(uuid4()), "platform": "ebay", "channel_fields": {}},
        headers=h,
    )
    assert missing.status_code == 404
    r = await client.put(
        f"/api/v1/channel-mappings/{mapping['id']}",
        json={"channel_fields": {"asin": "B1", "title": "T"}},
        headers=h,
    )
    assert r.status_code == 200
    assert r.json()["channel_fields"] == {"asin": "B1", "title": "T"}
    listing = (
        await client.get("/api/v1/channel-mappings", params={"spu_id": spu["id"]}, headers=h)
    ).json()
    assert len(listing) == 1 and listing[0]["id"] == mapping["id"]
    r = await client.put(
        f"/api/v1/channel-mappings/{uuid4()}", json={"channel_fields": {}}, headers=h
    )
    assert r.status_code == 404
    other = make_auth(uuid4())
    listing = (
        await client.get("/api/v1/channel-mappings", params={"spu_id": spu["id"]}, headers=other)
    ).json()
    assert listing == []
    r = await client.put(
        f"/api/v1/channel-mappings/{mapping['id']}", json={"channel_fields": {}}, headers=other
    )
    assert r.status_code == 404


async def test_spu_status_patch_and_get_404_for_other_tenant(
    client: AsyncClient, make_auth: AuthFactory
) -> None:
    h = make_auth(uuid4())
    spu = (await client.post("/api/v1/spus", json={"code": "SPU-S", "name": "S"}, headers=h)).json()
    r = await client.patch(f"/api/v1/spus/{spu['id']}", json={"status": "on_sale"}, headers=h)
    assert r.status_code == 200 and r.json()["status"] == "on_sale"
    bad = await client.patch(f"/api/v1/spus/{spu['id']}", json={"status": "bogus"}, headers=h)
    assert bad.status_code == 422
    other = make_auth(uuid4())
    r = await client.get(f"/api/v1/spus/{spu['id']}", headers=other)
    assert r.status_code == 404
    r = await client.patch(f"/api/v1/spus/{spu['id']}", json={"status": "archived"}, headers=other)
    assert r.status_code == 404
    listing = (await client.get("/api/v1/spus", headers=other)).json()
    assert listing["items"] == [] and listing["total"] == 0
    r = await client.get(f"/api/v1/spus/{spu['id']}/skus", headers=other)
    assert r.status_code == 404


async def test_spu_write_requires_permission_403(
    client: AsyncClient, make_auth: AuthFactory
) -> None:
    tid = uuid4()
    h = make_auth(tid)
    spu = (await client.post("/api/v1/spus", json={"code": "SPU-P", "name": "P"}, headers=h)).json()
    sku = (
        await client.post(f"/api/v1/spus/{spu['id']}/skus", json={"code": "SKU-P"}, headers=h)
    ).json()
    mapping = (
        await client.post(
            "/api/v1/channel-mappings",
            json={"spu_id": spu["id"], "platform": "temu", "channel_fields": {}},
            headers=h,
        )
    ).json()
    ro = make_auth(tid, ("product:read",))
    r = await client.post("/api/v1/spus", json={"code": "SPU-R", "name": "R"}, headers=ro)
    assert r.status_code == 403
    r = await client.patch(f"/api/v1/spus/{spu['id']}", json={"name": "X"}, headers=ro)
    assert r.status_code == 403
    r = await client.post(f"/api/v1/spus/{spu['id']}/skus", json={"code": "SKU-R"}, headers=ro)
    assert r.status_code == 403
    r = await client.patch(f"/api/v1/skus/{sku['id']}", json={"barcode": "1"}, headers=ro)
    assert r.status_code == 403
    r = await client.post(
        f"/api/v1/spus/{spu['id']}/images", json={"url": "https://x/y.png"}, headers=ro
    )
    assert r.status_code == 403
    r = await client.post(
        "/api/v1/channel-mappings",
        json={"spu_id": spu["id"], "platform": "amazon", "channel_fields": {}},
        headers=ro,
    )
    assert r.status_code == 403
    r = await client.put(
        f"/api/v1/channel-mappings/{mapping['id']}", json={"channel_fields": {}}, headers=ro
    )
    assert r.status_code == 403
    assert (await client.get(f"/api/v1/spus/{spu['id']}", headers=ro)).status_code == 200
    assert (await client.get(f"/api/v1/spus/{spu['id']}/skus", headers=ro)).status_code == 200
    assert (await client.get(f"/api/v1/spus/{spu['id']}/images", headers=ro)).status_code == 200
    assert (await client.get("/api/v1/channel-mappings", headers=ro)).status_code == 200
