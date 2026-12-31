-- PostgreSQL 首次初始化脚本：仅在 postgres 数据卷首次初始化时执行（数据卷已存在时不会重跑，需手工同步）。
-- 运行连接受限角色（spec §3.5：应用连接不得为 superuser/bypassrls）。
-- 密码为 dev 默认口令，仅供本地使用，生产必须通过环境变量/密钥管理覆盖。
-- 表级授权与迁移由 admin 角色（POSTGRES_USER）执行 alembic 后完成（M0 脚手架不含迁移 job）。

CREATE ROLE app_user WITH LOGIN PASSWORD 'app_user_dev' NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE;

GRANT CONNECT, TEMPORARY ON DATABASE lms TO app_user;
GRANT USAGE ON SCHEMA public TO app_user;
