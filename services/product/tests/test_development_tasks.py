from __future__ import annotations

from collections.abc import Callable
from uuid import uuid4

from httpx import AsyncClient

AuthFactory = Callable[..., dict[str, str]]


async def _create_project(client: AsyncClient, h: dict[str, str]) -> str:
    r = await client.post("/api/v1/development-projects", json={"name": "P"}, headers=h)
    assert r.status_code == 201
    return str(r.json()["id"])


async def test_create_and_patch_development_task(
    client: AsyncClient, make_auth: AuthFactory
) -> None:
    h = make_auth(uuid4())
    project_id = await _create_project(client, h)
    r = await client.post(
        "/api/v1/development-tasks",
        json={"project_id": project_id, "title": "Design sample"},
        headers=h,
    )
    assert r.status_code == 201
    task = r.json()
    assert task["status"] == "todo" and task["project_id"] == project_id
    assert task["title"] == "Design sample"
    assert task["assignee_id"] is None and task["due_at"] is None
    assignee = str(uuid4())
    r = await client.patch(
        f"/api/v1/development-tasks/{task['id']}",
        json={"status": "done", "assignee_id": assignee, "due_at": "2027-02-01T10:00:00Z"},
        headers=h,
    )
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "done" and body["assignee_id"] == assignee
    assert body["due_at"].startswith("2027-02-01T10:00:00")
    listing = (
        await client.get(
            "/api/v1/development-tasks", params={"project_id": project_id}, headers=h
        )
    ).json()
    assert listing["total"] == 1 and listing["page"] == 1 and listing["page_size"] == 20
    assert listing["items"][0]["id"] == task["id"]
    bad = await client.patch(
        f"/api/v1/development-tasks/{task['id']}", json={"status": "bogus"}, headers=h
    )
    assert bad.status_code == 422


async def test_task_unknown_project_404(client: AsyncClient, make_auth: AuthFactory) -> None:
    h = make_auth(uuid4())
    r = await client.post(
        "/api/v1/development-tasks",
        json={"project_id": str(uuid4()), "title": "T"},
        headers=h,
    )
    assert r.status_code == 404
    r = await client.patch(
        f"/api/v1/development-tasks/{uuid4()}", json={"title": "X"}, headers=h
    )
    assert r.status_code == 404


async def test_tasks_tenant_isolated(client: AsyncClient, make_auth: AuthFactory) -> None:
    h = make_auth(uuid4())
    project_id = await _create_project(client, h)
    task = (
        await client.post(
            "/api/v1/development-tasks",
            json={"project_id": project_id, "title": "T"},
            headers=h,
        )
    ).json()
    other = make_auth(uuid4())
    listing = (await client.get("/api/v1/development-tasks", headers=other)).json()
    assert listing["items"] == [] and listing["total"] == 0
    r = await client.patch(
        f"/api/v1/development-tasks/{task['id']}", json={"title": "X"}, headers=other
    )
    assert r.status_code == 404


async def test_tasks_require_write_permission_403(
    client: AsyncClient, make_auth: AuthFactory
) -> None:
    tid = uuid4()
    h = make_auth(tid)
    project_id = await _create_project(client, h)
    task = (
        await client.post(
            "/api/v1/development-tasks",
            json={"project_id": project_id, "title": "T"},
            headers=h,
        )
    ).json()
    ro = make_auth(tid, ("product:read",))
    r = await client.post(
        "/api/v1/development-tasks",
        json={"project_id": project_id, "title": "T2"},
        headers=ro,
    )
    assert r.status_code == 403
    r = await client.patch(
        f"/api/v1/development-tasks/{task['id']}", json={"status": "done"}, headers=ro
    )
    assert r.status_code == 403
    assert (await client.get("/api/v1/development-tasks", headers=ro)).status_code == 200
