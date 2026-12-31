# M0 工程底座 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 搭起 V1 的工程底座：monorepo 工具链 + shared kernel（多租户 / 事件 / 任务）+ identity（租户 / 用户 / RBAC / 审计）+ gateway + worker + plugin-runner 骨架 + 可观测性 + 部署与 CI 门禁。

**Architecture:** 一个 uv / pnpm workspace 的 monorepo，每个服务独立项目、独立启动。本计划建 6 个 Python 包（shared、plugin-sdk、identity、gateway、worker、plugin-runner）+ 1 个 Vue 应用（apps/web）。服务间同步走内部 HTTP、异步走 outbox 事件；共享 PostgreSQL 集群、每服务独立 schema、RLS 兜底。

**Tech Stack:** Python 3.12 / FastAPI / Pydantic v2 / SQLAlchemy 2.0 async / Alembic / PostgreSQL 16 / Redis 7 / RabbitMQ / aio-pika / uv / Vue 3 + TypeScript + Vite + Pinia + Element Plus / pnpm / Docker Compose / GitHub Actions。

**Spec:** docs/superpowers/specs/2026-12-31-listing-manage-system-design.md

## Global Constraints

- Python 3.12；`uv` 管理 Python 依赖；`pnpm` 管理前端依赖。
- 测试覆盖率 ≥ 80%，阻断门禁；不得降低阈值或让门禁失效。
- 所有业务表带 `tenant_id UUID NOT NULL`；PostgreSQL RLS 兜底：`USING (tenant_id = current_setting('app.tenant_id')::uuid)`。
- 服务间不直连数据库；同步走内部 API，异步走 outbox 事件。
- 事件信封字段：`event_id, event_type, event_version, tenant_id, aggregate_type, aggregate_id, occurred_at, trace_id, payload`；事件命名 `{domain}.{aggregate}.{verb}`。
- 任务状态：`pending → running → succeeded | partially_succeeded | failed → retrying → dead`。
- 插件只走 `plugin-runner`（进程外），扩展点版本化 `api_version`，分 sync / async。
- 时间一律 UTC 存储。
- 中文注释、中文交流。

## Review Focus

1. **跨租户访问**：租户 A 的 token 读租户 B 的数据 → 必须被挡（RLS 或租户上下文）— Task 3 的 RLS 测试 + Task 7 的审计日志隔离测试。
2. **过期 / 伪造 JWT**：过期或签名错误的 token → gateway 必须 401，不得透传 — Task 8 测试。
3. **同一 `event_id` 重复投递**：worker 只处理一次 — Task 9 测试。
4. **插件超时 / 抛异常**：核心流程不被拖垮，`plugin_execution_log` 记录失败 — Task 10 测试。
5. **重复注册同 slug / 同邮箱**：必须 409，不产生脏数据 — Task 6 测试。

---

### Task 1: Monorepo 骨架与质量门禁

**Files:**
- Create: `pyproject.toml`
- Create: `.python-version`
- Create: `.gitignore`
- Create: `pnpm-workspace.yaml`
- Create: `packages/shared/pyproject.toml`
- Create: `packages/shared/src/lms_shared/__init__.py`
- Create: `.github/workflows/ci.yml`
- Test: `tests/contract/test_quality_gate.py`

**Interfaces:**
- Consumes: 无
- Produces: uv workspace 根（`packages/*`、`services/*` 为成员）；`lms_shared` 包骨架；CI 工作流

- [ ] **Step 1: 写质量门禁契约测试**

```python
# tests/contract/test_quality_gate.py
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_coverage_threshold_matches_ci_and_is_blocking() -> None:
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")

    m_py = re.search(r"fail_under\s*=\s*(\d+)", pyproject)
    m_ci = re.search(r"--cov-fail-under=(\d+)", ci)
    assert m_py is not None and m_ci is not None
    assert m_py.group(1) == m_ci.group(1)
    assert int(m_py.group(1)) >= 80


def test_ci_test_step_is_blocking() -> None:
    ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert "continue-on-error: true" not in ci
```

- [ ] **Step 2: 运行测试确认失败**

Run: `uv run --with pytest pytest tests/contract/test_quality_gate.py -v`
Expected: FAIL（`FileNotFoundError`：`pyproject.toml` 不存在）

- [ ] **Step 3: 创建骨架文件**

`pyproject.toml`：

```toml
[project]
name = "listing-manage-system"
version = "0.1.0"
requires-python = ">=3.12"

[tool.uv.workspace]
members = ["packages/*", "services/*"]

[tool.pytest.ini_options]
asyncio_mode = "auto"
testpaths = ["tests", "packages", "services"]
addopts = "--cov --cov-report=term-missing --cov-fail-under=80"

[tool.coverage.run]
source = ["lms_shared", "lms_plugin_sdk", "lms_identity", "lms_gateway", "lms_worker", "lms_plugin_runner"]

[tool.coverage.report]
fail_under = 80

[tool.ruff]
line-length = 100
target-version = "py312"

[tool.ruff.lint]
select = ["E", "F", "I", "UP", "B"]

[tool.mypy]
python_version = "3.12"
strict = true
```

`.python-version`：`3.12`

`.gitignore`：Python（`__pycache__/`、`.venv/`、`.pytest_cache/`、`.coverage`、`*.egg-info/`）、Node（`node_modules/`、`dist/`）、环境（`.env`、`.env.*`）。

`pnpm-workspace.yaml`：

```yaml
packages:
  - "apps/*"
```

`packages/shared/pyproject.toml`：

```toml
[project]
name = "lms-shared"
version = "0.1.0"
requires-python = ">=3.12"
dependencies = [
  "pydantic>=2",
  "pydantic-settings>=2",
  "sqlalchemy[asyncio]>=2",
  "asyncpg>=0.29",
  "aio-pika>=9",
  "argon2-cffi>=23",
  "pyjwt>=2",
]

[build-system]
requires = ["hatchling"]
build-backend = "hatchling.build"

[tool.hatch.build.targets.wheel]
packages = ["src/lms_shared"]
```

`packages/shared/src/lms_shared/__init__.py`：`__version__ = "0.1.0"`

`.github/workflows/ci.yml`：

```yaml
name: ci

on: [push, pull_request]

jobs:
  python:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: astral-sh/setup-uv@v5
      - run: uv sync --all-packages
      - run: uv run ruff check .
      - run: uv run mypy packages services
      - run: uv run pytest --cov --cov-fail-under=80
```

- [ ] **Step 4: 运行测试确认通过**

Run: `uv sync --all-packages && uv run pytest tests/contract/test_quality_gate.py -v`
Expected: PASS（2 passed）

- [ ] **Step 5: 提交**

```bash
git add pyproject.toml .python-version .gitignore pnpm-workspace.yaml packages/shared tests/contract .github
git commit -m "chore: monorepo 骨架与质量门禁"
```

---

### Task 2: shared kernel — 配置、错误模型、请求上下文、结构化日志

**Files:**
- Create: `packages/shared/src/lms_shared/config.py`
- Create: `packages/shared/src/lms_shared/errors.py`
- Create: `packages/shared/src/lms_shared/context.py`
- Create: `packages/shared/src/lms_shared/logging.py`
- Test: `packages/shared/tests/test_errors.py`
- Test: `packages/shared/tests/test_config.py`
- Test: `packages/shared/tests/test_logging.py`

**Interfaces:**
- Consumes: `lms_shared` 包（Task 1）
- Produces: `BaseServiceSettings`、`AppError / NotFoundError / UnauthenticatedError / PermissionDeniedError / ConflictError`、`RequestContext / set_context / get_context / reset_context`、`configure_logging / JsonFormatter / get_logger`

- [ ] **Step 1: 写失败测试**

```python
# packages/shared/tests/test_errors.py
from lms_shared.errors import ConflictError, NotFoundError, PermissionDeniedError


def test_error_codes_and_status() -> None:
    assert PermissionDeniedError("no").status_code == 403
    assert PermissionDeniedError("no").code == "PERMISSION_DENIED"
    assert NotFoundError("gone").status_code == 404
    assert ConflictError("dup").status_code == 409
    assert NotFoundError("gone").message == "gone"
```

```python
# packages/shared/tests/test_config.py
import pytest
from pydantic import ValidationError

from lms_shared.config import BaseServiceSettings


def test_settings_reads_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://u:p@localhost:5432/db")
    monkeypatch.setenv("REDIS_URL", "redis://localhost:6379/0")
    monkeypatch.setenv("RABBITMQ_URL", "amqp://guest:guest@localhost:5672/")
    monkeypatch.setenv("JWT_SECRET", "test-secret")
    s = BaseServiceSettings()
    assert s.jwt_algorithm == "HS256"
    assert s.access_token_ttl_minutes == 30
    assert s.refresh_token_ttl_days == 7
    assert s.env == "dev"


def test_settings_requires_jwt_secret(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("JWT_SECRET", raising=False)
    with pytest.raises(ValidationError):
        BaseServiceSettings()
```

```python
# packages/shared/tests/test_logging.py
import json
import logging
from uuid import uuid4

from lms_shared.context import RequestContext, reset_context, set_context
from lms_shared.logging import JsonFormatter


def test_json_formatter_includes_context_fields() -> None:
    token = set_context(RequestContext(request_id="r1", trace_id="t1", tenant_id=uuid4()))
    try:
        record = logging.LogRecord("lms", logging.INFO, __file__, 1, "hello", (), None)
        payload = json.loads(JsonFormatter("identity").format(record))
        assert payload["service"] == "identity"
        assert payload["msg"] == "hello"
        assert payload["request_id"] == "r1"
        assert payload["trace_id"] == "t1"
        assert payload["tenant_id"] is not None
    finally:
        reset_context(token)


def test_context_default_is_none() -> None:
    from lms_shared.context import get_context

    assert get_context() is None
```

- [ ] **Step 2: 运行测试确认失败**

Run: `uv run pytest packages/shared/tests -v`
Expected: FAIL（`ModuleNotFoundError: No module named 'lms_shared.config'`）

- [ ] **Step 3: 实现四个模块**

`config.py`：

```python
class BaseServiceSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    env: str = "dev"
    database_url: str
    redis_url: str
    rabbitmq_url: str
    jwt_secret: str
    jwt_algorithm: str = "HS256"
    access_token_ttl_minutes: int = 30
    refresh_token_ttl_days: int = 7
```

`errors.py`：`AppError(Exception)`（类属性 `code`、`status_code`，实例 `message`）；子类 `NotFoundError(404, NOT_FOUND)`、`UnauthenticatedError(401, UNAUTHENTICATED)`、`PermissionDeniedError(403, PERMISSION_DENIED)`、`ConflictError(409, CONFLICT)`。

`context.py`：`@dataclass(frozen=True) class RequestContext`（`request_id: str`、`trace_id: str`、`tenant_id: UUID | None = None`、`user_id: UUID | None = None`）；模块级 `ContextVar`；`set_context(ctx) -> Token`、`get_context() -> RequestContext | None`、`reset_context(token) -> None`。

`logging.py`：`JsonFormatter(service_name: str)` 输出 JSON：`ts`、`service`、`level`、`logger`、`msg`、`request_id`、`trace_id`、`tenant_id`（从 `get_context()` 取，无上下文时写 `null`）；`configure_logging(service_name: str, level: int = logging.INFO) -> None` 设置根 logger 的 handler 与 formatter；`get_logger(name: str) -> logging.Logger`。

- [ ] **Step 4: 运行测试确认通过**

Run: `uv run pytest packages/shared/tests -v`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add packages/shared
git commit -m "feat(shared): config, errors, request context, json logging"
```

---

### Task 3: shared kernel — 数据库会话、租户上下文、RLS

**Files:**
- Create: `packages/shared/src/lms_shared/db.py`
- Test: `packages/shared/tests/test_rls.py`
- Modify: `packages/shared/pyproject.toml`（dev 依赖加 `pytest-asyncio`、`testcontainers[postgres]`）

**Interfaces:**
- Consumes: `RequestContext`（Task 2）
- Produces: `Base`、`create_engine(database_url: str) -> AsyncEngine`、`create_session_factory(engine) -> async_sessionmaker[AsyncSession]`、`set_tenant(session: AsyncSession, tenant_id: UUID) -> None`

- [ ] **Step 1: 写 RLS 失败测试**

```python
# packages/shared/tests/test_rls.py
from uuid import uuid4

import pytest
from sqlalchemy import text
from testcontainers.community.postgres import PostgresContainer

from lms_shared.db import create_engine, create_session_factory, set_tenant


@pytest.fixture(scope="module")
def pg_url():
    with PostgresContainer("postgres:16-alpine") as pg:
        yield pg.get_connection_url().replace("postgresql+psycopg2", "postgresql+asyncpg")


@pytest.mark.asyncio
async def test_rls_filters_other_tenant_rows(pg_url: str) -> None:
    tenant_a, tenant_b = uuid4(), uuid4()
    engine = create_engine(pg_url)
    async with engine.begin() as conn:
        await conn.execute(text("CREATE SCHEMA demo"))
        await conn.execute(text(
            "CREATE TABLE demo.item (id uuid PRIMARY KEY, tenant_id uuid NOT NULL, name text NOT NULL)"
        ))
        await conn.execute(text("ALTER TABLE demo.item ENABLE ROW LEVEL SECURITY"))
        await conn.execute(text(
            "CREATE POLICY tenant_isolation ON demo.item "
            "USING (tenant_id = current_setting('app.tenant_id')::uuid)"
        ))
        await conn.execute(text(
            "INSERT INTO demo.item VALUES (gen_random_uuid(), :a, 'a'), (gen_random_uuid(), :b, 'b')"
        ), {"a": str(tenant_a), "b": str(tenant_b)})
        await conn.execute(text("CREATE ROLE app_user NOLOGIN"))
        await conn.execute(text("GRANT USAGE ON SCHEMA demo TO app_user"))
        await conn.execute(text("GRANT SELECT ON demo.item TO app_user"))

    factory = create_session_factory(engine)
    async with factory() as session:
        await set_tenant(session, tenant_a)
        await session.execute(text("SET ROLE app_user"))
        rows = (await session.execute(text("SELECT name FROM demo.item"))).scalars().all()
        assert rows == ["a"]
    await engine.dispose()
```

- [ ] **Step 2: 运行测试确认失败**

Run: `uv run pytest packages/shared/tests/test_rls.py -v`
Expected: FAIL（`ModuleNotFoundError: lms_shared.db`）

- [ ] **Step 3: 实现 `db.py`**

- `class Base(DeclarativeBase)`：所有模型的公共基类
- `create_engine(database_url)`：`create_async_engine(database_url, pool_pre_ping=True)`
- `create_session_factory(engine)`：`async_sessionmaker(engine, expire_on_commit=False)`
- `set_tenant(session, tenant_id)`：`await session.execute(text("SELECT set_config('app.tenant_id', :tid, true)"), {"tid": str(tenant_id)})`
- 注意：PostgreSQL 超级用户会绕过 RLS，所以测试里用 `SET ROLE app_user` 切到非超级用户角色验证策略生效

- [ ] **Step 4: 运行测试确认通过**

Run: `uv run pytest packages/shared/tests/test_rls.py -v`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add packages/shared
git commit -m "feat(shared): db session, tenant context, RLS helper"
```

---

### Task 4: shared kernel — 事件信封、outbox、relay

**Files:**
- Create: `packages/shared/src/lms_shared/events.py`
- Create: `packages/shared/src/lms_shared/outbox.py`
- Test: `packages/shared/tests/test_events.py`
- Test: `packages/shared/tests/test_outbox.py`

**Interfaces:**
- Consumes: `Base`、`create_engine`、`create_session_factory`（Task 3）
- Produces: `EventEnvelope`、`make_event(...)`、`OutboxMessage`、`add_event(session, envelope)`、`OutboxRelay(session_factory, publish, batch_size=100)` 及 `run_once() -> int`

- [ ] **Step 1: 写失败测试**

```python
# packages/shared/tests/test_events.py
from uuid import uuid4

from lms_shared.events import make_event


def test_make_event_fills_envelope_fields() -> None:
    tenant_id, agg_id = uuid4(), uuid4()
    env = make_event(
        event_type="identity.tenant.registered",
        tenant_id=tenant_id,
        aggregate_type="Tenant",
        aggregate_id=agg_id,
        payload={"slug": "acme"},
    )
    assert env.event_type == "identity.tenant.registered"
    assert env.event_version == 1
    assert env.tenant_id == tenant_id
    assert env.aggregate_type == "Tenant"
    assert env.aggregate_id == agg_id
    assert env.payload == {"slug": "acme"}
    assert env.occurred_at.tzinfo is not None
    assert env.event_id is not None
```

```python
# packages/shared/tests/test_outbox.py
from uuid import uuid4

import pytest
from sqlalchemy import text

from lms_shared.db import Base, create_engine, create_session_factory
from lms_shared.events import make_event
from lms_shared.outbox import OutboxMessage, OutboxRelay, add_event


@pytest.mark.asyncio
async def test_add_event_and_relay_publishes(pg_url: str) -> None:
    engine = create_engine(pg_url)
    async with engine.begin() as conn:
        await conn.execute(text("CREATE SCHEMA IF NOT EXISTS shared"))
        await conn.run_sync(Base.metadata.create_all)
    factory = create_session_factory(engine)
    env = make_event(event_type="identity.tenant.registered", tenant_id=uuid4(),
                     aggregate_type="Tenant", aggregate_id=uuid4(), payload={"slug": "acme"})
    async with factory() as session:
        await add_event(session, env)
        await session.commit()

    published = []

    async def publish(e):
        published.append(e)

    relay = OutboxRelay(factory, publish)
    assert await relay.run_once() == 1
    assert published[0].event_id == env.event_id
    assert await relay.run_once() == 0
    await engine.dispose()


@pytest.mark.asyncio
async def test_relay_failure_keeps_unpublished_and_counts_attempts(pg_url: str) -> None:
    engine = create_engine(pg_url)
    factory = create_session_factory(engine)
    env = make_event(event_type="identity.tenant.registered", tenant_id=uuid4(),
                     aggregate_type="Tenant", aggregate_id=uuid4(), payload={})
    async with factory() as session:
        await add_event(session, env)
        await session.commit()

    async def publish(e):
        raise RuntimeError("broker down")

    relay = OutboxRelay(factory, publish)
    assert await relay.run_once() == 0
    async with factory() as session:
        row = (await session.execute(text("SELECT attempts, published_at FROM shared.outbox"))).one()
        assert row.attempts == 1
        assert row.published_at is None
    await engine.dispose()
```

- [ ] **Step 2: 运行测试确认失败**

Run: `uv run pytest packages/shared/tests/test_events.py packages/shared/tests/test_outbox.py -v`
Expected: FAIL（`ModuleNotFoundError: lms_shared.events`）

- [ ] **Step 3: 实现 `events.py` 与 `outbox.py`**

`events.py`：`EventEnvelope(BaseModel)` 字段 `event_id: UUID`、`event_type: str`、`event_version: int = 1`、`tenant_id: UUID`、`aggregate_type: str`、`aggregate_id: UUID`、`occurred_at: datetime`、`trace_id: str | None = None`、`payload: dict[str, Any] = Field(default_factory=dict)`；`make_event(...)` 生成 `event_id=uuid4()`、`occurred_at=datetime.now(UTC)`。

`outbox.py`：`OutboxMessage(Base)`（`__table_args__ = {"schema": "shared"}`；字段 `id`、`event_id` unique、`event_type`、`event_version`、`tenant_id`、`aggregate_type`、`aggregate_id`、`occurred_at`、`trace_id`、`payload` JSONB、`published_at` nullable、`attempts` int default 0）；`add_event(session, envelope)` 写一行；`OutboxRelay.run_once()`：`SELECT ... WHERE published_at IS NULL ORDER BY occurred_at LIMIT batch_size FOR UPDATE SKIP LOCKED` → 逐条 `await publish(envelope)` → 成功写 `published_at`，失败 `attempts += 1` → 提交 → 返回成功条数。

- [ ] **Step 4: 运行测试确认通过**

Run: `uv run pytest packages/shared/tests -v`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add packages/shared
git commit -m "feat(shared): event envelope and outbox relay"
```

---

### Task 5: identity — 数据模型与 Alembic 迁移

**Files:**
- Create: `services/identity/pyproject.toml`
- Create: `services/identity/src/lms_identity/__init__.py`
- Create: `services/identity/src/lms_identity/models.py`
- Create: `services/identity/alembic.ini`
- Create: `services/identity/alembic/env.py`
- Create: `services/identity/alembic/versions/0001_identity_init.py`
- Test: `services/identity/tests/conftest.py`
- Test: `services/identity/tests/test_migrations.py`

**Interfaces:**
- Consumes: `lms_shared.db.Base`（Task 3）
- Produces: 表 `identity.tenant`、`identity.user`、`identity.tenant_member`、`identity.role`、`identity.permission`、`identity.role_permission`、`identity.member_role`、`identity.audit_log`、`identity.platform_admin`；迁移 `0001_identity_init`；权限种子 `tenant:manage`、`user:manage`、`role:manage`、`audit:read`

- [ ] **Step 1: 写失败测试**

```python
# services/identity/tests/conftest.py
import pytest
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker
from testcontainers.community.postgres import PostgresContainer


@pytest.fixture(scope="session")
def pg_url():
    with PostgresContainer("postgres:16-alpine") as pg:
        yield pg.get_connection_url().replace("postgresql+psycopg2", "postgresql+asyncpg")


@pytest.fixture(scope="session")
def session_factory(pg_url):
    engine = create_async_engine(pg_url)
    return async_sessionmaker(engine, expire_on_commit=False)
```

```python
# services/identity/tests/test_migrations.py
import pytest
from sqlalchemy import text


@pytest.mark.asyncio
async def test_migration_creates_tables_and_seeds_permissions(session_factory) -> None:
    async with session_factory() as s:
        tables = (await s.execute(text(
            "SELECT table_name FROM information_schema.tables WHERE table_schema = 'identity'"
        ))).scalars().all()
        assert {"tenant", "user", "tenant_member", "role", "permission",
                "role_permission", "member_role", "audit_log"} <= set(tables)
        codes = (await s.execute(text("SELECT code FROM identity.permission"))).scalars().all()
        assert {"tenant:manage", "user:manage", "role:manage", "audit:read"} <= set(codes)
```

- [ ] **Step 2: 运行测试确认失败**

Run: `uv run pytest services/identity/tests -v`
Expected: FAIL（`ModuleNotFoundError: lms_identity`）

- [ ] **Step 3: 建包、模型、迁移**

`services/identity/pyproject.toml`：name `lms-identity`，依赖 `lms-shared`（workspace）、`fastapi`、`uvicorn`、`alembic`、`pydantic[email]`、`pwdlib[argon2]`（或 `argon2-cffi`）、`pyjwt`、`httpx`；dev 依赖 `pytest`、`pytest-asyncio`、`testcontainers[postgres]`。

`models.py` 表结构（`__table_args__ = {"schema": "identity"}`）：

| 表 | 字段 |
|---|---|
| tenant | id uuid pk、name、slug unique、status default 'active'、created_at、updated_at |
| user | id uuid pk、email unique、password_hash、name、status、created_at |
| tenant_member | id uuid pk、tenant_id、user_id、created_at；unique(tenant_id, user_id) |
| role | id uuid pk、tenant_id、code、name、created_at；unique(tenant_id, code) |
| permission | code pk、name、description |
| role_permission | role_id、permission_code 联合 pk |
| member_role | member_id、role_id 联合 pk |
| audit_log | id uuid pk、tenant_id、actor_id、action、resource_type、resource_id、detail JSONB、created_at |
| platform_admin | id uuid pk、email unique、password_hash、name、created_at（全局控制面身份，无 tenant_id） |

`alembic/env.py` 指向 `lms_identity.models.Base.metadata` 与 `settings.database_url`（async）；`0001_identity_init.py` 建 schema `identity`、建表、插入 4 个权限种子。

- [ ] **Step 4: 跑迁移 + 测试确认通过**

Run: `uv run pytest services/identity/tests -v`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add services/identity
git commit -m "feat(identity): data model and initial migration"
```

---

### Task 6: identity — 平台运营开通租户、登录、JWT

**Files:**
- Create: `services/identity/src/lms_identity/main.py`
- Create: `services/identity/src/lms_identity/schemas.py`
- Create: `services/identity/src/lms_identity/security.py`
- Create: `services/identity/src/lms_identity/service.py`
- Create: `services/identity/src/lms_identity/cli.py`
- Create: `services/identity/src/lms_identity/api/auth.py`
- Create: `services/identity/src/lms_identity/api/platform.py`
- Test: `services/identity/tests/test_auth.py`
- Test: `services/identity/tests/test_platform.py`

**Interfaces:**
- Consumes: 表结构（Task 5）、`AppError` 系列（Task 2）、`BaseServiceSettings`（Task 2）
- Produces: `POST /api/v1/platform/auth/login`（平台管理员登录）、`POST /api/v1/platform/tenants`（平台运营开通租户）、`POST /api/v1/auth/login`、`POST /api/v1/auth/refresh`、`GET /api/v1/auth/me`；`security.hash_password / verify_password / create_access_token / create_refresh_token / create_platform_token / decode_token`；CLI `python -m lms_identity.cli create-platform-admin`

- [ ] **Step 1: 写失败测试**

```python
# services/identity/tests/test_platform.py
import pytest


@pytest.mark.asyncio
async def test_platform_admin_creates_tenant_then_admin_logs_in(client, platform_token) -> None:
    r = await client.post("/api/v1/platform/tenants",
                          headers={"Authorization": f"Bearer {platform_token}"},
                          json={"tenant_name": "Acme", "tenant_slug": "acme",
                                "admin_email": "boss@acme.test", "admin_password": "secret123",
                                "admin_name": "Boss"})
    assert r.status_code == 201
    r = await client.post("/api/v1/auth/login", json={
        "email": "boss@acme.test", "password": "secret123", "tenant_slug": "acme"})
    assert r.status_code == 200
    me = await client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {r.json()['access_token']}"})
    assert me.status_code == 200
    assert "tenant_admin" in me.json()["roles"]


@pytest.mark.asyncio
async def test_tenant_creation_requires_platform_token(client, tenant_admin_token) -> None:
    r = await client.post("/api/v1/platform/tenants",
                          headers={"Authorization": f"Bearer {tenant_admin_token}"},
                          json={"tenant_name": "X", "tenant_slug": "x",
                                "admin_email": "a@x.test", "admin_password": "secret123", "admin_name": "A"})
    assert r.status_code == 403


@pytest.mark.asyncio
async def test_duplicate_tenant_slug_returns_409(client, platform_token) -> None:
    body = {"tenant_name": "Acme", "tenant_slug": "acme",
            "admin_email": "boss@acme.test", "admin_password": "secret123", "admin_name": "Boss"}
    headers = {"Authorization": f"Bearer {platform_token}"}
    assert (await client.post("/api/v1/platform/tenants", headers=headers, json=body)).status_code == 201
    r = await client.post("/api/v1/platform/tenants", headers=headers,
                          json={**body, "admin_email": "b@acme.test"})
    assert r.status_code == 409
```

```python
# services/identity/tests/test_auth.py
import pytest


@pytest.mark.asyncio
async def test_login_me_refresh_flow(client, provisioned_tenant) -> None:
    r = await client.post("/api/v1/auth/login", json={
        "email": "boss@acme.test", "password": "secret123", "tenant_slug": "acme"})
    assert r.status_code == 200
    access = r.json()["access_token"]
    me = await client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {access}"})
    assert me.status_code == 200
    assert me.json()["email"] == "boss@acme.test"
    assert "tenant_admin" in me.json()["roles"]
    rr = await client.post("/api/v1/auth/refresh", json={"refresh_token": r.json()["refresh_token"]})
    assert rr.status_code == 200


@pytest.mark.asyncio
async def test_wrong_password_returns_401(client, provisioned_tenant) -> None:
    r = await client.post("/api/v1/auth/login", json={
        "email": "boss@acme.test", "password": "wrong", "tenant_slug": "acme"})
    assert r.status_code == 401
```

- [ ] **Step 2: 运行测试确认失败**

Run: `uv run pytest services/identity/tests/test_auth.py -v`
Expected: FAIL（`ModuleNotFoundError: lms_identity.main`）

- [ ] **Step 3: 实现平台运营开通租户与登录 / JWT**

- `security.py`：`hash_password` / `verify_password` 用 `pwdlib.PasswordHash.recommended()`（argon2）；`create_access_token(*, user_id, tenant_id, permissions: list[str])` / `create_refresh_token(*, user_id, tenant_id)`：PyJWT，payload `{"sub": str(user_id), "tenant_id": str(tenant_id), "permissions": [...], "type": "access" | "refresh", "iat", "exp"}`（权限校验读 claim，见架构详细设计 §2.2.1）；`create_platform_token(*, admin_id)`：payload `{"sub": str(admin_id), "scope": "platform", "type": "access", "iat", "exp"}`；`decode_token(token) -> TokenPayload` 校验签名、过期、`type`，失败抛 `UnauthenticatedError`
- `cli.py`：`python -m lms_identity.cli create-platform-admin --email --password --name` 创建 `platform_admin`
- `POST /api/v1/platform/auth/login`：校验平台管理员密码 → 返回平台 token（`scope=platform`，无 tenant_id）
- `POST /api/v1/platform/tenants`（需平台 token）：建 tenant、admin user、tenant_member、`tenant_admin` 角色（带 4 个权限）、member_role、audit_log `platform.tenant.created`；slug 或邮箱重复 → `ConflictError`（409）
- `POST /api/v1/auth/login`：按 slug 找 tenant → 按 email 找 user → 校验密码 → 找 member → 返回 token 对；失败统一 401
- `POST /api/v1/auth/refresh`：校验 refresh token → 发新 access token
- `GET /api/v1/auth/me`：返回 `{user_id, email, name, tenant_id, roles, permissions}`
- 测试 conftest 增加 fixture：`platform_token`（插一行 `platform_admin` + 调平台登录）、`provisioned_tenant`（调平台接口开通 Acme 租户）、`tenant_admin_token`（租户管理员登录）

- [ ] **Step 4: 运行测试确认通过**

Run: `uv run pytest services/identity/tests -v`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add services/identity
git commit -m "feat(identity): platform-provisioned tenant, login, jwt"
```

---

### Task 7: identity — RBAC 与审计

**Files:**
- Create: `services/identity/src/lms_identity/deps.py`
- Create: `services/identity/src/lms_identity/api/rbac.py`
- Create: `services/identity/src/lms_identity/api/audit.py`
- Test: `services/identity/tests/test_rbac.py`

**Interfaces:**
- Consumes: `decode_token`（Task 6）、表结构（Task 5）
- Produces: `require_permission(code: str)` 依赖；`POST /api/v1/roles`、`POST /api/v1/members`、`PUT /api/v1/members/{user_id}/roles`、`GET /api/v1/audit-logs`

- [ ] **Step 1: 写失败测试**

```python
# services/identity/tests/test_rbac.py
import pytest


@pytest.mark.asyncio
async def test_member_without_permission_gets_403(client, admin_token, member_token) -> None:
    r = await client.post("/api/v1/roles", headers={"Authorization": f"Bearer {member_token}"},
                          json={"code": "viewer", "name": "Viewer", "permissions": ["audit:read"]})
    assert r.status_code == 403


@pytest.mark.asyncio
async def test_audit_logs_are_tenant_scoped(client, admin_token) -> None:
    r = await client.get("/api/v1/audit-logs", headers={"Authorization": f"Bearer {admin_token}"})
    assert r.status_code == 200
    assert all(item["tenant_id"] for item in r.json()["items"])
```

- [ ] **Step 2: 运行测试确认失败**

Run: `uv run pytest services/identity/tests/test_rbac.py -v`
Expected: FAIL（`ModuleNotFoundError: lms_identity.deps`）

- [ ] **Step 3: 实现 RBAC 与审计**

- `deps.py`：`get_current_user` 解析 Bearer token（含 `permissions` claim）→ 构建当前用户；`require_permission(code)` 校验 token 的 `permissions` claim（不调 identity），无权限抛 `PermissionDeniedError`（403）
- `POST /api/v1/roles`（`role:manage`）：创建角色并绑定权限
- `POST /api/v1/members`（`user:manage`）：邮箱已存在则复用 user，建 tenant_member
- `PUT /api/v1/members/{user_id}/roles`（`role:manage`）：设置成员角色
- `GET /api/v1/audit-logs`（`audit:read`）：只返回当前租户的审计日志（租户上下文 + RLS）
- 审计写入：`role.created`、`member.created`、`member.roles_updated`、`auth.login`

- [ ] **Step 4: 运行测试确认通过**

Run: `uv run pytest services/identity/tests -v`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add services/identity
git commit -m "feat(identity): rbac and audit log"
```

---

### Task 8: gateway — 鉴权、租户上下文、路由、限流

**Files:**
- Create: `services/gateway/pyproject.toml`
- Create: `services/gateway/src/lms_gateway/__init__.py`
- Create: `services/gateway/src/lms_gateway/main.py`
- Create: `services/gateway/src/lms_gateway/auth.py`
- Create: `services/gateway/src/lms_gateway/rate_limit.py`
- Test: `services/gateway/tests/test_gateway.py`

**Interfaces:**
- Consumes: `decode_token`（Task 6 的 JWT 格式）、`BaseServiceSettings`（Task 2）
- Produces: 统一入口：校验 JWT → 注入 `X-User-Id` / `X-Tenant-Id` / `X-Request-Id` → 转发到 identity；Redis 限流；`/healthz`、`/readyz`

- [ ] **Step 1: 写失败测试**

```python
# services/gateway/tests/test_gateway.py
import pytest


@pytest.mark.asyncio
async def test_missing_token_returns_401(client) -> None:
    r = await client.get("/api/v1/auth/me")
    assert r.status_code == 401


@pytest.mark.asyncio
async def test_expired_token_returns_401(client, expired_token) -> None:
    r = await client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {expired_token}"})
    assert r.status_code == 401


@pytest.mark.asyncio
async def test_valid_token_forwards_tenant_headers(client, valid_token, upstream) -> None:
    r = await client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {valid_token}"})
    assert r.status_code == 200
    assert upstream.last_headers["X-Tenant-Id"]
    assert upstream.last_headers["X-User-Id"]


@pytest.mark.asyncio
async def test_rate_limit_returns_429(client, valid_token) -> None:
    for _ in range(101):
        r = await client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {valid_token}"})
    assert r.status_code == 429
```

- [ ] **Step 2: 运行测试确认失败**

Run: `uv run pytest services/gateway/tests -v`
Expected: FAIL（`ModuleNotFoundError: lms_gateway`）

- [ ] **Step 3: 实现 gateway**

- `auth.py`：`PUBLIC_PATHS = {"/api/v1/auth/login", "/api/v1/auth/refresh", "/api/v1/platform/auth/login", "/healthz", "/readyz"}`；`verify_token(authorization: str | None) -> TokenPayload`，缺失 / 过期 / 签名错 → `UnauthenticatedError`
- `main.py`：FastAPI 应用；先删掉客户端自带的 `X-User-Id` / `X-Tenant-Id` / `X-platform-Admin-Id` 再注入；`scope == "platform"` 的 token 注入 `X-platform-Admin-Id`，租户 token 注入 `X-User-Id` / `X-Tenant-Id`；按路径前缀转发（M0：`/api/v1/*` → `IDENTITY_URL`，httpx.AsyncClient）；`X-Request-Id` 透传或生成 uuid4
- `rate_limit.py`：Redis 固定窗口，key `rate:{tenant_id or ip}:{window}`，默认 100 次/分钟 → 429 + `Retry-After`
- 配置项：`IDENTITY_URL`、`RATE_LIMIT_PER_MINUTE`（默认 100）
- 测试用 `respx` mock 上游、`fakeredis` 做 Redis

- [ ] **Step 4: 运行测试确认通过**

Run: `uv run pytest services/gateway/tests -v`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add services/gateway
git commit -m "feat(gateway): jwt auth, tenant headers, routing, rate limit"
```

---

### Task 9: worker — 事件消费、重试、死信、hello-world

**Files:**
- Create: `services/worker/pyproject.toml`
- Create: `services/worker/src/lms_worker/__init__.py`
- Create: `services/worker/src/lms_worker/main.py`
- Create: `services/worker/src/lms_worker/consumer.py`
- Create: `services/worker/src/lms_worker/handlers.py`
- Create: `services/worker/src/lms_worker/retry.py`
- Test: `services/worker/tests/test_retry.py`
- Test: `services/worker/tests/test_consumer.py`

**Interfaces:**
- Consumes: `EventEnvelope`（Task 4）
- Produces: `HANDLERS: dict[str, Handler]`、`handle_tenant_registered`、`handle_demo_ping`、`next_delay(attempt: int) -> float`、`EventConsumer`

- [ ] **Step 1: 写失败测试**

```python
# services/worker/tests/test_retry.py
from lms_worker.retry import MAX_ATTEMPTS, next_delay


def test_next_delay_exponential_and_capped() -> None:
    assert next_delay(0) == 1
    assert next_delay(1) == 2
    assert next_delay(2) == 4
    assert next_delay(10) == 60
    assert MAX_ATTEMPTS == 5
```

```python
# services/worker/tests/test_consumer.py
import pytest
from uuid import uuid4

from lms_shared.events import make_event
from lms_worker.consumer import EventConsumer
from lms_worker.handlers import HANDLERS


@pytest.mark.asyncio
async def test_same_event_id_handled_once(consumer, session_factory) -> None:
    calls = []

    async def handler(env):
        calls.append(env.event_id)

    HANDLERS["demo.ping"] = handler
    env = make_event(event_type="demo.ping", tenant_id=uuid4(), aggregate_type="Demo",
                     aggregate_id=uuid4(), payload={})
    await consumer.handle(env)
    await consumer.handle(env)
    assert len(calls) == 1


@pytest.mark.asyncio
async def test_failing_handler_moves_to_dead_after_max_attempts(consumer) -> None:
    async def boom(env):
        raise RuntimeError("boom")

    HANDLERS["demo.boom"] = boom
    env = make_event(event_type="demo.boom", tenant_id=uuid4(), aggregate_type="Demo",
                     aggregate_id=uuid4(), payload={})
    for _ in range(5):
        await consumer.handle(env)
    assert await consumer.is_dead(env.event_id)
```

- [ ] **Step 2: 运行测试确认失败**

Run: `uv run pytest services/worker/tests -v`
Expected: FAIL（`ModuleNotFoundError: lms_worker`）

- [ ] **Step 3: 实现 worker**

- `retry.py`：`MAX_ATTEMPTS = 5`；`next_delay(attempt) = min(2 ** attempt, 60)` 秒
- `consumer.py`：`EventConsumer` 消费 RabbitMQ 队列（exchange `lms.events`、queue `lms.events.worker`、routing key = event_type）；`handle(env)` 先写 `worker.processed_event(event_id pk)`，冲突则跳过（幂等）；handler 异常时 `attempts += 1`，未到 `MAX_ATTEMPTS` 进重试队列（延迟 `next_delay`），到顶进死信队列 `lms.events.dead` 并记录
- `handlers.py`：`HANDLERS` 注册表；`handle_tenant_registered`（记日志，hello-world）；`handle_demo_ping`
- `main.py`：启动 consumer

- [ ] **Step 4: 运行测试确认通过**

Run: `uv run pytest services/worker/tests -v`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add services/worker
git commit -m "feat(worker): event consumer, retry, dead letter, hello-world handler"
```

---

### Task 10: plugin-sdk + plugin-runner — hello-world 插件

**Files:**
- Create: `packages/plugin-sdk/pyproject.toml`
- Create: `packages/plugin-sdk/src/lms_plugin_sdk/__init__.py`
- Create: `packages/plugin-sdk/src/lms_plugin_sdk/manifest.py`
- Create: `packages/plugin-sdk/src/lms_plugin_sdk/types.py`
- Test: `packages/plugin-sdk/tests/test_manifest.py`
- Create: `services/plugin-runner/pyproject.toml`
- Create: `services/plugin-runner/src/lms_plugin_runner/main.py`
- Create: `services/plugin-runner/src/lms_plugin_runner/models.py`
- Create: `services/plugin-runner/src/lms_plugin_runner/executor.py`
- Create: `services/plugin-runner/src/lms_plugin_runner/api.py`
- Test: `services/plugin-runner/tests/test_execute.py`

**Interfaces:**
- Consumes: `BaseServiceSettings`、`Base`（Task 2/3）
- Produces: `PluginManifest`、`ExtensionPointSpec`；`POST /api/v1/plugins`、`POST /api/v1/plugins/{plugin_id}/install`、`POST /api/v1/plugins/{plugin_id}/enable`、`POST /internal/execute`；`PluginExecutionLog`

- [ ] **Step 1: 写失败测试**

```python
# packages/plugin-sdk/tests/test_manifest.py
from lms_plugin_sdk.manifest import ExtensionPointSpec, PluginManifest


def test_manifest_parses() -> None:
    m = PluginManifest(
        id="hello-world", name="Hello World", version="1.0.0",
        extension_points=[ExtensionPointSpec(id="demo.echo", type="sync",
                                             handler="hello_world:echo", timeout_ms=1000)],
        permissions=["product:read"],
    )
    assert m.api_version == "1"
    assert m.extension_points[0].timeout_ms == 1000
```

```python
# services/plugin-runner/tests/test_execute.py
import pytest


@pytest.mark.asyncio
async def test_install_enable_execute_hello_world(client, hello_manifest) -> None:
    await client.post("/api/v1/plugins", json=hello_manifest)
    await client.post("/api/v1/plugins/hello-world/install")
    await client.post("/api/v1/plugins/hello-world/enable")
    r = await client.post("/internal/execute", json={
        "tenant_id": str(TENANT_ID), "extension_point": "demo.echo", "payload": {"x": 1}})
    assert r.status_code == 200
    assert r.json()["results"][0]["output"] == {"echo": {"x": 1}}


@pytest.mark.asyncio
async def test_plugin_timeout_is_logged_not_raised(client, slow_manifest) -> None:
    await client.post("/api/v1/plugins", json=slow_manifest)
    await client.post("/api/v1/plugins/slow/install")
    await client.post("/api/v1/plugins/slow/enable")
    r = await client.post("/internal/execute", json={
        "tenant_id": str(TENANT_ID), "extension_point": "demo.slow", "payload": {}})
    assert r.status_code == 200
    assert r.json()["results"][0]["status"] == "timeout"
```

- [ ] **Step 2: 运行测试确认失败**

Run: `uv run pytest packages/plugin-sdk/tests services/plugin-runner/tests -v`
Expected: FAIL（`ModuleNotFoundError: lms_plugin_sdk`）

- [ ] **Step 3: 实现 SDK 与 runner**

- `manifest.py`：`ExtensionPointSpec`（`id`、`type: Literal["sync","async"]`、`handler: str`、`timeout_ms: int = 1000`）；`PluginManifest`（`id`、`name`、`version`、`api_version: str = "1"`、`extension_points`、`permissions: list[str] = []`、`config_schema: dict | None = None`）
- `types.py`：扩展点常量（`DEMO_ECHO = "demo.echo"` 等）
- plugin-runner 表：`plugin`、`plugin_version`、`tenant_plugin`（tenant_id、plugin_id、enabled、config）、`plugin_execution_log`（tenant_id、plugin_id、extension_point、duration_ms、status、error）
- `executor.py`：按 `handler` 字符串 import 函数，在独立子进程执行并设超时（`timeout_ms`）；超时 / 异常 → 记 `plugin_execution_log`（`status="timeout"` / `"error"`），按 fail-open 返回不阻断
- `api.py`：注册插件 → 租户安装 → 启用 → `/internal/execute` 执行启用的插件并返回 `results`

- [ ] **Step 4: 运行测试确认通过**

Run: `uv run pytest packages/plugin-sdk/tests services/plugin-runner/tests -v`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add packages/plugin-sdk services/plugin-runner
git commit -m "feat(plugin): sdk manifest and plugin-runner hello-world"
```

---

### Task 11: 可观测性 — 指标、链路、结构化日志

**Files:**
- Create: `packages/shared/src/lms_shared/observability.py`
- Test: `packages/shared/tests/test_observability.py`
- Modify: `services/identity/src/lms_identity/main.py`、`services/gateway/src/lms_gateway/main.py`（接入 `setup_observability`）

**Interfaces:**
- Consumes: `RequestContext`、`set_context`（Task 2）、`JsonFormatter`（Task 2）
- Produces: `setup_observability(app: FastAPI, service_name: str) -> None`：`/metrics`（Prometheus 文本）、trace 中间件（从 `traceparent` 取或生成 trace_id）、请求计数指标

- [ ] **Step 1: 写失败测试**

```python
# packages/shared/tests/test_observability.py
from fastapi import FastAPI
from fastapi.testclient import TestClient

from lms_shared.observability import setup_observability


def test_metrics_endpoint_and_trace_header() -> None:
    app = FastAPI()
    setup_observability(app, "demo")

    @app.get("/ping")
    def ping():
        return {"ok": True}

    client = TestClient(app)
    r = client.get("/ping", headers={"traceparent": "00-abc123-def456-01"})
    assert r.status_code == 200
    assert r.headers["X-Trace-Id"] == "abc123"
    m = client.get("/metrics")
    assert m.status_code == 200
    assert "http_requests_total" in m.text
```

- [ ] **Step 2: 运行测试确认失败**

Run: `uv run pytest packages/shared/tests/test_observability.py -v`
Expected: FAIL（`ModuleNotFoundError: lms_shared.observability`）

- [ ] **Step 3: 实现并接入**

`observability.py`：`setup_observability(app, service_name)` 加 `/metrics` 路由（`prometheus_client.generate_latest`）、HTTP 中间件（生成 / 解析 trace_id、写 `RequestContext`、响应头 `X-Trace-Id`、计数 `http_requests_total{service,method,path,status}`）；identity、gateway 的 `main.py` 调用它。

- [ ] **Step 4: 运行测试确认通过**

Run: `uv run pytest packages/shared/tests services/identity/tests services/gateway/tests -v`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add packages/shared services/identity services/gateway
git commit -m "feat(observability): metrics, trace id, structured logging"
```

---

### Task 12: 部署脚手架 — docker-compose、Dockerfile、nginx

**Files:**
- Create: `infra/docker-compose.yml`
- Create: `services/identity/Dockerfile`、`services/gateway/Dockerfile`、`services/worker/Dockerfile`、`services/plugin-runner/Dockerfile`
- Create: `infra/nginx/nginx.conf`
- Test: `tests/contract/test_deploy.py`

**Interfaces:**
- Consumes: 各服务入口（Task 6–10）
- Produces: `docker compose up` 起 PostgreSQL 16 + Redis 7 + RabbitMQ 3 + 各服务；nginx 反向代理配置（`/api/` → gateway，静态资源 → web）

- [ ] **Step 1: 写失败测试**

```python
# tests/contract/test_deploy.py
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_compose_has_core_dependencies() -> None:
    text = (ROOT / "infra" / "docker-compose.yml").read_text(encoding="utf-8")
    for name in ("postgres", "redis", "rabbitmq"):
        assert name in text


def test_every_service_has_dockerfile() -> None:
    for svc in ("identity", "gateway", "worker", "plugin-runner"):
        assert (ROOT / "services" / svc / "Dockerfile").exists()


def test_nginx_reverse_proxies_api_to_gateway() -> None:
    text = (ROOT / "infra" / "nginx" / "nginx.conf").read_text(encoding="utf-8")
    assert "/api/" in text
    assert "gateway" in text
```

- [ ] **Step 2: 运行测试确认失败**

Run: `uv run pytest tests/contract/test_deploy.py -v`
Expected: FAIL（`FileNotFoundError`：`infra/docker-compose.yml`）

- [ ] **Step 3: 写部署文件**

- `infra/docker-compose.yml`：`postgres:16-alpine`（5432）、`redis:7-alpine`（6379）、`rabbitmq:3-management`（5672/15672），加健康检查与 volume
- 每个服务的 `Dockerfile`：`python:3.12-slim` + `uv`，`uv sync --frozen --no-dev`，`uvicorn lms_<svc>.main:app --host 0.0.0.0 --port 8000`
- `infra/nginx/nginx.conf`：`/api/` → `gateway:8000`（proxy_pass），`/` → web 构建产物；upstream 健康检查；简单重试
- 不上 Kubernetes / 服务编排 / 容灾

- [ ] **Step 4: 运行测试确认通过**

Run: `uv run pytest tests/contract/test_deploy.py -v && docker compose -f infra/docker-compose.yml config > /dev/null`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add infra services/*/Dockerfile tests/contract/test_deploy.py
git commit -m "chore(infra): docker compose, dockerfiles, nginx"
```

---

### Task 13: apps/web — Vue 3 脚手架与登录页

**Files:**
- Create: `apps/web/package.json`
- Create: `apps/web/vite.config.ts`
- Create: `apps/web/tsconfig.json`
- Create: `apps/web/index.html`
- Create: `apps/web/src/main.ts`
- Create: `apps/web/src/App.vue`
- Create: `apps/web/src/router/index.ts`
- Create: `apps/web/src/stores/auth.ts`
- Create: `apps/web/src/api/client.ts`
- Create: `apps/web/src/views/Login.vue`
- Test: `apps/web/src/views/__tests__/Login.spec.ts`
- Modify: `.github/workflows/ci.yml`（加 web job）

**Interfaces:**
- Consumes: gateway 的 `POST /api/v1/auth/login`（Task 6/8）
- Produces: 可运行的 Vue 3 应用壳（Vue 3 + TS + Vite + Pinia + Vue Router + Element Plus + Axios）；登录页；`useAuthStore`

- [ ] **Step 1: 写失败测试**

```ts
// apps/web/src/views/__tests__/Login.spec.ts
import { mount } from '@vue/test-utils'
import { describe, it, expect, vi } from 'vitest'
import Login from '../Login.vue'

describe('Login', () => {
  it('renders email/password inputs and submits', async () => {
    const login = vi.fn().mockResolvedValue(undefined)
    const wrapper = mount(Login, { global: { provide: { login } } })
    await wrapper.find('input[name="email"]').setValue('a@acme.com')
    await wrapper.find('input[name="password"]').setValue('secret123')
    await wrapper.find('form').trigger('submit')
    expect(login).toHaveBeenCalledWith('a@acme.com', 'secret123')
  })
})
```

- [ ] **Step 2: 运行测试确认失败**

Run: `pnpm --filter web test`
Expected: FAIL（`Cannot find module '../Login.vue'`）

- [ ] **Step 3: 搭脚手架并实现登录页**

- `package.json`：`vue`、`vue-router`、`pinia`、`element-plus`、`axios`、`vite`、`@vitejs/plugin-vue`、`typescript`、`vue-tsc`、`vitest`、`@vue/test-utils`、`jsdom`；scripts：`dev`、`build`、`test`
- `vite.config.ts`：vue 插件 + `test: { environment: 'jsdom' }`；dev 代理 `/api` → `http://localhost:8000`（gateway）
- `Login.vue`：email / password 输入 + 提交；`inject('login')` 或调用 `useAuthStore().login(email, password)`
- `stores/auth.ts`：`login(email, password)` 调 `api/client.ts` 的 `POST /api/v1/auth/login`，存 token
- `router/index.ts`：`/login` → Login；`/` → 占位首页
- `.github/workflows/ci.yml` 加 `web` job：`pnpm install --frozen-lockfile && pnpm --filter web test`

- [ ] **Step 4: 运行测试确认通过**

Run: `pnpm install && pnpm --filter web test`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add apps/web .github/workflows/ci.yml pnpm-lock.yaml
git commit -m "feat(web): vue3 scaffold and login page"
```

---

## Self-Review

- **Spec coverage（M0 范围）**：M0 验收「平台运营开通租户 → 登录 → RBAC → 审计」= Task 5–8；「事件/任务/插件 hello-world 跑通」= Task 4/9/10；「CI 绿 + 覆盖率门禁」= Task 1 + Task 12/13；可观测性 = Task 11；部署脚手架 = Task 12；前端 = Task 13。
- **Type consistency**：`EventEnvelope`、`make_event`、`add_event`、`OutboxRelay`、`set_tenant`、`create_engine`、`create_session_factory` 在各任务 Interfaces 中一致引用。
- **Review Focus 测试归属**：1 → Task 3（RLS）+ Task 7（审计隔离）；2 → Task 8；3 → Task 9；4 → Task 10；5 → Task 6。
- **后续计划**：M1–M7 各自单独出计划（每个里程碑产出可运行、可测试的软件）。
