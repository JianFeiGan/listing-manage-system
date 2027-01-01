# 跨境多平台商品管理系统（listing-manage-system）· 设计文档

| 项 | 值 |
|---|---|
| 日期 | 2026-12-31 |
| 状态 | 已批准（2026-12-31） |
| 范围 | V1 全量（无范围裁剪） |
| 技术栈 | Vue 前端 + Python 后端 |
| 参考 | ux168 PA 业务管理系统（模式参考，不照搬） |

## 1. 背景与意图

### 1.1 意图

做一个**对外提供的 SaaS 跨境多平台商品管理系统**，服务多家跨境电商公司（多租户）。

标准产品覆盖跨境卖家从产品开发到广告的完整经营链路；每家公司的特殊需求不写进核心代码，而是**以插件的方式（像安装插件一样）接入系统核心流程的扩展点**，按租户安装、启停、配置。

项目一路做到 **V1 发布**：可商用、可上线，不是 demo。

### 1.2 目标

1. V1 全量交付 12 个业务模块：产品开发、商品管理、采购货源、库存、供应链物流、刊登、平台账号管理、订单、售后、财务、广告、AI 中心。
2. 平台：Amazon、eBay、TikTok Shop、Temu；平台适配器架构可继续接新平台。
3. 多租户 SaaS：数据、配置、插件按租户隔离。
4. 插件机制：租户级安装 / 启停 / 配置，接入核心流程的版本化扩展点。
5. 可商用、可上线：nginx 入口、进程守护、监控告警、CI/CD 与测试门禁（不上服务编排 / 容灾）。

### 1.3 非目标（业务边界之外，不是「以后再做」）

- 自建物流 / 仓储运营（只对接第三方）
- 支付 / 收款通道
- 独立站建站
- 通用 BI 平台（只做内置报表）

### 1.4 反目标

- 任何租户的定制需求需要改核心代码
- 租户数据串租户
- demo 级系统：单点、无备份、无监控、无审计
- 靠违规抓取接入平台
- 长耗时流程靠人工手动操作

### 1.5 约束

- 技术栈：Vue 前端 + Python 后端
- 多个项目、各自独立启动
- 讨论过的能力全部进 V1，不存在「以后再做」
- 测试覆盖率 ≥ 80%，且为阻断门禁
- 参考 ux168 的模式（任务主表 + 明细表、状态机、适配器、异步补偿），不照搬其 Java 架构、汽配领域模型与表结构

### 1.6 假设（已确认 2026-12-31）

- 目标客户：小公司（10–100 人）、多平台多店铺、商品 10 万 SKU 等级。
- 单租户：店铺数几十，用户数几十到几百。

### 1.7 环境要求

- 本机有 Docker 环境（Docker 28.0.4）：testcontainers、docker compose 可用。
- Python 环境管理使用 `uv`（Python 3.12；`uv sync` / `uv run`）。

## 2. 范围

### 2.1 业务模块（12 个）

| # | 模块 | 职责 |
|---|---|---|
| 1 | 产品开发 | 选品立项 → 开发任务 → 样品 → 评审 → 转商品 |
| 2 | 商品管理 | SPU/SKU 主数据、类目属性、图片、多语言、渠道映射、价格 |
| 3 | 采购货源 | 供应商、货源报价、采购单、跟单、收货 |
| 4 | 库存 | 仓库、库存余额、流水、调拨、盘点、预警 |
| 5 | 供应链物流 | 物流渠道、头程/货件、物流单、轨迹 |
| 6 | 刊登 | 刊登模板、批量刊登任务、发布/更新/下架、状态同步 |
| 7 | 平台账号管理 | 平台账号、店铺、授权、凭据、配额与健康 |
| 8 | 订单 | 多平台订单同步、处理、发货 |
| 9 | 售后 | 退换货、退款、工单 |
| 10 | 财务 | 结算、应收应付、成本、利润、汇率 |
| 11 | 广告 | 广告活动、投放数据、预算、报表 |
| 12 | AI 中心 | 统一 AI 能力：图片生成、图片处理、视频生成、文案生成、翻译、视觉理解 |

### 2.2 平台

Amazon（SP-API）、eBay（Sell APIs）、TikTok Shop（Open API）、Temu（Open API）。适配器可扩展。

### 2.3 角色

| 角色 | 职责 |
|---|---|
| 租户管理员 | 租户设置、用户与角色、店铺授权、插件安装、配额 |
| 产品开发 | 选品立项、开发任务、样品、评审 |
| 运营 | 商品资料、刊登、价格 |
| 采购 | 供应商、货源、采购单、跟单 |
| 仓储 / 物流 | 入库、出库、调拨、盘点、货件 |
| 客服 / 售后 | 订单、退换货、工单 |
| 财务 | 结算、应收应付、成本、利润 |
| 广告投放 | 广告活动、预算、报表 |
| 平台运营（SaaS 平台方） | 租户管理、套餐配额、平台级监控 |

## 3. 需求分析

### 3.1 端到端业务主线

```
产品开发 ─▶ 商品管理 ─▶ 采购货源 ─▶ 库存 ─▶ 供应链物流
                │                      │
                └──────▶ 刊登 ◀── 平台账号管理 ◀── 平台适配器（Amazon / eBay / TikTok Shop / Temu）
                            │
                            ▼
                          订单 ─▶ 售后
                            │
                            ▼
             财务（结算 / 成本 / 利润）        广告（投放 / 报表）
```

主线说明：

1. **产品开发**：选品立项 → 开发任务 → 样品 → 评审 → 定版 → 转商品。
2. **商品管理**：建立 SPU / SKU 主数据（类目、属性、图片、多语言、价格），维护渠道映射。
3. **采购货源**：选供应商与货源 → 采购单 → 跟单 → 到货入库。
4. **库存**：入库 → 可售库存 → 占用 → 出库；调拨、盘点、预警。
5. **供应链物流**：头程、货件、物流单、轨迹。
6. **刊登**：商品 → 渠道资料 → 刊登任务 → 平台发布 → 状态同步。
7. **平台账号管理**：店铺授权、凭据、配额、健康度。
8. **订单**：平台订单同步 → 分配库存 → 发货 → 回传平台。
9. **售后**：退换货、退款、工单。
10. **财务**：平台结算 → 收入；采购 / 物流 / 平台费用 → 成本；利润。
11. **广告**：广告活动 → 投放数据同步 → 报表 → 预算。
12. **AI 中心**：为商品管理 / 刊登 / 广告等模块统一提供 AI 能力（图片生成、图片处理、视频生成、文案生成、翻译、视觉理解）。

### 3.2 模块需求

#### 3.2.1 产品开发

- 开发项目：选品立项，目标市场/平台、目标成本、预期售价、负责人
- 开发任务：任务分派、里程碑、进度与状态
- 样品：样品申请、打样、寄样、验收
- 评审与审批：评审记录、审批流
- 转商品：定版后生成 SPU / SKU 草稿

#### 3.2.2 商品管理

- 主数据：SPU、SKU、类目、属性、规格、条码/UPC、图片、视频、文档
- 多语言：标题、描述、卖点、关键词
- 渠道映射：商品与各平台渠道字段的映射
- 价格：成本、售价、平台价、币种、汇率
- 状态：草稿 / 在售 / 停售 / 归档
- 批量导入导出

#### 3.2.3 采购货源

- 供应商档案、资质、评级
- 货源 / 报价：货源 SKU、价格、MOQ、交期
- 采购单：创建、审批、下单、跟单、收货、退货
- 采购入库联动库存

#### 3.2.4 库存

- 仓库：自营仓、平台仓（如 FBA）、第三方仓
- 库存模型：可售、在途、占用、冻结
- 流水账：入库、出库、调拨、盘点、调整（append-only）
- 预警：安全库存、断货预警
- 对账：平台库存同步、差异

#### 3.2.5 供应链物流

- 物流渠道 / 货代
- 头程 / 货件：发货计划、装箱、货件
- 物流单与轨迹
- 物流费用

#### 3.2.6 刊登

- 刊登模板（按平台）
- 批量刊登任务：选商品 → 生成渠道资料 → 校验 → 提交平台 → 状态跟踪
- 发布 / 更新 / 下架 / 删除
- 刊登状态同步、错误处理、重试
- 刊登记录与历史

#### 3.2.7 平台账号管理

- 平台账号、店铺
- 授权：OAuth 授权、token 刷新、失效告警
- 凭据管理：加密存储、轮换
- 健康度：限流、配额、调用统计
- 权限：谁可以管理哪些店铺

#### 3.2.8 订单

- 多平台订单同步（定时拉取 / 推送）
- 订单状态、拆单 / 合并
- 发货（回传平台）、物流单号
- 异常订单（缺货、地址异常等）

#### 3.2.9 售后

- 退换货、退款
- 售后工单、处理流程
- 平台售后同步

#### 3.2.10 财务

- 应收：平台结算、回款
- 应付：采购付款、物流费用
- 成本核算：采购成本、物流成本、平台费用
- 利润分析
- 汇率、币种

#### 3.2.11 广告

- 广告账户、活动、广告组、关键词
- 广告数据同步、报表
- 预算管理、投放调整

#### 3.2.12 AI 中心

- 能力目录：图片生成、图片处理（抠图 / 扩图 / 超分 / 背景替换 / 图片翻译）、视频生成、文案生成、翻译、视觉理解
- 模型接入与路由：多供应商适配器、按能力 / 租户路由、fallback、限流
- 生成任务：异步任务（主表 + 明细表），状态机、重试、超时、回调
- 提示词模板：模板 + 变量 + 版本
- 素材资产：生成结果入对象存储，素材库（元数据：prompt、模型、尺寸、任务）
- 用量与配额：租户级配额、用量记录、成本
- 内容安全：输入 / 输出审核
- 统一内部 API：`POST /internal/ai/generations`、查询任务、事件 `ai.generation.completed` / `ai.generation.failed`
- 被调用方：商品管理、刊登、广告等

### 3.3 非功能需求

| 类别 | 要求 |
|---|---|
| 多租户 | 数据 / 配置 / 插件按租户隔离；跨租户访问零容忍 |
| 性能 | API p95 ≤ 500ms（读）/ 1s（写）；批量刊登 1 万条/批；订单同步 1 万单/小时/租户（目标值，待压测确认） |
| 可用性 | nginx 反向代理 + 服务进程守护（systemd / Docker Compose）；不上 Kubernetes、服务编排、容灾 |
| 安全 | RBAC、审计、密钥加密与轮换、传输加密、依赖与漏洞扫描 |
| 可扩展 | 插件接入核心流程扩展点；平台适配器可扩展 |
| 可观测 | 指标、日志、链路、告警全覆盖 |
| 国际化 | 多语言界面与多币种 |

## 4. 领域模型

### 4.1 限界上下文

| 上下文 | 服务 | 核心聚合 |
|---|---|---|
| 租户与身份 | identity | Tenant, User, Role, Permission, AuditLog |
| 产品开发 | product | DevelopmentProject, DevelopmentTask, Sample, ReviewRecord |
| 商品 | product | Spu, Sku, Category, Attribute, ProductImage, ChannelMapping |
| 采购 | supply | Supplier, SourcingOffer, PurchaseOrder |
| 库存 | supply | Warehouse, InventoryBalance, InventoryLedger, StockTransfer, StockCount |
| 物流 | supply | LogisticsChannel, Shipment, TrackingEvent |
| 刊登 | listing | ListingTask, ListingTaskItem, ChannelListing, ListingTemplate |
| 订单 | trade | Order, OrderItem, OrderShipment |
| 售后 | trade | AfterSaleOrder, ReturnOrder, Refund |
| 财务 | finance | Settlement, Receivable, Payable, CostRecord, ExchangeRate |
| 广告 | ads | AdCampaign, AdGroup, AdReport, AdBudget |
| AI | ai | AiGenerationTask, AiGenerationTaskItem, PromptTemplate, AiModelRoute, AiAsset, AiUsageRecord |
| 平台 | platform | PlatformAccount, Shop, Authorization, Credential, RateLimitQuota |
| 插件 | plugin-runner | Plugin, PluginVersion, TenantPlugin, PluginExecutionLog |
| 任务 | worker | Task, TaskItem |

### 4.2 关键状态机

- **产品开发项目**：`draft → in_progress → review → approved → converting → converted`（另有 `rejected` / `cancelled`）
- **刊登任务**：`pending → running → succeeded | partially_succeeded | failed → retrying → dead`
- **采购单**：`draft → pending_approval → approved → ordered → partially_received → received → closed`（另有 `cancelled`）
- **订单**：`synced → pending_ship → shipped → completed`（另有 `cancelled` / `refunded`）
- **售后**：`created → processing → approved | rejected → returned → refunded → closed`
- **库存**：流水账 append-only，余额 = 流水聚合
- **插件安装**：`installed → enabled → disabled → upgraded → uninstalled`

## 5. 架构设计

### 5.1 总体架构

```
┌──────────────────────────────────────────────────────────────────┐
│  apps/web   Vue 3 + TS + Vite + Pinia + Element Plus            │
└──────────────────────────────┬───────────────────────────────────┘
                               │ HTTPS / REST (OpenAPI)
┌──────────────────────────────▼───────────────────────────────────┐
│  gateway   鉴权(JWT) · 租户上下文 · 路由 · 限流 · 审计入口       │
└──────────────────────────────┬───────────────────────────────────┘
   ┌──────────┬──────────┬──────────┬──────────┬──────────┬──────────┬────────┐
   ▼          ▼          ▼          ▼          ▼          ▼          ▼        ▼
 identity   product    supply    listing     trade     finance      ads      ai
 租户/权限   产品/商品  采购/库存/物流  刊登    订单/售后    财务       广告    AI 中心
   └──────────┴──────────┴──────────┴────┬─────┴──────────┴──────────┴────────┘
                              │ 同步内部 API + 异步事件（outbox → MQ）
                              ▼
             ┌─────────────────────────────────────────┐
             │ platform       账号授权 + 平台适配器     │
             │ worker         任务调度 / 事件消费 / 补偿 │
             │ plugin-runner  插件运行时                 │
             └─────────────────────────────────────────┘
 底座：PostgreSQL · Redis · RabbitMQ · 对象存储 · OpenSearch · OpenTelemetry
```

### 5.2 服务清单与职责

| 服务 | 职责 | 主要数据 |
|---|---|---|
| gateway | 统一入口、JWT 鉴权、租户上下文、路由、限流 | 无状态 |
| identity | 租户、用户、角色、权限、审计 | tenant, user, role, permission, audit_log |
| product | 产品开发、商品管理 | development_project, spu, sku, category, attribute, product_image, channel_mapping |
| supply | 采购货源、库存、供应链物流 | supplier, sourcing_offer, purchase_order, warehouse, inventory_balance, inventory_ledger, shipment |
| listing | 刊登 | listing_task, listing_task_item, channel_listing, listing_template |
| trade | 订单、售后 | order, order_item, after_sale, return_order |
| finance | 财务 | settlement, receivable, payable, cost_record, exchange_rate |
| ads | 广告 | ad_campaign, ad_group, ad_report, ad_budget |
| ai | AI 中心：图片生成、图片处理、视频生成、文案生成、翻译、视觉理解 | ai_generation_task, ai_generation_task_item, ai_model_route, prompt_template, ai_asset, ai_usage_record |
| platform | 平台账号、授权、适配器 | platform_account, shop, authorization, credential, rate_limit_quota |
| worker | 任务调度、事件消费、重试补偿（无状态） | —（任务表由各域服务维护） |
| plugin-runner | 插件注册、安装、执行、审计 | plugin, plugin_version, tenant_plugin, plugin_execution_log |
| web | 前端 | — |

### 5.3 仓库与工程结构

一个 monorepo，每个项目独立启动：

```
listing-manage-system/
├── apps/
│   └── web/                        # Vue 3 + TS + Vite + Pinia + Element Plus
├── services/
│   ├── gateway/                    # 统一入口 / BFF
│   ├── identity/                   # 租户 / 用户 / 角色 / 权限 / 审计
│   ├── product/                    # 产品开发 + 商品管理
│   ├── supply/                     # 采购货源 + 库存 + 供应链物流
│   ├── listing/                    # 刊登
│   ├── trade/                      # 订单 + 售后
│   ├── finance/                    # 财务
│   ├── ads/                        # 广告
│   ├── ai/                         # AI 中心（图片 / 视频 / 文案生成）
│   ├── platform/                   # 平台账号 + 平台适配器
│   ├── worker/                     # 任务调度 / 事件消费 / 重试补偿
│   └── plugin-runner/              # 插件运行时
├── packages/
│   ├── shared/                     # Python 共享内核
│   ├── plugin-sdk/                 # 插件 SDK
│   └── web-shared/                 # 前端共享组件与类型
├── infra/
│   ├── docker-compose.yml
│   ├── nginx/
│   └── scripts/
├── docs/
│   └── superpowers/specs/
├── pyproject.toml                  # uv workspace
└── pnpm-workspace.yaml
```

服务内部统一分层：

```
services/<name>/
├── pyproject.toml
├── alembic/
└── src/<name>/
    ├── api/            # FastAPI 路由、请求/响应模型
    ├── application/    # 用例编排、事务边界
    ├── domain/         # 实体、值对象、领域服务、领域事件
    ├── infrastructure/ # 仓储、外部适配、outbox
    └── main.py
```

### 5.4 服务间通信

**同步**：`web → gateway → 服务`（HTTP/JSON，OpenAPI）；服务间内部 HTTP API（httpx），透传 `X-Tenant-Id` / `X-Request-Id`。只用于需要即时结果的查询与校验，不允许跨服务写事务。

**异步**：领域事件经 **outbox 表 → relay → RabbitMQ → 消费者**。

事件信封：

```json
{
  "event_id": "uuid",
  "event_type": "listing.task.item.completed",
  "event_version": 1,
  "tenant_id": "uuid",
  "aggregate_type": "ListingTaskItem",
  "aggregate_id": "uuid",
  "occurred_at": "2026-12-31T10:00:00Z",
  "trace_id": "...",
  "payload": {}
}
```

- 至少一次投递；消费者按 `(consumer, event_id)` 幂等去重
- 重试：指数退避 + 抖动；死信队列 + 补偿
- 事件命名：`{domain}.{aggregate}.{verb}`

### 5.5 任务与补偿

- **任务主表 + 明细表**（沿用 ux168 的模式）：如 `listing_task` + `listing_task_item`
- 状态：`pending → running → succeeded | partially_succeeded | failed → retrying → dead`
- 幂等键：`idempotency_key` 唯一约束
- 自动重试（退避）+ 手动重试 + 死信处理
- `worker` 提供统一的任务调度、队列消费、定时调度（订单同步、库存同步、广告报表等）
- 任务表归属：各域服务拥有自己的任务表（如 `listing_task` / `listing_task_item`）；`worker` 无状态，只做调度、队列消费、重试、回调
- outbox relay 由 shared kernel 在服务内运行

### 5.6 多租户与数据架构

- 所有业务表带 `tenant_id UUID NOT NULL`
- PostgreSQL **RLS** 兜底：`USING (tenant_id = current_setting('app.tenant_id')::uuid)`
- 请求链路：JWT 校验 → `X-Tenant-Id` → 事务内 `SET LOCAL app.tenant_id`
- 每服务独立 schema（共享 PostgreSQL 集群），不跨服务直连数据库
- 租户配置：`tenant_setting`（JSON）；功能开关；插件启用状态
- 配额：按租户限流、存储、API 调用预算
- 迁移：Alembic，每服务独立

### 5.7 平台集成

`platform` 服务：

- 账号与店铺：`platform_account`、`shop`
- 授权：OAuth 流程、token 加密存储、自动刷新、失效告警
- 凭据：加密存储、可轮换
- 适配器接口 `PlatformAdapter`（发布/更新/下架、库存同步、订单拉取、发货回传、结算、广告报表、广告写操作：预算/出价/活动状态）
- 平台实现：`amazon/`、`ebay/`、`tiktok_shop/`、`temu/`
- 限流：按 (平台, 账号, 接口) 令牌桶（Redis）
- 重试：指数退避 + 抖动；幂等键
- 错误归一化：`PlatformError { code, message, retryable, raw }`
- 平台能力矩阵（各平台支持哪些接口）**按官方文档核实后登记**

### 5.8 插件架构

- **扩展点**：核心在关键节点定义、版本化（`api_version`）的契约。两种：
  - **同步扩展点（sync）**：核心流程调用插件（校验 / 改写），有超时
  - **异步扩展点（async）**：核心发领域事件，插件订阅
- **插件**：`manifest` + 代码包，在 `plugin-runner` 独立进程执行
- **租户级**：安装 → 配置 → 启用 → 禁用 → 升级 → 回滚 → 卸载
- **隔离**：独立子进程 / 容器执行，超时与资源限制；无数据库直连；凭 scope token 调核心 API
- **权限**：manifest 声明权限（scope），租户管理员安装时确认
- **失败策略**：每个扩展点声明 fail-open（跳过）或 fail-closed（阻断）
- **审计**：每次插件执行记录 `plugin_execution_log`
- **版本兼容**：扩展点契约语义化版本，核心保留 N-1 兼容

扩展点示例：

| 扩展点 | 类型 | 时机 |
|---|---|---|
| `product.before_save` / `product.after_save` | sync / async | 商品保存前后 |
| `listing.before_generate` | sync | 生成渠道资料前 |
| `listing.before_publish` | sync | 提交平台前 |
| `listing.after_publish` | async | 刊登成功后 |
| `listing.on_error` | async | 刊登失败 |
| `pricing.calculate` | sync | 价格计算 |
| `inventory.before_adjust` / `inventory.after_change` | sync / async | 库存调整前后 |
| `order.after_sync` / `order.before_ship` | async / sync | 订单同步后 / 发货前 |
| `aftersale.after_create` | async | 售后创建后 |
| `finance.cost.calculate` | sync | 成本计算 |
| `ads.before_sync` / `ads.after_report` | sync / async | 广告同步前 / 报表后 |
| `ai.before_generate` / `ai.after_generate` | sync / async | AI 生成前 / 生成后 |

`manifest.yaml` 示例：

```yaml
id: acme-custom-pricing
name: Acme 自定义定价
version: 1.2.0
api_version: "1"
extension_points:
  - id: pricing.calculate
    type: sync
    handler: acme_pricing.handlers:calculate
    timeout_ms: 1000
  - id: listing.after_publish
    type: async
    handler: acme_pricing.handlers:after_publish
permissions:
  - listing:read
  - product:read
config_schema:
  type: object
  properties:
    margin: { type: number }
```

### 5.9 安全架构

- 认证：JWT access（短时效）+ refresh；密码 Argon2 哈希
- 授权：RBAC（角色 → 权限码，租户内生效）
- 隔离：RLS + 服务内强制租户上下文
- 密钥：平台 token / 凭据 AES-256-GCM 加密，主密钥在 KMS / Secret Manager
- 审计：append-only 审计日志
- 传输：TLS；内部服务鉴权（服务 token / mTLS）
- 限流：gateway 按租户 / IP
- 扫描：依赖扫描、SAST

### 5.10 可观测性

- 结构化日志（JSON）：`trace_id`、`tenant_id`、`request_id`
- OpenTelemetry 链路：gateway → 服务 → worker → platform
- Prometheus 指标（RED + 业务指标：任务成功率、刊登成功率、订单同步延迟、outbox 积压）
- Grafana 看板 + 告警
- Sentry 异常追踪

### 5.11 部署

- 部署形态：**nginx + 服务进程**。不上 Kubernetes、服务编排、容灾。
- nginx：统一入口（80/443）——`/api/` → gateway，静态资源 → web 构建产物；upstream 健康检查 + 简单重试。
- 服务：每个服务独立进程（uvicorn）；生产用 systemd 或 Docker Compose 管理；本地开发 Docker Compose。
- 基础设施：PostgreSQL、Redis、RabbitMQ、对象存储（S3 兼容 / 本机 MinIO）单机部署。
- 发布：`uv sync` → 重启对应服务 → `nginx -s reload`；DB 迁移用 Alembic。
- 健康检查：`/healthz`、`/readyz`。
- 备份：`pg_dump` 定时备份（可选）。

## 6. 技术选型

| 层 | 选型 |
|---|---|
| 前端 | Vue 3 + TypeScript + Vite + Vue Router + Pinia + Element Plus + Axios + Vue I18n |
| 前端测试 | Vitest + Vue Test Utils + Playwright |
| 后端 | Python 3.12、FastAPI、Pydantic v2、SQLAlchemy 2.0（async）、Alembic、httpx |
| 后端工程 | uv workspace、ruff、mypy、pytest + pytest-asyncio + testcontainers |
| 数据库 | PostgreSQL 16（每服务独立 schema，RLS） |
| 缓存 | Redis 7 |
| 消息队列 | RabbitMQ（事件 + 任务） |
| 对象存储 | S3 兼容（本地 MinIO） |
| 搜索 | OpenSearch |
| 可观测 | OpenTelemetry、Prometheus、Grafana、Loki、Sentry |
| 部署 | nginx 反向代理 + Docker Compose / systemd（不上 Kubernetes、服务编排、容灾） |
| CI/CD | GitHub Actions |

## 7. 关键决策记录（Approaches）

| # | 决策 | 备选 | 选定 | 理由 |
|---|---|---|---|---|
| D1 | 服务拆分 | ① 模块化单体 + Worker ② 粗粒度多服务 ③ 按域全面微服务 | ② 粗粒度多服务 | 满足「多个项目独立启动」；故障隔离与扩容边界；避免全面微服务的分布式事务与运维成本 |
| D2 | 前端形态 | 单一 Vue 应用壳 / 微前端 | 单一应用壳 + 业务模块 | 单团队、无独立发布诉求；微前端成本高 |
| D3 | 多租户隔离 | 共享表 + tenant_id + RLS / schema per tenant / DB per tenant | 共享表 + tenant_id + RLS | 成本最低、租户数可扩展；隔离由数据库层强制 |
| D4 | 插件运行时 | 进程内 / 进程外 / 混合 | 进程外 plugin-runner | 插件故障不拖垮核心；可超时、限流、审计、回滚 |
| D5 | 服务间通信 | 全同步 / 全异步 / 同步 + 异步 | 同步查询 + 异步事件（outbox） | 查询要即时，状态变更要可靠可重试 |
| D6 | 平台连接器 | 混在 core / 独立 platform 服务 | 独立 platform 服务 | 平台 API 慢、会限流、会挂；隔离故障；与租户插件分开 |
| D7 | 数据存储 | 单库全表 / 每服务独立 schema | 共享 PostgreSQL 集群、每服务独立 schema | 边界清楚、运维可控，必要时再拆实例 |

**路线 2 的落地**：范围明确为 12 个模块后，`core` 按限界上下文拆成 7 个域服务：product / supply / listing / trade / finance / ads / ai。

### 7.1 评审补充裁定（2026-12-31）

builder check 提出的 9 个问题。第 4 条的租户开通方式已由用户裁定（平台运营开通）；其余按推荐默认采纳，其中第 1、2、6 条为未确认假设 / 默认值，需在对应里程碑前确认。

| # | 议题 | 裁定 |
|---|---|---|
| 1 | 交付约束 | 未确认假设：团队 = 用户 + AI、无硬性 deadline；V1 = 12 模块全完才发布；首批租户存量走期初导入（验收：导入条数对账、失败行可见） |
| 2 | 平台账号与验收口径 | 验收分三档：契约验证（模拟器 / 契约测试）→ 沙箱验证 → 真实店铺验证；M1–M5 先做契约 + 沙箱，V1 发布前必须补真实店铺验证；「4 平台连接器可用」只挂真实店铺证据；4 平台开发者资质是否具备为前置事实（未确认） |
| 3 | 插件信任模型 | 平台方插件 + 租户私有插件（无公开市场）；只扩展后端扩展点，不做前端 UI 扩展（V1 界面定制不支持，另立需求）；租户私有插件强制进程外 + scope token + 超时 + 审计 |
| 4 | 平台运营与租户身份 | 独立全局控制面；用户可属多租户；平台运营开通租户（用户 2026-12-31 裁定）；RBAC + 店铺级 ACL；V1 有配额模型（不做支付） |
| 5 | 审批 / 工作流 | 各模块内置固定审批（状态机 + 审批记录），不做通用工作流引擎；自定义走插件。节点：产品开发评审、采购单 pending_approval、售后处理 |
| 6 | 财务口径 | 默认值，待业务确认：加权平均；租户本位币 + 手工汇率（已知限制：与平台结算汇率差会进利润差）；订单预估 + 结算实收双口径（以结算实收为准）；采购 + 物流 + 平台费用按订单归集 |
| 7 | 广告 | V1 含写平台（预算 / 出价 / 活动状态）；平台广告 API 的权限 / 配额按官方文档核实 |
| 8 | 任务表归属 | 各域服务拥有自己的任务表；worker 无状态，只做调度、队列消费、重试、回调；outbox relay 由 shared kernel 在服务内运行 |
| 9 | 跨域报表与搜索 | 跨域报表先按量级判断（10 万 SKU / 日单几千到几万，优先同步聚合），超出量级再上事件投影读模型；OpenSearch 只做商品 / 刊登全文检索，索引由事件同步 |

## 8. 全流程阶段规划

### 8.1 阶段内流程（每个里程碑都走）

1. **需求细化**：模块 PRD / 用户故事 / 验收标准
2. **设计**：接口契约、数据模型、ADR
3. **开发**：TDD、代码评审
4. **测试**：单测（≥80% 阻断）、集成、E2E、契约测试
5. **验收**：演示 + 验收清单
6. **上线**：staging → prod

### 8.2 里程碑

| 里程碑 | 内容 | 验收 |
|---|---|---|
| M0 工程底座 | monorepo、CI/CD、gateway、identity、shared kernel、outbox/事件、任务中心、plugin-runner 骨架 + plugin SDK、可观测性、部署脚手架 | 租户注册 → 登录 → RBAC → 审计；事件/任务/插件 hello-world 跑通；CI 绿 + 覆盖率门禁 |
| M1 商品与平台账号 | product（产品开发 + 商品管理）、platform（账号/店铺/授权/适配器 + 4 平台连接器） | 产品开发 → SPU/SKU 全流程；4 平台店铺授权、token 自动刷新 |
| M2 供应链 | supply（采购货源 + 库存 + 供应链物流） | 采购单 → 入库 → 库存流水 → 调拨/盘点；物流单 |
| M3 刊登 | listing（模板、批量刊登、状态同步、重试） | 4 平台批量刊登 / 更新 / 下架，失败可重试可追踪 |
| M4 订单与售后 | trade（订单同步、发货、售后） | 平台订单自动同步 → 库存占用 → 发货回传；售后闭环 |
| M5 财务与广告 | finance、ads | 结算 / 成本 / 利润；4 平台广告数据同步 + 报表 |
| M6 AI 中心 | ai 服务：能力目录、模型路由、图片 / 视频 / 文案生成任务、素材资产、用量配额、内容审核 | 图片 / 视频生成任务跑通（契约 + 沙箱）；业务服务可经内部 API 调用 AI 能力 |
| M7 插件体系完善 | 全量扩展点、插件生命周期、隔离、审计、版本兼容、回滚 | 插件安装 → 启用 → 执行 → 禁用 → 回滚演练；故障隔离演练 |
| M8 加固与 V1 发布 | 压测、安全审计、上线检查、文档 | 发布标准清单全部通过 → V1 发布 |

### 8.3 V1 发布标准（门槛）

| 类别 | 发布标准 |
|---|---|
| 功能 | 12 个模块全量可用；4 平台连接器可用；AI 中心可用；插件机制可用 |
| 租户隔离 | RLS 生效；跨租户访问测试通过 |
| 权限 | RBAC 覆盖全部接口；审计日志完整 |
| 安全 | 密钥加密与轮换；渗透测试无高危；依赖扫描 |
| 可靠性 | 幂等、重试、限流、补偿验证；库存对账一致 |
| 插件 | 权限声明、超时、隔离、版本兼容、回滚演练通过 |
| 性能 | 压测达标（p95、批量刊登、订单同步） |
| 可用性 | nginx 入口 + 进程守护（systemd）配置完成；健康检查通过 |
| 可观测 | 指标、日志、链路、告警全覆盖 |
| 工程 | CI/CD 全绿；测试覆盖率 ≥ 80% 阻断 |
| 文档 | 部署手册、运维手册、用户手册、API 文档 |

## 9. 风险与待核实事项

- 各平台 API 能力、授权方式、限流配额、沙箱环境需按官方文档核实（Amazon SP-API、eBay、TikTok Shop、Temu）；没有真实账号无法完成生产验证
- 平台 API 使用条款与合规
- 插件安全模型（越权、恶意插件）
- 多租户 RLS 性能
- 财务口径（成本分摊、汇率）需业务确认
- 广告 / 财务数据量增长后的存储与查询
- AI 供应商配额 / 成本 / 内容合规；模型能力与价格按官方文档核实

## 10. 留给 builder 的决定

- 字段级表结构、OpenAPI 接口契约、事件清单、扩展点详细契约
- 各模块详细需求与验收用例
- 部署拓扑规格、压测方案
- 平台 API 调研与验证
- 实施顺序与任务拆分（下一阶段：writing-plans）

## 11. 修订记录

| 日期 | 变更 | 来源 |
|---|---|---|
| 2026-12-31 | 初版批准 | 用户批准（a42dc8e） |
| 2026-12-31 | §7.1 评审补充裁定（builder check 9 问） | builder check；按 ganjianfei 复核修正（633b3f3） |
| 2026-12-31 | 新增 AI 中心（第 12 个业务模块，ai 服务，M6 里程碑） | 用户要求（1bc7a22） |
| 2026-12-31 | §1.7 环境要求（本机 Docker；Python 用 uv） | 用户要求（eaf23e6） |
| 2026-12-31 | 部署改 nginx + 服务进程，去 K8s / 服务编排 / 容灾 | 用户裁定（0e9e316） |
| 2026-12-31 | 目标客户：小公司（10–100 人）· 商品 10 万 SKU 等级 | 用户确认（5589121） |
| 2026-12-31 | 技术方案评审补丁（权限 claim 等，见架构详细设计） | ganjianfei 评审（3085021） |
| 2027-01-01 | M1 商品与平台账号里程碑交付（product / platform 服务、gateway 前缀路由、`lms_shared.auth`、部署集成与平台 API 调研记录） | M1 实施计划 Task 1–14 |
| 2027-01-01 | M2 供应链里程碑交付（supply 服务：采购货源、append-only 库存账本 + outbox 事件、调拨盘点、期初导入与预警对账、供应链物流；product 多语言价格与期初导入导出、`/internal/skus/resolve` 内部接口；`lms_shared.relay` 与 `require_internal_token`；gateway 前缀路由与部署集成） | M2 实施计划 Task 1–13 |

详细设计：`2026-12-31-architecture-detailed.md` · `2026-12-31-prototype.md` · `docs/superpowers/prototypes/index.html`
