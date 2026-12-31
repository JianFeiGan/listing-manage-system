-- PostgreSQL 首次初始化脚本：仅在 postgres 数据卷首次初始化时执行（数据卷已存在时不会重跑，需手工同步）。
-- 运行连接受限角色（spec §3.5：应用连接不得为 superuser/bypassrls）。
-- 密码为硬编码的 dev 默认口令（init.sql 无法读取环境变量），仅供本地使用；生产如需更换，
-- 必须同步修改本文件字面量与 compose 的 APP_DB_PASSWORD（并重建数据卷或手工 ALTER ROLE 同步口令）。
-- 表级授权与迁移由 admin 角色（POSTGRES_USER）执行 alembic 后完成（M0 脚手架不含迁移 job）。

CREATE ROLE app_user WITH LOGIN PASSWORD 'app_user_dev' NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE;

GRANT CONNECT, TEMPORARY ON DATABASE lms TO app_user;
GRANT USAGE ON SCHEMA public TO app_user;
