from __future__ import annotations

import os
from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

import fakeredis.aioredis
import httpx
import jwt
import pytest
import respx
from httpx import ASGITransport, AsyncClient

TEST_JWT_SECRET = "gateway-test-jwt-secret-0123456789abcdef"
os.environ.setdefault("JWT_SECRET", TEST_JWT_SECRET)
os.environ.setdefault("REDIS_URL", "redis://localhost:6379/0")
os.environ.setdefault("IDENTITY_URL", "http://identity.test")
os.environ.setdefault("PRODUCT_URL", "http://product.test")
os.environ.setdefault("SUPPLY_URL", "http://supply.test")
os.environ.setdefault("platform_URL", "http://platform.test")


class UpstreamStub:
    """记录 gateway 转发到上游的请求。"""

    def __init__(self, route: respx.Route) -> None:
        self._route = route

    @property
    def last_request(self) -> httpx.Request:
        assert len(self._route.calls) > 0, "上游未被调用"
        return self._route.calls.last.request

    @property
    def last_headers(self) -> httpx.Headers:
        return self.last_request.headers

    @property
    def call_count(self) -> int:
        return len(self._route.calls)


@pytest.fixture(autouse=True)
def upstream() -> Iterator[UpstreamStub]:
    """拦截所有出站请求并返回 200，默认 autouse 以免测试真实连接上游。"""
    with respx.mock(assert_all_called=False) as router:
        route = router.route()
        route.mock(return_value=httpx.Response(200, json={"ok": True}))
        yield UpstreamStub(route)


@pytest.fixture
async def client() -> AsyncIterator[AsyncClient]:
    from lms_gateway.main import app

    app.state.redis = fakeredis.aioredis.FakeRedis(decode_responses=True)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c
    await app.state.redis.aclose()


def _sign(payload: dict[str, Any], *, ttl: timedelta = timedelta(minutes=5)) -> str:
    now = datetime.now(UTC)
    claims: dict[str, Any] = {"iat": now, "exp": now + ttl, **payload}
    return jwt.encode(claims, os.environ["JWT_SECRET"], algorithm="HS256")


@pytest.fixture
def valid_token() -> str:
    return _sign(
        {
            "sub": str(uuid4()),
            "tenant_id": str(uuid4()),
            "permissions": ["member.read"],
            "type": "access",
        }
    )


@pytest.fixture
def expired_token() -> str:
    return _sign(
        {
            "sub": str(uuid4()),
            "tenant_id": str(uuid4()),
            "permissions": [],
            "type": "access",
        },
        ttl=timedelta(minutes=-5),
    )


@pytest.fixture
def platform_token() -> str:
    return _sign({"sub": str(uuid4()), "scope": "platform", "type": "access"})

@pytest.fixture
def refresh_token() -> str:
    return _sign(
        {
            "sub": str(uuid4()),
            "tenant_id": str(uuid4()),
            "type": "refresh",
        }
    )
