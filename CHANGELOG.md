# Changelog

本项目遵循 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/) 与 [Semantic Versioning](https://semver.org/lang/zh-CN/)。

## [0.3.0] - 2027-01-01

M2 供应链（V1 的第三个里程碑）。

### Added

- **supply 服务（`services/supply`，包 `lms_supply`）**：供应商档案（资质 / 评级）与货源报价（MOQ / 交期 / 价格币种）、采购单（审批记录、创建 / 审批 / 下单 / 跟单、收货与退货同事务写入库存余额与 append-only 库存账本）、仓库、多维度库存余额、`inventory_ledger` append-only 账本（对 `app_user` 仅授权 SELECT / INSERT，REVOKE UPDATE / DELETE）、手工库存调整、调拨、盘点、安全库存 / 断货预警、平台库存对账、期初库存导入（条数对账、失败行可见、`import_key` 幂等）、物流渠道 / 货代、发货计划 / 装箱 / 货件、物流单与轨迹、物流费用（cost / currency）；库存变动事件经 `shared.outbox` 异步发布（`inventory.balance.changed`）；PostgreSQL RLS（schema `supply`，迁移 `0001_supply_init`）；identity 补齐 supply 权限码（迁移 `0003_supply_permissions`）
- **product 扩展**：多语言（`i18n`）与价格 / 币种字段、商品期初导入导出（`import_key` 幂等、条数对账、失败行可见）；新增内部接口 `POST /internal/skus/resolve`（`X-Internal-Token` 校验），供 supply 跨服务解析 SKU
- **共享能力 `lms_shared`**：outbox 事件中继 `lms_shared.relay` 与内部接口鉴权依赖 `require_internal_token`（读取 `BaseServiceSettings.internal_api_token`）
- **gateway 与部署集成**：gateway 新增 `supply_url` 与 `SUPPLY_PREFIXES` 路由（供应商、货源报价、采购单 / 退货、仓库、库存余额 / 流水 / 调整 / 预警 / 对账 / 期初导入、调拨、盘点、物流渠道、物流单）；supply Dockerfile，docker compose 新增内部服务 `supply`（不发布 ports）与 `product` / `supply` 的 `INTERNAL_API_TOKEN` 必填配置、gateway `SUPPLY_URL` 与 `supply` 依赖，`migrate.sh` 扩展为 7 个迁移顺序执行（末尾追加 supply），`env.example` 增加 `INTERNAL_API_TOKEN`，契约测试覆盖 7 服务迁移与 `supply.inventory_ledger` 不可 UPDATE / DELETE 的授权断言
- **文档**：M2 需求、M2 设计细化、M2 实施计划、README / CHANGELOG / 设计文档变更记录同步

## [0.2.0] - 2027-01-01

M1 商品与平台账号（V1 的第二个里程碑）。

### Added

- **product 服务（`services/product`，包 `lms_product`）**：类目与类目属性、产品开发项目（状态机与评审记录）/ 开发任务 / 样品、开发项目转 SPU/SKU、SPU/SKU/图片与渠道映射管理；PostgreSQL RLS（schema `product`，迁移 `0001_product_init`）
- **platform 服务（`services/platform`，包 `lms_platform`）**：平台账号、店铺、加密凭证（`CREDENTIAL_ENCRYPTION_KEY` / Fernet）管理；Amazon SP-API / eBay / TikTok Shop / Temu 四个 `PlatformAdapter` OAuth 连接器；店铺授权 URL / 回调换 token、取 token 时自动刷新、刷新失败置 `invalid` 并记录 `last_error`、上游失败返回 502 `UPSTREAM_ERROR`；OAuth 回调配置按平台区分：`OAUTH_REDIRECT_URI` 默认 `http://localhost/api/v1/oauth/callback`（供 Amazon / Temu），eBay RuName 通过 `EBAY_OAUTH_REDIRECT_URI` 单独配置、未设或空串时回退 `OAUTH_REDIRECT_URI`；限流配额表 `rate_limit_quota`；PostgreSQL RLS（schema `platform`，迁移 `0001_platform_init`）
- **gateway 按前缀路由**：新增 `routing.py` 与 `product_url` / `platform_url` 配置，`/api/v1` 下商品与平台账号相关前缀按路径段转发至 product / platform 服务，其余仍转发 identity
- **共享鉴权 `lms_shared.auth`**：`CurrentUser` / `get_current_user` / `require_permission` 依赖注入与本地 JWT 权限校验，供各业务服务统一复用；identity 补齐 M1 业务权限点（迁移 `0002_m1_permissions`）
- **部署集成**：product / platform 服务 Dockerfile（`uv sync --frozen --no-dev --all-packages`），docker compose 新增 `product` / `platform` 服务及 gateway `PRODUCT_URL` / `PLATFORM_URL` 与依赖，`migrate.sh` 扩展为 6 个迁移顺序执行，`env.example` 增加 `CREDENTIAL_ENCRYPTION_KEY`，契约测试覆盖部署与共享库 6 迁移授权
- **文档**：M1 实施计划、Amazon / eBay / TikTok Shop / Temu 平台 API 调研文档（`docs/project/reviews/2027-01-01-platform-api-research.md`）、README / CHANGELOG / 设计文档修订记录同步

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
