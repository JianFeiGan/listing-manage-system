from datetime import UTC, datetime, timedelta
from uuid import uuid4

import jwt
import pytest
from fastapi import Depends, FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient
from lms_shared.auth import (
    CurrentUser,
    decode_token,
    parse_bearer_token,
    require_internal_token,
    require_permission,
)
from lms_shared.errors import AppError, UnauthenticatedError


@pytest.fixture(autouse=True)
def _env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://u:p@localhost:5432/db")
    monkeypatch.setenv("REDIS_URL", "redis://localhost:6379/0")
    monkeypatch.setenv("RABBITMQ_URL", "amqp://guest:guest@localhost:5672/")
    monkeypatch.setenv("JWT_SECRET", "x" * 32)
    monkeypatch.setenv("JWT_ALGORITHM", "HS256")


def _make_token(**claims: object) -> str:
    now = datetime.now(UTC)
    return jwt.encode(
        {"iat": now, "exp": now + timedelta(minutes=5), **claims},
        "x" * 32,
        algorithm="HS256",
    )


def test_decode_token_returns_payload() -> None:
    sub, tid = uuid4(), uuid4()
    token = _make_token(
        sub=str(sub), tenant_id=str(tid), type="access", permissions=["product:read"]
    )
    payload = decode_token(token)
    assert payload.sub == sub and payload.tenant_id == tid
    assert payload.type == "access" and payload.permissions == ["product:read"]
    assert payload.scope is None


def test_decode_token_rejects_bad_signature() -> None:
    token = jwt.encode({"sub": str(uuid4()), "type": "access"}, "wrong", algorithm="HS256")
    with pytest.raises(UnauthenticatedError):
        decode_token(token)


def test_decode_token_rejects_unknown_type() -> None:
    token = _make_token(sub=str(uuid4()), tenant_id=str(uuid4()), type="id")
    with pytest.raises(UnauthenticatedError):
        decode_token(token)


def test_parse_bearer_token_rejects_missing_header() -> None:
    with pytest.raises(UnauthenticatedError):
        parse_bearer_token(None)
    with pytest.raises(UnauthenticatedError):
        parse_bearer_token("Basic abc")


def _app() -> FastAPI:
    app = FastAPI()

    @app.exception_handler(AppError)
    async def _handle_app_error(request: Request, exc: AppError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={"code": exc.code, "message": exc.message},
        )

    @app.get("/me")
    def me(
        user: CurrentUser = Depends(require_permission("product:read")),  # noqa: B008
    ) -> dict[str, str]:
        return {"user_id": str(user.user_id)}

    return app


def test_require_permission_rejects_missing_permission() -> None:
    token = _make_token(
        sub=str(uuid4()),
        tenant_id=str(uuid4()),
        type="access",
        permissions=["audit:read"],
    )
    resp = TestClient(_app()).get("/me", headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 403


def test_require_permission_allows_granted_permission() -> None:
    token = _make_token(
        sub=str(uuid4()),
        tenant_id=str(uuid4()),
        type="access",
        permissions=["product:read"],
    )
    resp = TestClient(_app()).get("/me", headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 200


def test_get_current_user_rejects_refresh_platform_and_tenantless_tokens() -> None:
    refresh = _make_token(sub=str(uuid4()), tenant_id=str(uuid4()), type="refresh")
    platform = _make_token(sub=str(uuid4()), type="access", scope="platform")
    no_tenant = _make_token(sub=str(uuid4()), type="access")
    for token in (refresh, platform, no_tenant):
        resp = TestClient(_app()).get("/me", headers={"Authorization": f"Bearer {token}"})
        assert resp.status_code == 401


def _internal_app() -> FastAPI:
    app = FastAPI()

    @app.exception_handler(AppError)
    async def _handle_app_error(request: Request, exc: AppError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={"code": exc.code, "message": exc.message},
        )

    @app.get("/internal/ping")
    def ping(_: None = Depends(require_internal_token)) -> dict[str, str]:  # noqa: B008
        return {"ok": "yes"}

    return app


def test_require_internal_token_accepts_matching_and_rejects_missing_or_wrong(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("INTERNAL_API_TOKEN", "test-internal-token")
    client = TestClient(_internal_app())
    headers = {"X-Internal-Token": "test-internal-token"}
    assert client.get("/internal/ping", headers=headers).status_code == 200
    assert client.get("/internal/ping").status_code == 401
    assert client.get("/internal/ping", headers={"X-Internal-Token": "wrong"}).status_code == 401

    # 未配置 INTERNAL_API_TOKEN 时即使带头也一律 401（无 dev 旁路）
    monkeypatch.delenv("INTERNAL_API_TOKEN")
    assert client.get("/internal/ping", headers=headers).status_code == 401


def test_require_internal_token_rejects_blank_config_and_blank_header(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = TestClient(_internal_app())
    # 空串/空白 env 视同未配置：携带空值头也必须 401（不得 fail-open）
    for blank in ("", "   "):
        monkeypatch.setenv("INTERNAL_API_TOKEN", blank)
        assert (
            client.get("/internal/ping", headers={"X-Internal-Token": ""}).status_code == 401
        )
        assert (
            client.get("/internal/ping", headers={"X-Internal-Token": blank}).status_code == 401
        )


def test_require_internal_token_rejects_non_ascii_header(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("INTERNAL_API_TOKEN", "test-internal-token")
    # 非 ASCII 令牌应返回 401，而不是 compare_digest 对非 ASCII str 抛 TypeError
    with pytest.raises(UnauthenticatedError):
        require_internal_token(x_internal_token="令牌")
