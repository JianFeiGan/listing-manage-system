from __future__ import annotations

import csv
import io
from collections.abc import Callable
from decimal import Decimal
from uuid import uuid4

from httpx import AsyncClient

AuthFactory = Callable[..., dict[str, str]]


def _parse_csv(text: str) -> list[list[str]]:
    return list(csv.reader(io.StringIO(text)))


async def test_spu_import_partial_success_and_failure_rows_visible(
    client: AsyncClient, make_auth: AuthFactory
) -> None:
    h = make_auth(uuid4())
    existing = await client.post(
        "/api/v1/spus", json={"code": "SPU-DUP", "name": "Existing"}, headers=h
    )
    assert existing.status_code == 201
    before = (await client.get("/api/v1/spus", headers=h)).json()["total"]

    r = await client.post(
        "/api/v1/spus/import",
        json={
            "import_key": "batch-001",
            "items": [
                {
                    "code": "SPU-NEW",
                    "name": "New Product",
                    "skus": [
                        {"code": "SKU-A"},
                        {"code": "SKU-B", "spec": {"color": "red"}},
                    ],
                },
                {"code": "SPU-DUP", "name": "Duplicate"},
                {"code": "SPU-BAD-CAT", "name": "Bad Category", "category_id": str(uuid4())},
            ],
        },
        headers=h,
    )
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["total"] == 3
    assert data["succeeded"] == 1
    assert data["failed"] == 2
    assert data["succeeded"] + data["failed"] == data["total"]
    assert data["import_key"] == "batch-001"
    assert data["import_id"]
    assert [failure["row"] for failure in data["failures"]] == [2, 3]
    assert all(failure["code"] and failure["reason"] for failure in data["failures"])
    assert data["failures"][1]["reason"] == "类目不存在"

    listing = (await client.get("/api/v1/spus", headers=h)).json()
    assert listing["total"] == before + 1
    new_spu = next(item for item in listing["items"] if item["code"] == "SPU-NEW")
    skus = (await client.get(f"/api/v1/spus/{new_spu['id']}/skus", headers=h)).json()
    assert {sku["code"] for sku in skus} == {"SKU-A", "SKU-B"}


async def test_spu_import_idempotency_key_returns_same_result(
    client: AsyncClient, make_auth: AuthFactory
) -> None:
    h = make_auth(uuid4())
    payload = {
        "import_key": "idem-001",
        "items": [{"code": "SPU-IDEM", "name": "Idempotent"}],
    }
    first = await client.post("/api/v1/spus/import", json=payload, headers=h)
    assert first.status_code == 200, first.text
    second = await client.post("/api/v1/spus/import", json=payload, headers=h)
    assert second.status_code == 200, second.text
    assert second.json()["import_id"] == first.json()["import_id"]
    assert second.json()["succeeded"] == 1
    listing = (await client.get("/api/v1/spus", headers=h)).json()
    assert listing["total"] == 1


async def test_spu_export_csv_matches_filter(
    client: AsyncClient, make_auth: AuthFactory
) -> None:
    h = make_auth(uuid4())
    imported = await client.post(
        "/api/v1/spus/import",
        json={
            "import_key": "export-001",
            "items": [
                {"code": "CSV-A", "name": "Alpha", "status": "on_sale"},
                {"code": "CSV-B", "name": "Beta", "status": "draft"},
            ],
        },
        headers=h,
    )
    assert imported.status_code == 200, imported.text

    r = await client.get("/api/v1/spus/export", headers=h)
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/csv")
    assert r.headers["content-disposition"] == "attachment; filename=spus.csv"
    rows = _parse_csv(r.text)
    assert rows[0] == [
        "id",
        "code",
        "name",
        "category_id",
        "status",
        "currency",
        "cost_price",
        "sale_price",
    ]
    assert len(rows) == 1 + 2
    assert {row[1] for row in rows[1:]} == {"CSV-A", "CSV-B"}

    filtered = await client.get(
        "/api/v1/spus/export", params={"status": "on_sale"}, headers=h
    )
    assert filtered.status_code == 200
    filtered_rows = _parse_csv(filtered.text)
    assert [row[1] for row in filtered_rows[1:]] == ["CSV-A"]
    listing = (
        await client.get("/api/v1/spus", params={"status": "on_sale"}, headers=h)
    ).json()
    assert len(filtered_rows) - 1 == listing["total"]

    by_keyword = await client.get(
        "/api/v1/spus/export", params={"keyword": "beta"}, headers=h
    )
    assert by_keyword.status_code == 200
    assert [row[1] for row in _parse_csv(by_keyword.text)[1:]] == ["CSV-B"]


async def test_spu_i18n_and_prices_roundtrip(
    client: AsyncClient, make_auth: AuthFactory
) -> None:
    h = make_auth(uuid4())
    r = await client.post(
        "/api/v1/spus",
        json={
            "code": "SPU-I18N",
            "name": "多语言商品",
            "i18n": {"en": {"name": "Phone"}, "ja": {"name": "電話"}},
            "cost_price": "10.5000",
            "sale_price": "19.9000",
            "currency": "USD",
        },
        headers=h,
    )
    assert r.status_code == 201, r.text
    created = r.json()
    assert created["i18n"] == {"en": {"name": "Phone"}, "ja": {"name": "電話"}}
    assert created["currency"] == "USD"

    detail = (await client.get(f"/api/v1/spus/{created['id']}", headers=h)).json()
    assert detail["i18n"] == {"en": {"name": "Phone"}, "ja": {"name": "電話"}}
    assert Decimal(detail["cost_price"]) == Decimal("10.5000")
    assert Decimal(detail["sale_price"]) == Decimal("19.9000")
    assert detail["currency"] == "USD"
