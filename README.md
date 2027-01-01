<div align="center">

<img src="docs/assets/banner.svg" alt="listing-manage-system" width="100%" />

# Listing Manage System · 跨境多平台商品管理系统

**面向跨境电商中小团队的多租户 SaaS 商品管理系统 —— 12 个业务模块 · 4 大平台 · 插件化租户定制**

[![CI](https://github.com/JianFeiGan/listing-manage-system/actions/workflows/ci.yml/badge.svg)](https://github.com/JianFeiGan/listing-manage-system/actions/workflows/ci.yml)
[![Python](https://img.shields.io/badge/Python-3.12%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.115%2B-009688?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![Vue 3](https://img.shields.io/badge/Vue-3-42b883?logo=vue.js&logoColor=white)](https://vuejs.org/)
[![PostgreSQL](https://img.shields.io/badge/PostgreSQL-16-4169E1?logo=postgresql&logoColor=white)](https://www.postgresql.org/)
[![RabbitMQ](https://img.shields.io/badge/RabbitMQ-3-FF6600?logo=rabbitmq&logoColor=white)](https://www.rabbitmq.com/)
[![License](https://img.shields.io/badge/License-Apache_2.0-blue.svg)](LICENSE)

[![GitHub stars](https://img.shields.io/github/stars/JianFeiGan/listing-manage-system?style=social)](https://github.com/JianFeiGan/listing-manage-system/stargazers)
[![GitHub forks](https://img.shields.io/github/forks/JianFeiGan/listing-manage-system?style=social)](https://github.com/JianFeiGan/listing-manage-system/network/members)
[![GitHub issues](https://img.shields.io/github/issues/JianFeiGan/listing-manage-system)](https://github.com/JianFeiGan/listing-manage-system/issues)
[![PRs Welcome](https://img.shields.io/badge/PRs-welcome-brightgreen.svg)](CONTRIBUTING.md)

**中文 · [English](README.en.md)**

</div>

> 💡 **一句话介绍**：listing-manage-system 把跨境电商「产品开发 → 商品管理 → 采购货源 → 库存 → 供应链物流 → 刊登 → 平台账号 → 订单 → 售后 → 财务 → 广告 → AI 中心」的完整经营链路装进一套多租户 SaaS 系统：Amazon / eBay / TikTok Shop / Temu 多平台统一接入，每家公司的定制需求以**插件**方式挂到核心流程的扩展点，而不是改核心代码。

> 🚧 **当前进度**：**M0 工程底座、M1 商品与平台账号与 M2 供应链已完成** —— M0 多租户 RLS、租户 / 登录 / RBAC / 审计、outbox 事件链路、插件运行时 hello-world、可观测性、部署脚手架与 CI 门禁全部落地；M1 新增 product（开发项目/任务/样品 → SPU/SKU、类目、渠道映射）与 platform（平台账号 / 店铺 / 加密凭证 / 授权与自动刷新 + Amazon、eBay、TikTok Shop、Temu 4 平台 OAuth 适配器）、共享鉴权 `lms_shared.auth`、gateway 前缀路由与 6 服务迁移部署集成；M2 新增 supply（供应商与货源报价、采购单及审批 / 收货 / 退货、仓库与库存余额、append-only 库存账本、手工调整、调拨与盘点、预警与平台库存对账、期初库存导入、物流渠道 / 发货计划 / 装箱 / 货件与物流单轨迹）、`lms_shared.relay` 与 `require_internal_token`、product 多语言价格与期初导入导出及 `/internal/skus/resolve` 内部接口、gateway `SUPPLY_URL` 路由与 7 服务迁移部署集成（313 个 Python 测试 + 17 个前端测试，Python 覆盖率 96.15%）。后续按 M3–M8 里程碑推进，目标 V1 全量交付 12 个业务模块 + 多租户 + 插件机制。

---

## 📑 目录

- [这是什么](#-这是什么)
- [业务模块（12 个）](#-业务模块12-个)
- [系统架构](#-系统架构)
- [工程底座（M0 已交付）](#-工程底座m0-已交付)
- [技术栈](#-技术栈)
- [快速开始](#-快速开始)
- [项目结构](#-项目结构)
- [里程碑与路线图](#-里程碑与路线图)
- [文档](#-文档)
- [贡献](#-贡献)
- [许可证](#-许可证)

---

## ✨ 这是什么

listing-manage-system 是一套**对外提供的多租户 SaaS 跨境商品管理系统**，目标客户是跨境电商小公司（10–100 人、多平台多店铺、商品 10 万 SKU 等级）。

- 🧩 **12 个业务模块**：产品开发、商品管理、采购货源、库存、供应链物流、刊登、平台账号管理、订单、售后、财务、广告、AI 中心
- 🌐 **4 大平台**：Amazon（SP-API）、eBay（Sell APIs）、TikTok Shop（Open API）、Temu（Open API）；适配器架构可持续接入新平台
- 🏢 **多租户**：数据、配置、插件按租户隔离；业务表带 `tenant_id`，PostgreSQL RLS 兜底
- 🔌 **插件机制**：租户级安装 / 启停 / 配置，接入核心流程的版本化扩展点（`api_version`）；插件只走进程外 `plugin-runner`，定制不改核心代码
- 🔁 **事件驱动**：业务事务内写 outbox → RabbitMQ → worker 消费；重试 + 死信兜底，处理幂等
- 📈 **可商用工程质量**：测试覆盖率 ≥ 80% 阻断门禁、ruff、mypy strict、GitHub Actions CI 全绿
- 🚀 **可上线部署**：nginx 统一入口 + docker compose 脚手架（不上 Kubernetes / 服务编排）

> 🖼 想先看看长什么样？打开可点击原型 [`docs/superpowers/prototypes/index.html`](docs/superpowers/prototypes/index.html)。

---

## 🧩 业务模块（12 个）

| # | 模块 | 职责 |
|---|---|---|
| 1 | 产品开发 | 选品立项 → 开发任务 → 样品 → 评审 → 转商品 |
| 2 | 商品管理 | SPU/SKU 主数据、类目属性、图片、多语言、渠道映射、价格 |
| 3 | 采购货源 | 供应商、货源报价、采购单、跟单、收货 |
| 4 | 库存 | 仓库、库存余额、流水、调拨、盘点、预警 |
| 5 | 供应链物流 | 物流渠道、头程 / 货件、物流单、轨迹 |
| 6 | 刊登 | 刊登模板、批量刊登任务、发布 / 更新 / 下架、状态同步 |
| 7 | 平台账号管理 | 平台账号、店铺、授权、凭据、配额与健康 |
| 8 | 订单 | 多平台订单同步、处理、发货 |
| 9 | 售后 | 退换货、退款、工单 |
| 10 | 财务 | 结算、应收应付、成本、利润、汇率 |
| 11 | 广告 | 广告活动、投放数据、预算、报表 |
| 12 | AI 中心 | 统一 AI 能力：图片生成、图片处理、视频生成、文案生成、翻译、视觉理解 |

**角色**：租户管理员、产品开发、运营、采购、仓储 / 物流、客服 / 售后、财务、广告投放、平台运营（SaaS 平台方）。

---

## 🏗️ 系统架构

```
┌──────────────────────────────────────────────────────────────────┐
│  apps/web   Vue 3 + TS + Vite + Pinia + Element Plus             │
└──────────────────────────────┬───────────────────────────────────┘
                               │ HTTPS / REST
┌──────────────────────────────▼───────────────────────────────────┐
│  gateway   鉴权(JWT) · 租户上下文 · 路由 · 限流 · 审计入口        │
└──────────────────────────────┬───────────────────────────────────┘
   ┌──────────┬──────────┬──────────┬──────────┬──────────┬──────────┬────────┐
   ▼          ▼          ▼          ▼          ▼          ▼          ▼        ▼
 identity   product    supply    listing     trade     finance      ads      ai
 租户/权限   产品/商品  采购/库存/物流  刊登    订单/售后    财务       广告    AI 中心
   └──────────┴──────────┴──────────┴────┬─────┴──────────┴──────────┴────────┘
                              │ 同步：内部 API  ·  异步：outbox → MQ 事件
                              ▼
             ┌─────────────────────────────────────────┐
             │ platform      账号授权 + 平台适配器     │
             │ worker         任务调度/ 事件消费 / 补偿│
             │ plugin-runner  插件运行时（进程外）     │
             └─────────────────────────────────────────┘
 底座：PostgreSQL 16 · Redis 7 · RabbitMQ · 对象存储 · OpenSearch · OpenTelemetry
```

**设计原则**

- 服务间**不直连数据库**：同步走内部 API，异步走 outbox 事件
- 业务表一律带 `tenant_id`，PostgreSQL **RLS**（ENABLE + FORCE）兜底；应用连接使用受限角色（非 superuser、无 BYPASSRLS）
- 插件**只走 `plugin-runner`**（进程外执行），扩展点版本化
- 每服务独立 schema、独立 Alembic 迁移、独立进程启动
- 时间一律 UTC 存储

---

## 🛡️ 工程底座（M0 已交付）

| 能力 | 说明 |
|---|---|
| 共享内核 `lms_shared` | 配置、错误模型、请求上下文、JSON 结构化日志、async SQLAlchemy 会话、RLS 校验、事件信封、outbox + relay、可观测性 |
| identity | 平台运营开通租户、登录签发 JWT、RBAC（角色 / 权限）、审计日志（append-only） |
| gateway | JWT 鉴权、租户上下文透传、`/api/v1/*` 路由、限流（租户 / 管理员 / IP 维度） |
| worker | RabbitMQ 事件消费、失败重试（指数退避）、死信（`lms.events.dead`）、`processed_event` 幂等 |
| plugin-sdk + plugin-runner | `PluginManifest`、版本化扩展点、hello-world 插件；子进程 handler allowlist、最小环境变量、超时中止进程组 |
| 可观测性 | `X-Trace-Id` / W3C `traceparent` 透传、Prometheus `/metrics`、结构化日志 |
| 部署脚手架 | `infra/`：docker compose（PostgreSQL 16 / Redis 7 / RabbitMQ / nginx + 4 个应用服务）、Dockerfile、`migrate.sh`、`init.sql` |
| 质量门禁 | pytest 覆盖率 ≥ 80% 阻断（当前 **96.15%**）、vitest v8 阈值 80%（当前 **100%**）、ruff、mypy strict、CI |
| 前端 | `apps/web`：Vue 3 + TypeScript + Vite + Pinia + Vue Router + Element Plus + Axios，登录页 + 鉴权流程 |

---

## 🛠 技术栈

| 层 | 选型 |
|---|---|
| 前端 | Vue 3 + TypeScript + Vite + Vue Router + Pinia + Element Plus + Axios |
| 前端测试 | Vitest + Vue Test Utils（E2E：Playwright） |
| 后端 | Python 3.12、FastAPI、Pydantic v2、SQLAlchemy 2.0（async）、Alembic、httpx |
| 后端工程 | uv workspace、ruff、mypy（strict）、pytest + pytest-asyncio + testcontainers |
| 数据库 | PostgreSQL 16（每服务独立 schema + RLS） |
| 缓存 | Redis 7 |
| 消息队列 | RabbitMQ（aio-pika） |
| 对象存储 / 搜索 / 可观测 | S3 兼容存储、OpenSearch、OpenTelemetry / Prometheus |
| 部署 | nginx 反向代理 + Docker Compose |
| CI/CD | GitHub Actions |

---

## 🚀 快速开始

**环境要求**：Python 3.12+、[uv](https://docs.astral.sh/uv/)、Node.js 22+、pnpm 10、Docker（测试用 testcontainers 会拉起 PostgreSQL 16 容器）。

```bash
git clone https://github.com/JianFeiGan/listing-manage-system.git
cd listing-manage-system

# 后端依赖 + 质量门禁（与 CI 一致）
uv sync --all-packages
uv run ruff check .
uv run mypy packages services
uv run pytest                  # 313 passed · 覆盖率 96.15%（< 80% 失败）

# 前端
pnpm install --frozen-lockfile
pnpm --filter web test         # 17 passed · v8 覆盖率 100%
pnpm --filter web dev          # 本地开发 http://localhost:5173
```

**Docker Compose 全栈脚手架**（本地调试用，非生产）

```bash
cp infra/env.example infra/.env           # 填写 POSTGRES_PASSWORD / RABBITMQ_PASSWORD / JWT_SECRET / CREDENTIAL_ENCRYPTION_KEY / INTERNAL_API_TOKEN
docker compose -f infra/docker-compose.yml up -d --build
POSTGRES_PASSWORD=<你设置的口令> bash infra/migrate.sh   # 依次迁移 shared / identity / worker / plugin-runner / product / platform / supply
```

> 详细说明（必填环境变量、app_user 受限角色、平台管理员创建命令）见 [`infra/docker-compose.yml`](infra/docker-compose.yml) 头部注释。

### 平台 OAuth 配置说明与已知限制（M1）

- **`CREDENTIAL_ENCRYPTION_KEY`**：platform 服务必填，用于店铺凭证加密落库（Fernet key），生成命令见 `infra/env.example`。
- **`OAUTH_REDIRECT_URI` 与 `EBAY_OAUTH_REDIRECT_URI`（eBay RuName）**：`OAUTH_REDIRECT_URI` 默认为 `http://localhost/api/v1/oauth/callback`，供 Amazon / Temu 授权与换 token 使用；eBay 的 RuName 通过 `EBAY_OAUTH_REDIRECT_URI` 单独配置，设置后优先用于 eBay 授权与换 token，未设置（或为空串）时回退 `OAUTH_REDIRECT_URI`，多平台同时部署互不干扰。
- **Amazon OAuth 回调**：回调会携带 `selling_partner_id` 与 `spapi_oauth_code`（即 LWA authorization code），其中 `spapi_oauth_code` **5 分钟**内有效，需及时换取 token。
- **已知限制**：
  - TikTok `service_id` 与 `app_key` 的值是否恒等尚未核实（当前 `authorize_url` 按官方文档传 `service_id=client_id`）。
  - TikTok HMAC-SHA256 摘要的 hex 编码细节调研文档未逐字摘录，接入真实店铺前需对照官方签名文档复核。
  - Temu 不签发 refresh token，令牌到期或失效后需卖家重新授权（裁定 M1-10）。
  - M1 不做跨租户后台定时刷新，仅在业务取 token 时按过期窗口惰性自动刷新（裁定 M1-2）。

---

## 📁 项目结构

```
.
├── apps/web                   # Vue 3 + TypeScript 前端
├── services/
│   ├── gateway                # 统一入口：JWT 鉴权、租户上下文、路由、限流
│   ├── identity               # 租户、用户、RBAC、审计
│   ├── product                # 商品域：开发项目/任务/样品、类目、SPU/SKU、渠道映射
│   ├── supply                 # 供应链域：采购货源、库存账本、调拨盘点、期初导入与对账、物流单
│   ├── platform               # 平台账号域：平台账号、店铺、授权、凭证与 4 平台 OAuth 适配器
│   ├── worker                 # 事件消费、重试、死信
│   └── plugin-runner          # 插件运行时（进程外）
├── packages/
│   ├── shared                 # 共享内核：配置、DB/RLS、事件、outbox、可观测性
│   └── plugin-sdk             # 插件 SDK：Manifest、扩展点
├── infra/                     # docker compose、nginx、postgres 初始化、迁移脚本
├── tests/contract             # 契约 / 部署 / 质量门禁测试
├── docs/                      # 设计文档、规范、实施计划、原型
├── scripts/verify_workflow.py # 工作流规范校验脚本
└── .github/workflows/ci.yml   # CI 门禁
```

---

## 🗺️ 里程碑与路线图

| 里程碑 | 内容 | 状态 |
|---|---|---|
| **M0 工程底座** | monorepo、CI/CD、gateway、identity、shared kernel、outbox/事件、plugin-runner 骨架 + plugin SDK、可观测性、部署脚手架 | ✅ 已完成 |
| **M1 商品与平台账号** | product（产品开发 + 商品管理）、platform（账号 / 店铺 / 授权 / 适配器 + 4 平台连接器） | ✅ 已完成 |
| **M2 供应链** | supply：采购货源 + 库存 + 供应链物流 | ✅ 已完成 |
| **M3 刊登** | listing：模板、批量刊登、状态同步、重试 | ⏳ 计划中 |
| **M4 订单与售后** | trade：订单同步、发货、售后 | ⏳ 计划中 |
| **M5 财务与广告** | finance、ads | ⏳ 计划中 |
| **M6 AI 中心** | ai：能力目录、模型路由、图片 / 视频 / 文案生成任务、素材资产、用量配额、内容审核 | ⏳ 计划中 |
| **M7 插件体系完善** | 全量扩展点、插件生命周期、隔离、审计、版本兼容、回滚 | ⏳ 计划中 |
| **M8 加固与 V1 发布** | 压测、安全审计、上线检查、文档 | ⏳ 计划中 |

---

## 📚 文档

| 文档 | 内容 |
|---|---|
| [设计文档](docs/superpowers/specs/2026-12-31-listing-manage-system-design.md) | 背景与意图、12 个业务模块需求、领域模型、架构设计、技术选型、里程碑 |
| [技术架构详细设计](docs/superpowers/specs/2026-12-31-architecture-detailed.md) | C4 视图、核心时序、数据模型、接口契约、事件清单、RLS、插件扩展点契约 |
| [原型设计](docs/superpowers/specs/2026-12-31-prototype.md) | 信息架构、页面清单、核心流程（附带 [可点击 HTML 原型](docs/superpowers/prototypes/index.html)） |
| [M0 实施计划](docs/superpowers/plans/2026-12-31-m0-engineering-foundation.md) | M0 工程底座的 13 个 Task 与验证标准 |
| [M1 实施计划](docs/superpowers/plans/2027-01-01-m1-products-and-platform-accounts.md) | M1 商品与平台账号的 14 个 Task 与验证标准 |
| [M2 实施计划](docs/superpowers/plans/2027-01-01-m2-supply.md) | M2 供应链的 13 个 Task 与验证标准 |
| [工程规范](docs/standards/README.md) | 编码、测试、Git、API、架构、文档、工作流规范 |
| [文档索引](docs/README.md) | 全部文档目录 |

---

## 🤝 贡献

欢迎各种形式的贡献：报告 Bug、提出需求、改进文档、提交 PR。

- 先读 [CONTRIBUTING.md](CONTRIBUTING.md)（开发环境、提交规范、PR 检查清单）
- 参与即表示同意遵守 [行为准则（Code of Conduct）](CODE_OF_CONDUCT.md)
- 安全漏洞请按 [SECURITY.md](SECURITY.md) 私下报告，不要开公开 Issue

如果这个项目对你有帮助，欢迎点个 **Star ⭐** 让更多人看到。

---

## 📄 许可证

[Apache License 2.0](LICENSE)

---

<div align="center">

## ⭐ Star History

[![Star History Chart](https://api.star-history.com/svg?repos=JianFeiGan/listing-manage-system&type=Date)](https://star-history.com/#JianFeiGan/listing-manage-system&Date)

**如果这个项目对你有帮助，欢迎给个 Star ⭐**

</div>
