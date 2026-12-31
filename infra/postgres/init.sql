-- PostgreSQL 首次初始化脚本：仅在 postgres 数据卷首次初始化时执行（数据卷已存在时不会重跑，需手工同步）。
-- 运行连接受限角色（spec §3.5：应用连接不得为 superuser/bypassrls）。
-- 密码为硬编码的 dev 默认口令（init.sql 无法读取环境变量），仅供本地使用；生产如需更换，
-- 必须同步修改本文件字面量与 compose 的 APP_DB_PASSWORD（并重建数据卷或手工 ALTER ROLE 同步口令）。
-- 表级授权与迁移由 admin 角色（POSTGRES_USER）执行迁移完成：仓库根目录运行 bash infra/migrate.sh
-- （迁移末尾会按 schema 授予 app_user USAGE / DML 权限，无需在 init.sql 硬编码表名）。

CREATE ROLE app_user WITH LOGIN PASSWORD 'app_user_dev' NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE;

-- 动态取当前库名，避免 init.sql 硬编码库名 lms
DO $$
BEGIN
  EXECUTE format('GRANT CONNECT, TEMPORARY ON DATABASE %I TO app_user', current_database());
END $$;
GRANT USAGE ON SCHEMA public TO app_user;
