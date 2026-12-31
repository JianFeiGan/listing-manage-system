# 跨境多平台商品管理系统 · 技术架构详细设计

| 项 | 值 |
|---|---|
| 日期 | 2026-12-31 |
| 状态 | 草案（待评审） |
| 上游 | `docs/superpowers/specs/2026-12-31-listing-manage-system-design.md` |
| 范围 | V1 全量：12 个业务模块 + 多租户 + 插件 + 平台连接器 + AI 中心 |

> 主设计文档给出意图、范围、决策与里程碑；本文把它展开到**接口、数据、时序、部署**级，作为 M0–M8 的实施依据。

## 0. 约定

- 服务名 = 仓库目录名 + Python 包前缀 `lms_`：`gateway` → `lms_gateway`，`identity` → `lms_identity` …
- 每服务一个 PostgreSQL schema：`identity`、`product`、`supply`、`listing`、`trade`、`finance`、`ads`、`ai`、`platform`、`plugin`、`shared`、`worker`。
- 「表」都带 `tenant_id UUID NOT NULL`，除非标注「全局表」。
- 金额 `numeric(18,4)` + `currency char(3)`；时间 `timestamptz`（UTC）；主键 `uuid`（`gen_random_uuid()`）。

## 1. C4 架构视图

### 1.1 L1 — 系统上下文

```
                    ┌───────────────────────────────┐
   租户用户 ────────▶│                               │──▶ 平台 API
   (浏览器)          │   跨境多平台商品管理系统        │    Amazon SP-API / eBay / TikTok Shop / Temu
                    │   (SaaS，多租户)               │
   平台运营 ────────▶│                               │──▶ AI 供应商（图片 / 视频 / 文本）
   (控制面)          └───────────────┬───────────────┘
                                    │
                          对象存储 · 消息队列 · 监控告警
```

| 外部角色 / 系统 | 交互 |
|---|---|
| 租户用户 | 浏览器经 gateway 访问系统 |
| 平台运营（SaaS 平台方） | 独立控制面：租户开通、配额、平台级监控 |
| 平台 API（Amazon SP-API、eBay Sell APIs、TikTok Shop Open API、Temu Open API） | 刊登、库存、订单、发货、结算、广告 |
| AI 供应商 | 图片生成、视频生成、文案 / 翻译、视觉理解 |

### 1.2 L2 — 容器图

```
web (Vue 3) ──HTTPS──▶ gateway ──▶ identity | product | supply | listing | trade | finance | ads | ai
                                   │
                                   └─同步内部 API─▶ platform（平台账号 + 适配器）
                                   └─异步事件────▶ RabbitMQ ◀── outbox relay（每服务内）
                                                        │
                                                        ▼
                                            worker（事件消费 / 调度 / 重试补偿）
                                            plugin-runner（插件运行时）

数据：PostgreSQL（每服务 schema）· Redis · RabbitMQ · 对象存储 · OpenSearch · OTel/Prometheus
```

| 容器 | 职责 | 入口 | 数据 |
|---|---|---|---|
| web | Vue 3 应用壳 | — | — |
| gateway | JWT 鉴权、租户上下文、路由、限流 | HTTPS `/api/v1/*` | 无状态 |
| identity | 租户、用户、角色、权限、审计、平台控制面 | 内部 HTTP | schema `identity` |
| product | 产品开发、商品管理 | 内部 HTTP | schema `product` |
| supply | 采购货源、库存、供应链物流 | 内部 HTTP | schema `supply` |
| listing | 刊登 | 内部 HTTP | schema `listing` |
| trade | 订单、售后 | 内部 HTTP | schema `trade` |
| finance | 财务 | 内部 HTTP | schema `finance` |
| ads | 广告 | 内部 HTTP | schema `ads` |
| ai | AI 中心 | 内部 HTTP | schema `ai` |
| platform | 平台账号、授权、适配器 | 内部 HTTP | schema `platform` |
| worker | 任务调度、事件消费、重试补偿 | 无对外端口 | schema `worker` |
| plugin-runner | 插件注册 / 安装 / 执行 / 审计 | 内部 HTTP | schema `plugin` |

### 1.3 L3 — 关键服务组件

**gateway**：`auth`（JWT 校验、公共路径白名单）→ `context`（注入 `X-User-Id` / `X-Tenant-Id` / `X-Request-Id` / `X-Trace-Id`，先剥离客户端伪造头）→ `router`（按路径前缀转发）→ `rate_limit`（Redis 固定窗口）→ `error_handler`（AppError → 标准错误体）。

**identity**：`auth`（平台管理员登录、租户登录、刷新、me）→ `rbac`（角色、权限码、成员、`require_permission`）→ `audit`（append-only 审计）→ `platform_control`（`/api/v1/platform/tenants`：平台运营开通租户）。

**listing**：`listing_template`（平台模板）→ `task`（主表 + 明细表、状态机）→ `channel_listing`（渠道商品）→ `sync`（状态同步 / 错误处理）。

**ai**：`capability_registry`（能力目录）→ `model_router`（按能力 / 租户路由）→ `provider_adapters`（供应商适配器）→ `task_executor`（异步生成任务）→ `asset_service`（素材资产）→ `usage`（用量配额）→ `moderation`（内容审核）。

**plugin-runner**：`registry`（插件 / 版本 / manifest 校验）→ `lifecycle`（安装 / 启用 / 禁用 / 升级 / 回滚）→ `executor`（子进程沙箱执行、超时）→ `extension_dispatcher`（sync / async 扩展点分发）→ `exec_log`。

**platform**：`account`（平台账号、店铺）→ `oauth`（授权、刷新、失效告警）→ `credential`（凭据加解密）→ `adapter`（`PlatformAdapter` 实现：amazon / ebay / tiktok_shop / temu）→ `quota`（令牌桶限流）。

### 1.4 同步依赖矩阵（M0–V1）

| 调用方 | 被调方 | 用途 |
|---|---|---|
| gateway | 全部域服务 | 路由转发 |
| listing | product / platform / ai | 取商品资料、发起发布、取生成素材 |
| supply | product | SKU 校验 |
| trade | platform / supply | 拉订单、占用库存 |
| ads | platform / ai | 广告数据、素材 |
| finance | trade / supply | 结算 / 成本归集 |
| 各域服务 | plugin-runner | 同步扩展点执行 |
| 各域服务 | identity | 审计写入（异步事件）；权限校验本地读 JWT `permissions` claim（§2.2.1） |

## 2. 核心时序

### 2.1 平台运营开通租户 → 租户管理员登录

```
平台运营        gateway          identity                    PostgreSQL
  │ POST /api/v1/platform/auth/login → 平台 token
  │ POST /api/v1/platform/tenants → 建 tenant + admin user + tenant_admin 角色 + audit_log
  │ 租户管理员: POST /api/v1/auth/login（email + password + tenant_slug）
  │                → access_token（短时效）+ refresh_token
  │ GET /api/v1/auth/me → {user_id, tenant_id, roles, permissions}
```

### 2.2 请求鉴权链路

```
web ──Bearer JWT──▶ gateway ──验签/过期/type──▶ 注入 X-User-Id, X-Tenant-Id, X-Request-Id
      ──▶ service（事务内 SET LOCAL app.tenant_id）──▶ RLS 过滤
```

- gateway 先剥离客户端自带的 `X-User-Id` / `X-Tenant-Id` / `X-Platform-Admin-Id`，再注入。
- `scope == platform` 的 token 注入 `X-Platform-Admin-Id`（无 tenant_id）。

### 2.2.1 权限校验（定稿）

- JWT access token 带 `permissions: [...]` claim（登录 / 刷新时由 identity 按 角色 → 权限码 计算写入）。
- 各服务 `require_permission(code)` 本地校验 claim，**不**每请求调 identity（不设 `/internal/authorize`）。
- 权限变更在 access token 过期后生效（默认 30 分钟）；需要立即生效 → 重新登录 / 刷新 token。

### 2.3 事件链路（outbox → MQ → worker）

```
service ──同事务写 outbox──▶ commit
outbox relay（shared kernel，服务内）──▶ RabbitMQ exchange lms.events（routing key = event_type）
worker ──消费 lms.events.worker──▶ 写 worker.processed_event（幂等）──▶ handler
              ▲ 失败：退避重试（next_delay=min(2^n,60)s）→ 超 MAX_ATTEMPTS(5) → 死信 lms.events.dead
```

### 2.4 批量刊登

```
listing: 创建 listing_task + listing_task_item（pending）
worker: 取待办 → 调 platform 适配器 publish_listing → 成功/失败回写 item
  失败 → item.status=failed → retrying（退避）→ 超过次数 → dead
全部完成 → 发事件 listing.task.completed
```

### 2.5 同步扩展点（插件）

```
service 调 plugin-runner POST /internal/execute {tenant_id, extension_point, payload}
plugin-runner 查租户已启用插件（按 priority）→ 子进程执行 handler（timeout_ms）
→ {results:[{plugin_id, status, output}]}；超时/异常 → plugin_execution_log(status=timeout/error)
→ 按扩展点 fail-open（跳过）/ fail-closed（阻断）汇总
```

### 2.6 AI 生成任务

```
业务服务 POST /internal/ai/generations {capability, prompt, inputs, callback?}
ai: 建 ai_generation_task + item（pending）→ model_router 选 provider/model
worker: 调 provider adapter（生成图片/视频/文案）→ 轮询或回调 → 存 ai_asset → 记 ai_usage_record
→ 发事件 ai.generation.completed / ai.generation.failed
```

### 2.7 订单同步 → 库存占用 → 发货

```
worker 定时 → trade 调 platform.fetch_orders → 写 order / order_item → 发 order.synced
supply 消费 order.synced → 占用库存（inventory_ledger 负向 + balance.reserved）
trade 发货 → platform.ship_order → order.status=shipped
```

### 2.8 采购入库 → 库存 → 成本

```
supply: purchase_order → 收货 → inventory_ledger(+qty) → inventory_balance 更新
finance: 归集 cost_record（采购 / 物流 / 平台费用）→ 利润
```

## 3. 数据模型

### 3.1 通用列约定

| 约定 | 值 |
|---|---|
| 主键 | `id uuid primary key default gen_random_uuid()` |
| 租户 | `tenant_id uuid not null`（全局表除外） |
| 时间 | `created_at timestamptz default now()`、`updated_at timestamptz` |
| 软删 | `deleted_at timestamptz null` |
| 金额 | `numeric(18,4)` + `currency char(3)` |
| 并发 | 热路径表带 `version int`（乐观锁） |

### 3.2 核心表（按域）

**identity**（全局表：`tenant`、`user`、`platform_admin`、`permission`）
| 表 | 关键列 |
|---|---|
| tenant | id, name, slug unique, status, created_at |
| user | id, email unique, password_hash, name, status |
| tenant_member | id, tenant_id, user_id, created_at; unique(tenant_id, user_id) |
| role | id, tenant_id, code, name; unique(tenant_id, code) |
| permission | code pk, name, description |
| role_permission | role_id, permission_code |
| member_role | member_id, role_id |
| audit_log | id, tenant_id, actor_id, action, resource_type, resource_id, detail jsonb, created_at |
| platform_admin | id, email unique, password_hash, name |

**product**
| 表 | 关键列 |
|---|---|
| development_project | id, tenant_id, name, target_market, target_platform, target_cost, target_price, owner_id, status |
| development_task | id, tenant_id, project_id, title, assignee_id, status, due_at |
| sample | id, tenant_id, project_id, stage, status, result |
| review_record | id, tenant_id, project_id, reviewer_id, decision, comment |
| spu | id, tenant_id, code, name, category_id, status, updated_at |
| sku | id, tenant_id, spu_id, code, barcode, spec jsonb, status |
| category | id, tenant_id, parent_id, name, path |
| attribute | id, tenant_id, category_id, name, type, required |
| product_image | id, tenant_id, spu_id, url, kind, sort |
| channel_mapping | id, tenant_id, spu_id, platform, channel_fields jsonb |

**supply**
| 表 | 关键列 |
|---|---|
| supplier | id, tenant_id, name, contact, rating, status |
| sourcing_offer | id, tenant_id, supplier_id, sku_id, price, currency, moq, lead_time_days |
| purchase_order | id, tenant_id, code, supplier_id, status, total_amount, currency, expected_at |
| purchase_order_line | id, po_id, sku_id, qty, price |
| warehouse | id, tenant_id, name, type |
| inventory_balance | id, tenant_id, warehouse_id, sku_id, on_hand, available, reserved, in_transit |
| inventory_ledger | id, tenant_id, warehouse_id, sku_id, change_type, qty_delta, ref_type, ref_id, occurred_at |
| stock_transfer | id, tenant_id, from_warehouse_id, to_warehouse_id, status |
| stock_count | id, tenant_id, warehouse_id, status |
| logistics_channel | id, tenant_id, name, carrier, type |
| shipment | id, tenant_id, channel_id, ref_type, ref_id, tracking_no, status |
| tracking_event | id, shipment_id, happened_at, description, location |

**listing**
| 表 | 关键列 |
|---|---|
| listing_template | id, tenant_id, platform, name, content jsonb |
| listing_task | id, tenant_id, type, status, total, succeeded, failed, created_by |
| listing_task_item | id, task_id, sku_id, channel_listing_id, status, attempts, last_error |
| channel_listing | id, tenant_id, platform, shop_id, sku_id, external_id, status, payload jsonb |

**trade**
| 表 | 关键列 |
|---|---|
| order | id, tenant_id, platform, shop_id, external_order_id, status, buyer, total_amount, currency, placed_at |
| order_item | id, order_id, sku_id, qty, price |
| order_shipment | id, order_id, tracking_no, carrier, shipped_at |
| after_sale_order | id, tenant_id, order_id, type, status, reason |
| return_order | id, after_sale_id, status |
| refund | id, after_sale_id, amount, currency, status |

**finance**
| 表 | 关键列 |
|---|---|
| settlement | id, tenant_id, platform, period, amount, currency, status |
| receivable | id, tenant_id, source_type, source_id, amount, currency, status |
| payable | id, tenant_id, source_type, source_id, amount, currency, status |
| cost_record | id, tenant_id, order_id, cost_type, amount, currency |
| exchange_rate | id, tenant_id, base, quote, rate, effective_at |

**ads**
| 表 | 关键列 |
|---|---|
| ad_campaign | id, tenant_id, platform, shop_id, external_id, name, status, budget |
| ad_group | id, campaign_id, name, status |
| ad_report | id, tenant_id, campaign_id, date, impressions, clicks, spend, sales, currency |
| ad_budget | id, tenant_id, campaign_id, amount, currency, period |

**ai**
| 表 | 关键列 |
|---|---|
| ai_generation_task | id, tenant_id, capability, status, total, succeeded, failed, created_by |
| ai_generation_task_item | id, task_id, prompt, input jsonb, output jsonb, asset_id, status, attempts, last_error |
| ai_model_route | id, tenant_id, capability, provider, model, priority, enabled, params jsonb |
| prompt_template | id, tenant_id, code, name, template, variables jsonb, version |
| ai_asset | id, tenant_id, media_type, storage_key, mime, width, height, duration, size, meta jsonb |
| ai_usage_record | id, tenant_id, task_id, provider, model, capability, units, cost, currency |

**platform**
| 表 | 关键列 |
|---|---|
| platform_account | id, tenant_id, platform, name, status |
| shop | id, tenant_id, platform_account_id, external_id, name, country, marketplace, status |
| authorization | id, shop_id, access_token_enc, refresh_token_enc, expires_at, status |
| credential | id, tenant_id, platform, client_id_enc, client_secret_enc, status |
| rate_limit_quota | id, platform, shop_id, endpoint, window, limit, used |

**plugin / shared / worker**
| 表 | 关键列 |
|---|---|
| plugin | id, name, owner_type(platform/tenant), tenant_id nullable, status |
| plugin_version | id, plugin_id, version, api_version, manifest jsonb, package_key, status |
| tenant_plugin | id, tenant_id, plugin_id, version, enabled, config jsonb, installed_at |
| plugin_execution_log | id, tenant_id, plugin_id, version, extension_point, request_id, duration_ms, status, error |
| shared.outbox | id, event_id unique, event_type, event_version, tenant_id, aggregate_type, aggregate_id, occurred_at, trace_id, payload jsonb, published_at, attempts |
| worker.processed_event | event_id pk, consumer, processed_at |

### 3.3 关系要点

- `tenant 1─n tenant_member n─1 user`；`tenant_member n─n role`（member_role）。
- `product.spu 1─n sku`；`sku 1─n channel_listing`；`channel_listing n─1 shop`。
- `supply.inventory_balance` 是聚合读模型，**真源是 `inventory_ledger`**（append-only，余额 = 流水聚合）。
- 防超卖：扣减走 `UPDATE inventory_balance SET available = available - :n WHERE ... AND available >= :n`（条件更新，affected=0 → 冲突），并写 `inventory_ledger`。
- `listing.listing_task 1─n listing_task_item`；item 引用 `sku_id` 与 `channel_listing_id`。
- `trade.order 1─n order_item`；`order 1─n order_shipment`；`order 1─n after_sale_order`。
- `listing_task` / `ai_generation_task` 同构：主表 + 明细表 + 同一状态机。

### 3.4 索引 / 约束原则

- 所有 `tenant_id` 列建索引（复合索引前缀 `(tenant_id, ...)`）。
- 业务唯一键用数据库唯一约束兜底：`tenant.slug`、`user.email`、`channel_listing (tenant_id, platform, shop_id, external_id)`、`order (tenant_id, platform, shop_id, external_order_id)`。
- `inventory_ledger` 只追加；`(tenant_id, sku_id, occurred_at)` 索引。
- 大表分页游标：`(tenant_id, created_at desc, id)`。

### 3.5 RLS

每个业务 schema 的表：

```sql
ALTER TABLE <schema>.<table> ENABLE ROW LEVEL SECURITY;
ALTER TABLE <schema>.<table> FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON <schema>.<table>
  USING (tenant_id = current_setting('app.tenant_id')::uuid);
```

- 事务开始：`SELECT set_config('app.tenant_id', :tenant_id, true)`（`shared.db.set_tenant`）。
- 全局表（tenant、user、platform_admin、permission）不启用 RLS；跨租户控制面走 platform 身份。
- 连接角色：应用连接用受限角色 `app_user`（非 superuser、非表 owner、无 BYPASSRLS，只授 DML）；迁移用 owner 角色；`FORCE ROW LEVEL SECURITY` 让 owner 也受策略约束。
- `db.create_engine(database_url, *, enforce_rls_role=True)`：连接时强制校验 `(rolsuper OR rolbypassrls) AND pg_has_role(session_user, r.oid, 'MEMBER')`，命中即 RuntimeError；admin / 迁移连接传 `enforce_rls_role=False`。
- `db.assert_rls_role(session)`：同一 membership 查询（session_user），可绕过 RLS 的角色直接报错（失败显形）。
- 测试：用受限角色通过 `create_engine → create_session_factory → set_tenant` 同一路径验证（不再手工 `SET ROLE`）。

## 4. 接口契约

### 4.1 通用约定

| 项 | 约定 |
|---|---|
| Base path | `/api/v1/{resource}`（复数、kebab-case） |
| 认证 | `Authorization: Bearer <JWT>` |
| 租户上下文 | gateway 注入 `X-Tenant-Id`；服务内事务 `SET LOCAL app.tenant_id` |
| 请求追踪 | `X-Request-Id`（透传或生成）、`X-Trace-Id`、`traceparent` |
| 响应体 | `{ "code": "OK", "message": "", "data": ... }` |
| 错误体 | `{ "code": "VALIDATION_ERROR", "message": "...", "details": [...] }` |
| 分页 | `page` / `page_size`（默认 20，最大 200）→ `{items, total, page, page_size}` |
| 幂等 | 写接口可带 `Idempotency-Key` |
| 时间 | ISO 8601 UTC（`2026-12-31T10:00:00Z`） |
| 版本 | 破坏性变更升 `/api/v2` |

### 4.2 错误码

| code | HTTP | 含义 |
|---|---|---|
| UNAUTHENTICATED | 401 | 未登录 / token 无效 / 过期 |
| PERMISSION_DENIED | 403 | 无权限 |
| NOT_FOUND | 404 | 资源不存在 |
| VALIDATION_ERROR | 422 | 请求体校验失败 |
| CONFLICT | 409 | 唯一约束冲突 / 状态冲突 |
| RATE_LIMITED | 429 | 限流（带 `Retry-After`） |
| INTERNAL_ERROR | 500 | 未预期错误 |
| UPSTREAM_ERROR | 502 | 平台 / AI 供应商错误 |

### 4.3 接口清单（V1 主干）

**identity**
- `POST /api/v1/platform/auth/login` — 平台管理员登录
- `POST /api/v1/platform/tenants` — 平台运营开通租户
- `POST /api/v1/auth/login` / `POST /api/v1/auth/refresh` / `GET /api/v1/auth/me`
- `GET|POST /api/v1/roles`、`POST /api/v1/members`、`PUT /api/v1/members/{user_id}/roles`
- `GET /api/v1/audit-logs`

**product**：`/api/v1/development-projects`、`/api/v1/development-tasks`、`/api/v1/spus`、`/api/v1/skus`、`/api/v1/categories`、`/api/v1/channel-mappings`
**supply**：`/api/v1/suppliers`、`/api/v1/sourcing-offers`、`/api/v1/purchase-orders`、`/api/v1/warehouses`、`/api/v1/inventory-balances`、`/api/v1/inventory-ledger`、`/api/v1/shipments`
**listing**：`/api/v1/listing-templates`、`/api/v1/listing-tasks`、`/api/v1/channel-listings`
**trade**：`/api/v1/orders`、`/api/v1/after-sales`
**finance**：`/api/v1/settlements`、`/api/v1/receivables`、`/api/v1/payables`、`/api/v1/cost-records`、`/api/v1/exchange-rates`
**ads**：`/api/v1/ad-campaigns`、`/api/v1/ad-reports`、`/api/v1/ad-budgets`
**ai**：`/api/v1/ai/generation-tasks`、`/api/v1/ai/assets`、`/api/v1/ai/prompt-templates`、`/api/v1/ai/model-routes`
**platform**：`/api/v1/platform-accounts`、`/api/v1/shops`、`/api/v1/shops/{id}/authorize`
**plugin**：`/api/v1/plugins`、`/api/v1/plugins/{id}/install|enable|disable`、`/api/v1/plugin-execution-logs`

内部接口（仅服务间）：
- `POST /internal/execute`（plugin-runner）
- `POST /internal/ai/generations`、`GET /internal/ai/generations/{id}`（ai）

### 4.4 事件清单（event_type）

| event_type | 生产方 | 消费方 | 载荷要点 |
|---|---|---|---|
| identity.tenant.registered | identity | worker | tenant_id, slug |
| identity.member.created | identity | worker | user_id, tenant_id |
| listing.task.created | listing | worker | task_id |
| listing.task.completed | listing | worker | task_id, succeeded, failed |
| listing.item.failed | listing | worker | item_id, error |
| inventory.balance.changed | supply | 读模型 / worker | sku_id, warehouse_id, delta |
| order.synced | trade | supply / finance | order_id |
| order.shipped | trade | supply | order_id |
| after_sale.created | trade | supply / finance | after_sale_id |
| finance.settlement.synced | finance | — | settlement_id |
| ai.generation.completed | ai | 调用方 | task_id, asset_id |
| ai.generation.failed | ai | 调用方 | task_id, error |

信封字段固定：`event_id, event_type, event_version, tenant_id, aggregate_type, aggregate_id, occurred_at, trace_id, payload`。消费者幂等键：`(consumer, event_id)`。

### 4.5 核心接口字段（主干）

| 接口 | 请求字段 | 响应字段 |
|---|---|---|
| `POST /api/v1/platform/auth/login` | email, password | access_token, refresh_token, token_type |
| `POST /api/v1/platform/tenants` | tenant_name, tenant_slug, admin_email, admin_password, admin_name | tenant_id |
| `POST /api/v1/auth/login` | email, password, tenant_slug | access_token, refresh_token, token_type |
| `GET /api/v1/auth/me` | — | user_id, tenant_id, email, name, roles[], permissions[] |
| `GET /api/v1/spus` | page, page_size, keyword, status | items[]{id, code, name, category_id, status}, total, page, page_size |
| `POST /api/v1/listing-tasks` | type, platform, shop_id, sku_ids[], template_id | task_id |
| `GET /api/v1/listing-tasks/{id}` | — | id, status, total, succeeded, failed, items[]{id, sku_id, status, last_error} |
| `POST /internal/ai/generations` | tenant_id, capability, prompt, inputs, count | task_id |
| `GET /internal/ai/generations/{id}` | — | task_id, status, items[]{asset_id, status} |

未列出的接口，字段级 schema 由对应里程碑的 Task brief 定稿；但必须遵守 §4.1 的约定。

## 5. 插件扩展点契约

### 5.1 扩展点目录（示例）

| 扩展点 | 类型 | 输入 → 输出 | fail 策略 | 默认 timeout |
|---|---|---|---|---|
| `product.before_save` / `product.after_save` | sync / async | 商品数据 → 改写 / 空 | fail-open | 1000ms |
| `listing.before_generate` | sync | 商品 → 渠道资料 | fail-closed | 1000ms |
| `listing.before_publish` | sync | 刊登 payload → 通过 / 拒绝 | fail-closed | 2000ms |
| `listing.after_publish` | async | 结果事件 | fail-open | — |
| `pricing.calculate` | sync | 成本 / 汇率 → 价格 | fail-closed | 500ms |
| `inventory.before_adjust` | sync | 调整单 → 通过 / 拒绝 | fail-closed | 500ms |
| `order.before_ship` | sync | 订单 → 通过 / 拒绝 | fail-closed | 1000ms |
| `finance.cost.calculate` | sync | 成本 → 金额 | fail-open | 500ms |
| `ai.before_generate` / `ai.after_generate` | sync / async | 生成请求 / 结果 | fail-open | 1000ms |

### 5.2 Manifest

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
permissions: [listing:read, product:read]
config_schema: {type: object, properties: {margin: {type: number}}}
```

### 5.3 执行协议

- **同步**：调用方 → `POST /internal/execute {tenant_id, extension_point, payload}` → plugin-runner 按 `tenant_plugin.enabled` + priority 依次执行 → 返回 `{results: [{plugin_id, status, output}], outcome: "allow" | "deny"}`。
- 扩展点契约（id / type / api_version / 默认 timeout / fail 策略）由核心代码（`packages/plugin-sdk` 常量，版本化）定义——真相源在代码；租户可配：启用 / 禁用 / priority / config。改契约走 `api_version`，旧版继续兼容。
- **async**：领域事件 → plugin-runner 按订阅分发。
- 隔离：子进程 / 容器执行；`timeout_ms` 超时强制终止；无数据库直连；凭 scope token 调核心 API。
- 审计：每次执行写 `plugin_execution_log`（tenant_id, plugin_id, extension_point, duration_ms, status, error）。
- 生命周期：`installed → enabled → disabled → upgraded → uninstalled`；回滚 = 切回上一版本。

## 6. PlatformAdapter 接口

```python
class PlatformAdapter(Protocol):
    platform: str
    def capabilities(self) -> PlatformCapabilities: ...
    async def publish_listing(self, ctx, req) -> PublishResult: ...
    async def update_listing(self, ctx, req) -> PublishResult: ...
    async def delete_listing(self, ctx, req) -> None: ...
    async def fetch_listing_status(self, ctx, req) -> ListingStatus: ...
    async def update_inventory(self, ctx, req) -> None: ...
    async def fetch_orders(self, ctx, cursor) -> Page[PlatformOrder]: ...
    async def ship_order(self, ctx, req) -> None: ...
    async def fetch_settlements(self, ctx, req) -> Page[Settlement]: ...
    async def fetch_ad_report(self, ctx, req) -> Page[AdReport]: ...
    async def update_ad(self, ctx, req) -> None: ...
```

- 错误归一化：`PlatformError { code, message, retryable, raw }`。
- 限流：按 (platform, account, endpoint) 令牌桶（Redis）；429 / 5xx 指数退避 + 抖动。
- 幂等：调用方带幂等键。
- 平台能力矩阵按官方文档核实后登记（未核实前不得对外承诺）。

## 7. AI ProviderAdapter 接口

```python
class AIProviderAdapter(Protocol):
    provider: str
    def capabilities(self) -> set[str]: ...
    async def generate_image(self, req: ImageReq) -> ImageResult: ...
    async def edit_image(self, req: ImageEditReq) -> ImageResult: ...
    async def generate_video(self, req: VideoReq) -> VideoResult: ...
    async def generate_text(self, req: TextReq) -> TextResult: ...
    async def translate(self, req: TranslateReq) -> TextResult: ...
    async def understand(self, req: VisionReq) -> VisionResult: ...
```

- `ai_model_route` 决定 capability → (provider, model, priority)。
- 每次调用写 `ai_usage_record`（units, cost）；租户配额在调用前检查：配额不足 → 创建任务前返回 `QUOTA_EXCEEDED`。
- 内容审核：输入 / 输出各一次；审核拒绝 → item `failed`（`last_error=MODERATION_REJECTED`），任务终态可见。

## 8. 部署拓扑

```
                    ┌──────────────────────────────┐
   浏览器 ──80/443──▶│ nginx（反向代理 / 静态资源）   │
                    └───────────────┬──────────────┘
                                    │ /api/
                                    ▼
                           gateway（uvicorn）
                                    │ 转发
     identity · product · supply · listing · trade · finance · ads · ai · platform
                                    │
                     worker · plugin-runner
    数据：PostgreSQL · Redis · RabbitMQ · 对象存储（S3 兼容 / 本机 MinIO）
```

| 项 | 约定 |
|---|---|
| 本地开发 | `infra/docker-compose.yml`：postgres 16、redis 7、rabbitmq 3、minio；各服务 `uv run uvicorn ...` |
| 生产 | **nginx + 服务进程**（systemd 或 Docker Compose）；不上 Kubernetes、服务编排、容灾 |
| nginx | `/api/` → gateway；静态资源 → web 构建产物；upstream 健康检查 + 简单重试 |
| 发布 | `uv sync` → 重启服务 → `nginx -s reload`；Alembic 迁移 |
| 健康检查 | `/healthz`、`/readyz` |
| 配置 | 环境变量 / `.env`；密钥走环境变量（Secret Manager 可选） |
| 可观测 | 结构化 JSON 日志（trace_id / tenant_id）、Prometheus 指标、告警 |

## 9. 安全设计

- **租户隔离 4 层**：gateway JWT → `X-Tenant-Id`；服务上下文；PostgreSQL RLS；跨租户测试。
- **认证**：JWT access（短时效）+ refresh；密码 argon2 哈希；登录失败限流。
- **授权**：RBAC（`role → permission code`）+ 资源级 ACL（店铺维度）。
- **密钥**：平台 token / 凭据应用层加密（AES-256-GCM），主密钥放 Secret Manager；可轮换。
- **审计**：append-only `audit_log`。
- **插件**：进程外执行、scope token、timeout、fail 策略、执行审计。
- **输入**：Pydantic 校验；出参清洗；日志脱敏。
- **依赖**：依赖扫描 + SAST。

## 10. 容量与性能基线

| 指标 | 基线（目标，待压测） |
|---|---|
| 目标客户 | 小公司（10–100 人）· 商品 10 万 SKU 等级 |
| 租户规模 | 单机起步；单机可承载租户数 / SKU 数上限由压测确定（不预设 100 租户）；超限先升配，再按服务拆机 |
| 单租户 SKU | 10 万级 |
| 单租户日单 | 1 万级 |
| API p95 | 读 ≤ 500ms，写 ≤ 1s |
| 批量刊登 | 1 万条 / 批 |
| 订单同步 | 1 万单 / 小时 / 租户 |
| 事件投递 | 至少一次；outbox 积压告警 |

## 11. 未决与待确认

- 平台 API 能力矩阵（Amazon / eBay / TikTok Shop / Temu）— 按官方文档核实后登记。
- AI 供应商清单与价格 — 按官方文档核实。
- 插件子进程隔离的具体实现（子进程 vs 容器）— 在 M6 定稿。
- 跨域报表读模型的量级阈值 — 压测后定。
