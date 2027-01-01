from __future__ import annotations

import os
from collections.abc import Callable
from uuid import uuid4

import pytest
from httpx import AsyncClient
from lms_platform.crypto import TokenCipher
from lms_shared.db import set_tenant
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

AuthFactory = Callable[..., dict[str, str]]


def test_invalid_cipher_key_raises_value_error() -> None:
    with pytest.raises(ValueError):
        TokenCipher("not-a-valid-fernet-key")


async def test_credentials_are_encrypted_at_rest(
    client: AsyncClient,
    make_auth: AuthFactory,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    tid = uuid4()
    client_id = "cid-amazon-plain-001"
    client_secret = "cs-amazon-super-secret-001"

    r = await client.post(
        "/api/v1/platform-credentials",
        json={"platform": "amazon", "client_id": client_id, "client_secret": client_secret},
        headers=make_auth(tid),
    )
    assert r.status_code == 201
    body = r.json()
    assert set(body) == {"id", "platform", "status"}
    assert body["platform"] == "amazon" and body["status"] == "active"

    cipher = TokenCipher(os.environ["CREDENTIAL_ENCRYPTION_KEY"])
    async with session_factory() as s:
        await set_tenant(s, tid)
        # 用原生 SQL 直查，避免测试模块顶层导入 ORM 模型污染共享 Base.metadata
        row = (
            await s.execute(
                text(
                    "SELECT client_id_enc, client_secret_enc "
                    "FROM platform.credential WHERE platform = 'amazon'"
                )
            )
        ).one()
        assert row.client_id_enc != client_id
        assert row.client_secret_enc != client_secret
        assert cipher.decrypt(row.client_id_enc) == client_id
        assert cipher.decrypt(row.client_secret_enc) == client_secret


async def test_credentials_response_never_contains_secret(
    client: AsyncClient, make_auth: AuthFactory
) -> None:
    tid = uuid4()
    client_id = "cid-ebay-plain-777"
    client_secret = "cs-ebay-super-secret-777"
    h = make_auth(tid)

    r = await client.post(
        "/api/v1/platform-credentials",
        json={"platform": "ebay", "client_id": client_id, "client_secret": client_secret},
        headers=h,
    )
    assert r.status_code == 201
    assert client_secret not in r.text
    assert client_id not in r.text

    listing = await client.get("/api/v1/platform-credentials", headers=h)
    assert listing.status_code == 200
    assert listing.json() == [
        {"id": r.json()["id"], "platform": "ebay", "status": "active"}
    ]
    assert client_secret not in listing.text
    assert client_id not in listing.text
    assert "client_secret" not in listing.text and "_enc" not in listing.text


async def test_duplicate_credential_platform_409(
    client: AsyncClient, make_auth: AuthFactory
) -> None:
    tid = uuid4()
    h = make_auth(tid)
    payload = {"platform": "tiktok_shop", "client_id": "k1", "client_secret": "s1"}
    r1 = await client.post("/api/v1/platform-credentials", json=payload, headers=h)
    assert r1.status_code == 201
    r2 = await client.post("/api/v1/platform-credentials", json=payload, headers=h)
    assert r2.status_code == 409
    assert r2.json()["code"] == "CONFLICT"

    # 不同平台可分别配置
    r3 = await client.post(
        "/api/v1/platform-credentials",
        json={"platform": "temu", "client_id": "k2", "client_secret": "s2"},
        headers=h,
    )
    assert r3.status_code == 201

    # 另一租户可配置同平台凭据且互不可见
    other_tid = uuid4()
    h_other = make_auth(other_tid)
    r4 = await client.post(
        "/api/v1/platform-credentials", json=payload, headers=h_other
    )
    assert r4.status_code == 201
    other_list = await client.get("/api/v1/platform-credentials", headers=h_other)
    assert len(other_list.json()) == 1
