import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_compose_has_core_dependencies() -> None:
    text = (ROOT / "infra" / "docker-compose.yml").read_text(encoding="utf-8")
    for name in ("postgres", "redis", "rabbitmq"):
        assert name in text


def test_every_service_has_dockerfile() -> None:
    for svc in ("identity", "gateway", "worker", "plugin-runner", "product", "supply","platform"):
        assert (ROOT / "services" / svc / "Dockerfile").exists()


def test_nginx_reverse_proxies_api_to_gateway() -> None:
    text = (ROOT / "infra" / "nginx" / "nginx.conf").read_text(encoding="utf-8")
    assert "/api/" in text
    assert "gateway" in text


def _compose_service_block(text: str, name: str) -> str:
    """提取 compose 文本中指定服务的顶层配置块（不依赖 YAML 解析库）。"""
    lines = text.splitlines()
    start = next(i for i, line in enumerate(lines) if line == f"  {name}:")
    end = len(lines)
    for i in range(start + 1, len(lines)):
        line = lines[i]
        if line and not line.startswith("    ") and not line.lstrip().startswith("#"):
            end = i
            break
    return "\n".join(lines[start:end])


def test_nginx_blocks_internal_location() -> None:
    text = (ROOT / "infra" / "nginx" / "nginx.conf").read_text(encoding="utf-8")
    match = re.search(r"location\s+/internal/\s*\{[^}]*\}", text, re.DOTALL)
    assert match is not None
    assert "return 404" in match.group(0)


def test_plugin_runner_not_published_and_not_referenced_in_nginx() -> None:
    compose = (ROOT / "infra" / "docker-compose.yml").read_text(encoding="utf-8")
    block = _compose_service_block(compose, "plugin-runner")
    assert not re.search(r"(?m)^\s+ports\s*:", block)

    nginx = (ROOT / "infra" / "nginx" / "nginx.conf").read_text(encoding="utf-8")
    assert "plugin-runner" not in nginx


def test_worker_dockerfile_runs_module_not_uvicorn() -> None:
    text = (ROOT / "services" / "worker" / "Dockerfile").read_text(encoding="utf-8")
    assert "lms_worker.main" in text
    assert "uvicorn" not in text


def test_dockerfiles_base_image_uv_sync_and_no_secrets() -> None:
    for svc in ("identity", "gateway", "worker", "plugin-runner", "product", "supply","platform"):
        text = (ROOT / "services" / svc / "Dockerfile").read_text(encoding="utf-8")
        assert "python:3.12-slim" in text
        assert "uv sync --frozen --no-dev" in text
        for line in text.splitlines():
            stripped = line.strip()
            if stripped.startswith("COPY") and not stripped.startswith("COPY --from="):
                assert ".env" not in stripped
                assert "secret" not in stripped.lower()


def test_compose_uses_restricted_app_user_and_non_guest_rabbitmq() -> None:
    text = (ROOT / "infra" / "docker-compose.yml").read_text(encoding="utf-8")
    # 应用运行连接使用受限角色 app_user（enforce_rls_role 默认校验不能为 superuser/bypassrls）
    assert "app_user" in text
    # RabbitMQ 不得使用仅限 loopback 的 guest 默认账号
    assert "guest:guest" not in text
    assert ":-guest" not in text


def test_postgres_init_creates_restricted_app_user_and_is_mounted() -> None:
    init_sql = ROOT / "infra" / "postgres" / "init.sql"
    assert init_sql.exists()
    text = init_sql.read_text(encoding="utf-8")
    assert "NOSUPERUSER" in text
    assert "NOBYPASSRLS" in text

    compose = (ROOT / "infra" / "docker-compose.yml").read_text(encoding="utf-8")
    assert "./postgres/init.sql:/docker-entrypoint-initdb.d/10-app-user.sql:ro" in compose


def test_compose_requires_jwt_secret_without_default() -> None:
    text = (ROOT / "infra" / "docker-compose.yml").read_text(encoding="utf-8")
    # 不得存在静默的 dev JWT 密钥回退，必须由 .env / 环境变量提供
    assert "JWT_SECRET:-" not in text
    assert "${JWT_SECRET:?" in text


def test_compose_infra_ports_bound_to_loopback_only() -> None:
    text = (ROOT / "infra" / "docker-compose.yml").read_text(encoding="utf-8")
    for port in ("5432", "6379", "5672", "15672"):
        assert f'"127.0.0.1:{port}:{port}"' in text
        assert f'- "{port}:{port}"' not in text


def test_nginx_overwrites_x_forwarded_for() -> None:
    text = (ROOT / "infra" / "nginx" / "nginx.conf").read_text(encoding="utf-8")
    # 覆盖而非追加 X-Forwarded-For，防止客户端伪造前置地址
    assert "proxy_set_header X-Forwarded-For $remote_addr;" in text
    assert "$proxy_add_x_forwarded_for" not in text


def test_compose_header_documents_infra_env_location_and_app_user_note() -> None:
    text = (ROOT / "infra" / "docker-compose.yml").read_text(encoding="utf-8")
    header = "\n".join(line for line in text.splitlines() if line.startswith("#"))
    # Compose v2 默认读取 compose 文件同目录的 .env（infra/.env），注释必须给出正确位置
    assert "infra/.env" in header
    # APP_DB_PASSWORD 与 init.sql 硬编码口令需同步修改
    assert "APP_DB_PASSWORD" in header
    assert "init.sql" in header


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


def test_compose_has_supply_service_internal_only() -> None:
    compose = (ROOT / "infra" / "docker-compose.yml").read_text(encoding="utf-8")
    block = _compose_service_block(compose, "supply")
    assert "dockerfile: services/supply/Dockerfile" in block
    assert "PRODUCT_URL: http://product:8000" in block
    assert "INTERNAL_API_TOKEN:?" in block
    assert "JWT_SECRET:?" in block
    assert not re.search(r"(?m)^\s+ports\s*:", block)
    assert "INTERNAL_API_TOKEN:?" in _compose_service_block(compose, "product")


def test_gateway_routes_supply_upstream_in_compose() -> None:
    compose = (ROOT / "infra" / "docker-compose.yml").read_text(encoding="utf-8")
    block = _compose_service_block(compose, "gateway")
    assert "SUPPLY_URL: http://supply:8000" in block


def test_migrate_script_upgrades_supply() -> None:
    text = (ROOT / "infra" / "migrate.sh").read_text(encoding="utf-8")
    assert "cd /app/services/supply && alembic upgrade head" in text
