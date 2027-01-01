# Changelog

本项目遵循 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/) 与 [Semantic Versioning](https://semver.org/lang/zh-CN/)。

## [0.1.0] - 2027-01-01

M0 工程底座（V1 的第一个里程碑）。

### Added

- **Monorepo 骨架与质量门禁**：uv workspace（`packages/*`、`services/*`）+ pnpm workspace（`apps/web`）；ruff、mypy strict、pytest（覆盖率 ≥ 80% 阻断）、vitest（v8 覆盖率阈值 80%）；GitHub Actions CI
- **shared kernel（`lms_shared`）**：配置、错误模型、请求上下文、JSON 结构化日志、async SQLAlchemy 会话、RLS 校验（受限角色 + 连接校验）、事件信封、outbox 与 relay、可观测性（`X-Trace-Id` / `traceparent`、Prometheus `/metrics`）
- **identity**：平台运营开通租户（同事务写 outbox 事件 `identity.tenant.registered`）、登录 / JWT、RBAC、append-only 审计日志；PostgreSQL RLS（ENABLE + FORCE）
- **gateway**：JWT 鉴权、租户上下文透传、`/api/v1/*` 路由、限流
- **worker**：RabbitMQ 事件消费、重试（指数退避）、死信（`lms.events.dead`）、`processed_event` 幂等
- **plugin-sdk + plugin-runner**：`PluginManifest`、版本化扩展点、hello-world 插件；handler allowlist、最小环境变量、超时中止进程组、插件执行审计
- **apps/web**：Vue 3 + TypeScript + Vite + Pinia + Vue Router + Element Plus 脚手架；登录页与鉴权流程
- **部署脚手架（`infra/`）**：docker compose（PostgreSQL 16 / Redis 7 / RabbitMQ / nginx + gateway / identity / worker / plugin-runner）、服务 Dockerfile、nginx 配置、`init.sql`（受限角色 `app_user`）、`migrate.sh`（顺序执行 shared / identity / worker / plugin-runner 迁移）
- **文档**：设计文档、技术架构详细设计、原型设计（含可点击 HTML 原型）、M0 实施计划、工程规范、`AGENTS.md`

[0.1.0]: https://github.com/JianFeiGan/listing-manage-system/releases/tag/v0.1.0
