#!/usr/bin/env bash
# 以 admin 角色（POSTGRES_USER）执行全部数据库迁移：shared / identity / worker / plugin-runner / product / platform / supply
# 用法（仓库根目录）：POSTGRES_PASSWORD=... bash infra/migrate.sh
# 注意：docker compose 解析 compose 文件时仍需 RABBITMQ_PASSWORD、JWT_SECRET、CREDENTIAL_ENCRYPTION_KEY、INTERNAL_API_TOKEN（可放在 infra/.env）。
set -euo pipefail

POSTGRES_USER="${POSTGRES_USER:-postgres}"
POSTGRES_DB="${POSTGRES_DB:-lms}"
if [ -z "${POSTGRES_PASSWORD:-}" ]; then
  echo "缺少必填环境变量 POSTGRES_PASSWORD（admin 角色口令）" >&2
  exit 1
fi

ADMIN_DATABASE_URL="postgresql+asyncpg://${POSTGRES_USER}:${POSTGRES_PASSWORD}@postgres:5432/${POSTGRES_DB}"

# identity 镜像包含完整 workspace（packages + services），复用其容器按顺序执行各子项目迁移
docker compose -f infra/docker-compose.yml run --rm --no-deps \
  -e DATABASE_URL="${ADMIN_DATABASE_URL}" identity \
  sh -c "cd /app/packages/shared && alembic upgrade head \
    && cd /app/services/identity && alembic upgrade head \
    && cd /app/services/worker && alembic upgrade head \
    && cd /app/services/plugin-runner && alembic upgrade head \
    && cd /app/services/product && alembic upgrade head \
    && cd /app/services/platform && alembic upgrade head \
    && cd /app/services/supply && alembic upgrade head"

# 创建平台管理员（CLI 必填参数：--email / --password / --name）
cat <<'EOF'
迁移完成。创建平台管理员示例（替换邮箱/口令/姓名后执行）：
  docker compose -f infra/docker-compose.yml run --rm --no-deps \
    -e DATABASE_URL="postgresql+asyncpg://${POSTGRES_USER}:${POSTGRES_PASSWORD}@postgres:5432/${POSTGRES_DB}" \
    identity sh -c "cd /app/services/identity && python -m lms_identity.cli create-platform-admin --email admin@example.com --password 'CHANGE_ME' --name Admin"
EOF
