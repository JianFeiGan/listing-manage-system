from __future__ import annotations

from collections.abc import Callable
from uuid import uuid4

from httpx import AsyncClient

AuthFactory = Callable[..., dict[str, str]]


async def _create_project(client: AsyncClient, h: dict[str, str]) -> str:
    r = await client.post("/api/v1/development-projects", json={"name": "P"}, headers=h)
    assert r.status_code == 201
    return str(r.json()["id"])


async def test_sample_create_and_patch_status(
    client: AsyncClient, make_auth: AuthFactory
) -> None:
    h = make_auth(uuid4())
    project_id = await _create_project(client, h)
    r = await client.post(
        f"/api/v1/development-projects/{project_id}/samples",
        json={"stage": "evt"},
        headers=h,
    )
    assert r.status_code == 201
    sample = r.json()
    assert sample["status"] == "requested" and sample["stage"] == "evt"
    assert sample["result"] is None and sample["project_id"] == project_id
    r = await client.patch(
        f"/api/v1/samples/{sample['id']}",
        json={"status": "accepted", "result": "looks good"},
        headers=h,
    )
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "accepted" and body["result"] == "looks good"
    listing = (
        await client.get(f"/api/v1/development-projects/{project_id}/samples", headers=h)
    ).json()
    assert len(listing) == 1 and listing[0]["id"] == sample["id"]
    bad = await client.patch(
        f"/api/v1/samples/{sample['id']}", json={"status": "lost"}, headers=h
    )
    assert bad.status_code == 422


async def test_sample_create_unknown_project_404(
    client: AsyncClient, make_auth: AuthFactory
) -> None:
    h = make_auth(uuid4())
    r = await client.post(
        f"/api/v1/development-projects/{uuid4()}/samples",
        json={"stage": "evt"},
        headers=h,
    )
    assert r.status_code == 404
    r = await client.patch(
        f"/api/v1/samples/{uuid4()}", json={"status": "shipped"}, headers=h
    )
    assert r.status_code == 404


async def test_samples_tenant_isolated(client: AsyncClient, make_auth: AuthFactory) -> None:
    h = make_auth(uuid4())
    project_id = await _create_project(client, h)
    sample = (
        await client.post(
            f"/api/v1/development-projects/{project_id}/samples",
            json={"stage": "evt"},
            headers=h,
        )
    ).json()
    other = make_auth(uuid4())
    r = await client.get(f"/api/v1/development-projects/{project_id}/samples", headers=other)
    assert r.status_code == 404
    r = await client.post(
        f"/api/v1/development-projects/{project_id}/samples",
        json={"stage": "x"},
        headers=other,
    )
    assert r.status_code == 404
    r = await client.patch(
        f"/api/v1/samples/{sample['id']}", json={"status": "shipped"}, headers=other
    )
    assert r.status_code == 404


async def test_samples_require_write_permission_403(
    client: AsyncClient, make_auth: AuthFactory
) -> None:
    tid = uuid4()
    h = make_auth(tid)
    project_id = await _create_project(client, h)
    ro = make_auth(tid, ("product:read",))
    r = await client.post(
        f"/api/v1/development-projects/{project_id}/samples",
        json={"stage": "evt"},
        headers=ro,
    )
    assert r.status_code == 403
    sample = (
        await client.post(
            f"/api/v1/development-projects/{project_id}/samples",
            json={"stage": "evt"},
            headers=h,
        )
    ).json()
    r = await client.patch(
        f"/api/v1/samples/{sample['id']}", json={"status": "shipped"}, headers=ro
    )
    assert r.status_code == 403
    r = await client.get(f"/api/v1/development-projects/{project_id}/samples", headers=ro)
    assert r.status_code == 200
