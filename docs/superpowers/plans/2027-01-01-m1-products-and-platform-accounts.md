# M1 商品与平台账号 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 落地 M1 里程碑：product 服务（产品开发 + 商品管理）与 platform 服务（平台账号 / 店铺 / 授权 / 凭据 / 适配器 + 4 平台连接器），gateway 按路径前缀路由到新服务，部署脚手架与文档同步。验收：**产品开发 → SPU/SKU 全流程；4 平台店铺授权、token 自动刷新**。

**Architecture:** 两个新 FastAPI 服务，各自 `services/<name>`（uv workspace 成员）、独立 schema + Alembic（`alembic_version_product` / `alembic_version_platform`）、RLS（ENABLE + FORCE）+ 受限角色 `app_user`；鉴权复用 `lms_shared.auth`（本地校验 JWT `permissions` claim）；gateway 按路径前缀把 `/api/v1/*` 转发到 identity / product / platform；平台适配器走 `lms_platform.adapters`（Protocol + registry + 4 个 OAuth 适配器），凭据与 token 用 Fernet 加密存库。

**Tech Stack:** Python 3.12、FastAPI、Pydantic v2、SQLAlchemy 2.0 async、Alembic、PostgreSQL 16 (RLS)、cryptography (Fernet)、httpx、respx、pytest + testcontainers、Docker Compose。

**Spec:** docs/superpowers/specs/2026-12-31-listing-manage-system-design.md （§3.2.1 / §3.2.2 / §3.2.7 / §4.2 / §8.2 M1）；`docs/superpowers/specs/2026-12-31-architecture-detailed.md`（§3.2 product/platform、§4.3、§6）
**平台 API 依据：** `docs/project/reviews/2027-01-01-platform-api-research.md`

## Global Constraints

- Python 3.12；`uv` 管理依赖；以现有 identity 服务为模板（models / alembic / api / conftest 结构）。
- 测试覆盖率 ≥ 80%，阻断门禁；不得降低阈值或绕过。新包 `lms_product`、`lms_platform` 加入根 `pyproject.toml` 的 `[tool.coverage.run].source`。
- 所有业务表带 `tenant_id uuid not null`；PostgreSQL RLS：`ENABLE` + `FORCE` + policy `USING (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid)`；应用连接走受限角色（`create_engine` 默认 `enforce_rls_role=True`），事务内先 `set_tenant`。
- 服务间不直连数据库（不读别的服务的 schema）；同步走内部 API。
- 鉴权：各服务 `require_permission(code)` 本地校验 JWT `permissions` claim（不调 identity）；JWT 解码统一用 `lms_shared.auth`。
- 错误体 `{code, message}`（AppError → exception handler）；成功响应为裸 JSON（M0 裁定 I7，不套 `{code,message,data}` 信封）。
- 分页：query `page`（默认 1）、`page_size`（默认 20，最大 200）→ `{items, total, page, page_size}`。
- 时间 ISO 8601 UTC；金额 `numeric(18,4)` + `currency char(3)`。
- 权限码（M1 新增，`tenant_admin` 自动拥有）：`product:read`、`product:write`、`platform:read`、`platform:write`。
- 平台枚举：`amazon`、`ebay`、`tiktok_shop`、`temu`。
- 平台适配器与租户插件分开（platform 服务不含插件代码）；平台 API 能力以调研文档已核实内容为准，未核实不得对外承诺。
- 中文注释、中文交流。
- 每个 Task 结束以一个 Conventional Commit 提交（`feat:` / `fix:` / `chore:` / `docs:` / `test:`）。

## Review Focus

1. **跨租户读写**：租户 A 的 token 读/改租户 B 的 product / platform 资源 → 必须 404 或空列表（RLS + `set_tenant`）— Task 4/5/6/8/10 的跨租户测试。
2. **越权调用**：只有 `product:read` 的 token 调写接口 → 403；无权限码 → 403 — Task 4/5/6/8/10 的权限测试。
3. **凭据 / token 泄露**：`credential` 的 client_id / client_secret、`authorization` 的 access / refresh token 在库中必须是 Fernet 密文；API 响应与日志不得出现明文 — Task 8/10 测试。
4. **令牌刷新失败**：refresh 返回 invalid_grant → authorization 置 `invalid` + 记 `last_error`，不抛 500，不泄露平台原始响应 — Task 10 测试。
5. **状态机非法流转**：`draft` 直接 `convert`、`converted` 后再次 `convert`、重复 `spu_code` → 409；未审批不能转商品 — Task 5 测试。

---

### Task 1: shared 认证模块 `lms_shared.auth`

**Files:**
- Create: `packages/shared/src/lms_shared/auth.py`
- Create: `packages/shared/tests/test_auth.py`
- Modify: `services/identity/src/lms_identity/security.py`（删除本地 `TokenPayload` / `parse_bearer_token` / `decode_token` 实现，改为从 `lms_shared.auth` import 并 re-export）
- Modify: `services/identity/src/lms_identity/deps.py`（`CurrentUser` / `get_current_user` / `require_permission` 改为从 `lms_shared.auth` re-export）

**Interfaces:**
- Consumes: `lms_shared.errors.UnauthenticatedError / PermissionDeniedError`、`lms_shared.context.get_context / set_context`、`lms_shared.config.BaseServiceSettings`
- Produces（`lms_shared.auth` 公开名）：
  - `@dataclass(frozen=True) class TokenPayload: sub: UUID; type: str; tenant_id: UUID | None = None; permissions: list[str] = field(default_factory=list); scope: str | None = None`
  - `def parse_bearer_token(authorization: str | None) -> str`
  - `def decode_token(token: str) -> TokenPayload`
  - `@dataclass(frozen=True) class CurrentUser: user_id: UUID; tenant_id: UUID; permissions: tuple[str, ...]` + `has_permission(code: str) -> bool`
  - `def get_current_user(authorization: Annotated[str | None, Header()] = None) -> CurrentUser`（FastAPI 依赖）
  - `def require_permission(code: str) -> Callable[[CurrentUser], CurrentUser]`

**行为要求（从 identity 现有实现原样迁移）**：
- `decode_token`：PyJWT 验签失败/过期 → `UnauthenticatedError("token 无效或已过期")`；`type not in {"access","refresh"}`、`sub` 非 UUID、`tenant_id` 非 UUID → 同样错误；`permissions` 仅接受 list[str]；`scope` 仅 str。
- `get_current_user`：`decode_token` 后要求 `type == "access"`、`scope is None`、`tenant_id is not None`，否则 `UnauthenticatedError("需要有效的访问令牌")`；把 `tenant_id` / `user_id` 写入 `get_context()`（`replace(ctx, tenant_id=..., user_id=...)`）。
- `require_permission(code)`：缺权限 → `PermissionDeniedError(f"缺少权限: {code}")`。
- 配置每次调用 `BaseServiceSettings()` 读取（与 identity 一致，不缓存）。

- [ ] **Step 1: 写失败测试** `packages/shared/tests/test_auth.py`

```python
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import jwt
import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from lms_shared.auth import CurrentUser, decode_token, parse_bearer_token, require_permission
from lms_shared.errors import UnauthenticatedError


@pytest.fixture(autouse=True)
def _env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://u:p@localhost:5432/db")
    monkeypatch.setenv("REDIS_URL", "redis://localhost:6379/0")
    monkeypatch.setenv("RABBITMQ_URL", "amqp://guest:guest@localhost:5672/")
    monkeypatch.setenv("JWT_SECRET", "x" * 32)
    monkeypatch.setenv("JWT_ALGORITHM", "HS256")


def _make_token(**claims: object) -> str:
    now = datetime.now(UTC)
    return jwt.encode({"iat": now, "exp": now + timedelta(minutes=5), **claims}, "x" * 32,
                      algorithm="HS256")


def test_decode_token_returns_payload() -> None:
    sub, tid = uuid4(), uuid4()
    token = _make_token(sub=str(sub), tenant_id=str(tid), type="access",
                        permissions=["product:read"])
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

    @app.get("/me")
    def me(user: CurrentUser = Depends(require_permission("product:read"))) -> dict[str, str]:
        return {"user_id": str(user.user_id)}

    return app


def test_require_permission_rejects_missing_permission() -> None:
    token = _make_token(sub=str(uuid4()), tenant_id=str(uuid4()), type="access",
                        permissions=["audit:read"])
    resp = TestClient(_app()).get("/me", headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 403


def test_require_permission_allows_granted_permission() -> None:
    token = _make_token(sub=str(uuid4()), tenant_id=str(uuid4()), type="access",
                        permissions=["product:read"])
    resp = TestClient(_app()).get("/me", headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 200


def test_get_current_user_rejects_refresh_platform_and_tenantless_tokens() -> None:
    refresh = _make_token(sub=str(uuid4()), tenant_id=str(uuid4()), type="refresh")
    platform = _make_token(sub=str(uuid4()), type="access", scope="platform")
    no_tenant = _make_token(sub=str(uuid4()), type="access")
    for token in (refresh, platform, no_tenant):
        resp = TestClient(_app()).get("/me", headers={"Authorization": f"Bearer {token}"})
        assert resp.status_code == 401
```

- [ ] **Step 2: 运行确认失败**：`uv run pytest packages/shared/tests/test_auth.py -q --no-cov` → Expected: FAIL（`ModuleNotFoundError: lms_shared.auth`）
- [ ] **Step 3: 实现迁移**：把 identity `security.py` 的 `TokenPayload` / `parse_bearer_token` / `decode_token` 与 `deps.py` 的 `CurrentUser` / `get_current_user` / `require_permission` 原样移入 `lms_shared/auth.py`；identity 两个文件改为 `from lms_shared.auth import ...` 并保留同名 re-export（现有 import 路径继续可用）。
- [ ] **Step 4: 运行**：`uv run pytest packages/shared/tests/test_auth.py services/identity/tests -q --no-cov` → 全部 PASS；`uv run mypy packages services` 无错；`uv run ruff check .` 通过；Expected: PASS。
- [ ] **Step 5: Commit**：`git add -A && git commit -m "feat(shared): extract JWT auth deps into lms_shared.auth"`

---

### Task 2: M1 权限码（identity 迁移 0002 + tenant_admin 自动拥有）

**Files:**
- Create: `services/identity/alembic/versions/0002_m1_permissions.py`
- Modify: `services/identity/src/lms_identity/service.py`（`TENANT_ADMIN_PERMISSIONS` 追加 4 个码）
- Modify: `services/identity/tests/test_migrations.py`（断言新权限码 + 既有 tenant_admin 角色回填）

**Interfaces:**
- Consumes: 迁移 0001（`identity.permission`、`identity.role_permission(tenant_id, role_id, permission_code)`、`identity.role`）
- Produces: 权限码 `product:read`、`product:write`、`platform:read`、`platform:write` 入库；`TENANT_ADMIN_PERMISSIONS = ("tenant:manage", "user:manage", "role:manage", "audit:read", "product:read", "product:write", "platform:read", "platform:write")`

**行为要求**：
- `0002_m1_permissions`：`revision = "0002_m1_permissions"`，`down_revision = "0001_identity_init"`。
  - `INSERT INTO identity.permission (code, name, description) VALUES ... ON CONFLICT (code) DO NOTHING`
    - `product:read` / `查看商品` / `查看产品开发与商品数据`
    - `product:write` / `管理商品` / `管理产品开发与商品数据`
    - `platform:read` / `查看平台账号` / `查看平台账号、店铺与授权状态`
    - `platform:write` / `管理平台账号` / `管理平台账号、店铺、凭据与授权`
  - 回填既有租户的 `tenant_admin` 角色：
    ```sql
    INSERT INTO identity.role_permission (tenant_id, role_id, permission_code)
    SELECT r.tenant_id, r.id, p.code
    FROM identity.role r
    CROSS JOIN (VALUES ('product:read'), ('product:write'),
                       ('platform:read'), ('platform:write')) AS p(code)
    WHERE r.code = 'tenant_admin'
    ON CONFLICT DO NOTHING
    ```
  - `downgrade()`：删除这 4 个 permission 行 + 对应 role_permission 行。
- `TENANT_ADMIN_PERMISSIONS` 追加：`"product:read"`, `"product:write"`, `"platform:read"`, `"platform:write"`（顺序在后）。

- [ ] **Step 1: 写失败测试**（追加到 `services/identity/tests/test_migrations.py`）

```python
@pytest.mark.asyncio
async def test_m1_permissions_seeded_and_granted_to_tenant_admin(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with session_factory() as s:
        codes = set((await s.execute(text("SELECT code FROM identity.permission"))).scalars().all())
        assert {"product:read", "product:write", "platform:read", "platform:write"} <= codes
```

  并在 `services/identity/tests/test_auth.py` 的 `test_login_me_refresh_flow` 断言里补：`assert {"product:read", "product:write", "platform:read", "platform:write"} <= set(me.json()["permissions"])`。

- [ ] **Step 2: 运行确认失败**：`uv run pytest services/identity/tests/test_migrations.py -q --no-cov` → Expected: FAIL
- [ ] **Step 3: 实现**：写 `0002_m1_permissions.py`；改 `TENANT_ADMIN_PERMISSIONS`。
- [ ] **Step 4: 运行**：`uv run pytest services/identity/tests -q --no-cov` → 全 PASS；`uv run mypy packages services`/`ruff` 通过；Expected: PASS。
- [ ] **Step 5: Commit**：`git add -A && git commit -m "feat(identity): seed M1 permission codes (product/platform)"`

---

### Task 3: product 服务骨架、数据模型与迁移

**Files:**
- Create: `services/product/pyproject.toml`（name `lms-product`；deps: `lms-shared`、`fastapi>=0.115`、`uvicorn>=0.30`、`alembic>=1.13`、`pydantic>=2`；dev: `pytest`、`pytest-asyncio`、`testcontainers[postgres]`；`[tool.uv.sources] lms-shared = { workspace = true }`；hatchling 打包 `src/lms_product`）
- Create: `services/product/src/lms_product/__init__.py`
- Create: `services/product/src/lms_product/models.py`
- Create: `services/product/src/lms_product/service.py`（`_session_factory_for(state)` + `get_session(request)`，照 identity 现有写法）
- Create: `services/product/src/lms_product/main.py`（`create_app()`：FastAPI title `lms-product`、lifespan `configure_logging("product")` + 关闭时 dispose engine、`setup_observability(application, "product")`、`AppError` → `JSONResponse(status_code=exc.status_code, content={"code": exc.code, "message": exc.message})`）
- Create: `services/product/alembic.ini`（照 identity，`script_location = %(here)s/alembic`）、`services/product/alembic/env.py`（照 identity，**`version_table="alembic_version_product"`**，离线/在线两处都设）、`services/product/alembic/versions/0001_product_init.py`（`revision = "0001_product_init"`）
- Create: `services/product/tests/conftest.py`、`services/product/tests/test_product_migrations.py`
- Modify: 根 `pyproject.toml` `[tool.coverage.run].source` 追加 `"lms_product"`

**Interfaces:**
- Consumes: `lms_shared.db`（`Base`、`create_engine`、`create_session_factory`、`set_tenant`）、`lms_shared.logging.configure_logging`、`lms_shared.observability.setup_observability`、`lms_shared.errors.AppError`、`lms_shared.config.BaseServiceSettings`
- Produces: schema `product` 的 10 张表（全部 `tenant_id uuid not null` + RLS ENABLE/FORCE + policy `USING (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid)`）：

| 表 | 列（除通用 id/created_at/tenant_id 外） |
|---|---|
| development_project | id uuid pk `gen_random_uuid()`, tenant_id, name varchar(200) not null, target_market varchar(100) null, target_platform varchar(50) null, target_cost numeric(18,4) null, target_price numeric(18,4) null, owner_id uuid null, status varchar(32) not null default 'draft', created_at, updated_at timestamptz null；unique(tenant_id, id) |
| development_task | id, tenant_id, project_id uuid not null, title varchar(200) not null, assignee_id uuid null, status varchar(32) not null default 'todo', due_at timestamptz null, created_at；composite FK (tenant_id, project_id) → development_project(tenant_id, id) |
| sample | id, tenant_id, project_id, stage varchar(50) not null, status varchar(32) not null default 'requested', result varchar(500) null, created_at；composite FK 同前 |
| review_record | id, tenant_id, project_id, reviewer_id uuid not null, decision varchar(32) not null, comment varchar(500) null, created_at；composite FK 同前 |
| category | id, tenant_id, parent_id uuid null, name varchar(200) not null, path varchar(500) not null, created_at；unique(tenant_id, id)；composite FK (tenant_id, parent_id) → category(tenant_id, id) |
| attribute | id, tenant_id, category_id uuid not null, name varchar(200) not null, type varchar(32) not null, required boolean not null default false, created_at；composite FK (tenant_id, category_id) → category(tenant_id, id) |
| spu | id, tenant_id, code varchar(100) not null, name varchar(200) not null, category_id uuid null, status varchar(32) not null default 'draft', created_at, updated_at；unique(tenant_id, code)、unique(tenant_id, id)；composite FK (tenant_id, category_id) → category(tenant_id, id) |
| sku | id, tenant_id, spu_id uuid not null, code varchar(100) not null, barcode varchar(100) null, spec jsonb not null default '{}', status varchar(32) not null default 'draft', created_at, updated_at；unique(tenant_id, code)；composite FK (tenant_id, spu_id) → spu(tenant_id, id) |
| product_image | id, tenant_id, spu_id uuid not null, url varchar(1000) not null, kind varchar(32) not null default 'main', sort integer not null default 0, created_at；composite FK (tenant_id, spu_id) → spu(tenant_id, id) |
| channel_mapping | id, tenant_id, spu_id uuid not null, platform varchar(50) not null, channel_fields jsonb not null default '{}', created_at, updated_at；unique(tenant_id, spu_id, platform)；composite FK (tenant_id, spu_id) → spu(tenant_id, id) |

- 迁移末尾 DO 块授权（照 identity `0001_identity_init.py` 末尾）：角色 `app_user` 存在时 `GRANT USAGE ON SCHEMA product` + `GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA product` + `ALTER DEFAULT PRIVILEGES IN SCHEMA product ... TO app_user`。
- `service.get_session(request: Request) -> AsyncIterator[AsyncSession]`：取 `request.app.state.session_factory`（懒创建，参考 identity `_session_factory_for`）。
- `tests/conftest.py`：`pg_url`（PostgresContainer postgres:16-alpine）→ `migrated_db`（子进程 `python -m alembic -c services/product/alembic.ini upgrade head`，`_create_app_role` 建 `app_user` 并授权 product schema，`DATABASE_URL` 换成 app_user 连接）→ `session_factory`（NullPool）→ autouse `_truncate_product_tables`（TRUNCATE 全部 10 张表 CASCADE）→ `client`（ASGITransport + `lms_product.main.app`，用后 dispose）。

- [ ] **Step 1: 写失败测试** `services/product/tests/test_product_migrations.py`

```python
PRODUCT_TABLES = {
    "development_project", "development_task", "sample", "review_record", "spu", "sku",
    "category", "attribute", "product_image", "channel_mapping",
}


async def test_migration_creates_product_tables_with_forced_rls(session_factory) -> None:
    async with session_factory() as s:
        tables = set((await s.execute(text(
            "SELECT table_name FROM information_schema.tables WHERE table_schema = 'product'"
        ))).scalars().all())
        assert PRODUCT_TABLES <= tables
        flags = {r.relname: (r.relrowsecurity and r.relforcerowsecurity) for r in (await s.execute(text(
            "SELECT c.relname, c.relrowsecurity, c.relforcerowsecurity FROM pg_class c "
            "JOIN pg_namespace n ON n.oid = c.relnamespace WHERE n.nspname = 'product'"
        ))).all()}
        assert all(flags[t] for t in PRODUCT_TABLES)
        quals = {r.tablename: r.qual for r in (await s.execute(text(
            "SELECT tablename, qual FROM pg_policies WHERE schemaname = 'product'"
        ))).all()}
        for t in PRODUCT_TABLES:
            assert "app.tenant_id" in quals[t] and "NULLIF" in quals[t]
```

- [ ] **Step 2: 运行确认失败**：`uv run pytest services/product/tests/test_product_migrations.py -q --no-cov` → Expected: FAIL（无该服务/迁移）
- [ ] **Step 3: 实现** 上述文件（models.py 用 `Mapped`/`mapped_column`，`__table_args__` 带 schema `product`；`0001_product_init.py` 显式 `op.create_table` + RLS `op.execute`）。
- [ ] **Step 4: 运行**：`uv run sync --all-packages`（或 `uv sync --all-packages`）→ `uv run pytest services/product/tests -q --no-cov` PASS；`uv run pytest -q`（全量，覆盖率仍 ≥ 80）；`uv run ruff check .`、`uv run mypy packages services` PASS；Expected: PASS。
- [ ] **Step 5: Commit**：`git add -A && git commit -m "feat(product): service skeleton, models and migration"`

---

### Task 4: product 类目与属性 API

**Files:**
- Create: `services/product/src/lms_product/schemas.py`
- Create: `services/product/src/lms_product/api/__init__.py`、`services/product/src/lms_product/api/categories.py`
- Modify: `services/product/src/lms_product/service.py`（`create_category`、`list_categories`、`create_attribute`、`list_attributes`）、`services/product/src/lms_product/main.py`（`include_router(categories.router)`）
- Modify: `services/product/tests/conftest.py`（新增 `make_auth` fixture）
- Create: `services/product/tests/test_categories.py`

**Interfaces:**
- Produces（HTTP）：
  - `POST /api/v1/categories`（`product:write`）body `{name: str(1..200), parent_id: UUID | null}` → 201 `{id, name, parent_id, path}`
    - `path`：根 `name`；子节点 `f"{parent.path}/{name}"`；`parent_id` 不存在（本租户）→ 404
  - `GET /api/v1/categories`（`product:read`）→ `[{id, name, parent_id, path}]`（按 path 升序）
  - `POST /api/v1/categories/{category_id}/attributes`（`product:write`）body `{name, type: Literal["text","number","select","bool"], required: bool = false}` → 201 `{id, category_id, name, type, required}`；category 不存在 → 404
  - `GET /api/v1/categories/{category_id}/attributes`（`product:read`）→ 列表
- Produces（Python）：`lms_product.schemas.CategoryCreate / CategoryResponse / AttributeCreate / AttributeResponse`；service 函数都接收 `session` + `tenant_id`（调用方已 `set_tenant`）。
- 所有 router：`router = APIRouter(prefix="/api/v1", tags=["categories"])`；每个 endpoint 先 `await set_tenant(session, current.tenant_id)`。

- [ ] **Step 1: 写失败测试** `services/product/tests/test_categories.py`（conftest 加 `make_auth(tenant_id, permissions=("product:read","product:write")) -> dict[str, str]`，用 `jwt.encode` + `BaseServiceSettings().jwt_secret` 造 access token，claims 含 `sub`、`tenant_id`、`type="access"`、`permissions`）

```python
async def test_create_category_tree_and_list(client, make_auth) -> None:
    tid = uuid4()
    h = make_auth(tid)
    r = await client.post("/api/v1/categories", json={"name": "Electronics"}, headers=h)
    assert r.status_code == 201
    root = r.json()
    assert root["path"] == "Electronics" and root["parent_id"] is None
    r2 = await client.post("/api/v1/categories", json={"name": "Phones", "parent_id": root["id"]}, headers=h)
    assert r2.status_code == 201 and r2.json()["path"] == "Electronics/Phones"
    listing = await client.get("/api/v1/categories", headers=h)
    assert [c["name"] for c in listing.json()] == ["Electronics", "Phones"]


async def test_create_category_unknown_parent_404(client, make_auth) -> None:
    r = await client.post("/api/v1/categories", json={"name": "X", "parent_id": str(uuid4())}, headers=make_auth(uuid4()))
    assert r.status_code == 404


async def test_missing_permission_returns_403(client, make_auth) -> None:
    r = await client.post("/api/v1/categories", json={"name": "X"}, headers=make_auth(uuid4(), ("product:read",)))
    assert r.status_code == 403


async def test_categories_are_tenant_isolated(client, make_auth) -> None:
    await client.post("/api/v1/categories", json={"name": "A"}, headers=make_auth(tid_a := uuid4()))
    r = await client.get("/api/v1/categories", headers=make_auth(uuid4()))
    assert r.json() == []


async def test_attributes_create_and_list(client, make_auth) -> None:
    h = make_auth(uuid4())
    cat = (await client.post("/api/v1/categories", json={"name": "C"}, headers=h)).json()
    r = await client.post(f"/api/v1/categories/{cat['id']}/attributes",
                          json={"name": "Color", "type": "select", "required": True}, headers=h)
    assert r.status_code == 201 and r.json()["required"] is True
    assert len((await client.get(f"/api/v1/categories/{cat['id']}/attributes", headers=h)).json()) == 1
```

- [ ] **Step 2: 运行确认失败**：`uv run pytest services/product/tests/test_categories.py -q --no-cov` → Expected: FAIL（404）
- [ ] **Step 3: 实现** 上述文件与函数。
- [ ] **Step 4: 运行**：`uv run pytest services/product/tests -q --no-cov` 与全量 `uv run pytest -q`、`ruff`、`mypy` 通过；Expected: PASS。
- [ ] **Step 5: Commit**：`git add -A && git commit -m "feat(product): categories and attributes API"`

---

### Task 5: product 开发项目 API（状态机 / 评审 / 转商品）

**Files:**
- Modify: `services/product/src/lms_product/schemas.py`、`services/product/src/lms_product/service.py`、`services/product/src/lms_product/main.py`
- Create: `services/product/src/lms_product/api/development.py`
- Create: `services/product/tests/test_development_projects.py`

**Interfaces:**
- 状态机（设计文档 §4.2）：`draft → in_progress → review → approved → converted`（`reject`: `review → rejected`；`cancel`: `draft|in_progress|review → cancelled`；`convert`: `approved → converted`）
- HTTP：
  - `POST /api/v1/development-projects`（`product:write`）body `{name: str(1..200), target_market?: str|null, target_platform?: str|null, target_cost?: Decimal|null, target_price?: Decimal|null, owner_id?: UUID|null}` → 201 详情（`status="draft"`）
  - `GET /api/v1/development-projects?page=&page_size=&keyword=&status=`（`product:read`）→ `{items, total, page, page_size}`；`keyword` 对 `name` ilike 匹配
  - `GET /api/v1/development-projects/{id}`（`product:read`）→ 详情；不存在（本租户）→ 404
  - `PATCH /api/v1/development-projects/{id}`（`product:write`）body 任意子集 `{name?, target_market?, target_platform?, target_cost?, target_price?, owner_id?}` → 详情；`status in {"converted","cancelled"}` → 409
  - `POST /api/v1/development-projects/{id}/transitions`（`product:write`）body：
    ```json
    {"action": "start|submit_review|approve|reject|cancel|convert",
     "comment": "可选", "spu_code": "convert 必填", "spu_name": "convert 必填", "sku_codes": ["convert 必填，至少 1 个"]}
    ```
    - 合法流转：`start`（draft→in_progress）、`submit_review`（in_progress→review）、`approve`（review→approved；写 `review_record(decision="approved", reviewer_id=current.user_id, comment=comment)`）、`reject`（review→rejected；写 `review_record(decision="rejected", ...)`）、`cancel`（draft|in_progress|review→cancelled）、`convert`（approved→converted；创建 SPU（status=draft）+ 每个 sku_code 一个 SKU（status=draft））
    - 非法流转 → 409 `ConflictError`；`convert` 缺 `spu_code/spu_name/sku_codes` → 422；`spu_code` 或 `sku_codes` 与已有重复 → 409
    - `convert` 响应：项目详情字段 + `{"spu_id": UUID, "sku_ids": [UUID, ...]}`
  - `GET /api/v1/development-projects/{id}/reviews`（`product:read`）→ `[{id, reviewer_id, decision, comment, created_at}]`

- [ ] **Step 1: 写失败测试** `services/product/tests/test_development_projects.py`

```python
async def test_full_product_development_flow(client, make_auth) -> None:
    tid, h = uuid4(), None
    h = make_auth(tid)
    p = (await client.post("/api/v1/development-projects", json={"name": "Widget", "target_market": "US", "target_price": 19.9}, headers=h)).json()
    assert p["status"] == "draft"
    for action in ("start", "submit_review"):
        r = await client.post(f"/api/v1/development-projects/{p['id']}/transitions", json={"action": action}, headers=h)
        assert r.status_code == 200
    r = await client.post(f"/api/v1/development-projects/{p['id']}/transitions", json={"action": "approve", "comment": "ok"}, headers=h)
    assert r.json()["status"] == "approved"
    assert len((await client.get(f"/api/v1/development-projects/{p['id']}/reviews", headers=h)).json()) == 1
    r = await client.post(f"/api/v1/development-projects/{p['id']}/transitions", json={
        "action": "convert", "spu_code": "SPU-001", "spu_name": "Widget", "sku_codes": ["SKU-001"]
    }, headers=h)
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "converted" and body["spu_id"] and len(body["sku_ids"]) == 1


async def test_illegal_transition_and_duplicate_convert_return_409(client, make_auth) -> None:
    h = make_auth(uuid4())
    p = (await client.post("/api/v1/development-projects", json={"name": "A"}, headers=h)).json()
    r = await client.post(f"/api/v1/development-projects/{p['id']}/transitions",
                          json={"action": "convert", "spu_code": "S", "spu_name": "N", "sku_codes": ["K"]}, headers=h)
    assert r.status_code == 409


async def test_development_project_is_tenant_isolated(client, make_auth) -> None:
    h = make_auth(uuid4())
    p = (await client.post("/api/v1/development-projects", json={"name": "A"}, headers=h)).json()
    r = await client.get(f"/api/v1/development-projects/{p['id']}", headers=make_auth(uuid4()))
    assert r.status_code == 404
```

  另加：`test_read_only_token_cannot_transition_403`、`test_list_filter_keyword_status_and_pagination`。

- [ ] **Step 2: 运行确认失败** → Expected: FAIL（404 / 405）
- [ ] **Step 3: 实现** service 函数：`create_development_project`、`list_development_projects`（`func.count()` total）、`get_development_project`、`update_development_project`、`transition_development_project`（`_PROJECT_TRANSITIONS` 字典 + 409 校验）、`list_review_records`；`api/development.py` 路由。
- [ ] **Step 4: 运行**：`uv run pytest services/product/tests -q --no-cov` PASS；全量 `uv run pytest -q`、ruff、mypy PASS；Expected: PASS。
- [ ] **Step 5: Commit**：`git add -A && git commit -m "feat(product): development projects with state machine and convert-to-product"`

---

### Task 6: product 开发任务与样品 API

**Files:**
- Modify: `services/product/src/lms_product/schemas.py`、`service.py`、`main.py`
- Create: `services/product/src/lms_product/api/development_tasks.py`、`services/product/src/lms_product/api/samples.py`
- Create: `services/product/tests/test_development_tasks.py`、`services/product/tests/test_samples.py`

**Interfaces:**
- HTTP：
  - `POST /api/v1/development-tasks`（`product:write`）body `{project_id: UUID, title: str(1..200), assignee_id?: UUID|null, due_at?: datetime|null}` → 201 `{id, project_id, title, assignee_id, status: "todo", due_at}`；project 不存在 → 404
  - `GET /api/v1/development-tasks?project_id=&page=&page_size=`（`product:read`）→ `{items, total, page, page_size}`
  - `PATCH /api/v1/development-tasks/{id}`（`product:write`）body `{title?, assignee_id?, status?: Literal["todo","in_progress","done"], due_at?}` → 200；不存在 → 404
  - `POST /api/v1/development-projects/{project_id}/samples`（`product:write`）body `{stage: str(1..50), result?: str|null}` → 201 `{id, project_id, stage, status: "requested", result}`；project 不存在 → 404
  - `GET /api/v1/development-projects/{project_id}/samples`（`product:read`）→ 列表
  - `PATCH /api/v1/samples/{id}`（`product:write`）body `{status?: Literal["requested","sampling","shipped","accepted","rejected"], result?}` → 200

- [ ] **Step 1: 写失败测试**：`test_create_and_patch_development_task`（建项目 → 建任务 status==todo → PATCH status=done）、`test_task_unknown_project_404`、`test_sample_create_and_patch_status`、`test_samples_tenant_isolated`、`test_tasks_require_write_permission_403`。
- [ ] **Step 2: 运行确认失败** → Expected: FAIL
- [ ] **Step 3: 实现** service 函数 + 路由。
- [ ] **Step 4: 运行** `uv run pytest services/product/tests -q --no-cov` + 全量 pytest/ruff/mypy PASS；Expected: PASS。
- [ ] **Step 5: Commit**：`git add -A && git commit -m "feat(product): development tasks and samples API"`

---

### Task 7: product SPU / SKU / 图片 / 渠道映射 API

**Files:**
- Modify: `services/product/src/lms_product/schemas.py`、`service.py`、`main.py`
- Create: `services/product/src/lms_product/api/products.py`
- Create: `services/product/tests/test_products.py`

**Interfaces:**
- `SPU_STATUSES = ("draft", "on_sale", "off_sale", "archived")`；`PLATFORMS = ("amazon", "ebay", "tiktok_shop", "temu")`
- HTTP：
  - `POST /api/v1/spus`（`product:write`）body `{code: str(1..100), name: str(1..200), category_id?: UUID|null}` → 201 `{id, code, name, category_id, status: "draft"}`；重复 `(tenant_id, code)` → 409；category 不存在 → 404
  - `GET /api/v1/spus?page=&page_size=&keyword=&status=`（`product:read`）→ `{items: [{id, code, name, category_id, status}], total, page, page_size}`
  - `GET /api/v1/spus/{id}`（`product:read`）→ `{id, code, name, category_id, status}`
  - `PATCH /api/v1/spus/{id}`（`product:write`）body `{name?, category_id?, status?}`（status 用 `Literal`）→ 200
  - `POST /api/v1/spus/{id}/skus`（`product:write`）body `{code: str(1..100), barcode?: str|null, spec?: dict}` → 201 `{id, spu_id, code, barcode, spec, status: "draft"}`；重复 code → 409
  - `GET /api/v1/spus/{id}/skus`（`product:read`）→ 列表
  - `PATCH /api/v1/skus/{id}`（`product:write`）body `{barcode?, spec?, status?}` → 200（`status` 为可选但不可为 null，校验 `min_length=1, max_length=32`：显式传 `null`、`""` 或 >32 字符均返回 422）
  - `POST /api/v1/spus/{id}/images`（`product:write`）body `{url: str, kind: str = "main", sort: int = 0}` → 201 `{id, spu_id, url, kind, sort}`
  - `GET /api/v1/spus/{id}/images`（`product:read`）→ 列表（按 sort 升序）
  - `POST /api/v1/channel-mappings`（`product:write`）body `{spu_id, platform: Literal["amazon","ebay","tiktok_shop","temu"], channel_fields: dict}` → 201 `{id, spu_id, platform, channel_fields}`；重复 `(tenant_id, spu_id, platform)` → 409；spu 不存在 → 404
  - `GET /api/v1/channel-mappings?spu_id=`（`product:read`）→ 列表
  - `PUT /api/v1/channel-mappings/{id}`（`product:write`）body `{channel_fields: dict}` → 200

- [ ] **Step 1: 写失败测试** `services/product/tests/test_products.py`：
  - `test_spu_crud_pagination_and_duplicate_code_409`
  - `test_sku_create_patch_and_duplicate_409`
  - `test_images_sorted_listing`
  - `test_channel_mapping_create_duplicate_409_and_put`
  - `test_spu_status_patch_and_get_404_for_other_tenant`
  - `test_spu_write_requires_permission_403`
- [ ] **Step 2: 运行确认失败** → Expected: FAIL
- [ ] **Step 3: 实现** service 函数 + `api/products.py` 路由（`include_router` 进 main.py）。
- [ ] **Step 4: 运行** `uv run pytest services/product/tests -q --no-cov` + 全量 pytest/ruff/mypy PASS；Expected: PASS。
- [ ] **Step 5: Commit**：`git add -A && git commit -m "feat(product): SPU/SKU, images and channel mapping API"`

---

### Task 8: platform 服务骨架、数据模型与迁移

**Files:**
- Create: `services/platform/pyproject.toml`（name `lms-platform`；deps: `lms-shared`、`fastapi>=0.115`、`uvicorn>=0.30`、`alembic>=1.13`、`pydantic>=2`、`cryptography>=43`、`httpx>=0.27`、`pyjwt>=2`；dev: `pytest`、`pytest-asyncio`、`testcontainers[postgres]`、`respx`）
- Create: `services/platform/src/lms_platform/__init__.py`、`models.py`、`service.py`、`main.py`（title `lms-platform`，`configure_logging("platform")`、`setup_observability(application, "platform")`、AppError handler，同 Task 3）
- Create: `services/platform/src/lms_platform/settings.py`：`PlatformSettings(BaseServiceSettings)` 追加 `credential_encryption_key: str`、`oauth_redirect_uri: str = "http://localhost/api/v1/oauth/callback"`、`token_refresh_skew_seconds: int = 300`
- Create: `services/platform/alembic.ini`、`alembic/env.py`（**`version_table="alembic_version_platform"`**）、`alembic/versions/0001_platform_init.py`（`revision = "0001_platform_init"`）
- Create: `services/platform/tests/conftest.py`、`services/platform/tests/test_platform_migrations.py`
- Modify: 根 `pyproject.toml` coverage source 追加 `"lms_platform"`

**Interfaces:**
- Produces: schema `platform` 的 5 张表（全部 `tenant_id uuid not null` + RLS ENABLE/FORCE + NULLIF policy）：

| 表 | 列 |
|---|---|
| platform_account | id, tenant_id, platform varchar(32) not null, name varchar(200) not null, status varchar(32) not null default 'active', created_at, updated_at；unique(tenant_id, id) |
| shop | id, tenant_id, platform_account_id uuid not null, external_id varchar(200) not null, name varchar(200) not null, country varchar(2) null, marketplace varchar(100) null, status varchar(32) not null default 'pending', created_at, updated_at；unique(tenant_id, id)；unique(tenant_id, platform_account_id, external_id)；composite FK (tenant_id, platform_account_id) → platform_account(tenant_id, id) |
| credential | id, tenant_id, platform varchar(32) not null, client_id_enc text not null, client_secret_enc text not null, status varchar(32) not null default 'active', created_at, updated_at；unique(tenant_id, platform) |
| authorization | id, tenant_id, shop_id uuid not null, access_token_enc text not null, refresh_token_enc text null, expires_at timestamptz null, status varchar(32) not null default 'active', last_error varchar(500) null, created_at, updated_at；unique(tenant_id, shop_id)；composite FK (tenant_id, shop_id) → shop(tenant_id, id) |
| rate_limit_quota | id, tenant_id, platform varchar(32) not null, shop_id uuid null, endpoint varchar(200) not null, window varchar(32) not null, limit integer not null, used integer not null default 0, created_at；index (tenant_id, platform, endpoint) |

- 迁移末尾 DO 块授权同 Task 3（schema `platform`）。
- `tests/conftest.py` 照 Task 3，额外 setenv `CREDENTIAL_ENCRYPTION_KEY`（测试用 `Fernet.generate_key().decode()` 固定值即可）。

- [ ] **Step 1: 写失败测试** `services/platform/tests/test_platform_migrations.py`：`test_migration_creates_platform_tables_with_forced_rls`（表集合 `{"platform_account", "shop", "credential", "authorization", "rate_limit_quota"}`、relrowsecurity+relforcerowsecurity 全 True、policy qual 含 `app.tenant_id` + `NULLIF`）。
- [ ] **Step 2: 运行确认失败**：`uv run pytest services/platform/tests -q --no-cov` → Expected: FAIL
- [ ] **Step 3: 实现**。
- [ ] **Step 4: 运行**：`uv sync --all-packages` → `uv run pytest services/platform/tests -q --no-cov` PASS；全量 `uv run pytest -q`、ruff、mypy PASS；Expected: PASS。
- [ ] **Step 5: Commit**：`git add -A && git commit -m "feat(platform): service skeleton, models and migration"`

---

### Task 9: platform 账号、店铺与凭据 API（Fernet 加密）

**Files:**
- Create: `services/platform/src/lms_platform/crypto.py`、`schemas.py`、`api/__init__.py`、`api/accounts.py`
- Modify: `services/platform/src/lms_platform/service.py`、`main.py`、`tests/conftest.py`（`make_auth` fixture，同 Task 4）
- Create: `services/platform/tests/test_accounts.py`、`tests/test_credentials.py`

**Interfaces:**
- `crypto.py`：`class TokenCipher`：`__init__(self, key: str)`（用 `cryptography.fernet.Fernet(key.encode())`；key 非法直接抛 `ValueError`）、`encrypt(self, value: str) -> str`、`decrypt(self, token: str) -> str`；`def get_cipher() -> TokenCipher`（读 `PlatformSettings().credential_encryption_key`）
- HTTP（`PLATFORMS = ("amazon", "ebay", "tiktok_shop", "temu")`；权限 `platform:read` / `platform:write`）：
  - `POST /api/v1/platform-accounts` body `{platform: Literal[...], name: str(1..200)}` → 201 `{id, platform, name, status: "active"}`
  - `GET /api/v1/platform-accounts?page=&page_size=` → `{items, total, page, page_size}`
  - `GET /api/v1/platform-accounts/{id}` → 详情 / 404
  - `PATCH /api/v1/platform-accounts/{id}` body `{name?, status?: Literal["active","disabled"]}` → 200
  - `POST /api/v1/shops` body `{platform_account_id, external_id: str(1..200), name: str(1..200), country?: str|null(2), marketplace?: str|null}` → 201 `{..., status: "pending"}`；账号不存在 → 404；重复 `(tenant, account, external_id)` → 409
  - `GET /api/v1/shops?platform_account_id=&page=&page_size=` → 分页
  - `GET /api/v1/shops/{id}` → 详情 / 404
  - `PATCH /api/v1/shops/{id}` body `{name?, country?, marketplace?, status?: Literal["pending","active","disabled"]}` → 200
  - `POST /api/v1/platform-credentials` body `{platform: Literal[...], client_id: str, client_secret: str}` → 201 `{id, platform, status: "active"}`；同平台重复 → 409；**client_id / client_secret 必须先经 `TokenCipher.encrypt` 存入 `client_id_enc` / `client_secret_enc`**
  - `GET /api/v1/platform-credentials` → `[{id, platform, status}]`（**不得返回 client_id / client_secret / 密文**）

- [ ] **Step 1: 写失败测试**
  - `test_account_shop_crud_and_cross_tenant_404`
  - `test_duplicate_shop_external_id_409`
  - `test_credentials_are_encrypted_at_rest`：POST credential 后用 `session_factory` 直查 `platform.credential`：`client_id_enc != client_id` 且 `client_secret_enc != client_secret`；`TokenCipher(key).decrypt(...)` 能还原
  - `test_credentials_response_never_contains_secret`：POST/GET 的 JSON 文本里不含明文 client_secret
  - `test_missing_permission_returns_403`
- [ ] **Step 2: 运行确认失败** → Expected: FAIL
- [ ] **Step 3: 实现**（`platform_account` / `shop` / `credential` 的 service 函数 + `/api/v1` 路由）。
- [ ] **Step 4: 运行**：`uv run pytest services/platform/tests -q --no-cov` PASS；全量 pytest/ruff/mypy PASS；Expected: PASS。
- [ ] **Step 5: Commit**：`git add -A && git commit -m "feat(platform): accounts, shops and encrypted credentials API"`

---

### Task 10: PlatformAdapter 协议与 4 平台 OAuth 适配器

**Files:**
- Create: `services/platform/src/lms_platform/adapters/__init__.py`、`base.py`、`registry.py`、`amazon.py`、`ebay.py`、`tiktok.py`、`temu.py`
- Create: `services/platform/tests/test_adapters.py`

**Interfaces:**
- `adapters/base.py`：
  ```python
  @dataclass(frozen=True)
  class PlatformCapabilities:
      listing: bool
      orders: bool
      inventory: bool
      settlements: bool
      ads: bool

  @dataclass(frozen=True)
  class PlatformCredentials:
      client_id: str
      client_secret: str

  @dataclass(frozen=True)
  class OAuthToken:
      access_token: str
      refresh_token: str | None
      expires_at: datetime | None
      scopes: tuple[str, ...] = ()

  @dataclass(frozen=True)
  class ShopIdentity:
      external_id: str
      name: str
      country: str | None = None
      marketplace: str | None = None

  class PlatformError(Exception):
      def __init__(self, *, code: str, message: str, retryable: bool = False,
                   raw: dict[str, object] | None = None) -> None: ...

  class PlatformAdapter(Protocol):
      platform: str
      def capabilities(self) -> PlatformCapabilities: ...
      def authorize_url(self, *, state: str, redirect_uri: str, credentials: PlatformCredentials) -> str: ...
      async def exchange_code(self, *, code: str, redirect_uri: str, credentials: PlatformCredentials) -> OAuthToken: ...
      async def refresh_access_token(self, *, refresh_token: str, credentials: PlatformCredentials) -> OAuthToken: ...
      async def fetch_shop(
          self, *, access_token: str,
          credentials: PlatformCredentials | None = None,
          external_id: str | None = None,
      ) -> ShopIdentity: ...
  ```
- `adapters/registry.py`：`SUPPORTED_PLATFORMS = ("amazon", "ebay", "tiktok_shop", "temu")`；`def get_adapter(platform: str) -> PlatformAdapter`（未知平台 → `KeyError` / `ValueError`）；四个实例 `AmazonAdapter()`/`EbayAdapter()`/`TikTokShopAdapter()`/`TemuAdapter()`。
- `adapters/tiktok.py`：类名 `TikTokShopAdapter`，`platform = "tiktok_shop"`。
- **4 个适配器的授权 URL / token endpoint / 参数 / 响应字段，以 `docs/project/reviews/2027-01-01-platform-api-research.md` 的「已核实」内容为准**（未核实项不得写成确定性实现，若研究文档标记未核实需在代码注释中标明）。
- 错误归一化：HTTP 非 2xx / 网络错误 → `PlatformError`（4xx 认证类 `retryable=False`；5xx / 超时 `retryable=True`；`raw` 保留原始响应 JSON；`message` 不得包含 token/secret）。
- `capabilities()` 按研究文档核实结果给出（未核实不对外承诺）：amazon / ebay 五项全 True；tiktok_shop `ads=False`（Open API 无广告类目），其余 True；temu `settlements=False`（独立结算 API 未核实），其余 True。
- Temu 无已核实的 refresh token 机制：`TemuAdapter.refresh_access_token` 抛 `PlatformError(code="UNSUPPORTED_REFRESH", message="Temu 不支持 refresh token，需重新授权", retryable=False)`（注释注明依据研究文档 §4.2 / §5.1）；对应 refresh 测试断言抛该 `PlatformError` 且 `code == "UNSUPPORTED_REFRESH"`（`test_temu_refresh_access_token` 断言此行为）。其余平台 refresh 测试正常 mock token endpoint。
- `fetch_shop` 优先用研究文档已核实的店铺/账号接口；若该平台无已核实店铺信息接口，允许抛 `PlatformError(code="SHOP_INFO_UNVERIFIED", message="该平台店铺信息接口未核实", retryable=False)` 并在代码注释说明（测试与实现一致）。
- 裁定 M1-16（授权 URL 与拉店签名，依据调研一手原文）：
  - TikTok `authorize_url` 的 query 参数必须传 `service_id={credentials.client_id}` 与 `state`（调研 §3.2 R1088 Seller/Partner 授权入口已核实参数名为 `service_id`，不是 `app_key`；`service_id` 与 `app_key` 值是否恒等未核实，在注释与已知限制中写明；`redirect_uri` 在 Partner Center 预配置，不进 query）。
  - TikTok `fetch_shop`：传入 `credentials` 时按调研 R1099 带公共 query 参数 `app_key`、`timestamp`（10 位秒级字符串）、`sign`。GET 无 body，待签串 = `credentials.client_secret + "/authorization/202309/shops" + f"app_key{credentials.client_id}timestamp{timestamp}" + credentials.client_secret`（即 `app_secret + path + 按 key 升序拼接且不含 sign/access_token 的 key+value + app_secret`），`sign = hmac.new(client_secret.encode(), msg.encode(), hashlib.sha256).hexdigest()`（小写 hex；摘要编码格式在注释标「调研未逐字摘录」）。Header 带 `x-tts-access-token: {access_token}` 与 `content-type: application/json`。未传 `credentials` 时直接抛 `PlatformError(code="MISSING_CREDENTIALS", message="TikTok Shop 店铺查询需要签名凭据", retryable=False)`，不发 HTTP 请求。
  - Amazon `fetch_shop`：传入 `external_id`（OAuth 回调 `selling_partner_id`，调研 R143/R230 已核实为卖家 ID）时用它作为 `ShopIdentity.external_id`；未传时保留现有首个 marketplace id 回退行为并在注释说明（兼容既有测试）。
  - eBay / Temu 的 `fetch_shop` 签名同步加两个可选参数但忽略，保持现有行为（Temu 仍抛 `SHOP_INFO_UNVERIFIED`）。
  - 同步调整/新增测试（`services/platform/tests/test_adapters.py`）：改 `test_tiktok_shop_authorize_url_contains_expected_params` 断言 `q["service_id"] == [client_id]` 且 `"app_key" not in q`；改 `test_tiktok_shop_fetch_shop_uses_verified_authorized_shops_endpoint` 传 `credentials=PlatformCredentials(client_id=..., client_secret=...)` 并在测试内用 `hmac`/`hashlib` 独立计算期望 `sign`，断言请求 query 含 `app_key`/`timestamp`/`sign` 且 `sign` 等于期望值；新增 `test_tiktok_shop_fetch_shop_without_credentials_raises_missing_credentials`（断言 `code == "MISSING_CREDENTIALS"` 且 respx route 未被调用）与 `test_amazon_fetch_shop_uses_external_id_when_given`（传 `external_id="A1SELLER123"` 断言 `shop.external_id == "A1SELLER123"`）。

- [ ] **Step 1: 写失败测试** `services/platform/tests/test_adapters.py`（用 `respx` mock httpx）：
  - `test_registry_returns_adapter_for_each_supported_platform`（4 个 platform 都能 `get_adapter`，未知平台抛错）
  - 每平台一组：`test_<platform>_authorize_url_contains_expected_params`（含 client_id、redirect_uri、state 等查询参数）
  - `test_<platform>_exchange_code_posts_and_parses_token`（respx mock token endpoint → 返回 `OAuthToken` 且字段正确）
  - `test_<platform>_refresh_access_token` 
  - `test_platform_error_from_4xx_is_not_retryable`（respx 400 → `PlatformError.retryable is False`，且 message 不含 secret）
  - `test_platform_error_from_5xx_is_retryable`
- [ ] **Step 2: 运行确认失败** → Expected: FAIL
- [ ] **Step 3: 实现**（每个适配器一个类，使用 `httpx.AsyncClient(timeout=...)`）。
- [ ] **Step 4: 运行**：`uv run pytest services/platform/tests -q --no-cov` PASS；全量 + ruff/mypy PASS；Expected: PASS。
- [ ] **Step 5: Commit**：`git add -A && git commit -m "feat(platform): PlatformAdapter protocol and 4 platform OAuth adapters"`

---

### Task 11: 店铺授权流程与 token 自动刷新

**Files:**
- Create: `services/platform/src/lms_platform/oauth.py`、`api/oauth.py`
- Modify: `services/platform/src/lms_platform/service.py`、`main.py`、`schemas.py`
- Create: `services/platform/tests/test_oauth.py`

**Interfaces:**
- `oauth.py` 公开函数（都接收 `session`，调用方已 `set_tenant`；`tenant_id` 用于 state 校验）：
  - `async def build_authorize_url(session, *, tenant_id: UUID, shop_id: UUID) -> tuple[str, str]`：加载 shop（404）→ platform_account.platform → credential（不存在 → 404 `"平台凭据未配置"`）→ `get_adapter(platform)`；`state = jwt.encode({"shop_id": str(shop_id), "tenant_id": str(tenant_id), "nonce": uuid4().hex, "exp": now + 10min}, settings.jwt_secret, algorithm=settings.jwt_algorithm)`；返回 `(adapter.authorize_url(state=..., redirect_uri=settings.oauth_redirect_uri, credentials=PlatformCredentials(client_id, client_secret)), state)`
  - `async def complete_authorization(session, *, tenant_id: UUID, shop_id: UUID, code: str, state: str) -> Authorization`：校验 state（验签 + `exp` + `shop_id`/`tenant_id` 匹配，失败 → `ConflictError("授权 state 无效或已过期")`）→ `adapter.exchange_code(...)` → 写/更新 `authorization`（`access_token_enc=cipher.encrypt(...)`、`refresh_token_enc=...`、`expires_at`、`status="active"`、`last_error=None`）；同一 shop 已有 authorization 则更新
  - `async def get_valid_access_token(session, *, tenant_id: UUID, shop_id: UUID) -> str`：取 authorization（无/`status != "active"` → `ConflictError("店铺未授权或授权已失效")`）；若 `expires_at is None` 或 `expires_at - now > timedelta(seconds=settings.token_refresh_skew_seconds)` → 直接返回 `cipher.decrypt(access_token_enc)`；否则用 `refresh_token_enc` 解密调 `adapter.refresh_access_token(...)`，成功则更新密文与 `expires_at` 并返回新 token；失败（`PlatformError`）→ `status="invalid"`、`last_error=str(exc)`（截断 ≤500）、commit，并抛 `UpstreamError("平台授权刷新失败")`（不泄露平台原始响应）
  - `async def refresh_authorization(session, *, tenant_id: UUID, shop_id: UUID) -> Authorization`：强制用 refresh_token 刷新（成功更新；失败同上置 invalid 并抛 `UpstreamError("平台授权刷新失败")`）
- `oauth.py` 定义 `class UpstreamError(AppError): code = "UPSTREAM_ERROR"; status_code = 502`（`AppError.__init__` 只接收 `message`）。
- HTTP（`platform:write`）：
  - `GET /api/v1/shops/{id}/authorize-url` → `{authorize_url, state}`
  - `POST /api/v1/shops/{id}/authorize` body `{code: str, state: str}` → `{shop_id, status: "active", expires_at}`
  - `POST /api/v1/shops/{id}/authorize/refresh` → `{shop_id, status, expires_at}`
- 测试（`respx` mock 平台 token endpoint；`session_factory` 直调 service 时用 `set_tenant`）：
  - `test_authorize_url_returns_state_and_client_id`
  - `test_complete_authorization_stores_encrypted_tokens`（直查 DB：enc 列不含明文；响应无 token 字段）
  - `test_complete_authorization_rejects_bad_state`
  - 裁定 M1-16（失败显形，与刷新失败 M1-12 对齐）：`complete_authorization` 捕获 `adapter.exchange_code` 抛出的 `PlatformError` → 抛 `UpstreamError("平台授权码换取 token 失败")`（HTTP 502、`code="UPSTREAM_ERROR"`，`from exc` 保留异常链但不向响应泄露平台原始响应/secret/token；异常发生在首次 `commit()` 前，DB 不写入半成品 `Authorization`）。新增测试 `test_complete_authorization_exchange_failure_returns_502_upstream_error`（先通过 `GET /api/v1/shops/{id}/authorize-url` 拿合法 `state`，respx mock 平台 token 端点返回 400，再 `POST /api/v1/shops/{id}/authorize` → 断言 HTTP 状态 502、响应 JSON `code == "UPSTREAM_ERROR"`、响应文本不含 client_secret；在 `set_tenant` 后查 DB 断言该 shop 无 `status="active"` 的 authorization 记录）。
  - 裁定 M1-18 衔接：`build_authorize_url` / `complete_authorization` 的 `redirect_uri` 改用 `oauth.py` 的 `_redirect_uri_for(adapter.platform, settings)`（完整规格见 Task 13 裁定 M1-18）。
  - `test_get_valid_access_token_refreshes_when_expiring`（authorization.expires_at = now + 30s，respx mock refresh → 返回新 token 且 DB 更新）
  - `test_get_valid_access_token_returns_cached_token_when_fresh`
  - `test_refresh_failure_marks_authorization_invalid`（respx 400 → 抛 `UpstreamError`（HTTP 502、code `UPSTREAM_ERROR`）；DB status=invalid、last_error 非空）
  - `test_authorize_requires_write_permission_403`、`test_authorize_url_cross_tenant_404`

- [ ] **Step 1: 写失败测试**
- [ ] **Step 2: 运行确认失败** → Expected: FAIL
- [ ] **Step 3: 实现**
- [ ] **Step 4: 运行**：`uv run pytest services/platform/tests -q --no-cov` → Expected: PASS；全量 pytest/ruff/mypy PASS。
- [ ] **Step 5: Commit**：`git add -A && git commit -m "feat(platform): shop authorization flow and automatic token refresh"`

---

### Task 12: gateway 按路径前缀路由到 product / platform

**Files:**
- Modify: `services/gateway/src/lms_gateway/settings.py`（追加 `product_url: str = "http://localhost:8002"`、`platform_url: str = "http://localhost:8003"`）
- Create: `services/gateway/src/lms_gateway/routing.py`
- Modify: `services/gateway/src/lms_gateway/main.py:181`（`target = settings.identity_url.rstrip("/") + path` → `target = resolve_upstream(path, settings).rstrip("/") + path`，并 import）
- Modify: `services/gateway/tests/conftest.py:19`（追加 `os.environ.setdefault("PRODUCT_URL", "http://product.test")`、`os.environ.setdefault("platform_URL", "http://platform.test")`）
- Create: `services/gateway/tests/test_routing.py`

**Interfaces:**
- `routing.py`：
  ```python
  PRODUCT_PREFIXES = (
      "/api/v1/development-projects",
      "/api/v1/development-tasks",
      "/api/v1/samples",
      "/api/v1/spus",
      "/api/v1/skus",
      "/api/v1/categories",
      "/api/v1/channel-mappings",
  )
  PLATFORM_PREFIXES = (
      "/api/v1/platform-accounts",
      "/api/v1/platform-credentials",
      "/api/v1/shops",
  )

  def resolve_upstream(path: str, settings: GatewaySettings) -> str: ...
  ```
  匹配规则：`path == prefix or path.startswith(prefix + "/")`；product 命中 → `settings.product_url`；platform 命中 → `settings.platform_url`；否则 `settings.identity_url`。
- 认证 / 限流 / 头注入逻辑不变（新服务与 identity 同用 `lms_shared.auth` 本地校验 JWT）。

- [ ] **Step 1: 写失败测试** `services/gateway/tests/test_routing.py`：
  ```python
  import pytest
  from lms_gateway.routing import resolve_upstream
  from lms_gateway.settings import GatewaySettings


  def _settings() -> GatewaySettings:
      return GatewaySettings(
          jwt_secret="unit-test-secret", identity_url="http://identity:8000",
          product_url="http://product:8000", platform_url="http://platform:8000",
      )


  def test_resolve_upstream_routes_by_prefix() -> None:
      s = _settings()
      assert resolve_upstream("/api/v1/spus", s) == "http://product:8000"
      assert resolve_upstream("/api/v1/spus/abc/skus", s) == "http://product:8000"
      assert resolve_upstream("/api/v1/platform-accounts", s) == "http://platform:8000"
      assert resolve_upstream("/api/v1/shops/abc/authorize-url", s) == "http://platform:8000"
      assert resolve_upstream("/api/v1/auth/me", s) == "http://identity:8000"
      assert resolve_upstream("/api/v1/platform/tenants", s) == "http://identity:8000"
      # 前缀必须按路径段匹配，不误吞相似前缀
      assert resolve_upstream("/api/v1/shopsomething", s) == "http://identity:8000"
      assert resolve_upstream("/api/v1/spusx", s) == "http://identity:8000"


  @pytest.mark.asyncio
  async def test_proxy_forwards_product_and_platform_paths(client, valid_token, upstream) -> None:
      for path, host in (
          ("/api/v1/spus", "product.test"),
          ("/api/v1/categories", "product.test"),
          ("/api/v1/platform-accounts", "platform.test"),
          ("/api/v1/shops/abc/authorize-url", "platform.test"),
          ("/api/v1/auth/me", "identity.test"),
      ):
          r = await client.get(path, headers={"Authorization": f"Bearer {valid_token}"})
          assert r.status_code == 200
          assert upstream.last_request.url.host == host, path
  ```
- [ ] **Step 2: 运行确认失败**：`uv run pytest services/gateway/tests/test_routing.py -q --no-cov` → Expected: FAIL（`ModuleNotFoundError: lms_gateway.routing`）
- [ ] **Step 3: 实现** `routing.py` + `settings.py` + `main.py` 替换 target 计算（保留 query 拼接与其余逻辑）。
- [ ] **Step 4: 运行**：`uv run pytest services/gateway/tests -q --no-cov` 与全量 `uv run pytest -q`、`uv run mypy packages services`、`uv run ruff check .` → Expected: PASS。
- [ ] **Step 5: Commit**：`git add -A && git commit -m "feat(gateway): route /api/v1 paths to product and platform services"`

---

### Task 13: 部署集成（Dockerfile / compose / migrate.sh / env.example / 契约测试）

**Files:**
- Create: `services/product/Dockerfile`、`services/platform/Dockerfile`（照 `services/identity/Dockerfile`：`python:3.12-slim`、uv 0.5.11、`uv sync --frozen --no-dev --all-packages`、`EXPOSE 8000`；CMD 分别 `uvicorn lms_product.main:app --host 0.0.0.0 --port 8000` / `uvicorn lms_platform.main:app --host 0.0.0.0 --port 8000`；不得 COPY `.env`）；首行注释写服务名
- Modify: `infra/docker-compose.yml`
  - 头部注释：必填变量追加 `CREDENTIAL_ENCRYPTION_KEY`；迁移顺序追加 `product / platform`
  - 新增 `product` 服务（`build.context: ..`、`dockerfile: services/product/Dockerfile`；environment：`DATABASE_URL`（同 identity 的 app_user 连接串）、`REDIS_URL: redis://redis:6379/0`、`RABBITMQ_URL`、`JWT_SECRET: ${JWT_SECRET:?...}`、`JWT_ALGORITHM: HS256`；depends_on postgres/redis/rabbitmq healthy；restart: unless-stopped；不发布 ports）
  - 新增 `platform` 服务（同上 + `CREDENTIAL_ENCRYPTION_KEY: ${CREDENTIAL_ENCRYPTION_KEY:?set CREDENTIAL_ENCRYPTION_KEY in .env or environment}`、`OAUTH_REDIRECT_URI: ${OAUTH_REDIRECT_URI:-http://localhost/api/v1/oauth/callback}`、`EBAY_OAUTH_REDIRECT_URI: ${EBAY_OAUTH_REDIRECT_URI:-}`、`TOKEN_REFRESH_SKEW_SECONDS: "300"`；不发布 ports）
  - `gateway.environment` 追加 `PRODUCT_URL: http://product:8000`、`PLATFORM_URL: http://platform:8000`；`gateway.depends_on` 追加 `product` / `platform`（`condition: service_started`）
- Modify: `infra/migrate.sh:19-22`（`alembic upgrade head` 链追加 `&& cd /app/services/product && alembic upgrade head && cd /app/services/platform && alembic upgrade head`；注释同步）
- Modify: `infra/env.example`（"必填" 段追加 `CREDENTIAL_ENCRYPTION_KEY=` 及注释：Fernet key，可用 `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"` 生成）
- Modify: `tests/contract/test_deploy.py`
- Modify: `tests/contract/test_migrations.py`

**Interfaces:**
- `tests/contract/test_deploy.py` 更新点：
  - `test_every_service_has_dockerfile` 与 `test_dockerfiles_base_image_uv_sync_and_no_secrets` 的循环元组追加 `"product"`、`"platform"`（原：`("identity", "gateway", "worker", "plugin-runner")`）
  - 新增：
    ```python
    def test_compose_has_product_and_platform_services() -> None:
        compose = (ROOT / "infra" / "docker-compose.yml").read_text(encoding="utf-8")
        for name in ("product", "platform"):
            block = _compose_service_block(compose, name)
            assert f"dockerfile: services/{name}/Dockerfile" in block
            assert "DATABASE_URL" in block
            assert "JWT_SECRET:?" in block
            assert not re.search(r"(?m)^\s+ports\s*:", block)
        assert "CREDENTIAL_ENCRYPTION_KEY:?" in _compose_service_block(compose, "platform")

    def test_gateway_knows_product_and_platform_upstreams() -> None:
        compose = (ROOT / "infra" / "docker-compose.yml").read_text(encoding="utf-8")
        block = _compose_service_block(compose, "gateway")
        assert "PRODUCT_URL: http://product:8000" in block
        assert "PLATFORM_URL: http://platform:8000" in block

    def test_migrate_script_upgrades_product_and_platform() -> None:
        text = (ROOT / "infra" / "migrate.sh").read_text(encoding="utf-8")
        assert "cd /app/services/product && alembic upgrade head" in text
        assert "cd /app/services/platform && alembic upgrade head" in text
    ```

- 裁定 M1-17（迁移契约与 `infra/migrate.sh` 的 6 服务共享库链对齐，`tests/contract/test_migrations.py` 更新点）：
  - `MIGRATION_INIS` 末尾按序追加 `"services/product/alembic.ini"`、`"services/platform/alembic.ini"`（顺序 shared → identity → worker → plugin-runner → product → platform，与 `infra/migrate.sh` 完全一致）。
  - `_assert_version_tables` docstring「四个服务」改为「六个服务」；`version_tables` 字典追加 `"alembic_version_product": "0001_product_init"` 与 `"alembic_version_platform": "0001_platform_init"`（两者均在 `public` schema，已在 `env.py` 核实 `version_table` 未指定 schema）。
  - `_assert_app_user_grants` 的 `checks` 追加 `"product schema": "SELECT has_schema_privilege('app_user', 'product', 'USAGE')"`、`"platform schema": "SELECT has_schema_privilege('app_user', 'platform', 'USAGE')"`、`"product.spu SELECT": "SELECT has_table_privilege('app_user', 'product.spu', 'SELECT')"`、`"product.spu INSERT": "SELECT has_table_privilege('app_user', 'product.spu', 'INSERT')"`、`"platform.shop SELECT": "SELECT has_table_privilege('app_user', 'platform.shop', 'SELECT')"`、`"platform.shop INSERT": "SELECT has_table_privilege('app_user', 'platform.shop', 'INSERT')"`；实际查询元组追加 `"product.spu"`、`"platform.shop"`（两表 FORCE RLS，未 `set_tenant` 时 `count(*)` 应为 0，现有 `== 0` 断言直接成立）。
  - `test_all_services_migrate_on_one_database_with_app_user_grants` docstring「四个迁移」改为「六个迁移」；文件顶部 `MIGRATION_INIS` 上方注释同步补全 6 个迁移；`infra/migrate.sh` 第 2 行注释改为 `# 以 admin 角色（POSTGRES_USER）执行全部数据库迁移：shared / identity / worker / plugin-runner / product / platform。`。
  - 不得改动 `tests/contract/test_migrations.py` 文件名，也不得用 `sys.modules.pop` 变通。
- 裁定 M1-18（多平台共存 redirect_uri 按平台区分，解决 Task 12–14 报告 concern 1；完全向后兼容）：
  - 背景：`settings.oauth_redirect_uri` 为单值，但 Amazon `exchange_code` 的 `redirect_uri` 是回调 URL（调研 §1.2.4），eBay `authorize_url`/`exchange_code` 的 `redirect_uri` 必须是 RuName（调研 §2.2.3），两者共用一个值时真实环境必有一家失败。
  - `services/platform/src/lms_platform/settings.py`：`PlatformSettings` 新增 `ebay_oauth_redirect_uri: str | None = None`（环境变量 `EBAY_OAUTH_REDIRECT_URI`）；`oauth_redirect_uri` 字段与默认值保持不变。
  - `services/platform/src/lms_platform/oauth.py`：新增内部函数
    ```python
    def _redirect_uri_for(platform: str, settings: PlatformSettings) -> str:
        """eBay 优先使用 EBAY_OAUTH_REDIRECT_URI（RuName），未设/空串回退 OAUTH_REDIRECT_URI。"""
        if platform == "ebay":
            return settings.ebay_oauth_redirect_uri or settings.oauth_redirect_uri
        return settings.oauth_redirect_uri
    ```
    `build_authorize_url` 调 `adapter.authorize_url` 与 `complete_authorization` 调 `adapter.exchange_code` 处的 `redirect_uri=settings.oauth_redirect_uri` 均改为 `redirect_uri=_redirect_uri_for(adapter.platform, settings)`（`_settings()` 每次新建实例，读最新 env）。
  - `infra/docker-compose.yml`：`platform` 服务 `OAUTH_REDIRECT_URI` 改为 `${OAUTH_REDIRECT_URI:-http://localhost/api/v1/oauth/callback}`，下一行追加 `EBAY_OAUTH_REDIRECT_URI: ${EBAY_OAUTH_REDIRECT_URI:-}`。
  - `infra/env.example`：文末追加注释掉的选填示例（不要加入「必填」段）：
    ```
    # 可选：OAuth 回调 URL（默认 http://localhost/api/v1/oauth/callback，Amazon/Temu 使用）
    # OAUTH_REDIRECT_URI=http://localhost/api/v1/oauth/callback
    # 可选：eBay 专用 RuName（设置后 eBay 授权/换 token 使用它，未设则回退 OAUTH_REDIRECT_URI）
    # EBAY_OAUTH_REDIRECT_URI=
    ```
  - 测试（写入 `services/platform/tests/test_oauth.py`，复用现有 `_setup_shop(client, make_auth, tid, platform=..., client_id=...)` 返回 `(shop, headers)`；沿用 `_oauth_module()` 延迟导入模式，不要在模块顶层 import ORM 模型）：
    - `test_ebay_authorize_and_exchange_use_ebay_ru_name_override`：`monkeypatch.setenv('OAUTH_REDIRECT_URI', 'https://app.example.com/api/v1/oauth/callback')`、`monkeypatch.setenv('EBAY_OAUTH_REDIRECT_URI', 'RuName-Override-123')`；建 eBay 店铺后 `GET /api/v1/shops/{id}/authorize-url` → 解析返回 `authorize_url` query 断言 `redirect_uri == ['RuName-Override-123']`；respx mock `POST https://api.ebay.com/identity/v1/oauth2/token` 返回 `200` JSON `{'access_token': 'eb-at-1', 'refresh_token': 'eb-rt-1', 'expires_in': 7200, 'token_type': 'Bearer'}`，`POST /api/v1/shops/{id}/authorize` body `{'code': 'c1', 'state': state}` → 200，断言 token 请求 form `redirect_uri == 'RuName-Override-123'`。
    - `test_amazon_exchange_ignores_ebay_ru_name_override`：同样设置上述两个 env；建 amazon 店铺拿 `state` 后 respx mock `POST https://api.amazon.com/auth/o2/token` 返回 200 JSON `{'access_token': 'amz-at-1', 'refresh_token': 'amz-rt-1', 'expires_in': 3600, 'token_type': 'bearer'}`，`POST /api/v1/shops/{id}/authorize` → 200，断言请求 form `redirect_uri == 'https://app.example.com/api/v1/oauth/callback'`（不受 eBay RuName 影响）。
    - `test_ebay_redirect_uri_falls_back_to_oauth_redirect_uri_when_unset`：`monkeypatch.delenv('EBAY_OAUTH_REDIRECT_URI', raising=False)`，`monkeypatch.setenv('OAUTH_REDIRECT_URI', 'https://app.example.com/fallback-cb')`；eBay `authorize-url` 返回 query `redirect_uri == ['https://app.example.com/fallback-cb']`。
- [ ] **Step 1: 写失败测试**（上述 `tests/contract/test_deploy.py` 与 `tests/contract/test_migrations.py` 改动）。
- [ ] **Step 2: 运行确认失败**：`uv run pytest tests/contract/test_deploy.py -q --no-cov` → Expected: FAIL（缺 Dockerfile / 服务块 / 迁移行 / 元组内文件不存在）；另运行 `uv run pytest tests/contract/test_migrations.py -q --no-cov` 确认 6 个迁移在同一共享库依次执行且授权断言通过（Task 3/8 迁移已存在，此测试为契约补齐）。
- [ ] **Step 3: 实现** Dockerfile、compose、migrate.sh、env.example。
- [ ] **Step 4: 运行**：`uv run pytest tests/contract -q --no-cov`、全量 `uv run pytest -q` → Expected: PASS；`POSTGRES_PASSWORD=x RABBITMQ_PASSWORD=x JWT_SECRET=x CREDENTIAL_ENCRYPTION_KEY=x docker compose -f infra/docker-compose.yml config -q`（docker compose v2 可用时）→ 退出码 0。
- [ ] **Step 5: Commit**：`git add -A && git commit -m "chore(infra): add product and platform services to compose, migrations and contract tests"`

---

### Task 14: 文档与 M1 验收记录

**Files:**
- Modify: `README.md`（第 28 行进度 callout、第 212 行 M1 里程碑行改 `✅ 已完成`、第 230 行后新增 M1 实施计划行、项目结构 `services/` 注释如缺 product/platform 则补）；`README.en.md` 对应行（第 28、207、225 行）
- Modify: `CHANGELOG.md`（顶部新增 `## [0.2.0] - 2027-01-01`，Added 列 product / platform / gateway 路由 / lms_shared.auth / 部署 / 文档）
- Modify: `docs/project/README.md`（「当前文档」追加 M1 实施计划与平台调研文档路径）
- Modify: `docs/superpowers/specs/2026-12-31-listing-manage-system-design.md`（变更记录追加一行 M1 交付记录）
- Create/确认：`docs/project/reviews/2027-01-01-platform-api-research.md`（调研 worker 产出，若存在则一并 `git add`）
- Create: `tests/contract/test_m1_docs.py`
- 裁定补充（写入 README 或部署说明与已知限制，eBay 配置按裁定 M1-18 表述）：eBay 的 RuName 通过 `EBAY_OAUTH_REDIRECT_URI` 单独配置（未设置时回退 `OAUTH_REDIRECT_URI`，多平台同时部署时 Amazon/Temu 的 `OAUTH_REDIRECT_URI` 保持回调 URL 不受影响）；将 README.md / README.en.md 原「`OAUTH_REDIRECT_URI` 在 eBay 环境必须设为 RuName」那条 bullet 替换为上述 `EBAY_OAUTH_REDIRECT_URI` + 回退说明；Amazon OAuth 回调携带 `selling_partner_id` 与 `spapi_oauth_code`（`spapi_oauth_code` 5 分钟有效）；已知限制如实列出：TikTok `service_id` 与 `app_key` 值是否恒等未核实、TikTok HMAC-SHA256 摘要 hex 编码调研未逐字摘录、Temu 无 refresh token 需重新授权（M1-10）、M1 不做跨租户后台定时刷新（M1-2）。

**Interfaces:**
- `tests/contract/test_m1_docs.py` 断言文档状态与交付一致（纯文本检查，不引第三方库）：
  ```python
  from pathlib import Path

  ROOT = Path(__file__).resolve().parents[2]


  def test_readme_marks_m1_done() -> None:
      zh = (ROOT / "README.md").read_text(encoding="utf-8")
      en = (ROOT / "README.en.md").read_text(encoding="utf-8")
      assert "⏳ 下一步" not in zh
      assert "⏳ Next" not in en
      assert "✅ 已完成" in zh.split("**M1")[1].splitlines()[0]
      assert "✅ Done" in en.split("**M1")[1].splitlines()[0]


  def test_changelog_has_m1_release() -> None:
      text = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
      assert "## [0.2.0] - 2027-01-01" in text
      assert "product" in text and "platform" in text


  def test_project_docs_index_lists_m1_plan() -> None:
      text = (ROOT / "docs" / "project" / "README.md").read_text(encoding="utf-8")
      assert "2027-01-01-m1-products-and-platform-accounts.md" in text
  ```

**验收清单（写入最终报告，不新增文件）：**
- [ ] `uv run pytest -q` 全量 PASS 且覆盖率 ≥ 80%
- [ ] `uv run mypy packages services`、`uv run ruff check .`、`pnpm --dir apps/web test` 通过
- [ ] M1 验收 1（产品开发 → SPU/SKU 全流程）：由 Task 5 `convert` 测试 + Task 7 SPU/SKU 测试覆盖
- [ ] M1 验收 2（4 平台店铺授权、token 自动刷新）：由 Task 10 四适配器测试 + Task 11 授权/刷新/失效测试覆盖

- [ ] **Step 1: 写失败测试** `tests/contract/test_m1_docs.py`（上述断言）。
- [ ] **Step 2: 运行确认失败**：`uv run pytest tests/contract/test_m1_docs.py -q --no-cov` → Expected: FAIL（README 仍是 ⏳、CHANGELOG 无 0.2.0、索引无 M1 计划）。
- [ ] **Step 3: 更新文档**（按 Files 列表逐项修改；README 中进度 callout 的数字以本轮全量 `uv run pytest -q` 实际输出为准，不得编造）。
- [ ] **Step 4: 运行验证**：`uv run pytest -q`、`uv run mypy packages services`、`uv run ruff check .`、`python3 scripts/verify_workflow.py` → Expected: PASS（verify_workflow 全绿）。
- [ ] **Step 5: Commit**：`git add -A && git commit -m "docs: mark M1 milestone delivered (products and platform accounts)"`

---

## Self-Review

**1. Spec coverage**
- design §3.2.1/§3.2.2 商品域（类目/属性、开发项目/任务/样品、SPU/SKU/图片/渠道映射）→ Task 3–7。
- design §3.2.7 / architecture §3.2 平台域（platform 服务 account / oauth / credential / adapter / quota）→ Task 8–11（`rate_limit_quota` 建表在 Task 8；令牌桶限流实现留给 M3 刊登接入时使用，本计划只落表结构）。
- design §4.2 状态机（开发项目 draft→in_progress→review→approved→converted，rejected/cancelled；驳回重提）→ Task 5。
- design §8.2 M1 验收（产品开发 → SPU/SKU 全流程；4 平台店铺授权、token 自动刷新）→ Task 5/7/10/11 + Task 14 验收清单。
- architecture §6 PlatformAdapter 接口 → Task 10 实现 OAuth 子集（capabilities / authorize_url / exchange_code / refresh_access_token / fetch_shop）与 `PlatformError` 归一化；刊登/订单等方法归 M3–M5 各自里程碑实现。
- 多租户隔离（RLS + set_tenant + 跨租户 404）→ Task 3/8 的 RLS 测试与 Task 4/9/11 的跨租户用例；越权 403 → 各 API 测试；密文落库 → Task 9/11；刷新失败置 invalid + last_error → Task 11；非法状态流转 409 → Task 5。

**2. Step scan**
每个 Task 的步骤均为「写失败测试 → 确认 FAIL → 实现 → 全量验证 PASS → git commit」五步；测试断言、接口签名、状态码、表结构均已给出精确值；未用「TBD / 适当处理」等无决定内容。

**3. Type consistency**
- `lms_shared.auth` 的 `CurrentUser` / `get_current_user` / `require_permission` 在 Task 1 定义，Task 3–11 的 `api/*.py` 统一使用 `Depends(require_permission("<code>"))` 与 `current: CurrentUser`。
- `TokenCipher`（Task 9）在 Task 11 的 `oauth.py` 复用；`PlatformAdapter` / `PlatformCredentials` / `OAuthToken` / `PlatformError` / `get_adapter`（Task 10）在 Task 11 使用，命名一致。
- 表名/列名：product 用 `spu` / `sku` / `spu_image` / `category` / `category_attribute` / `development_project` / `review_record` / `development_task` / `sample` / `channel_mapping`；platform 用 `platform_account` / `shop` / `credential` / `authorization` / `rate_limit_quota`，与 Task 3/8 定义一致。

**4. Review Focus**
每条 Review Focus 都有对应测试：跨租户访问（Task 4/9/11 的 `*_cross_tenant_404` 与 `*_cross_tenant_403`）；越权（各 `test_missing_permission_returns_403` / `test_authorize_requires_write_permission_403`）；密文（Task 9 `test_credentials_are_encrypted_at_rest`、Task 11 `test_complete_authorization_stores_encrypted_tokens`）；刷新失败（Task 11 `test_refresh_failure_marks_authorization_invalid`）；状态机非法流转（Task 5 `test_invalid_transition_returns_409`）。

**5. Proportion**
计划以签名、表结构、测试断言与验证命令为主，无逐行实现转录；Task 1–2 为共享/权限小改动，Task 3–11 按服务域切分，Task 12–14 为集成与文档收尾。

---
