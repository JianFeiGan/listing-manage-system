from __future__ import annotations

from collections.abc import Callable
from uuid import UUID, uuid4

from httpx import AsyncClient
from lms_shared.db import set_tenant
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

AuthFactory = Callable[..., dict[str, str]]


async def test_full_product_development_flow(
    client: AsyncClient, make_auth: AuthFactory
) -> None:
    tid, h = uuid4(), None
    h = make_auth(tid)
    p = (
        await client.post(
            "/api/v1/development-projects",
            json={"name": "Widget", "target_market": "US", "target_price": 19.9},
            headers=h,
        )
    ).json()
    assert p["status"] == "draft"
    for action in ("start", "submit_review"):
        r = await client.post(
            f"/api/v1/development-projects/{p['id']}/transitions",
            json={"action": action},
            headers=h,
        )
        assert r.status_code == 200
    r = await client.post(
        f"/api/v1/development-projects/{p['id']}/transitions",
        json={"action": "approve", "comment": "ok"},
        headers=h,
    )
    assert r.json()["status"] == "approved"
    reviews = (
        await client.get(f"/api/v1/development-projects/{p['id']}/reviews", headers=h)
    ).json()
    assert len(reviews) == 1
    assert reviews[0]["decision"] == "approved" and reviews[0]["comment"] == "ok"
    r = await client.post(
        f"/api/v1/development-projects/{p['id']}/transitions",
        json={
            "action": "convert",
            "spu_code": "SPU-001",
            "spu_name": "Widget",
            "sku_codes": ["SKU-001"],
        },
        headers=h,
    )
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "converted" and body["spu_id"] and len(body["sku_ids"]) == 1


async def test_convert_creates_draft_spu_and_skus(
    client: AsyncClient,
    make_auth: AuthFactory,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    tid = uuid4()
    h = make_auth(tid)
    p = (await client.post("/api/v1/development-projects", json={"name": "G"}, headers=h)).json()
    for action in ("start", "submit_review", "approve"):
        await client.post(
            f"/api/v1/development-projects/{p['id']}/transitions",
            json={"action": action},
            headers=h,
        )
    r = await client.post(
        f"/api/v1/development-projects/{p['id']}/transitions",
        json={
            "action": "convert",
            "spu_code": "SPU-100",
            "spu_name": "Gadget",
            "sku_codes": ["SKU-100-A", "SKU-100-B"],
        },
        headers=h,
    )
    assert r.status_code == 200
    body = r.json()
    assert len(body["sku_ids"]) == 2
    async with session_factory() as s:
        await set_tenant(s, tid)
        spu = (
            await s.execute(
                text("SELECT code, name, status FROM product.spu WHERE id = :id"),
                {"id": body["spu_id"]},
            )
        ).one()
        assert tuple(spu) == ("SPU-100", "Gadget", "draft")
        skus = (
            await s.execute(
                text("SELECT spu_id, code, status FROM product.sku ORDER BY code"),
                {},
            )
        ).all()
        assert [tuple(row) for row in skus] == [
            (UUID(body["spu_id"]), "SKU-100-A", "draft"),
            (UUID(body["spu_id"]), "SKU-100-B", "draft"),
        ]


async def test_illegal_transition_and_duplicate_convert_return_409(
    client: AsyncClient, make_auth: AuthFactory
) -> None:
    h = make_auth(uuid4())
    p = (await client.post("/api/v1/development-projects", json={"name": "A"}, headers=h)).json()
    r = await client.post(
        f"/api/v1/development-projects/{p['id']}/transitions",
        json={"action": "convert", "spu_code": "S", "spu_name": "N", "sku_codes": ["K"]},
        headers=h,
    )
    assert r.status_code == 409
    for action in ("start", "submit_review", "approve"):
        assert (
            await client.post(
                f"/api/v1/development-projects/{p['id']}/transitions",
                json={"action": action},
                headers=h,
            )
        ).status_code == 200
    first = await client.post(
        f"/api/v1/development-projects/{p['id']}/transitions",
        json={"action": "convert", "spu_code": "S", "spu_name": "N", "sku_codes": ["K"]},
        headers=h,
    )
    assert first.status_code == 200
    again = await client.post(
        f"/api/v1/development-projects/{p['id']}/transitions",
        json={"action": "convert", "spu_code": "S2", "spu_name": "N2", "sku_codes": ["K2"]},
        headers=h,
    )
    assert again.status_code == 409


async def test_convert_duplicate_codes_409_and_missing_fields_422(
    client: AsyncClient, make_auth: AuthFactory
) -> None:
    h = make_auth(uuid4())

    async def _approved_project(name: str) -> str:
        p = (
            await client.post("/api/v1/development-projects", json={"name": name}, headers=h)
        ).json()
        for action in ("start", "submit_review", "approve"):
            await client.post(
                f"/api/v1/development-projects/{p['id']}/transitions",
                json={"action": action},
                headers=h,
            )
        return str(p["id"])

    first = await _approved_project("A")
    r = await client.post(
        f"/api/v1/development-projects/{first}/transitions",
        json={
            "action": "convert",
            "spu_code": "SPU-DUP",
            "spu_name": "N",
            "sku_codes": ["SKU-DUP"],
        },
        headers=h,
    )
    assert r.status_code == 200

    dup_spu = await _approved_project("B")
    r = await client.post(
        f"/api/v1/development-projects/{dup_spu}/transitions",
        json={"action": "convert", "spu_code": "SPU-DUP", "spu_name": "N", "sku_codes": ["SKU-B"]},
        headers=h,
    )
    assert r.status_code == 409

    dup_sku = await _approved_project("C")
    r = await client.post(
        f"/api/v1/development-projects/{dup_sku}/transitions",
        json={"action": "convert", "spu_code": "SPU-C", "spu_name": "N", "sku_codes": ["SKU-DUP"]},
        headers=h,
    )
    assert r.status_code == 409
    # 冲突回滚后项目仍为 approved
    detail = await client.get(f"/api/v1/development-projects/{dup_sku}", headers=h)
    assert detail.json()["status"] == "approved"

    # convert 缺字段 → 422
    r = await client.post(
        f"/api/v1/development-projects/{dup_sku}/transitions",
        json={"action": "convert", "spu_code": "SPU-X"},
        headers=h,
    )
    assert r.status_code == 422


async def test_development_project_is_tenant_isolated(
    client: AsyncClient, make_auth: AuthFactory
) -> None:
    h = make_auth(uuid4())
    p = (
        await client.post("/api/v1/development-projects", json={"name": "A"}, headers=h)
    ).json()
    other = make_auth(uuid4())
    r = await client.get(f"/api/v1/development-projects/{p['id']}", headers=other)
    assert r.status_code == 404
    listing = (await client.get("/api/v1/development-projects", headers=other)).json()
    assert listing["items"] == [] and listing["total"] == 0
    assert (
        await client.patch(
            f"/api/v1/development-projects/{p['id']}", json={"name": "B"}, headers=other
        )
    ).status_code == 404
    assert (
        await client.post(
            f"/api/v1/development-projects/{p['id']}/transitions",
            json={"action": "start"},
            headers=other,
        )
    ).status_code == 404
    assert (
        await client.get(f"/api/v1/development-projects/{p['id']}/reviews", headers=other)
    ).status_code == 404


async def test_read_only_token_cannot_transition_403(
    client: AsyncClient, make_auth: AuthFactory
) -> None:
    tid = uuid4()
    h = make_auth(tid)
    p = (await client.post("/api/v1/development-projects", json={"name": "A"}, headers=h)).json()
    ro = make_auth(tid, ("product:read",))
    r = await client.post(
        f"/api/v1/development-projects/{p['id']}/transitions",
        json={"action": "start"},
        headers=ro,
    )
    assert r.status_code == 403
    assert (
        await client.post("/api/v1/development-projects", json={"name": "B"}, headers=ro)
    ).status_code == 403
    assert (
        await client.patch(
            f"/api/v1/development-projects/{p['id']}", json={"name": "B"}, headers=ro
        )
    ).status_code == 403
    assert (
        await client.get(f"/api/v1/development-projects/{p['id']}", headers=ro)
    ).status_code == 200


async def test_list_filter_keyword_status_and_pagination(
    client: AsyncClient, make_auth: AuthFactory
) -> None:
    h = make_auth(uuid4())
    ids: list[str] = []
    for name in ("Alpha Widget", "Beta Widget", "Gamma Gadget"):
        r = await client.post("/api/v1/development-projects", json={"name": name}, headers=h)
        ids.append(str(r.json()["id"]))
    await client.post(
        f"/api/v1/development-projects/{ids[0]}/transitions",
        json={"action": "start"},
        headers=h,
    )
    r = await client.get("/api/v1/development-projects", params={"keyword": "widget"}, headers=h)
    assert r.json()["total"] == 2
    assert {item["name"] for item in r.json()["items"]} == {"Alpha Widget", "Beta Widget"}
    r = await client.get(
        "/api/v1/development-projects", params={"status": "in_progress"}, headers=h
    )
    assert r.json()["total"] == 1 and r.json()["items"][0]["id"] == ids[0]
    page1 = (
        await client.get(
            "/api/v1/development-projects", params={"page": 1, "page_size": 2}, headers=h
        )
    ).json()
    assert page1["total"] == 3 and len(page1["items"]) == 2
    assert page1["page"] == 1 and page1["page_size"] == 2
    page2 = (
        await client.get(
            "/api/v1/development-projects", params={"page": 2, "page_size": 2}, headers=h
        )
    ).json()
    assert len(page2["items"]) == 1
    assert (
        await client.get("/api/v1/development-projects", params={"page_size": 201}, headers=h)
    ).status_code == 422


async def test_patch_and_cancel_lifecycle_guards(
    client: AsyncClient, make_auth: AuthFactory
) -> None:
    h = make_auth(uuid4())
    p = (
        await client.post(
            "/api/v1/development-projects",
            json={"name": "P", "target_market": "US"},
            headers=h,
        )
    ).json()
    r = await client.patch(
        f"/api/v1/development-projects/{p['id']}",
        json={"name": "P2", "target_price": 12.5, "owner_id": str(uuid4())},
        headers=h,
    )
    assert r.status_code == 200
    body = r.json()
    assert body["name"] == "P2" and body["target_market"] == "US"
    assert body["target_price"] is not None and body["owner_id"] is not None
    r = await client.post(
        f"/api/v1/development-projects/{p['id']}/transitions",
        json={"action": "cancel"},
        headers=h,
    )
    assert r.status_code == 200 and r.json()["status"] == "cancelled"
    assert (
        await client.patch(
            f"/api/v1/development-projects/{p['id']}", json={"name": "X"}, headers=h
        )
    ).status_code == 409
    r = await client.post(
        f"/api/v1/development-projects/{p['id']}/transitions",
        json={"action": "start"},
        headers=h,
    )
    assert r.status_code == 409


async def test_reject_writes_review_record_and_blocks_transitions(
    client: AsyncClient, make_auth: AuthFactory
) -> None:
    h = make_auth(uuid4())
    p = (await client.post("/api/v1/development-projects", json={"name": "R"}, headers=h)).json()
    for action in ("start", "submit_review"):
        await client.post(
            f"/api/v1/development-projects/{p['id']}/transitions",
            json={"action": action},
            headers=h,
        )
    r = await client.post(
        f"/api/v1/development-projects/{p['id']}/transitions",
        json={"action": "reject", "comment": "not ready"},
        headers=h,
    )
    assert r.status_code == 200 and r.json()["status"] == "rejected"
    reviews = (
        await client.get(f"/api/v1/development-projects/{p['id']}/reviews", headers=h)
    ).json()
    assert len(reviews) == 1
    assert reviews[0]["decision"] == "rejected" and reviews[0]["comment"] == "not ready"
    r2 = await client.post(
        f"/api/v1/development-projects/{p['id']}/transitions",
        json={"action": "approve"},
        headers=h,
    )
    assert r2.status_code == 409
