# 4 平台 API 能力矩阵调研（M1 平台账号服务前置）

> 日期：2027-01-01（所有链接与结论均为该日抓取的官方页面）
>
> 用途：为 M1「平台账号服务（账号 / 店铺 / 授权 / 凭据 / 配额健康 + PlatformAdapter + 4 个平台连接器）」提供按官方文档核实过的平台能力输入。设计约束：「平台能力矩阵按官方文档核实后登记（未核实前不得对外承诺）」。
>
> 方法：只采信官方一手来源（官方文档站、官方 API Reference、官方 GitHub OpenAPI/Swagger 模型与官方 SDK）；每条结论附来源 URL；拿不准的明确写「未核实」，不编造 endpoint、字段或数值。二手来源（博客、第三方 SDK）未作为依据。
>
> 范围：Amazon（SP-API）、eBay（Sell APIs）、TikTok Shop（Open API）、Temu（Open API）。每平台一节，各节结构一致：官方文档链接 → OAuth 授权流程 → 关键 endpoint 清单 → 限流/配额与错误响应、重试建议 → 沙箱环境 → 未核实项/待确认清单。

## 0. 结论先行

### 0.1 四平台横向对比（速览）

| 维度 | Amazon（SP-API） | eBay（Sell APIs） | TikTok Shop（Open API） | Temu（Open API） |
|---|---|---|---|---|
| 授权模型 | LWA（OAuth 2.0）：公有应用走授权码 OAuth；私有应用走 self-authorization。AWS SigV4/IAM 自 2023-10-02 起已废除 | OAuth 2.0：authorization code → User access token + refresh token；client credentials → Application access token | OAuth 2.0：授权链接 → `auth_code` → `access_token` + `refresh_token`；按 Seller / Creator / Partner 分授权入口 | 卖家中心授权（Manual 或 Callback）；回调 `code` 调 `bg.open.accesstoken.create` 换 `accessToken`；未发现 refresh token 机制 |
| 授权入口 | `{Seller Central}/apps/authorize/consent?application_id=…&state=…` | `https://auth.ebay.com/oauth2/authorize`（sandbox 见 2.2.2） | `https://services.tiktokshop.com/open/authorize?service_id=…`（US 用 `services.us.tiktokshop.com`） | `https://seller.temu.com/open-platform/client-manage/authorization?appKey=…&redirect_uri=…&state=…`（按站点换 Seller Center 域名） |
| Token 端点 | `POST https://api.amazon.com/auth/o2/token` | `POST https://api.ebay.com/identity/v1/oauth2/token`（sandbox：`api.sandbox.ebay.com`） | `GET https://auth.tiktok-shops.com/api/v2/token/get`、`…/token/refresh` | `POST {站点 host}/openapi/router`（`type=bg.open.accesstoken.create`） |
| Access token 有效期 | 约 1 小时 | 示例 `expires_in: 7200`（2 小时） | 默认 7 天（`access_token_expire_in`） | 响应返回 `expiredTime`；具体时长未核实 |
| Refresh | 有；refresh token 需卖家每 365 天再授权；client secret 每 180 天轮换 | 有；`refresh_token_expires_in` 示例 47304000 秒（约 548 天）；卖家改用户名/密码会被撤销 | 有；`refresh_token_expire_in` = 授权时长（固定天数未核实）；到期前 30 天 webhook 提醒 | 未见 refresh 机制（未核实）；token 失效（`3000034`）需卖家重新授权 |
| 签名 / 认证 | `x-amz-access-token`（LWA token）+ `x-amz-date` + `host` + `user-agent`（必填） | `Authorization: Bearer <accessToken>`；token 端点用 Basic（client_id:client_secret） | `sign`（HMAC-SHA256，app_secret 首尾包裹）+ `x-tts-access-token` 头 + `timestamp` | `sign`（MD5 大写，app_secret 首尾包裹）+ `access_token` + `timestamp`（±300 秒）；所有请求 POST JSON |
| 基础域名 | 区域端点：`sellingpartnerapi-na/eu/fe.amazon.com` | 分 API：`api.ebay.com` / `apiz.ebay.com`（host 差异待核实） | `https://open-api.tiktokglobalshop.com` | `openapi-b-us / openapi-b-eu / openapi-b-global.temu.com/openapi/router` |
| 刊登 | Listings Items API（put/patch/delete/get/search）+ Feeds（`JSON_LISTINGS_FEED`）+ Product Type Definitions | Inventory API（inventory_item / offer / publishOffer / withdrawOffer 等） | Create / Edit / Partial Edit Product + Activate / Deactivate / Delete | `temu.local.goods.v3.add` / `v2.add` / `bg.local.goods.add`；`bg.local.goods.partial.update` / `update`；`bg.local.goods.sale.status.set`、`temu.local.goods.delete` |
| 订单 | Orders API v2026-01-01（v0 于 2027-03-27 移除） | Fulfillment API `getOrders` / `getOrder` | `POST /order/202309/orders/search`、`GET /order/202507/orders` | `bg.order.list.v2.get`、`bg.order.detail.v2.get` |
| 库存 | Listings Items `fulfillment_availability`（patch / feeds）；FBA Inventory 只读 | Inventory API `createOrReplaceInventoryItem` / `bulkUpdatePriceQuantity` | `POST /product/202309/products/{product_id}/inventory/update` | `bg.local.goods.stock.edit`（全量 / 增量） |
| 结算 / 财务 | Finances v2024-06-19（listTransactions / listBalances / listSummary） | Finances API（getTransactions / getPayouts 等） | Finance API（payments / statements / withdrawals / transactions） | 仅订单金额查询；**未找到独立结算 API**（未核实） |
| 广告 | 独立 Amazon Ads API（与 SP-API 不是同一套授权） | Marketing API（Promoted Listings 等） | TikTok Shop Open API **无广告类目**（TikTok Ads 属独立平台，未核实） | `temu.searchrec.ad.*`（创建 / 查询 / 改预算与 ROAS / 报表） |
| 限流模型 | Token bucket，per operation × (seller, app)；响应头 `x-amzn-RateLimit-Limit` | 按 API / 资源的每日配额（Inventory 2,000,000/天、Account 25,000/天…）；429 = errorId `2001`；`Retry-After` 未核实 | 动态 QPS，按 App ID × 已授权店铺隔离；429 + 业务码 `36009002`；指数退避 + 抖动 + `Retry-After` | 每 app_key 初始 20 QPS（可申请提额）；错误码 `4000004`；广告批量 1 请求/5 秒 |
| 沙箱 | `sandbox.sellingpartnerapi-{na,eu,fe}.amazon.com`（Static / Dynamic / AI） | `api.sandbox.ebay.com`、sandbox 授权页、`TESTUSER_*` 测试用户 | Development Shop Sandbox（测试卖家账号）；沙箱 QPH 1000（另一公告 QPH 100） | Sandbox Test Shops（文档需登录，访客 403） |
| 官方文档入口 | https://developer-docs.amazon.com/sp-api/ | https://developer.ebay.com/develop/guides/sell/authorization | https://partner.tiktokshop.com/docv2/ | https://partner.temu.com/documentation |

### 0.2 对 M1 的关键结论

1. **四平台授权模型差异大，不能用一个 OAuth 抽象硬套**。Amazon 的 refresh token 需卖家每 365 天再授权、client secret 每 180 天轮换、新增角色最长 60 分钟生效；eBay 的 refresh token 在卖家改用户名/密码时会被撤销；TikTok 的 `auth_code` 30 分钟一次性、`grant_type` 必须写 `authorized_code`；Temu 在可核实范围内没有 refresh token，token 失效需卖家重新授权。→ 「token 自动刷新」要按平台分别实现；Temu 以「失效检测 + 重新授权引导」为主。
2. **签名与公共参数各不相同**：Amazon 仅需 LWA token 头（SigV4 已废除，但 `user-agent` 必填）；eBay 纯 Bearer；TikTok 需 HMAC-SHA256 `sign` + `x-tts-access-token`；Temu 需 MD5 大写 `sign` + `access_token` 放 body（所有请求 POST JSON）。
3. **域名与区域路由不同**：Amazon 三个区域端点；eBay 各 API host 不同（`api.ebay.com` 与 `apiz.ebay.com` 的差异未核实）；TikTok 单一 host；Temu 三个区域 host（US / EU / Global），必须按店铺站点选择。
4. **限流维度不同，quota 模块要按平台配置**：Amazon 是 token bucket per (operation × seller+app)；eBay 是每日配额 per API/资源；TikTok 是动态 QPS（App ID × 店铺）；Temu 是每 app_key 初始 20 QPS。
5. **能力覆盖不全相同**（对 `PlatformAdapter`）：刊登 / 库存 / 订单拉取四平台都有；发货回传 eBay / TikTok / Temu 有、Amazon 本次未核实；结算财务 Amazon / eBay / TikTok 有、Temu 未找到独立结算 API；广告 Amazon（独立 Ads API）/ eBay（Marketing API）/ Temu（searchrec ad）有、TikTok Shop Open API 无广告类目。
6. **版本与弃用要进适配器基线**：Amazon Orders v0 于 2027-03-27 移除（直接用 v2026-01-01）、Finances v0 于 2027-08-27 移除、旧 XML/Flat File 刊登 feed 已停用；TikTok 版本在路径中且每个 endpoint 独立演进（202309 / 202502 / 202507 / 202509 / 202605 / 202611 等），不要硬编码；eBay 优先现代 REST（Inventory / Fulfillment / Finances），Trading API 只作存量兼容。
7. **未核实项共 54 条**（Amazon 17 / eBay 16 / TikTok Shop 10 / Temu 11），逐条见各平台 `x.6` 与 §5.2；这些能力在核实前不得对外承诺。

## 1. Amazon（SP-API）

> 取证说明：全部结论来自 Amazon 官方一手来源——SP-API 官方文档站 `developer-docs.amazon.com/sp-api/`（抓取时使用其 `.md` 版本，官方文档首页说明「在任意页面 URL 后加 `.md` 可得到 Markdown 版本」，见 [Welcome to SP-API Documentation](https://developer-docs.amazon.com/sp-api/docs/welcome)）、官方 GitHub 仓库 `amzn/selling-partner-api-models`（OpenAPI/Swagger 模型与 JSON Schema）、Amazon Ads 官方文档（`advertising.amazon.com/API/docs/` 及其官方 CDN 上的 Markdown 原文）。二手博客/第三方 SDK 未作为依据。

### 1.1 官方文档链接（primary sources）

**入口与索引**

- <https://developer-docs.amazon.com/sp-api/docs/welcome> — SP-API 文档首页（站点导航、入门步骤总览）。
- <https://developer-docs.amazon.com/sp-api/llms.txt> — 官方给 AI/自动化客户端的全站文档索引（列出全部文档页与 API Reference 页，含 `.md` 链接）。
- <https://developer-docs.amazon.com/sp-api/reference> — API Reference 入口（各 API 版本的 OpenAPI 定义页）。

**授权 / 角色 / 注册**

- <https://developer-docs.amazon.com/sp-api/docs/authorizing-selling-partner-api-applications> — 授权总览（public vs private 应用的授权方式对比）。
- <https://developer-docs.amazon.com/sp-api/docs/authorize-public-applications> — 公有应用授权（LWA / OAuth 2.0、URI 概念、令牌有效期）。
- <https://developer-docs.amazon.com/sp-api/docs/website-authorization-workflow> — 网站授权流程（授权 URI、log-in URI、redirect URI、code 换 token、refresh token 换 access token 的完整参数）。
- <https://developer-docs.amazon.com/sp-api/docs/selling-partner-appstore-authorization-workflow> — Selling Partner Appstore 授权流程（公有应用另一种起点，不适用于 vendor）。
- <https://developer-docs.amazon.com/sp-api/docs/self-authorization> — 私有应用自助授权（self-authorization）。
- <https://developer-docs.amazon.com/sp-api/docs/reauthorize-applications> — 再授权（365 天 / 新增角色后）。
- <https://developer-docs.amazon.com/sp-api/docs/application-authorization-limits> — 应用级授权数量上限。
- <https://developer-docs.amazon.com/sp-api/docs/roles-in-the-selling-partner-api> — SP-API 角色定义（含受限角色）。
- <https://developer-docs.amazon.com/sp-api/docs/role-mappings> — 操作 → 所需角色的映射表。
- <https://developer-docs.amazon.com/sp-api/docs/register-as-a-public-developer>、<https://developer-docs.amazon.com/sp-api/docs/register-as-a-private-developer> — 公有/私有开发者注册。
- <https://developer-docs.amazon.com/sp-api/docs/rotating-your-apps-lwa-credentials>、<https://developer-docs.amazon.com/sp-api/docs/lwa-credentials-faq> — LWA 凭据轮换（180 天）与 FAQ。
- <https://developer-docs.amazon.com/sp-api/docs/tokens-api>、<https://developer-docs.amazon.com/sp-api/docs/authorization-with-the-restricted-data-token> — Tokens API 与 Restricted Data Token（RDT）。
- <https://developer-docs.amazon.com/sp-api/docs/grantless-operations> — 无需卖家授权的 grantless 操作与 LWA scope。

**调用方式 / 端点 / 限流 / 错误 / 沙箱**

- <https://developer-docs.amazon.com/sp-api/docs/connecting-to-the-selling-partner-api> — 调用 SP-API 的步骤（LWA access token、URI 构造、请求头）。
- <https://developer-docs.amazon.com/sp-api/docs/sp-api-endpoints> — 区域端点（NA / EU / FE）。
- <https://developer-docs.amazon.com/sp-api/docs/store-identifiers> — 各站点 `marketplaceId` 列表。
- <https://developer-docs.amazon.com/sp-api/docs/seller-central-urls>、<https://developer-docs.amazon.com/sp-api/docs/vendor-central-urls> — 各站点 Seller Central / Vendor Central URL（拼授权 URI 用）。
- <https://developer-docs.amazon.com/sp-api/docs/usage-plans-and-rate-limits> — 限流算法（token bucket）、usage plan、`x-amzn-RateLimit-Limit`。
- <https://developer-docs.amazon.com/sp-api/docs/strategies-to-optimize-rate-limits-for-your-application-workloads> — 限流优化、重试/退避建议。
- <https://developer-docs.amazon.com/sp-api/docs/optimize-calls-to-the-selling-partner-api> — 批量/批量下载/事件驱动等降调用策略。
- <https://developer-docs.amazon.com/sp-api/docs/response-format> — 响应头与错误响应结构。
- <https://developer-docs.amazon.com/sp-api/docs/resolve-common-http-and-authorization-error-codes> — 常见 HTTP（400/403/404/429）与授权错误码。
- <https://developer-docs.amazon.com/sp-api/docs/troubleshoot-sp-api-errors> — 排障步骤。
- <https://developer-docs.amazon.com/sp-api/docs/sp-api-sandbox> — 沙箱（static / dynamic / AI 沙箱、沙箱端点、支持矩阵）。
- <https://developer-docs.amazon.com/sp-api/docs/onboarding-step-4-register-your-first-sandbox-application>、<https://developer-docs.amazon.com/sp-api/docs/onboarding-step-5-make-your-first-call-to-the-sp-api-sandbox> — 注册沙箱应用并拿到沙箱凭据/首次调用。
- <https://developer-docs.amazon.com/sp-api/docs/onboarding-step-6-set-up-the-authorization-workflow>、<https://developer-docs.amazon.com/sp-api/docs/onboarding-step-7-register-your-first-production-application> — 授权流程搭建、生产应用注册（90 天保活规则）。

**各业务 API 指南与限流页**

- Listings Items API：<https://developer-docs.amazon.com/sp-api/docs/listings-items-api>、限流 <https://developer-docs.amazon.com/sp-api/docs/listings-items-api-rate-limits>、工作流指南 <https://developer-docs.amazon.com/sp-api/docs/building-listings-management-workflows-guide>、生命周期指南 <https://developer-docs.amazon.com/sp-api/docs/manage-product-listings-guide>、创建/局部更新/删除/合并/改价 <https://developer-docs.amazon.com/sp-api/docs/create-a-listing>、<https://developer-docs.amazon.com/sp-api/docs/partially-update-a-listing>、<https://developer-docs.amazon.com/sp-api/docs/delete-a-listing>、<https://developer-docs.amazon.com/sp-api/docs/merge-a-listing>、<https://developer-docs.amazon.com/sp-api/docs/manage-purchasable-offer>、<https://developer-docs.amazon.com/sp-api/docs/update-price-for-multiple-amazon-stores>。
- Feeds API：<https://developer-docs.amazon.com/sp-api/docs/feeds-api>、限流 <https://developer-docs.amazon.com/sp-api/docs/feeds-api-rate-limits>、提交步骤 <https://developer-docs.amazon.com/sp-api/docs/submit-a-feed>、Listings feed 类型 <https://developer-docs.amazon.com/sp-api/docs/listings-feed-type-values>、全部 feed 类型 <https://developer-docs.amazon.com/sp-api/docs/feed-type-values>。
- Orders API：<https://developer-docs.amazon.com/sp-api/docs/orders-api>、迁移指南 <https://developer-docs.amazon.com/sp-api/docs/orders-api-migration-guide>、限流 <https://developer-docs.amazon.com/sp-api/docs/orders-api-rate-limits>、订单 PII <https://developer-docs.amazon.com/sp-api/docs/access-orders-pii>。
- FBA Inventory API：<https://developer-docs.amazon.com/sp-api/docs/fba-inventory-api>；Finances API：<https://developer-docs.amazon.com/sp-api/docs/finances-api>；Sellers API：<https://developer-docs.amazon.com/sp-api/docs/sellers-api>；Product Type Definitions：<https://developer-docs.amazon.com/sp-api/docs/product-type-definitions-api>、限流 <https://developer-docs.amazon.com/sp-api/docs/product-type-definitions-api-rate-limits>；Catalog Items 限流 <https://developer-docs.amazon.com/sp-api/docs/catalog-items-api-rate-limits>；Listings Restrictions 限流 <https://developer-docs.amazon.com/sp-api/docs/listings-restrictions-api-rate-limits>；Reports API：<https://developer-docs.amazon.com/sp-api/docs/reports-api>。

**弃用 / 变更公告**

- <https://developer-docs.amazon.com/sp-api/docs/sp-api-deprecations> — 弃用时间表（Orders v0、Finances v0、Catalog v0、旧 Feed 类型等）。
- <https://developer-docs.amazon.com/sp-api/changelog/sp-api-will-no-longer-require-aws-iam-or-aws-signature-version-4> — 官方公告：2023-10-02 起 SP-API 不再要求 AWS IAM / SigV4。
- <https://developer-docs.amazon.com/sp-api/changelog/deprecation-of-feeds-api-support-for-xml-and-flat-file-listings-feeds> — 旧 XML / Flat File 刊登类 feed 弃用公告。

**官方 GitHub**

- <https://github.com/amzn/selling-partner-api-models> — 官方 Swagger/OpenAPI 模型（`models/`）、Schema（`schemas/`）、鉴权客户端库（`clients/`）。默认分支 `main`。
- <https://github.com/amzn/selling-partner-api-models/tree/main/models> — 各 API 模型 JSON（如 `listings-items-api-model/listingsItems_2021-08-01.json`、`orders-api-model/orders_2026-01-01.json`、`feeds-api-model/feeds_2021-06-30.json`）。
- <https://raw.githubusercontent.com/amzn/selling-partner-api-models/main/schemas/feeds/listings-feed-schema-v2.json> — `JSON_LISTINGS_FEED` 的 JSON Schema（v2）。
- <https://github.com/amzn/selling-partner-api-docs> — 旧文档仓库，**已归档（archived，最后推送 2024-05-21）**，仅作历史参考；现行文档以文档站为准。

**Amazon Ads API（与 SP-API 是两套 API，仅作核实用）**

- <https://advertising.amazon.com/API/docs/en-us/guides/onboarding/overview> — Ads API 入门（申请审批 + LWA client）。
- <https://advertising.amazon.com/API/docs/en-us/guides/get-started/create-authorization-grant> — Ads API 授权 URL / scope / 同意流程。
- <https://advertising.amazon.com/API/docs/en-us/guides/get-started/retrieve-access-token> — Ads API token 端点与参数。
- <https://advertising.amazon.com/API/docs/en-us/guides/account-management/authorization/overview> — Ads API 授权总览与请求头。
- <https://advertising.amazon.com/API/docs/en-us/guides/account-management/authorization/access-tokens>、<https://advertising.amazon.com/API/docs/en-us/guides/account-management/authorization/refresh-tokens> — Ads API access/refresh token 有效期。
- <https://d3a0d0y2hgofx6.cloudfront.net/llms.txt> — Ads 文档站官方 llms.txt（含区域端点 `advertising-api.amazon.com` / `-eu` / `-fe`；文档正文实际从该 CDN 的 `en-us/<path>.md` 抓取）。

---

### 1.2 OAuth 授权流程

#### 1.2.1 先厘清两件事：LWA 与 SigV4

- **LWA（Login with Amazon）** 是 Amazon 的 OAuth 2.0 实现，SP-API 的「卖家授权 + 运行时取 access token」都走 LWA（[Authorize Public Applications](https://developer-docs.amazon.com/sp-api/docs/authorize-public-applications)）。
- **AWS SigV4 签名已被废除**：官方公告，**2023-10-02 起** SP-API 不再要求 AWS IAM 或 AWS Signature Version 4，开发者无需注册 IAM 资源、无需签名；仍要求每个请求带 LWA access token。若请求里仍带 SigV4 签名，Amazon 会忽略签名并按 LWA 授权处理（[官方 changelog](https://developer-docs.amazon.com/sp-api/changelog/sp-api-will-no-longer-require-aws-iam-or-aws-signature-version-4)）。
- 现行调用方式：请求头 `x-amz-access-token`（LWA access token；受限操作用 RDT 代替）、`x-amz-date`、`host`、`user-agent`（必填，≤500 字符，格式 `AppId/AppVersion (Language=...)`）（[Connect to the SP-API](https://developer-docs.amazon.com/sp-api/docs/connecting-to-the-selling-partner-api)）。

#### 1.2.2 两类应用与授权方式（卖家侧）

| 应用类型 | 授权方式 | 谁授权 | 开发者是否要实现授权流 | 说明 |
|---|---|---|---|---|
| 公有应用（Public，服务多个卖家，需上架 Selling Partner Appstore） | OAuth 2.0 via LWA | 卖家 | 是（要实现 OAuth 登录 URI、redirect URI、授权流与再授权流） | 起点二选一：卖家从你的网站点 Authorize（Website Authorization Workflow），或从 Appstore 点 Authorize Now（Appstore Workflow，不适用于 vendor） |
| 私有应用（Private，仅本组织使用） | Self-authorization（自助授权） | 你自己 | 否（在 Solution Provider Portal / Seller Central / Vendor Central 里点 Authorize app） | 在草稿（Draft）状态即可授权；生成 refresh token 需该 Seller Central 账号的 Primary User |

来源：[Authorizing Applications](https://developer-docs.amazon.com/sp-api/docs/authorizing-selling-partner-api-applications)、[Authorize Public Applications](https://developer-docs.amazon.com/sp-api/docs/authorize-public-applications)、[Authorize Private Applications](https://developer-docs.amazon.com/sp-api/docs/self-authorization)。

#### 1.2.3 公有应用 OAuth 授权 URL（同意页）与 URI

- **授权 URI（同意页）**：`{Seller Central URL 或 Vendor Central URL}/apps/authorize/consent?application_id={application_id}&state={state}`。
  - 区域示例：`https://sellercentral.amazon.com/apps/authorize/consent?application_id=...&state=...`；EU 用 `https://sellercentral-europe.amazon.com` 等（按站点取 [Seller Central URLs](https://developer-docs.amazon.com/sp-api/docs/seller-central-urls) 中的域名）。
  - 测试 `Draft` 状态应用时加 `version=beta`；正式发布后去掉该参数。
  - 必须为每次授权生成唯一 `state` 防 CSRF，并建议设置响应头 `Referrer-Policy: no-referrer`。
  - 来源：[Website Authorization Workflow](https://developer-docs.amazon.com/sp-api/docs/website-authorization-workflow)。
- **Log-in URI（你自己的站点）**：Amazon 带 `amazon_callback_uri`、`amazon_state`、`selling_partner_id`（以及可选的 `version=beta`）跳到该 URI，用于把授权绑定到你系统里的卖家账号（[Website Authorization Workflow](https://developer-docs.amazon.com/sp-api/docs/website-authorization-workflow)）。
- **Redirect URI（你自己的站点）**：卖家同意后 Amazon 带 `state`、`selling_partner_id`、`spapi_oauth_code` 跳回；`spapi_oauth_code` 即 LWA authorization code（[Website Authorization Workflow](https://developer-docs.amazon.com/sp-api/docs/website-authorization-workflow)）。
- **Amazon callback URI**（仅 Appstore 流程）：你从 `amazon_callback_uri` 参数拿到后，把卖家重定向过去，并带 `redirect_uri`、`amazon_state`、`state`（可选 `version=beta`）（[Authorize Public Applications](https://developer-docs.amazon.com/sp-api/docs/authorize-public-applications)、[Website Authorization Workflow](https://developer-docs.amazon.com/sp-api/docs/website-authorization-workflow)）。
- **时效**：authorization code（`spapi_oauth_code`）**5 分钟**内过期；整个授权流程超过 **10 分钟**可能失败需重来（[Website Authorization Workflow](https://developer-docs.amazon.com/sp-api/docs/website-authorization-workflow)）。

#### 1.2.4 Token 交换与刷新（LWA）

- **Token 端点**：`POST https://api.amazon.com/auth/o2/token`，`Content-Type: application/x-www-form-urlencoded;charset=UTF-8`（[Connect to the SP-API](https://developer-docs.amazon.com/sp-api/docs/connecting-to-the-selling-partner-api)、[Website Authorization Workflow](https://developer-docs.amazon.com/sp-api/docs/website-authorization-workflow)）。
- **授权码换 token（首次授权）**：参数 `grant_type=authorization_code`、`code`（即 `spapi_oauth_code`）、`redirect_uri`（须与注册的一致）、`client_id`、`client_secret`。
  返回 JSON：`access_token`、`token_type`（`bearer`）、`expires_in`（**通常 3600**）、`refresh_token`（长期有效，安全存储）（[Website Authorization Workflow](https://developer-docs.amazon.com/sp-api/docs/website-authorization-workflow)）。
- **运行时用 refresh token 换 access token**：参数 `grant_type=refresh_token`、`refresh_token`、`client_id`、`client_secret`。返回 `access_token`、`token_type`、`expires_in`（通常 3600）（[Website Authorization Workflow](https://developer-docs.amazon.com/sp-api/docs/website-authorization-workflow)、[Connect to the SP-API](https://developer-docs.amazon.com/sp-api/docs/connecting-to-the-selling-partner-api)）。
- **Grantless 操作**（不需要卖家授权，仅卖家应用）：`grant_type=client_credentials` + `scope` + `client_id` + `client_secret`，**不要**传 `refresh_token`。当前文档列出的 scope：`sellingpartnerapi::notifications`（Notifications API）、`sellingpartnerapi::client_credential:rotation`（Application Management API）、`sellingpartnerapi::shipments:track`（Tracking API）。不要与 `refresh_token` 同时传（[Connect to the SP-API](https://developer-docs.amazon.com/sp-api/docs/connecting-to-the-selling-partner-api)、[Grantless Operations](https://developer-docs.amazon.com/sp-api/docs/grantless-operations)）。
- **运行时使用**：access token 放进请求头 `x-amz-access-token`；受限操作（restricted operations，返回 PII）改用 RDT（Restricted Data Token）放在同一请求头（[Connect to the SP-API](https://developer-docs.amazon.com/sp-api/docs/connecting-to-the-selling-partner-api)）。

#### 1.2.5 有效期 / 生命周期汇总

| 凭据 | 有效期 / 规则 | 来源 |
|---|---|---|
| LWA authorization code（`spapi_oauth_code`） | 5 分钟内必须换 token；整流程 >10 分钟可能失败 | [Website Authorization Workflow](https://developer-docs.amazon.com/sp-api/docs/website-authorization-workflow) |
| LWA access token | 约 1 小时（`expires_in` 通常 3600） | [Connect to the SP-API](https://developer-docs.amazon.com/sp-api/docs/connecting-to-the-selling-partner-api)、[Authorize Public Applications](https://developer-docs.amazon.com/sp-api/docs/authorize-public-applications) |
| LWA refresh token | 长期有效；**卖家须每 365 天再授权**（重新生成 refresh token），Amazon 在到期前 30 天发提醒邮件 | [Authorize Public Applications](https://developer-docs.amazon.com/sp-api/docs/authorize-public-applications)、[Reauthorize Applications](https://developer-docs.amazon.com/sp-api/docs/reauthorize-applications) |
| LWA client secret | 所有应用须**每 180 天轮换**；生成新 secret 后旧 secret 7 天后失效；轮换后无需重新生成 refresh token | [Rotate your Application's LWA Credentials](https://developer-docs.amazon.com/sp-api/docs/rotating-your-apps-lwa-credentials)、[LWA Credentials FAQ](https://developer-docs.amazon.com/sp-api/docs/lwa-credentials-faq) |
| 角色/授权变更生效 | 新增/变更角色或卖家（重新）授权后，**最长 60 分钟**生效；期间新授权 API 可能返回 403，等 60 分钟再重试 | [Authorizing Applications](https://developer-docs.amazon.com/sp-api/docs/authorizing-selling-partner-api-applications)、[Resolve Common HTTP and Authorization Error Codes](https://developer-docs.amazon.com/sp-api/docs/resolve-common-http-and-authorization-error-codes) |
| RDT（Restricted Data Token） | 由 Tokens API `createRestrictedDataToken` 申请（带 LWA access token），放在 `x-amz-access-token` 头调用受限操作；**最大有效期正文未核实**（模型示例里 `expiresIn: 3600`） | [Authorization with the Restricted Data Token](https://developer-docs.amazon.com/sp-api/docs/authorization-with-the-restricted-data-token)、[createRestrictedDataToken](https://developer-docs.amazon.com/sp-api/reference/createrestricteddatatoken) |

#### 1.2.6 私有应用自助授权（Self-authorization）要点

- 入口：Solution Provider Portal / Seller Central（Apps and Services → Develop Apps）/ Vendor Central（Integration → API Integration）；在应用页点 **Authorize app**，每授权一个账号生成一个 refresh token；**生成新 refresh token 不会使旧 refresh token 失效**（[Authorize Private Applications](https://developer-docs.amazon.com/sp-api/docs/self-authorization)）。
- Seller Central 账号自助授权必须是该账号的 Primary User（[Authorize Private Applications](https://developer-docs.amazon.com/sp-api/docs/self-authorization)）。
- 新增角色后需要重新 self-authorize（[Authorizing Applications](https://developer-docs.amazon.com/sp-api/docs/authorizing-selling-partner-api-applications)）。

#### 1.2.7 权限 / 角色（Role）申请、应用审核与授权数量上限

- **角色是 SP-API 的权限模型**：调用某操作若缺角色会返回 403。角色需先在 **developer profile** 中申请、由 Amazon 审核批准（受限角色需补充数据用途与安全控制说明）；再在应用注册时勾选；新增角色后要重新授权拿新 refresh token（[Selling Partner API Roles](https://developer-docs.amazon.com/sp-api/docs/roles-in-the-selling-partner-api)、[Authorize Public Applications](https://developer-docs.amazon.com/sp-api/docs/authorize-public-applications)）。
- 文档列出的角色：Account Information Service Provider、Amazon Fulfillment、Amazon Warehousing and Distribution、Brand Analytics、Buyer Communication、Buyer Solicitation、Direct-to-Consumer Shipping (Restricted)、Finance and Accounting、Inventory and Order Tracking、Notifications in Seller Central、Payment Initiation Service Provider、Pricing、Product Listing、Professional Services (Restricted)、Selling Partner Insights、Selling Partner Support (Restricted)、Shop Direct、Tax Invoicing (Restricted)、Tax Remittance (Restricted)（[Selling Partner API Roles](https://developer-docs.amazon.com/sp-api/docs/roles-in-the-selling-partner-api)）。
- 操作 → 角色映射（至少满足其一即可）：例如
  - Listings Items v2021-08-01 的 put/patch/delete/get/searchListingsItem：**Inventory and Order Tracking** 或 **Product Listing**；
  - Product Type Definitions 的 get/searchDefinitionsProductTypes：**Inventory and Order Tracking** 或 **Product Listing**；
  - Feeds v2021-06-30 的 createFeed 等：多角色任一（含 Amazon Fulfillment、Inventory and Order Tracking、Pricing、Product Listing、Tax Invoicing (Restricted) 等）；
  - Orders v2026-01-01 的 searchOrders / getOrder：Amazon Fulfillment、Buyer Communication、Buyer Solicitation、Direct to Consumer Shipping (Restricted)、Finance and Accounting、Inventory and Order Tracking（任一）；
  - FBA Inventory getInventorySummaries：Amazon Fulfillment 或 Product Listing；
  - Finances v2024-06-19 的 listTransactions / listBalances / listSummary：Finance and Accounting；
  - Sellers getAccount：Account Information Service Provider 或 Finance and Accounting；getMarketplaceParticipations：Product Listing、Selling Partner Insights 等（含 FE only 角色变体）；
  - Catalog Items v2022-04-01 getCatalogItem/searchCatalogItems：Product Listing；Product Pricing v0：Pricing 或 Product Listing。
  完整表见 [Role Mappings for SP-API Operations](https://developer-docs.amazon.com/sp-api/docs/role-mappings)。
- **应用审核**：公有开发者需在 Selling Partner Appstore 上架应用、需完整安全审核；私有开发者应用不上架、审核流程简化（[Step 1: Prepare for Registration](https://developer-docs.amazon.com/sp-api/docs/onboarding-step-1-prepare-for-registration)、[Register as a Public SP-API Developer](https://developer-docs.amazon.com/sp-api/docs/register-as-a-public-developer)）。
- **授权数量上限（多租户要特别注意）**（[Authorization Limits](https://developer-docs.amazon.com/sp-api/docs/application-authorization-limits)）：

| 应用类型 | 自助授权上限 | OAuth 授权上限 |
|---|---|---|
| Private | 10 | 不可用 |
| Public（未上架 Appstore） | 10 | **Seller: 25**；Vendor: 不限 |
| Public（已上架 Appstore） | 10 | 不限 |

- **再授权**：公有应用卖家须每 365 天在 Seller Central → Manage Your Apps → Re-Authorize 重新授权，或在新增角色后重新授权（[Reauthorize Applications](https://developer-docs.amazon.com/sp-api/docs/reauthorize-applications)）。
- **RDT（受限操作）**：Orders v0、Reports `getReportDocument` 等受限操作需要 RDT；**Orders API v2026-01-01 的 PII 不再需要 RDT**，只需具备相应角色（Direct-to-Consumer Shipping (Restricted) 等）（[Tokens API](https://developer-docs.amazon.com/sp-api/docs/tokens-api)、[Access Orders PII](https://developer-docs.amazon.com/sp-api/docs/access-orders-pii)、[Orders API Migration Guide](https://developer-docs.amazon.com/sp-api/docs/orders-api-migration-guide)）。

#### 1.2.8 与 Amazon Ads API 的关系（核实结论：不是同一套授权）

- 核实结论：**Amazon Ads API 与 SP-API 都使用 LWA（Login with Amazon / OAuth 2.0）与 Amazon 账号体系，但授权不是同一套**：
  - Ads API 需单独申请访问并获批（最多约 1 个工作日），再创建独立的 LWA client 并把 Ads API 访问权限分配给该 LWA client（[Ads Onboarding](https://advertising.amazon.com/API/docs/en-us/guides/onboarding/overview)）；
  - Ads API 授权 URL 是 LWA 标准授权端点 `https://www.amazon.com/ap/oa?client_id=...&scope=advertising::campaign_management&response_type=code&redirect_uri=...`（EU 用 `https://eu.account.amazon.com/ap/oa`，FE 用 `https://apac.account.amazon.com/ap/oa`）；scope 为 `advertising::campaign_management`（Data Provider API 为 `advertising::audiences`）（[Ads: Create an authorization grant](https://advertising.amazon.com/API/docs/en-us/guides/get-started/create-authorization-grant)）；
  - Ads API 的 token 端点是**分区域**的：NA `https://api.amazon.com/auth/o2/token`、EU `https://api.amazon.co.uk/auth/o2/token`、FE `https://api.amazon.co.jp/auth/o2/token`（[Ads: Generate access and refresh tokens](https://advertising.amazon.com/API/docs/en-us/guides/get-started/retrieve-access-token)）；
  - Ads API 请求头是 `Amazon-Advertising-API-ClientId`、`Authorization: Bearer <access_token>`、`Amazon-Advertising-API-Scope: <profileId>`（大多数资源必需）（[Ads Authorization overview](https://advertising.amazon.com/API/docs/en-us/guides/account-management/authorization/overview)）；
  - Ads API access token 有效 **60 分钟**；2026-07-30 起签发的 advertising scope refresh token 为 **365 天**（此前签发的无固定过期）（[Ads Access tokens](https://advertising.amazon.com/API/docs/en-us/guides/account-management/authorization/access-tokens)、[Ads Refresh tokens](https://advertising.amazon.com/API/docs/en-us/guides/account-management/authorization/refresh-tokens)）；
  - Ads API 区域端点：`https://advertising-api.amazon.com`（NA）、`https://advertising-api-eu.amazon.com`（EU）、`https://advertising-api-fe.amazon.com`（FE）（[Ads docs llms.txt](https://d3a0d0y2hgofx6.cloudfront.net/llms.txt)）。
- 因此：**SP-API 的 refresh token / 角色 / 授权流程不能直接用于 Ads API**；Ads 需要独立申请与独立授权（详见 1.6 中关于「能否复用同一份卖家同意」的未核实项）。

---

### 1.3 关键 endpoint 清单（只写能核实的）

**通用规则**

- 端点按销售区域选择（路径相对于区域端点）：NA `https://sellingpartnerapi-na.amazon.com`（us-east-1）；EU `https://sellingpartnerapi-eu.amazon.com`（eu-west-1）；FE `https://sellingpartnerapi-fe.amazon.com`（us-west-2）（[SP-API Endpoints](https://developer-docs.amazon.com/sp-api/docs/sp-api-endpoints)）。
- 每个请求带 `x-amz-access-token`（LWA access token 或 RDT）、`x-amz-date`、`host`、`user-agent`（[Connect to the SP-API](https://developer-docs.amazon.com/sp-api/docs/connecting-to-the-selling-partner-api)）。
- `marketplaceId` 示例：US `ATVPDKIKX0DER`、CA `A2EUQ1WTGCTBG2`、MX `A1AM78C64UM0Y8`、BR `A2Q3Y263D00KWC`、DE `A1PA6795UKMFR9`、UK `A1F83G8C2ARO7P`、JP `A1VC38T7YXB528` 等，完整表见 [Store Identifiers](https://developer-docs.amazon.com/sp-api/docs/store-identifiers)。

> **重要弃用提醒（M1 选型直接相关）**：
> - **Orders API v0 已弃用**（弃用日 2026-01-28，**移除日 2027-03-27**：`getOrders`、`getOrder`、`getOrderBuyerInfo`、`getOrderAddress`、`getOrderItems`、`getOrderItemsBuyerInfo`）→ 新接入直接用 **Orders API v2026-01-01**（仅 Sellers；Sandbox: Static）（[SP-API Deprecation Schedule](https://developer-docs.amazon.com/sp-api/docs/sp-api-deprecations)、[Orders API](https://developer-docs.amazon.com/sp-api/docs/orders-api)、[Orders API Migration Guide](https://developer-docs.amazon.com/sp-api/docs/orders-api-migration-guide)）。
> - **Finances v0 的 `listFinancialEvents` / `listFinancialEventsByGroupId` / `listFinancialEventsByOrderId` 已弃用**（弃用 2025-07-21，**移除 2027-08-27**）→ 新接入用 **Finances v2024-06-19**（`listTransactions` / `listBalances` / `listSummary`）（[SP-API Deprecation Schedule](https://developer-docs.amazon.com/sp-api/docs/sp-api-deprecations)、[Finances API](https://developer-docs.amazon.com/sp-api/docs/finances-api)）。
> - **Feeds API 的旧 XML / Flat File 刊登类 feed 已弃用并停止支持**（`POST_PRODUCT_DATA`、`POST_INVENTORY_AVAILABILITY_DATA`、`POST_FLAT_FILE_LISTINGS_DATA` 等）→ 新接入用 **`JSON_LISTINGS_FEED`** 或 **Listings Items API v2021-08-01**（[弃用公告](https://developer-docs.amazon.com/sp-api/changelog/deprecation-of-feeds-api-support-for-xml-and-flat-file-listings-feeds)、[Listings Feed Type Values](https://developer-docs.amazon.com/sp-api/docs/listings-feed-type-values)）。
> - Catalog Items v0 的 `listCatalogItems` / `getCatalogItem` 已于 2025-04-24 移除、`listCatalogCategories` 于 2026-08-26 移除 → 用 Catalog Items v2022-04-01（[SP-API Deprecation Schedule](https://developer-docs.amazon.com/sp-api/docs/sp-api-deprecations)）。

| 能力 | API 名称（版本） | HTTP 方法 + 路径 | 说明 | 来源 URL |
|---|---|---|---|---|
| 店铺/账号身份 | Sellers API v1 `getMarketplaceParticipations` | `GET /sellers/v1/marketplaceParticipations` | 返回卖家可刊登的 marketplace、参与信息与店铺名（`storeName`）；角色：Product Listing、Selling Partner Insights 等；限速 0.016 rps / burst 15 | [ref](https://developer-docs.amazon.com/sp-api/reference/getmarketplaceparticipations) |
| 店铺/账号身份 | Sellers API v1 `getAccount` | `GET /sellers/v1/account` | 返回卖家账户与 marketplace 信息（`businessType`、`sellingPlan`、`marketplaceParticipationList`）；角色：Account Information Service Provider 或 Finance and Accounting；限速 0.016 / 15 | [ref](https://developer-docs.amazon.com/sp-api/reference/getaccount)、[Sellers API](https://developer-docs.amazon.com/sp-api/docs/sellers-api) |
| 店铺/账号身份 | OAuth 回调参数 `selling_partner_id` | （非 endpoint）授权 redirect URI 返回 `selling_partner_id`、`spapi_oauth_code`、`state` | `selling_partner_id` 即后续 Listings API 路径中的 `sellerId`（文档对 `sellerId` 的描述："A selling partner identifier, such as a merchant account or vendor code"） | [Website Authorization Workflow](https://developer-docs.amazon.com/sp-api/docs/website-authorization-workflow)、[putListingsItem](https://developer-docs.amazon.com/sp-api/reference/putlistingsitem) |
| 刊登（单条） | Listings Items v2021-08-01 `putListingsItem` | `PUT /listings/2021-08-01/items/{sellerId}/{sku}` | 创建或**全量更新** listing（替换现有内容，未提交的属性可能被丢弃）；query：`marketplaceIds`(必填)、`includedData`、`mode=VALIDATION_PREVIEW`、`issueLocale`；body：`productType`、`requirements`（`LISTING` / `LISTING_PRODUCT_ONLY` / `LISTING_OFFER_ONLY`）、`attributes` | [ref](https://developer-docs.amazon.com/sp-api/reference/putlistingsitem)、[Create or fully update a listing](https://developer-docs.amazon.com/sp-api/docs/create-a-listing) |
| 刊登（单条） | Listings Items v2021-08-01 `patchListingsItem` | `PATCH /listings/2021-08-01/items/{sellerId}/{sku}` | JSON Patch（RFC 6902）局部更新，仅支持顶层属性；`op: merge` 可用于 `fulfillment_availability` 的 `quantity` 合并更新；query 同上 | [ref](https://developer-docs.amazon.com/sp-api/reference/patchlistingsitem)、[Partially update a listing](https://developer-docs.amazon.com/sp-api/docs/partially-update-a-listing)、[Merge a listing](https://developer-docs.amazon.com/sp-api/docs/merge-a-listing) |
| 刊登（单条） | Listings Items v2021-08-01 `deleteListingsItem` | `DELETE /listings/2021-08-01/items/{sellerId}/{sku}` | 删除 listing；query：`marketplaceIds`、`issueLocale` | [ref](https://developer-docs.amazon.com/sp-api/reference/deletelistingsitem)、[Delete a listing](https://developer-docs.amazon.com/sp-api/docs/delete-a-listing) |
| 刊登（单条） | Listings Items v2021-08-01 `getListingsItem` | `GET /listings/2021-08-01/items/{sellerId}/{sku}` | 查询单条 listing；`includedData` 可选 `summaries, attributes, issues, offers, fulfillmentAvailability, procurement, relationships, productTypes`；`marketplaceIds` 单次最多 12 个站点（仅卖家） | [ref](https://developer-docs.amazon.com/sp-api/reference/getlistingsitem)、[Retrieve details about a listing](https://developer-docs.amazon.com/sp-api/docs/retrieve-details-about-a-listing) |
| 刊登（单条） | Listings Items v2021-08-01 `searchListingsItems` | `GET /listings/2021-08-01/items/{sellerId}` | 按 SKU/ASIN/EAN/UPC 等搜索 listing；支持 `identifiers`、`identifiersType`、`withStatus`、`sortBy`、`pageSize`、`pageToken` 等 | [ref](https://developer-docs.amazon.com/sp-api/reference/searchlistingsitems) |
| 刊登（辅助） | Listings Restrictions v2021-08-01 `getListingsRestrictions` | `GET /listings/2021-08-01/restrictions` | 查询 listing 限制；每个 `marketplaceIds` 计入一次请求 | [ref](https://developer-docs.amazon.com/sp-api/reference/getlistingsrestrictions) |
| 刊登（辅助） | Product Type Definitions v2020-09-01 `getDefinitionsProductType` | `GET /definitions/2020-09-01/productTypes/{productType}` | 获取该 productType 的 JSON Schema（刊登属性要求）；query：`productType`*、`sellerId`、`marketplaceIds`*、`productTypeVersion`、`requirements`、`requirementsEnforced`、`locale`、`parentageLevel` | [ref](https://developer-docs.amazon.com/sp-api/reference/getdefinitionsproducttype) |
| 刊登（辅助） | Product Type Definitions v2020-09-01 `searchDefinitionsProductTypes` | `GET /definitions/2020-09-01/productTypes` | 搜索可用的 product type | [ref](https://developer-docs.amazon.com/sp-api/reference/searchdefinitionsproducttypes) |
| 刊登（辅助） | Catalog Items v2022-04-01 `getCatalogItem` / `searchCatalogItems` | `GET /catalog/2022-04-01/items/{asin}`；`GET /catalog/2022-04-01/items` | 查询/搜索 Amazon 目录（ASIN、分类等）；角色 Product Listing | [ref getCatalogItem](https://developer-docs.amazon.com/sp-api/reference/getcatalogitem)、[ref searchCatalogItems](https://developer-docs.amazon.com/sp-api/reference/searchcatalogitems) |
| 刊登（批量 Feeds） | Feeds v2021-06-30 `createFeedDocument` | `POST /feeds/2021-06-30/documents` | 创建 feed 文档，返回 `feedDocumentId` 与**预签名上传 URL**（URL 5 分钟过期）；body：`contentType` | [ref](https://developer-docs.amazon.com/sp-api/reference/createfeeddocument) |
| 刊登（批量 Feeds） | Feeds v2021-06-30 `createFeed` | `POST /feeds/2021-06-30/feeds` | 提交 feed；body：`inputFeedDocumentId`*、`feedType`*、`marketplaceIds`*（1–25 个）、`feedOptions`；上传用 `PUT` 到预签名 URL（Content-Type 须与 createFeedDocument 一致）；`feedDocumentId` 2 天后过期 | [ref](https://developer-docs.amazon.com/sp-api/reference/createfeed)、[Submit a feed](https://developer-docs.amazon.com/sp-api/docs/submit-a-feed) |
| 刊登（批量 Feeds） | Feeds v2021-06-30 `getFeed` / `getFeeds` | `GET /feeds/2021-06-30/feeds/{feedId}`；`GET /feeds/2021-06-30/feeds` | 查询 feed 处理状态与结果文档 id | [ref getFeed](https://developer-docs.amazon.com/sp-api/reference/getfeed)、[ref getFeeds](https://developer-docs.amazon.com/sp-api/reference/getfeeds) |
| 刊登（批量 Feeds） | Feeds v2021-06-30 `getFeedDocument` | `GET /feeds/2021-06-30/documents/{feedDocumentId}` | 获取结果文档下载信息 | [ref](https://developer-docs.amazon.com/sp-api/reference/getfeeddocument) |
| 刊登（批量 Feeds） | Feeds v2021-06-30 `cancelFeed` | `DELETE /feeds/2021-06-30/feeds/{feedId}` | 仅 `processingStatus=IN_QUEUE` 的 feed 可取消 | [ref](https://developer-docs.amazon.com/sp-api/reference/cancelfeed) |
| 刊登（批量 Feeds） | `feedType = JSON_LISTINGS_FEED` | 通过 Feeds API 提交（同上 `createFeedDocument` → `createFeed`） | 批量刊登的 JSON feed，与 Listings Items API 同构；`operationType`：`UPDATE` / `PARTIAL_UPDATE` / `PATCH` / `DELETE`；`messages` 最多 25,000 条；角色 Product Listing；Sellers 与 Vendors 可用 | [Listings Feed Type Values](https://developer-docs.amazon.com/sp-api/docs/listings-feed-type-values)、[JSON Schema v2](https://raw.githubusercontent.com/amzn/selling-partner-api-models/main/schemas/feeds/listings-feed-schema-v2.json)、[Building Listings Management Workflows Guide](https://developer-docs.amazon.com/sp-api/docs/building-listings-management-workflows-guide) |
| 订单拉取 | Orders API v2026-01-01 `searchOrders` | `GET /orders/2026-01-01/orders` | 按创建/更新时间与过滤条件查订单；query：`createdAfter`、`createdBefore`、`lastUpdatedAfter`、`lastUpdatedBefore`、`fulfillmentStatuses`、`marketplaceIds`（≤50）、`fulfilledBy`、`maxResultsPerPage`、`paginationToken`、`includedData`（`BUYER, RECIPIENT, PROCEEDS, EXPENSE, PROMOTION, CANCELLATION, FULFILLMENT, PACKAGES, TAX, PAYMENT, FULFILLMENT_ORDERS`）；仅 Sellers；分页 token 24 小时有效；订单超过 2 年不返回（JP 预订除外） | [ref](https://developer-docs.amazon.com/sp-api/reference/searchorders)、[Orders API](https://developer-docs.amazon.com/sp-api/docs/orders-api)、[Migration Guide](https://developer-docs.amazon.com/sp-api/docs/orders-api-migration-guide) |
| 订单拉取 | Orders API v2026-01-01 `getOrder` | `GET /orders/2026-01-01/orders/{orderId}` | 查单笔订单（items 总是包含）；`includedData` 取 `BUYER`/`RECIPIENT` 等；PII 无需 RDT，需相应角色 | [ref](https://developer-docs.amazon.com/sp-api/reference/getorder-3)、[Access Orders PII](https://developer-docs.amazon.com/sp-api/docs/access-orders-pii) |
| 订单拉取 | Orders API v2026-01-01 `cancelOrder` | `PUT /orders/2026-01-01/orders/{orderId}/cancellation` | 取消订单（不支持部分取消）；限速 1 / burst 5 | [ref](https://developer-docs.amazon.com/sp-api/reference/cancelorder-1) |
| 订单拉取（旧，已弃用） | Orders API v0 `getOrders` / `getOrder` / `getOrderItems` | `GET /orders/v0/orders`；`GET /orders/v0/orders/{orderId}`；`GET /orders/v0/orders/{orderId}/orderItems` | 2027-03-27 移除，仅作存量兼容参考 | [ref getOrders](https://developer-docs.amazon.com/sp-api/reference/getorders)、[ref getOrder](https://developer-docs.amazon.com/sp-api/reference/getorder)、[ref getOrderItems](https://developer-docs.amazon.com/sp-api/reference/getorderitems) |
| 库存更新 | Listings Items v2021-08-01 `patchListingsItem`（属性 `fulfillment_availability`） | `PATCH /listings/2021-08-01/items/{sellerId}/{sku}` | 通过 JSON Patch 更新 `/attributes/fulfillment_availability`（如 `fulfillment_channel_code: "DEFAULT"`、`quantity`）；`merge` op 可只改 `quantity` 不动 `restock_date` 等 | [Merge a listing](https://developer-docs.amazon.com/sp-api/docs/merge-a-listing)、[Partially update a listing](https://developer-docs.amazon.com/sp-api/docs/partially-update-a-listing) |
| 库存更新 | Feeds `JSON_LISTINGS_FEED`（`fulfillment_availability`） | 同 Feeds 流程 | feed 消息里用 `PATCH` op 改 `/attributes/fulfillment_availability`（schema 示例：`fulfillment_channel_code: "DEFAULT"`, `quantity: 10`） | [JSON Schema v2](https://raw.githubusercontent.com/amzn/selling-partner-api-models/main/schemas/feeds/listings-feed-schema-v2.json)、[Listings Feed Type Values](https://developer-docs.amazon.com/sp-api/docs/listings-feed-type-values) |
| 库存查询 | FBA Inventory API v1 `getInventorySummaries` | `GET /fba/inventory/v1/summaries` | 只读查询 FBA 库存摘要（fulfillable/inbound/reserved/unfulfillable/researching 等）；query：`details`、`granularityType=Marketplace`*、`granularityId`*、`startDateTime`、`sellerSkus`、`sellerSku`、`nextToken`、`marketplaceIds`*；该 API 其余操作（createInventoryItem/deleteInventoryItem/addInventory）为沙箱库存专用 | [ref](https://developer-docs.amazon.com/sp-api/reference/getinventorysummaries)、[FBA Inventory API](https://developer-docs.amazon.com/sp-api/docs/fba-inventory-api) |
| 结算/财务 | Finances API v2024-06-19 `listTransactions` | `GET /finances/2024-06-19/transactions` | 按参数查交易（近 48 小时订单的财务事件可能未包含）；角色 Finance and Accounting | [ref](https://developer-docs.amazon.com/sp-api/reference/listtransactions) |
| 结算/财务 | Finances API v2024-06-19 `listBalances` | `GET /finances/2024-06-19/balances` | 查询指定日期或当前余额 | [ref](https://developer-docs.amazon.com/sp-api/reference/listbalances) |
| 结算/财务 | Finances API v2024-06-19 `listSummary` | `GET /finances/2024-06-19/summary` | 查询时间段/结算期的财务摘要 | [ref](https://developer-docs.amazon.com/sp-api/reference/listsummary) |
| 结算/财务（旧，已弃用） | Finances API v0 `listFinancialEventGroups` / `listFinancialEvents` / `listFinancialEventsByGroupId` / `listFinancialEventsByOrderId` | `GET /finances/v0/financialEventGroups`；`GET /finances/v0/financialEvents`；`GET /finances/v0/financialEventGroups/{eventGroupId}/financialEvents`；`GET /finances/v0/orders/{orderId}/financialEvents` | `listFinancialEvents*` 于 2027-08-27 移除 | [ref](https://developer-docs.amazon.com/sp-api/reference/listfinancialevents)、[Deprecations](https://developer-docs.amazon.com/sp-api/docs/sp-api-deprecations) |
| 报表（财务/库存等） | Reports API v2021-06-30 `createReport` / `getReport` / `getReportDocument` | `POST /reports/2021-06-30/reports`；`GET /reports/2021-06-30/reports/{reportId}`；`GET /reports/2021-06-30/documents/{reportDocumentId}` | 异步报表（部分受限报表 `getReportDocument` 需 RDT） | [ref createReport](https://developer-docs.amazon.com/sp-api/reference/createreport)、[ref getReport](https://developer-docs.amazon.com/sp-api/reference/getreport)、[ref getReportDocument](https://developer-docs.amazon.com/sp-api/reference/getreportdocument)、[Reports API](https://developer-docs.amazon.com/sp-api/docs/reports-api) |
| 令牌 | Tokens API v2021-03-01 `createRestrictedDataToken` | `POST /tokens/2021-03-01/restrictedDataToken` | 用 LWA access token 换 RDT；限速 1 / burst 10 | [ref](https://developer-docs.amazon.com/sp-api/reference/createrestricteddatatoken) |
| 价格（可选） | Product Pricing v0 `getPricing` / `getCompetitivePricing` / `getListingOffers` / `getItemOffers` | `GET /products/pricing/v0/price`；`GET /products/pricing/v0/competitivePrice`；`GET /products/pricing/v0/listings/{SellerSKU}/offers`；`GET /products/pricing/v0/items/{Asin}/offers` | 查询价格/最低报价；改价用 Listings Items `purchasable_offer`（PATCH） | [ref getPricing](https://developer-docs.amazon.com/sp-api/reference/getpricing)、[Manage purchasable offer](https://developer-docs.amazon.com/sp-api/docs/manage-purchasable-offer) |

**广告（Amazon Ads API，不属于 SP-API，独立授权与主机）**：见 1.2.8。已核实的 Ads API 入口：区域端点 `https://advertising-api.amazon.com` / `-eu` / `-fe`（[Ads llms.txt](https://d3a0d0y2hgofx6.cloudfront.net/llms.txt)）、授权 URL 与 token 端点见 1.2.8。**Ads API 的具体 campaign / reporting 业务 endpoint 本次未逐一核实**（见 1.6）。

---

### 1.4 限流 / 配额与错误响应、重试建议

#### 1.4.1 限流模型

- **Token bucket**：每个操作按 usage plan 给 bucket 设「速率（rate，rps）」与「容量（burst）」；每次请求消耗一个 token，bucket 空则被限流（返回错误）（[Usage Plans and Rate Limits](https://developer-docs.amazon.com/sp-api/docs/usage-plans-and-rate-limits)）。
- **限流维度**：`API operation` ×（`selling partner` + `application`）对；区域/站点也会形成独立 bucket（不同站点账号有不同 seller id）。Grantless 操作按其它维度。请求先撞到哪个阈值就按哪个限（[Usage Plans and Rate Limits](https://developer-docs.amazon.com/sp-api/docs/usage-plans-and-rate-limits)）。
- **usage plan 类型**：多数为标准（固定值，见 API Reference）；少数为**动态**（随卖家业务指标自动调整，rate 可升可降）（[Usage Plans and Rate Limits](https://developer-docs.amazon.com/sp-api/docs/usage-plans-and-rate-limits)）。
- **响应头 `x-amzn-RateLimit-Limit`**：当可用时返回该操作「per account-application pair」的限速；**不要依赖它一定存在**（best-effort）；只在 HTTP 20x、400、404 响应带，未授权/未认证请求不带；**不包含其它 usage plan 限速**（[Usage Plans and Rate Limits](https://developer-docs.amazon.com/sp-api/docs/usage-plans-and-rate-limits)）。应用不要硬编码计时器，应按事件驱动/读响应头（同上）。
- **多限速的 API**：如 Listings API 同时有「按卖家账号」与「按卖家账号+应用」两种限速，先撞到者生效（[Optimize Rate Limits for Application Workloads](https://developer-docs.amazon.com/sp-api/docs/strategies-to-optimize-rate-limits-for-your-application-workloads)）。

#### 1.4.2 错误响应结构与响应头

- 错误响应体（JSON）：

```json
{
  "errors": [
    { "message": "Access to requested resource is denied.", "code": "Unauthorized", "details": "Access token is missing in the request header." }
  ]
}
```

  字段：`code`（HTTP 状态码）、`message`（错误说明）、`details`（可选，补充信息/链接）（[Parse SP-API Responses](https://developer-docs.amazon.com/sp-api/docs/response-format)）。
- 响应头（节选）：`x-amzn-RequestId`（请求 ID，报障用）、`x-amzn-ErrorType`（4xx/5xx 时的错误类型，可选）、`x-amzn-RateLimit-Limit`、`x-amz-apigw-id`、`X-Amzn-Trace-Id`（可选）（[Parse SP-API Responses](https://developer-docs.amazon.com/sp-api/docs/response-format)）。
- 常见 HTTP 状态（[Resolve Common HTTP and Authorization Error Codes](https://developer-docs.amazon.com/sp-api/docs/resolve-common-http-and-authorization-error-codes)）：
  - **400**：参数缺失/格式错误、日期格式非 ISO 8601、GET 带 body、URL 编码错误、`nextToken` 被修改、标识符错误等；
  - **403**：缺角色/缺权限、token 过期或吊销（access token 1 小时、refresh token 365 天、client secret 180 天）、新增角色后 refresh token 未含新角色（需重新授权，等 ≤60 分钟）、卖家账号停用等；
  - **404**：资源标识符错误或不存在、对异步创建资源过早轮询等；
  - **429**：超过配额/突发速率；
  - 文档该页**未给出 401 与 5xx 的处理小节**（401 仅在 Ads 文档里出现）；5xx 重试策略见 1.6 未核实项。
- 排障建议：记录每次请求的 path、状态码、错误信息、seller id、marketplace id；查 API Health Dashboard；字段名/枚举大小写敏感；遇到 `null` 枚举值可能是模型版本过旧需更新 Swagger 模型（[Troubleshoot SP-API Errors](https://developer-docs.amazon.com/sp-api/docs/troubleshoot-sp-api-errors)）。

#### 1.4.3 429 与重试建议

- 429 是**可重试**状态码；反复被限流需要 back-off 策略，可参考 `x-amzn-RateLimit-Limit` 判断实际限额（[Usage Plans and Rate Limits FAQ](https://developer-docs.amazon.com/sp-api/docs/usage-plans-and-rate-limits)）。
- 官方建议：**自动重试 + 指数退避 + 抖动（jitter）**，并设**最大延迟**与**最大重试次数**（按操作调整）；用队列错峰；优先用批量 API（Feeds/Reports）、推送通知（Notifications API）减少调用（[Optimize Rate Limits for Application Workloads](https://developer-docs.amazon.com/sp-api/docs/strategies-to-optimize-rate-limits-for-your-application-workloads)、[Optimize Calls to the SP-API](https://developer-docs.amazon.com/sp-api/docs/optimize-calls-to-the-selling-partner-api)）。
- 官方未给出具体的初始延迟/倍数/次数数值（见 1.6）。
- 沙箱可用来测试 429 处理，但**无法测限速本身**（沙箱所有操作共享同一速率）（[Usage Plans and Rate Limits FAQ](https://developer-docs.amazon.com/sp-api/docs/usage-plans-and-rate-limits)）。

#### 1.4.4 已核实的默认限速（rate / burst）

> 说明：下表以**专门限流文档**（Listings / Feeds / Orders / Product Type Definitions / Catalog / Listings Restrictions）为主；没有专门限流页的操作取 **API Reference 页的 Usage Plan**。两者对个别操作不一致（见 1.6 第 1 条），运行期以 `x-amzn-RateLimit-Limit` 为准。

**Listings / Feeds / Product Type Definitions / Catalog / Listings Restrictions**

| 操作 | 每 account-application pair（rps） | 每 application（rps） | Burst | 来源 |
|---|---|---|---|---|
| `putListingsItem` | 5 | 100 | 5（Reference 页写 10） | [Listings 限流](https://developer-docs.amazon.com/sp-api/docs/listings-items-api-rate-limits)、[ref](https://developer-docs.amazon.com/sp-api/reference/putlistingsitem) |
| `patchListingsItem` | 5 | 500 | 5 | [Listings 限流](https://developer-docs.amazon.com/sp-api/docs/listings-items-api-rate-limits)（特殊：关系属性/product data 属性 100/app/s；validation preview 20/app/s） |
| `deleteListingsItem` | 5 | 100 | 5 | [Listings 限流](https://developer-docs.amazon.com/sp-api/docs/listings-items-api-rate-limits) |
| `getListingsItem` | 5 | 100 | 5（Reference 页写 10） | [Listings 限流](https://developer-docs.amazon.com/sp-api/docs/listings-items-api-rate-limits)、[ref](https://developer-docs.amazon.com/sp-api/reference/getlistingsitem) |
| `searchListingsItems` | 5 | 100 | 5 | [Listings 限流](https://developer-docs.amazon.com/sp-api/docs/listings-items-api-rate-limits) |
| `getListingsRestrictions` | 5 | 20 | 10 | [Listings Restrictions 限流](https://developer-docs.amazon.com/sp-api/docs/listings-restrictions-api-rate-limits) |
| `createFeedDocument` | 0.5 | N/A | 15 | [Feeds 限流](https://developer-docs.amazon.com/sp-api/docs/feeds-api-rate-limits) |
| `createFeed` | 0.0083 | N/A | 15 | [Feeds 限流](https://developer-docs.amazon.com/sp-api/docs/feeds-api-rate-limits)（`JSON_LISTINGS_FEED` 额外：每账号每 5 分钟 5 次；单次 ≤25,000 条） |
| `getFeed` | 2 | N/A | 15 | [Feeds 限流](https://developer-docs.amazon.com/sp-api/docs/feeds-api-rate-limits) |
| `getFeeds` | 0.0222 | N/A | 10 | [Feeds 限流](https://developer-docs.amazon.com/sp-api/docs/feeds-api-rate-limits) |
| `getFeedDocument` | 0.0222 | N/A | 10 | [Feeds 限流](https://developer-docs.amazon.com/sp-api/docs/feeds-api-rate-limits) |
| `cancelFeed` | 2 | N/A | 15 | [Feeds 限流](https://developer-docs.amazon.com/sp-api/docs/feeds-api-rate-limits) |
| `getDefinitionsProductType` / `searchDefinitionsProductTypes` | 5 | 100 | 5（Reference 页写 5/10） | [Product Type Definitions 限流](https://developer-docs.amazon.com/sp-api/docs/product-type-definitions-api-rate-limits) |
| `getCatalogItem` | 2 | 250 | 2 | [Catalog Items 限流](https://developer-docs.amazon.com/sp-api/docs/catalog-items-api-rate-limits) |
| `searchCatalogItems` | 2 | 500 | 2 | [Catalog Items 限流](https://developer-docs.amazon.com/sp-api/docs/catalog-items-api-rate-limits) |

**Orders / FBA Inventory / Finances / Sellers / Reports / Tokens / Pricing**

| 操作 | 每 account-application pair（rps） | Burst | 来源 |
|---|---|---|---|
| `searchOrders`（v2026-01-01） | 0.0056 | 20 | [Orders 限流](https://developer-docs.amazon.com/sp-api/docs/orders-api-rate-limits)、[ref](https://developer-docs.amazon.com/sp-api/reference/searchorders) |
| `getOrder`（v2026-01-01） | 0.5 | 30 | [Orders 限流](https://developer-docs.amazon.com/sp-api/docs/orders-api-rate-limits)、[ref](https://developer-docs.amazon.com/sp-api/reference/getorder-3) |
| `cancelOrder`（v2026-01-01） | 1 | 5 | [ref](https://developer-docs.amazon.com/sp-api/reference/cancelorder-1) |
| `getOrders`（v0，弃用） | 0.0167 | 20 | [Orders 限流](https://developer-docs.amazon.com/sp-api/docs/orders-api-rate-limits) |
| `getOrder` / `getOrderItems`（v0，弃用） | 0.5 | 30 | [Orders 限流](https://developer-docs.amazon.com/sp-api/docs/orders-api-rate-limits) |
| `getInventorySummaries` | 2 | 2 | [ref](https://developer-docs.amazon.com/sp-api/reference/getinventorysummaries) |
| `listTransactions` / `listBalances` / `listSummary`（Finances v2024-06-19） | 0.5 | 10 | [ref listTransactions](https://developer-docs.amazon.com/sp-api/reference/listtransactions)、[ref listBalances](https://developer-docs.amazon.com/sp-api/reference/listbalances)、[ref listSummary](https://developer-docs.amazon.com/sp-api/reference/listsummary) |
| `listFinancialEvents` / `listFinancialEventGroups` / `...ByGroupId` / `...ByOrderId`（v0，弃用） | 0.5 | 30 | [ref](https://developer-docs.amazon.com/sp-api/reference/listfinancialevents)、[ref](https://developer-docs.amazon.com/sp-api/reference/listfinancialeventgroups) |
| `getMarketplaceParticipations` / `getAccount` | 0.016 | 15 | [ref](https://developer-docs.amazon.com/sp-api/reference/getmarketplaceparticipations)、[ref](https://developer-docs.amazon.com/sp-api/reference/getaccount) |
| `createReport` / `getReport` / `getReportDocument` | 0.0167 / 2 / 0.0167 | 15 / 15 / 15 | [ref createReport](https://developer-docs.amazon.com/sp-api/reference/createreport)、[ref getReport](https://developer-docs.amazon.com/sp-api/reference/getreport)、[ref getReportDocument](https://developer-docs.amazon.com/sp-api/reference/getreportdocument) |
| `createRestrictedDataToken` | 1 | 10 | [ref](https://developer-docs.amazon.com/sp-api/reference/createrestricteddatatoken) |
| `getPricing` / `getCompetitivePricing` / `getListingOffers` / `getItemOffers` | 0.5 / 0.5 / 1 / 0.5 | 1 / 1 / 2 / 1 | [ref getPricing](https://developer-docs.amazon.com/sp-api/reference/getpricing)、[ref getListingOffers](https://developer-docs.amazon.com/sp-api/reference/getlistingoffers) |

---

### 1.5 沙箱环境

#### 1.5.1 沙箱端点

| 销售区域 | 沙箱端点 | AWS Region |
|---|---|---|
| North America（含 US/CA/MX/BR） | `https://sandbox.sellingpartnerapi-na.amazon.com` | us-east-1 |
| Europe | `https://sandbox.sellingpartnerapi-eu.amazon.com` | eu-west-1 |
| Far East | `https://sandbox.sellingpartnerapi-fe.amazon.com` | us-west-2 |

来源：[Selling Partner API Sandbox](https://developer-docs.amazon.com/sp-api/docs/sp-api-sandbox)。

#### 1.5.2 三类沙箱

- **Static sandbox（静态）**：请求打到沙箱端点，按 Swagger 模型 JSON 里 `x-amzn-api-sandbox.static` 的 request 参数做模式匹配返回固定 mock 响应（[SP-API Sandbox](https://developer-docs.amazon.com/sp-api/docs/sp-api-sandbox)）。
- **Dynamic sandbox（动态）**：模型里带 `x-amzn-api-sandbox.dynamic: {}` 的操作会把请求转发到沙箱后端，返回随参数变化的（可有状态的）响应（同上）。
- **Sample AI sandbox（本地）**：本地部署（GitHub `amzn/selling-partner-api-samples` 的 `local-ai-sandbox`），Node.js 22+，依赖 Amazon Bedrock；默认监听 `http://localhost:9001`（同上）。
- **sandbox-only 操作**：模型里带 `"x-amzn-api-sandbox-only": true` 的操作只能在沙箱端点成功（同上）。

#### 1.5.3 各 API 沙箱支持（与 M1 相关的）

| API | 沙箱支持 |
|---|---|
| Listings Items API | Static + AI |
| Listings Restrictions API | Static + AI |
| Feeds API | Static |
| Orders API | Static + AI |
| FBA Inventory API | Dynamic + AI |
| Finances API | Static |
| Sellers API | Static |
| Tokens API | Static |
| Product Type Definitions API | Static + AI |
| Catalog Items API | Static + AI |
| Product Pricing API | Static + AI |
| Reports API | Static + AI |
| Uploads API | Dynamic |

来源：[SP-API Sandbox（Sandbox support by API）](https://developer-docs.amazon.com/sp-api/docs/sp-api-sandbox)。（表中无 "Dynamic" 的 API 即只支持 Static / AI，本表按原文整理。）

#### 1.5.4 如何访问沙箱

1. 在 Solution Provider Portal 注册沙箱应用（Application type 选 **Sandbox**；API type 选 **SP-API**），开发者资料审核期间即可用（[Step 4: Register a Sandbox Application](https://developer-docs.amazon.com/sp-api/docs/onboarding-step-4-register-your-first-sandbox-application)）。
2. 在 Solution Provider Portal 应用行的 **LWA credentials → View sandbox credentials** 拿 Client ID / Client secret；在 **Action → Create Token** 生成沙箱 refresh token（形如 `Atzr|...`）（[Step 5: Make Your First Call to the SP-API Sandbox](https://developer-docs.amazon.com/sp-api/docs/onboarding-step-5-make-your-first-call-to-the-sp-api-sandbox)）。
3. 用沙箱 refresh token 调 `POST https://api.amazon.com/auth/o2/token`（`grant_type=refresh_token`）换 access token（有效期 1 小时），再带 `x-amz-access-token` 调沙箱端点（同上）。
4. 静态沙箱调用：从对应 API 的 Swagger 模型里找 `x-amzn-api-sandbox.static.request.parameters` 的取值作为请求参数（同上；[SP-API Sandbox](https://developer-docs.amazon.com/sp-api/docs/sp-api-sandbox)）。

#### 1.5.5 沙箱限制与注意事项

- 沙箱端点限流统一为 **rate = 5 rps、burst = 15**；**不能**在沙箱测试各操作真实限速（[SP-API Sandbox](https://developer-docs.amazon.com/sp-api/docs/sp-api-sandbox)、[Usage Plans FAQ](https://developer-docs.amazon.com/sp-api/docs/usage-plans-and-rate-limits)）。
- 受限操作在沙箱调用时，RDT 必须从**生产环境**获取后传给沙箱调用（[SP-API Sandbox](https://developer-docs.amazon.com/sp-api/docs/sp-api-sandbox)）。
- 沙箱调用不计入生产应用保活：生产应用须每 **90 天**至少成功调用一次生产端点，否则被停用且**不能重新激活**（[Step 7: Register Your Production Application](https://developer-docs.amazon.com/sp-api/docs/onboarding-step-7-register-your-first-production-application)）。

---

### 1.6 未核实项 / 待确认清单

1. **官方两处限速数值不一致**：API Reference 页与专门限流页对 `putListingsItem`（burst 10 vs 5）、`getListingsItem`（10 vs 5）、`getDefinitionsProductType` / `searchDefinitionsProductTypes`（Reference 5/10 vs 限流页 5/5）不一致。**未核实哪一组是最终默认值**；原因是官方两页未互相引用说明；需以运行期响应头 `x-amzn-RateLimit-Limit` 实测确认（或以官方支持答复为准）。
2. **动态 usage plan 的具体数值**：文档只写 "Selling partner specific: Variable"（如 Product Type Definitions），无法静态获知；需生产环境读 `x-amzn-RateLimit-Limit` 响应头或官方支持确认。
3. **Orders / Finances / Sellers / FBA Inventory 的「per application」限速**：这些 API 的 Reference 页只给「per account-application pair」与 burst，llms.txt 中未找到它们专门的限流页（只有 Orders 有，且只有 account-application 列）；是否另有 per-application 限制**未核实**，需官方确认或实测。
4. **RDT 最大有效期**：正文页未明确写上限；唯一证据是 `createRestrictedDataToken` Reference 的沙箱示例里 `expiresIn: 3600`（模型示例，非正文承诺）。**未核实**；需 Tokens API 文档正文或实测确认。
5. **5xx 的重试指引**：官方「Resolve Common HTTP and Authorization Error Codes」只覆盖 400/403/404/429，未找到 5xx 的官方重试建议；**未核实**是否有统一 5xx 重试约定；需官方文档或支持 case 确认。
6. **具体退避参数（初始延迟、倍数、最大重试次数）**：官方只说「指数退避 + jitter + 设最大延迟/最大次数」，未给具体数值；**未核实**；需按官方示例/自身压测确定。
7. **Amazon Ads API 与 SP-API 能否共用同一份卖家同意 / 同一 LWA client**：已核实 Ads 是独立 onboarding（申请审批 + 独立 LWA client + `advertising::campaign_management` scope + `Amazon-Advertising-API-ClientId` / `-Scope` 头 + 区域化 token 端点）；但 Ads 文档未提及与 SP-API 共用授权，**未核实**是否可行；需官方确认。
8. **Amazon Ads API 的限流与具体业务 endpoint（campaign/reporting 等）**：本次只核实了 Ads 的授权流程、token 与区域端点；限流值、各业务 endpoint 路径与字段**未逐一核实**；需查 Ads API Reference 页。
9. **`getAccount` / `getMarketplaceParticipations` 角色要求是否按区域不同**：role-mappings 显示 `getMarketplaceParticipations` 有 "(FE only)" 的角色变体，`getAccount` 为 Account Information Service Provider / Finance and Accounting；**未实测**各区域差异；需按目标区域在沙箱/生产验证。
10. **`getMarketplaceParticipations` 返回的 `marketplace.id` 是否等于 Store Identifiers 的 `marketplaceId`**：模型里 `Marketplace.id` 描述为 "The encrypted marketplace value"，而 Store Identifiers 页给的是 `marketplaceId` 值（如 `ATVPDKIKX0DER`）；**未核实**两者是否同一取值；需实测确认。
11. **Product Type 覆盖范围对 M1 的影响**：官方说明 Listings Items API「尚未完全支持所有 Amazon product types」，未完全支持的类型可用 `PRODUCT` 类型做 offer-only / 部分更新；**未核实**具体哪些类型不支持、对 M1 类目范围的影响多大；需用 `searchDefinitionsProductTypes` 实测。
12. **沙箱 static/dynamic 在目标操作上的具体可用性**：支持矩阵只给到 API 级（Listings/Orders 为 Static + AI，无 Dynamic）；具体操作是否支持 dynamic、静态匹配参数长什么样需逐个查模型 JSON；**未实测**。
13. **沙箱 refresh token 的有效期 / 是否受 365 天规则约束**：未在文档中找到说明；**未核实**；需官方说明或实测。
14. **旧 XML/Flat File 刊登 feed 的停止时间点在官方页面表述不一致**：弃用公告写「迁移截止 2025-03-31」，Listings Feed Type Values 写「2025-07-31 起不再支持」，弃用时间表写 removal date 2025-12-03；**未核实**以哪个为准（结论不受影响：不要再用旧 feed 类型）。
15. **SP-API 是否有独立的「登录用户信息」接口**：文档索引中未见类似 `/me` 的用户信息 API；能核实到的只有 Sellers API `getAccount` / `getMarketplaceParticipations` 与 OAuth 回调的 `selling_partner_id`。是否另有官方接口**未核实**。
16. **Orders v0 2027-03-27 移除是否覆盖所有区域/账号**：弃用时间表只列日期，未给区域例外说明；**未核实**；需官方确认。
17. **Vendor Central 各站点授权 URL 的具体域名**：仅核实了 Seller Central URLs（并抓到 NA/EU 表）；Vendor Central URLs 页存在但本次未逐条抓取，**未核实**具体值；需查 [Vendor Central URLs](https://developer-docs.amazon.com/sp-api/docs/vendor-central-urls)。

---

### 1.7 来源清单

**SP-API 文档站（developer-docs.amazon.com）**

- <https://developer-docs.amazon.com/sp-api/docs/welcome>
- <https://developer-docs.amazon.com/sp-api/llms.txt>
- <https://developer-docs.amazon.com/sp-api/reference>
- <https://developer-docs.amazon.com/sp-api/docs/authorizing-selling-partner-api-applications>
- <https://developer-docs.amazon.com/sp-api/docs/authorize-public-applications>
- <https://developer-docs.amazon.com/sp-api/docs/website-authorization-workflow>
- <https://developer-docs.amazon.com/sp-api/docs/selling-partner-appstore-authorization-workflow>
- <https://developer-docs.amazon.com/sp-api/docs/self-authorization>
- <https://developer-docs.amazon.com/sp-api/docs/reauthorize-applications>
- <https://developer-docs.amazon.com/sp-api/docs/application-authorization-limits>
- <https://developer-docs.amazon.com/sp-api/docs/roles-in-the-selling-partner-api>
- <https://developer-docs.amazon.com/sp-api/docs/role-mappings>
- <https://developer-docs.amazon.com/sp-api/docs/register-as-a-public-developer>
- <https://developer-docs.amazon.com/sp-api/docs/register-as-a-private-developer>
- <https://developer-docs.amazon.com/sp-api/docs/rotating-your-apps-lwa-credentials>
- <https://developer-docs.amazon.com/sp-api/docs/lwa-credentials-faq>
- <https://developer-docs.amazon.com/sp-api/docs/tokens-api>
- <https://developer-docs.amazon.com/sp-api/docs/authorization-with-the-restricted-data-token>
- <https://developer-docs.amazon.com/sp-api/docs/grantless-operations>
- <https://developer-docs.amazon.com/sp-api/docs/connecting-to-the-selling-partner-api>
- <https://developer-docs.amazon.com/sp-api/docs/sp-api-endpoints>
- <https://developer-docs.amazon.com/sp-api/docs/store-identifiers>
- <https://developer-docs.amazon.com/sp-api/docs/seller-central-urls>
- <https://developer-docs.amazon.com/sp-api/docs/vendor-central-urls>
- <https://developer-docs.amazon.com/sp-api/docs/usage-plans-and-rate-limits>
- <https://developer-docs.amazon.com/sp-api/docs/strategies-to-optimize-rate-limits-for-your-application-workloads>
- <https://developer-docs.amazon.com/sp-api/docs/optimize-calls-to-the-selling-partner-api>
- <https://developer-docs.amazon.com/sp-api/docs/response-format>
- <https://developer-docs.amazon.com/sp-api/docs/resolve-common-http-and-authorization-error-codes>
- <https://developer-docs.amazon.com/sp-api/docs/troubleshoot-sp-api-errors>
- <https://developer-docs.amazon.com/sp-api/docs/sp-api-sandbox>
- <https://developer-docs.amazon.com/sp-api/docs/onboarding-step-1-prepare-for-registration>
- <https://developer-docs.amazon.com/sp-api/docs/onboarding-step-3-create-a-developer-profile>
- <https://developer-docs.amazon.com/sp-api/docs/onboarding-step-4-register-your-first-sandbox-application>
- <https://developer-docs.amazon.com/sp-api/docs/onboarding-step-5-make-your-first-call-to-the-sp-api-sandbox>
- <https://developer-docs.amazon.com/sp-api/docs/onboarding-step-6-set-up-the-authorization-workflow>
- <https://developer-docs.amazon.com/sp-api/docs/onboarding-step-7-register-your-first-production-application>
- <https://developer-docs.amazon.com/sp-api/docs/sp-api-deprecations>
- <https://developer-docs.amazon.com/sp-api/docs/orders-api>
- <https://developer-docs.amazon.com/sp-api/docs/orders-api-migration-guide>
- <https://developer-docs.amazon.com/sp-api/docs/orders-api-rate-limits>
- <https://developer-docs.amazon.com/sp-api/docs/access-orders-pii>
- <https://developer-docs.amazon.com/sp-api/docs/listings-items-api>
- <https://developer-docs.amazon.com/sp-api/docs/listings-items-api-rate-limits>
- <https://developer-docs.amazon.com/sp-api/docs/building-listings-management-workflows-guide>
- <https://developer-docs.amazon.com/sp-api/docs/manage-product-listings-guide>
- <https://developer-docs.amazon.com/sp-api/docs/create-a-listing>
- <https://developer-docs.amazon.com/sp-api/docs/partially-update-a-listing>
- <https://developer-docs.amazon.com/sp-api/docs/delete-a-listing>
- <https://developer-docs.amazon.com/sp-api/docs/merge-a-listing>
- <https://developer-docs.amazon.com/sp-api/docs/manage-purchasable-offer>
- <https://developer-docs.amazon.com/sp-api/docs/update-price-for-multiple-amazon-stores>
- <https://developer-docs.amazon.com/sp-api/docs/retrieve-details-about-a-listing>
- <https://developer-docs.amazon.com/sp-api/docs/search-for-listings-items-by-id>
- <https://developer-docs.amazon.com/sp-api/docs/feeds-api>
- <https://developer-docs.amazon.com/sp-api/docs/feeds-api-rate-limits>
- <https://developer-docs.amazon.com/sp-api/docs/submit-a-feed>
- <https://developer-docs.amazon.com/sp-api/docs/listings-feed-type-values>
- <https://developer-docs.amazon.com/sp-api/docs/feed-type-values>
- <https://developer-docs.amazon.com/sp-api/docs/fba-inventory-api>
- <https://developer-docs.amazon.com/sp-api/docs/finances-api>
- <https://developer-docs.amazon.com/sp-api/docs/sellers-api>
- <https://developer-docs.amazon.com/sp-api/docs/product-type-definitions-api>
- <https://developer-docs.amazon.com/sp-api/docs/product-type-definitions-api-rate-limits>
- <https://developer-docs.amazon.com/sp-api/docs/catalog-items-api-rate-limits>
- <https://developer-docs.amazon.com/sp-api/docs/listings-restrictions-api-rate-limits>
- <https://developer-docs.amazon.com/sp-api/docs/reports-api>
- <https://developer-docs.amazon.com/sp-api/changelog/sp-api-will-no-longer-require-aws-iam-or-aws-signature-version-4>
- <https://developer-docs.amazon.com/sp-api/changelog/deprecation-of-feeds-api-support-for-xml-and-flat-file-listings-feeds>

**SP-API API Reference（developer-docs.amazon.com/sp-api/reference/...）**

- <https://developer-docs.amazon.com/sp-api/reference/putlistingsitem>
- <https://developer-docs.amazon.com/sp-api/reference/patchlistingsitem>
- <https://developer-docs.amazon.com/sp-api/reference/deletelistingsitem>
- <https://developer-docs.amazon.com/sp-api/reference/getlistingsitem>
- <https://developer-docs.amazon.com/sp-api/reference/searchlistingsitems>
- <https://developer-docs.amazon.com/sp-api/reference/getlistingsrestrictions>
- <https://developer-docs.amazon.com/sp-api/reference/createfeed>
- <https://developer-docs.amazon.com/sp-api/reference/createfeeddocument>
- <https://developer-docs.amazon.com/sp-api/reference/getfeed>
- <https://developer-docs.amazon.com/sp-api/reference/getfeeds>
- <https://developer-docs.amazon.com/sp-api/reference/getfeeddocument>
- <https://developer-docs.amazon.com/sp-api/reference/cancelfeed>
- <https://developer-docs.amazon.com/sp-api/reference/searchorders>
- <https://developer-docs.amazon.com/sp-api/reference/getorder-3>
- <https://developer-docs.amazon.com/sp-api/reference/cancelorder-1>
- <https://developer-docs.amazon.com/sp-api/reference/getorders>
- <https://developer-docs.amazon.com/sp-api/reference/getorder>
- <https://developer-docs.amazon.com/sp-api/reference/getorderitems>
- <https://developer-docs.amazon.com/sp-api/reference/getinventorysummaries>
- <https://developer-docs.amazon.com/sp-api/reference/listtransactions>
- <https://developer-docs.amazon.com/sp-api/reference/listbalances>
- <https://developer-docs.amazon.com/sp-api/reference/listsummary>
- <https://developer-docs.amazon.com/sp-api/reference/listfinancialevents>
- <https://developer-docs.amazon.com/sp-api/reference/listfinancialeventgroups>
- <https://developer-docs.amazon.com/sp-api/reference/listfinancialeventsbygroupid>
- <https://developer-docs.amazon.com/sp-api/reference/listfinancialeventsbyorderid>
- <https://developer-docs.amazon.com/sp-api/reference/getmarketplaceparticipations>
- <https://developer-docs.amazon.com/sp-api/reference/getaccount>
- <https://developer-docs.amazon.com/sp-api/reference/createrestricteddatatoken>
- <https://developer-docs.amazon.com/sp-api/reference/createreport>
- <https://developer-docs.amazon.com/sp-api/reference/getreport>
- <https://developer-docs.amazon.com/sp-api/reference/getreportdocument>
- <https://developer-docs.amazon.com/sp-api/reference/getdefinitionsproducttype>
- <https://developer-docs.amazon.com/sp-api/reference/searchdefinitionsproducttypes>
- <https://developer-docs.amazon.com/sp-api/reference/getcatalogitem>
- <https://developer-docs.amazon.com/sp-api/reference/searchcatalogitems>
- <https://developer-docs.amazon.com/sp-api/reference/getpricing>
- <https://developer-docs.amazon.com/sp-api/reference/getcompetitivepricing>
- <https://developer-docs.amazon.com/sp-api/reference/getlistingoffers>
- <https://developer-docs.amazon.com/sp-api/reference/getitemoffers>

**GitHub（官方仓库）**

- <https://github.com/amzn/selling-partner-api-models>
- <https://github.com/amzn/selling-partner-api-models/tree/main/models>
- <https://raw.githubusercontent.com/amzn/selling-partner-api-models/main/schemas/feeds/listings-feed-schema-v2.json>
- <https://github.com/amzn/selling-partner-api-docs>（已归档）

**Amazon Ads API（官方文档）**

- <https://advertising.amazon.com/API/docs/en-us/guides/onboarding/overview>
- <https://advertising.amazon.com/API/docs/en-us/guides/get-started/overview>
- <https://advertising.amazon.com/API/docs/en-us/guides/get-started/create-authorization-grant>
- <https://advertising.amazon.com/API/docs/en-us/guides/get-started/retrieve-access-token>
- <https://advertising.amazon.com/API/docs/en-us/guides/account-management/authorization/overview>
- <https://advertising.amazon.com/API/docs/en-us/guides/account-management/authorization/access-tokens>
- <https://advertising.amazon.com/API/docs/en-us/guides/account-management/authorization/refresh-tokens>
- <https://d3a0d0y2hgofx6.cloudfront.net/llms.txt>（Ads 文档站官方 llms.txt；正文 Markdown 从 `https://d3a0d0y2hgofx6.cloudfront.net/en-us/<path>.md` 抓取）

## 2. eBay（Sell APIs）

> 调研范围：eBay Sell 侧 REST API（Identity / Inventory / Account / Fulfillment / Finances / Marketing）与传统 Trading API；用于「平台账号服务 + 4 平台连接器」M1 里程碑。
> 访问日期：2027-01-01（以下所有链接均在该日通过 curl 抓取核实，来源均为 developer.ebay.com 或 github.com/eBay 官方组织）。
> 凡标注「未核实」的内容不得作为实现依据，详见 2.6。

### 2.1 官方文档链接（primary sources）

#### 核心指南与规范

| 页面 | 说明 |
|---|---|
| [Authorization](https://developer.ebay.com/develop/guides/sell/authorization) | OAuth 2.0 授权指南：client credentials / authorization code / refresh token 三种 grant、scope 与 keyset、token 有效期与最佳实践、token introspect / revoke、Auth'n'Auth、传统 API 使用 OAuth |
| [Using eBay RESTful APIs](https://developer.ebay.com/develop/guides/sell/using-ebay-restful-apis) | REST 请求 URI 组成、HTTP 请求/响应头（`Authorization: Bearer <accessToken>`）、HTTP 状态码、errors/warnings 响应结构与通用错误码表、sandbox 基地址说明 |
| [API Call Limits](https://developer.ebay.com/develop/api/sell/api_call_limits) | 默认 API 调用限额表（按 API/资源）、GraphQL 限流与查询复杂度限制 |
| [Response Status and Error Codes](https://developer.ebay.com/develop/api/sell/error_codes) | ErrorType 字段定义、ErrorCategory、HTTP 400/401/403/404/429/500/502 及对应 errorId |
| [Get Started with eBay APIs](https://developer.ebay.com/develop/guides/sell/get-started-with-ebay-apis) | Developer Program 账号、application keyset（App ID / Cert ID / Dev ID）、Sandbox/Production、RuName、创建沙箱测试用户 |
| [eBay Sandbox Overview](https://developer.ebay.com/develop/tools/sandbox) | 沙箱概览、测试用户、API Explorer、IP 白名单说明 |
| [KB 684: Sandbox Supported / Unsupported Features](https://developer.ebay.com/support/knowledge-base/684) | 沙箱不支持特性清单 |
| [Listing Management Guide](https://developer.ebay.com/develop/guides/sell/listing-management) | 刊登管理指南（Listing API / Inventory API / Feed / Trading 修订限制、每 listing 每天 250 次修订上限、错误处理与重试原则） |
| [Modern APIs Migration Guide](https://developer.ebay.com/develop/guides/sell/modern-apis-migration-guide) | 传统 Trading API → GraphQL Listing API 迁移说明 |
| [Digital Signatures for APIs](https://developer.ebay.com/develop/guides/sell/digital-signatures-for-apis) | EU/UK 卖家数字签名要求（Finances API 全部方法、Fulfillment `issueRefund`、Trading `GetAccount` 等） |
| [Analytics and Reporting Guide](https://developer.ebay.com/develop/guides/sell/analytics-and-reporting-guide) | 用 Developer Analytics API 查询 app / user 调用限额 |
| [Application Growth Check](https://developer.ebay.com/grow/application-growth-check) | 提升默认调用限额的官方申请入口 |
| [Application Keys](https://developer.ebay.com/my/keys) | keyset / App ID / Cert ID / RuName / OAuth scopes 配置页（需登录） |
| [Create Test Users](https://developer.ebay.com/sandbox/register) | 创建沙箱测试用户（需登录） |
| [Sandbox API Status](https://developer.ebay.com/support/api-status/sandbox) | 沙箱站点状态 |
| [sandbox.ebay.com](https://sandbox.ebay.com/) | 沙箱站点（用于验证沙箱 listing） |

#### API 参考（新版页面）与 OpenAPI spec

| API | 参考页 | OpenAPI spec（用于核实路径 / scope / server） |
|---|---|---|
| Identity API | [develop/api/sell/identity_api](https://developer.ebay.com/develop/api/sell/identity_api) | [identity_api.json](https://developer.ebay.com/develop/api/spec/identity_api.json) |
| Inventory API | [develop/api/sell/inventory_api](https://developer.ebay.com/develop/api/sell/inventory_api)；[Overview](https://developer.ebay.com/api-docs/sell/inventory/overview.html) | [inventory_api.json](https://developer.ebay.com/develop/api/spec/inventory_api.json) |
| Account API v1 | [develop/api/sell/account_api_v1](https://developer.ebay.com/develop/api/sell/account_api_v1) | [account_api_v1.json](https://developer.ebay.com/develop/api/spec/account_api_v1.json) |
| Account API v2 | [develop/api/sell/account_api_v2](https://developer.ebay.com/develop/api/sell/account_api_v2) | [account_api_v2.json](https://developer.ebay.com/develop/api/spec/account_api_v2.json) |
| Fulfillment API | [develop/api/sell/fulfillment_api](https://developer.ebay.com/develop/api/sell/fulfillment_api) | [fulfillment_api.json](https://developer.ebay.com/develop/api/spec/fulfillment_api.json) |
| Finances API | [develop/api/sell/finances_api](https://developer.ebay.com/develop/api/sell/finances_api) | [finances_api.json](https://developer.ebay.com/develop/api/spec/finances_api.json) |
| Marketing API | [develop/api/sell/marketing_api](https://developer.ebay.com/develop/api/sell/marketing_api) | [marketing_api.json](https://developer.ebay.com/develop/api/spec/marketing_api.json) |
| Developer Analytics API | [develop/api/sell/developer_analytics_api](https://developer.ebay.com/develop/api/sell/developer_analytics_api) | [developer_analytics_api.json](https://developer.ebay.com/develop/api/spec/developer_analytics_api.json) |
| Listing（GraphQL Listing API） | [develop/api/sell/listing](https://developer.ebay.com/develop/api/sell/listing) | —（GraphQL） |
| Notification API | [develop/api/sell/notification_api](https://developer.ebay.com/develop/api/sell/notification_api) | —（本次未展开） |

#### 传统 API（Trading API 等）

| 页面 | 说明 |
|---|---|
| [Traditional Listing APIs](https://developer.ebay.com/develop/api/sell/traditional_listing_apis) | 传统刊登调用：AddItem / AddFixedPriceItem / ReviseItem / ReviseFixedPriceItem / ReviseInventoryStatus / EndItem / EndFixedPriceItem / GetItem / GetSellerList 等；WSDL：[traditional_listing_apis.wsdl](https://developer.ebay.com/develop/api/spec/traditional_listing_apis.wsdl) |
| [Traditional Sell User Account APIs](https://developer.ebay.com/develop/api/sell/traditional_sell_user_account_apis) | 传统用户/账号调用：GetUser / GetUserContactDetails / GetAccount / GetUserPreferences / GetMyeBaySelling / FetchToken / GetSessionID / RevokeToken / GetTokenStatus 等 |
| [Traditional Sell Order Management APIs](https://developer.ebay.com/develop/api/sell/traditional_sell_order_management_apis) | 传统订单调用：GetOrders / GetItemTransactions / GetSellerTransactions / CompleteSale / AddOrder / SendInvoice 等 |
| Trading API 参考页（devzone） | [AddFixedPriceItem](https://developer.ebay.com/devzone/xml/docs/reference/ebay/AddFixedPriceItem.html)、[EndItems](https://developer.ebay.com/devzone/xml/docs/reference/ebay/EndItems.html)、[GetUser](https://developer.ebay.com/devzone/xml/docs/reference/ebay/GetUser.html) |
| [KB 2137: ErrorCode 21919144: Maximum Call Limit Exceeded](https://developer.ebay.com/support/knowledge-base/2137) | Trading API 卖家级调用频率限制说明 |

#### 官方客户端库（eBay GitHub 组织）

- [ebay-oauth-python-client](https://github.com/eBay/ebay-oauth-python-client)
- [ebay-oauth-nodejs-client](https://github.com/eBay/ebay-oauth-nodejs-client)
- [ebay-oauth-java-client](https://github.com/eBay/ebay-oauth-java-client)
- [ebay-oauth-csharp-client](https://github.com/eBay/ebay-oauth-csharp-client)
- [ebay-oauth-android](https://github.com/eBay/ebay-oauth-android)

（以上 OAuth 客户端库清单来自 [Authorization 指南](https://developer.ebay.com/develop/guides/sell/authorization) 的 "The eBay OAuth client libraries" 小节。）

### 2.2 OAuth 授权流程

#### 2.2.1 两种 grant 与两种 token

| grant 流程 | 产出的 token | 用途 | 来源 |
|---|---|---|---|
| Client credentials grant（`grant_type=client_credentials`） | **Application access token** | 访问「应用自身拥有的资源 / 不特定于某个 eBay 用户的数据」 | [Authorization](https://developer.ebay.com/develop/guides/sell/authorization) |
| Authorization code grant（`grant_type=authorization_code`） | **User access token**（同时返回 refresh token） | 访问「属于某个 eBay 用户的资源 / 代表用户读写其数据」（Sell 侧卖家操作走这条） | [Authorization](https://developer.ebay.com/develop/guides/sell/authorization) |
| Refresh token grant（`grant_type=refresh_token`） | 新的 User access token | 用 refresh token 续期已过期的 User access token | [Authorization](https://developer.ebay.com/develop/guides/sell/authorization) |

- eBay 原文：client credentials 产出的 Application token「can be used if the application is accessing or working with resources and data that is not specific to an eBay user」；authorization code 产出的 User token「are used for methods that post or return data that is specific to an eBay user」。（[Authorization](https://developer.ebay.com/develop/guides/sell/authorization)）
- Identity API 文档明确要求 **User access token**（[Identity API](https://developer.ebay.com/develop/api/sell/identity_api) / [identity_api.json](https://developer.ebay.com/develop/api/spec/identity_api.json)）。

#### 2.2.2 Endpoint（含 sandbox）

| 用途 | Production | Sandbox | 来源 |
|---|---|---|---|
| 用户同意页（Grant Application Access，浏览器跳转，GET） | `GET https://auth.ebay.com/oauth2/authorize` | `GET https://auth.sandbox.ebay.com/oauth2/authorize` | [Authorization](https://developer.ebay.com/develop/guides/sell/authorization) |
| Token 端点（换取 / 刷新） | `POST https://api.ebay.com/identity/v1/oauth2/token` | `POST https://api.sandbox.ebay.com/identity/v1/oauth2/token` | [Authorization](https://developer.ebay.com/develop/guides/sell/authorization) |
| Token introspection | `POST https://api.ebay.com/identity/v1/oauth2/token/introspect` | （文档只给 Production 基地址 `https://api.ebay.com/identity/v1/oauth2/token`） | [Authorization](https://developer.ebay.com/develop/guides/sell/authorization) |
| Token revocation | `POST https://api.ebay.com/identity/v1/oauth2/token/revoke` | 同上 | [Authorization](https://developer.ebay.com/develop/guides/sell/authorization) |
| 沙箱登录页 | — | `https://signin.sandbox.ebay.com/ws/eBayISAPI.dll`（授权指南链接） | [Authorization](https://developer.ebay.com/develop/guides/sell/authorization) |

Token 端点请求头（三种 grant 通用）：
- `Content-Type: application/x-www-form-urlencoded`
- `Authorization: Basic <base64(client_id:client_secret)>`（即 App ID : Cert ID）
（[Authorization](https://developer.ebay.com/develop/guides/sell/authorization)）

#### 2.2.3 Authorization code grant（用户授权，三步）

1. **引导用户同意**：浏览器 GET 授权页，query 参数：
   - `client_id`（必填，目标环境的 App ID）
   - `redirect_uri`（必填，值是 **RuName**，不是 URL 本身）
   - `response_type=code`（必填）
   - `scope`（必填，URL 编码的空格分隔 scope 列表）
   - `state`（可选，官方建议使用以防 CSRF）
   - `locale`（可选，如 `de-DE`）、`prompt=login`（可选，强制重新登录）
   （[Authorization](https://developer.ebay.com/develop/guides/sell/authorization)）
2. **用户同意后回调**：eBay 重定向到 RuName 配置的 Accept URL，附带 `code`、`state` 与 `expires_in`（文档示例 `expires_in=299` 秒）。授权码是一次性、仅用于换取 token、最大 1024 字符，不要持久化。（[Authorization](https://developer.ebay.com/develop/guides/sell/authorization)）
3. **换取 User access token**：`POST <token 端点>`，body：`grant_type=authorization_code`、`code=<URL 编码后的授权码>`、`redirect_uri=<RuName>`。响应示例字段：`access_token`、`expires_in: 7200`、`refresh_token`、`refresh_token_expires_in: 47304000`、`token_type: "User Access Token"`。（[Authorization](https://developer.ebay.com/develop/guides/sell/authorization)）

#### 2.2.4 Refresh token 流程

- `POST <token 端点>`，Basic 认证，body：`grant_type=refresh_token`、`refresh_token=<值>`、`scope=<可选>`；不传 `scope` 时默认沿用当初 consent 请求的 scope 集合。（[Authorization](https://developer.ebay.com/develop/guides/sell/authorization)）
- 响应示例：`access_token`、`expires_in: 7200`、`token_type: "User Access Token"`（示例中不返回新的 refresh_token；refresh 请求产出的 access token 具有与原 token 相同的授权属性）。（[Authorization](https://developer.ebay.com/develop/guides/sell/authorization)）
- **失效/撤销**：卖家修改 eBay 登录名或密码，eBay 会自动撤销其活跃 refresh token；卖家也可在 eBay 账号页自行撤销。refresh token 失效/过期后必须重新走 consent 流程。（[Authorization](https://developer.ebay.com/develop/guides/sell/authorization)）

#### 2.2.5 Client credentials grant

- `POST <token 端点>`，Basic 认证，body：`grant_type=client_credentials`、`scope=<scope 列表>`。响应示例：`access_token`、`expires_in: 7200`、`token_type: "Application Access Token"`。（[Authorization](https://developer.ebay.com/develop/guides/sell/authorization)）
- 适用示例：Developer Analytics API 的 `getRateLimits` 在 spec 中声明为 client credentials + `https://api.ebay.com/oauth/api_scope`（[developer_analytics_api.json](https://developer.ebay.com/develop/api/spec/developer_analytics_api.json)）。

#### 2.2.6 有效期

| 项 | 文档给出的值 | 说明 |
|---|---|---|
| access token（User / Application） | 示例 `expires_in: 7200` 秒（2 小时） | 文档文字称 access token 为 short-lived；示例响应为 7200 秒（[Authorization](https://developer.ebay.com/develop/guides/sell/authorization)） |
| refresh token | 示例 `refresh_token_expires_in: 47304000` 秒（数值换算约 548 天 / 约 18 个月） | 文档正文只称「long-lived / extended period」，未直接写出月数；「18 months」出现在同页 **Auth'n'Auth** token 小节，不适用于 OAuth refresh token（[Authorization](https://developer.ebay.com/develop/guides/sell/authorization)） |
| authorization code | 示例 `expires_in=299` 秒 | 一次性；文档只说「use before it expires」，示例值为 299 秒（[Authorization](https://developer.ebay.com/develop/guides/sell/authorization)） |

#### 2.2.7 Scope / 权限申请

- scope 完整形式为 `https://api.ebay.com/oauth/api_scope/<name>`；默认基础 scope 为 `https://api.ebay.com/oauth/api_scope`（[Authorization](https://developer.ebay.com/develop/guides/sell/authorization) 示例）。
- 各 API 在 OpenAPI spec 中声明的 scope（从 spec 的 `securitySchemes` / operation `security` 提取）：

| API | scope（短名） | 来源 |
|---|---|---|
| Inventory API | `sell.inventory`、`sell.inventory.readonly` | [inventory_api.json](https://developer.ebay.com/develop/api/spec/inventory_api.json) |
| Account API v1 / v2 | `sell.account`、`sell.account.readonly`；v2 部分操作还涉及 `sell.finances` | [account_api_v1.json](https://developer.ebay.com/develop/api/spec/account_api_v1.json)、[account_api_v2.json](https://developer.ebay.com/develop/api/spec/account_api_v2.json) |
| Fulfillment API | `sell.fulfillment`、`sell.fulfillment.readonly`；`issueRefund` 用 `sell.finances`；支付纠纷相关 `sell.payment.dispute` | [fulfillment_api.json](https://developer.ebay.com/develop/api/spec/fulfillment_api.json) |
| Finances API | `sell.finances`；新增的 order earnings 用 `sell.finances.earnings.read` | [finances_api.json](https://developer.ebay.com/develop/api/spec/finances_api.json) |
| Marketing API | `sell.marketing`、`sell.marketing.readonly` | [marketing_api.json](https://developer.ebay.com/develop/api/spec/marketing_api.json) |
| Identity API | `commerce.identity.readonly`（默认）、`commerce.identity.status.readonly`、`.name.readonly`、`.address.readonly`、`.email.readonly`、`.phone.readonly` | [identity_api.json](https://developer.ebay.com/develop/api/spec/identity_api.json) |
| Developer Analytics API | `getRateLimits`：`https://api.ebay.com/oauth/api_scope`（client credentials）；`getUserRateLimits`：`sell.inventory(.readonly)`、`sell.marketing(.readonly)`、`sell.marketplace.insights.readonly`、`commerce.catalog.readonly` 等 | [developer_analytics_api.json](https://developer.ebay.com/develop/api/spec/developer_analytics_api.json) |

- **申请方式（keyset 绑定）**：
  - 在 eBay Developer Program 登录后，于 Application Keys 页面分别生成 **Sandbox** 与 **Production** 两套 application keyset；每个 keyset 在创建时被分配一组 scopes，可在 Application Keys 页的 OAuth Scopes / User Tokens 示例请求中查看（[Authorization](https://developer.ebay.com/develop/guides/sell/authorization)、[Get Started](https://developer.ebay.com/develop/guides/sell/get-started-with-ebay-apis)）。
  - keyset 字段：Application ID/client ID（不可改）、Dev ID（不可改）、Cert ID/secret（可重置，带 0–4000 天宽限期）（[Get Started](https://developer.ebay.com/develop/guides/sell/get-started-with-ebay-apis)）。
  - Sandbox 与 Production 支持的 scope 集合可能不同，token 请求的 scope 必须匹配目标环境（[Authorization](https://developer.ebay.com/develop/guides/sell/authorization)）。
  - 给已有 User access token 增加新 scope 需要每个用户重新授权（重新 consent）；应一次申请「当前 + 规划中」所需 scope，并只申请用得到的 scope（[Authorization](https://developer.ebay.com/develop/guides/sell/authorization)）。
  - Production keyset 启用前必须先订阅或退出「eBay marketplace account deletion/closure notifications」（[Get Started](https://developer.ebay.com/develop/guides/sell/get-started-with-ebay-apis)）。
  - RuName：应用在 Sandbox 与 Production 各有一个 RuName；在 Application Keys → User Tokens → Redirect URL 配置 Accept/Reject URL（[Authorization](https://developer.ebay.com/develop/guides/sell/authorization)）。
  - 更高调用限额需通过 [Application Growth Check](https://developer.ebay.com/grow/application-growth-check)（[API Call Limits](https://developer.ebay.com/develop/api/sell/api_call_limits)）。

#### 2.2.8 调用 API 时的认证头

- REST：`Authorization: Bearer <accessToken>`（[Using eBay RESTful APIs](https://developer.ebay.com/develop/guides/sell/using-ebay-restful-apis)）。
- 传统 API（Trading API）：传统 API **不使用 OAuth scopes**；用 OAuth 时移除 `<RequesterCredentials>`，改为在 HTTP 头 `X-EBAY-API-IAF-TOKEN: <UserAccessToken>` 传 User access token（需 authorization code grant 产出的 User token）；旧的 Auth'n'Auth 仍可用（[Authorization](https://developer.ebay.com/develop/guides/sell/authorization)）。

### 2.3 关键 endpoint 清单（只写能核实的）

#### 2.3.1 Base URL（来自各 API 的 OpenAPI spec `servers`，2027-01-01 抓取）

| API | Production base | Sandbox base（spec 声明） | 来源 |
|---|---|---|---|
| Inventory API | `https://api.ebay.com/sell/inventory/v1` | spec 未声明（按通用规则为 `https://api.sandbox.ebay.com`，见 2.6） | [inventory_api.json](https://developer.ebay.com/develop/api/spec/inventory_api.json) |
| Account API v1 | `https://api.ebay.com/sell/account/v1` | spec 未声明 | [account_api_v1.json](https://developer.ebay.com/develop/api/spec/account_api_v1.json) |
| Account API v2 | `https://api.ebay.com/sell/account/v2` | spec 未声明 | [account_api_v2.json](https://developer.ebay.com/develop/api/spec/account_api_v2.json) |
| Fulfillment API | `https://apiz.ebay.com/sell/fulfillment/v1`（spec）；指南示例为 `https://api.ebay.com/sell/fulfillment/v1` | `https://apiz.sandbox.ebay.com/sell/fulfillment/v1` | [fulfillment_api.json](https://developer.ebay.com/develop/api/spec/fulfillment_api.json)、[Using eBay RESTful APIs](https://developer.ebay.com/develop/guides/sell/using-ebay-restful-apis) |
| Finances API | `https://apiz.ebay.com/sell/finances/v1`（spec；billing_activity 另列 `https://api.ebay.com/sell/finances/v1/billing_activity`） | spec 未声明 | [finances_api.json](https://developer.ebay.com/develop/api/spec/finances_api.json) |
| Marketing API | `https://api.ebay.com/sell/marketing/v1` | `https://api.sandbox.ebay.com/sell/marketing/v1` | [marketing_api.json](https://developer.ebay.com/develop/api/spec/marketing_api.json) |
| Identity API | `https://apiz.ebay.com/commerce/identity/v1` | `https://apiz.sandbox.ebay.com/commerce/identity/v1` | [identity_api.json](https://developer.ebay.com/develop/api/spec/identity_api.json) |
| Developer Analytics API | `https://api.ebay.com/developer/analytics/v1_beta` | `https://api.sandbox.ebay.com/developer/analytics/v1_beta` | [developer_analytics_api.json](https://developer.ebay.com/develop/api/spec/developer_analytics_api.json) |
| Trading API | SOAP：`https://api.ebay.com/wsapi`（WSDL `soap:address`）；XML POST：指南只给了 sandbox 示例 `https://api.sandbox.ebay.com/ws/api.dll` | `https://api.sandbox.ebay.com/wsapi?...`（SOAP）/ `https://api.sandbox.ebay.com/ws/api.dll`（XML） | [traditional_listing_apis.wsdl](https://developer.ebay.com/develop/api/spec/traditional_listing_apis.wsdl)、[Authorization](https://developer.ebay.com/develop/guides/sell/authorization) |

> 注：Identity / Fulfillment / Finances 的 spec 声明 `apiz.ebay.com`，而指南示例与旧文档用 `api.ebay.com`，两者差异见 2.6 第 2 条。

#### 2.3.2 店铺 / 账号身份

| 能力 | API 名称 | HTTP 方法 + 路径 | 说明 | 来源 URL |
|---|---|---|---|---|
| 当前用户信息（userId / username / accountType / registrationMarketplaceId / status / businessAccount / individualAccount） | Identity API — `getUser` | `GET /commerce/identity/v1/user/`（spec 路径 `/user/`） | 需 User access token；返回字段受 scope 控制；默认 scope `commerce.identity.readonly` | [Identity API](https://developer.ebay.com/develop/api/sell/identity_api)、[identity_api.json](https://developer.ebay.com/develop/api/spec/identity_api.json) |
| 订阅 / KYC / 卖家权限 / 已加入 program / 广告资格 | Account API v1 | `GET /sell/account/v1/subscription`、`GET /kyc`、`GET /privilege`、`GET /program/get_opted_in_programs`、`GET /advertising_eligibility` | scope `sell.account` / `sell.account.readonly` | [account_api_v1.json](https://developer.ebay.com/develop/api/spec/account_api_v1.json) |
| 业务政策（创建 offer 前必须存在 payment / fulfillment / return policy） | Account API v1 | `GET /sell/account/v1/fulfillment_policy`、`GET /payment_policy`、`GET /return_policy`（另有 `POST` 创建、`PUT` 更新、`DELETE` 删除） | scope `sell.account` / `sell.account.readonly`；Inventory API 的 offer 必须引用 business policy | [account_api_v1.json](https://developer.ebay.com/develop/api/spec/account_api_v1.json)、[Inventory API Overview](https://developer.ebay.com/api-docs/sell/inventory/overview.html) |
| 账号设置（rate table / split payouts / combined shipping rules / user preferences） | Account API v2 | `GET /sell/account/v2/rate_table/{rate_table_id}`、`GET /payout_settings`、`GET /combined_shipping_rules`、`GET /user_preferences` 等（共 14 个操作） | scope `sell.account` / `sell.account.readonly`（部分操作 `sell.finances`） | [account_api_v2.json](https://developer.ebay.com/develop/api/spec/account_api_v2.json) |
| 传统用户信息 / 账号信息 | Trading API | `POST GetUser`、`POST GetAccount`、`POST GetUserPreferences` | 传统 API 不用 OAuth scope；User token 通过 `X-EBAY-API-IAF-TOKEN` | [Traditional Sell User Account APIs](https://developer.ebay.com/develop/api/sell/traditional_sell_user_account_apis)、[GetUser 参考](https://developer.ebay.com/devzone/xml/docs/reference/ebay/GetUser.html) |

#### 2.3.3 刊登：publish / update / delete

**Inventory API（现代 REST，推荐）**（base `https://api.ebay.com/sell/inventory/v1`，scope `sell.inventory`；来源：[inventory_api.json](https://developer.ebay.com/develop/api/spec/inventory_api.json)、[Inventory API](https://developer.ebay.com/develop/api/sell/inventory_api)）

| 能力 | 操作名 | HTTP 方法 + 路径 | 说明 |
|---|---|---|---|
| 创建/替换库存商品（SKU） | `createOrReplaceInventoryItem` | `PUT /inventory_item/{sku}` | 发布前的前置；sku 在卖家库存内唯一 |
| 批量创建/替换库存商品 | `bulkCreateOrReplaceInventoryItem` | `POST /bulk_create_or_replace_inventory_item` | 一次最多 25 条 inventory item 记录 |
| 读取库存商品 | `getInventoryItem` | `GET /inventory_item/{sku}` | `sell.inventory.readonly` 或 `sell.inventory` |
| 删除库存商品 | `deleteInventoryItem` | `DELETE /inventory_item/{sku}` | 同时删除该 SKU 的未发布 offer 与单变体 listing 等 |
| 创建库存地点（前置） | `createInventoryLocation` | `POST /location/{merchantLocationKey}` | 卖家至少要有 1 个 location 才能发布 offer |
| 查询库存地点 | `getInventoryLocations` | `GET /location` | — |
| 创建 offer | `createOffer` | `POST /offer` | 关联 marketplace / inventory item / location / category / business policies |
| 批量创建 offer | `bulkCreateOffer` | `POST /bulk_create_offer` | 一次最多 25 个 offer |
| 查询 offer | `getOffer` | `GET /offer/{offerId}` | — |
| 更新 offer | `updateOffer` | `PUT /offer/{offerId}` | 改价 / 改描述 / 改数量等 |
| 删除 offer | `deleteOffer` | `DELETE /offer/{offerId}` | 未发布 offer 永久删除；已发布 offer 则结束对应 listing（多变体仅移除该变体） |
| 发布 offer（上架） | `publishOffer` | `POST /offer/{offerId}/publish` | 生成活跃 listing |
| 批量发布 | `bulkPublishOffer` | `POST /bulk_publish_offer` | 一次最多 25 个未发布 offer |
| 下架（撤回） | `withdrawOffer` | `POST /offer/{offerId}/withdraw` | 结束对应 listing，offer 对象保留并回到未发布状态 |
| 多 SKU（变体）发布/下架 | `publishOfferByInventoryItemGroup` / `withdrawOfferByInventoryItemGroup` | `POST /offer/publish_by_inventory_item_group` / `POST /offer/withdraw_by_inventory_item_group` | 变体 listing |
| 库存商品组（变体） | `createOrReplaceInventoryItemGroup` 等 | `PUT /inventory_item_group/{inventoryItemGroupKey}` | — |
| 获取 listing 费用 | `getListingFees` | `POST /offer/get_listing_fees` | — |
| 把已有 listing 迁移进 Inventory 模型 | `bulkMigrateListing` | `POST /bulk_migrate_listing` | — |

（路径均来自 spec；全部 36 个操作的 `sandboxEnabled=true`（页面内嵌数据）。）

**传统 Trading API（也支持刊登；使用 OAuth User token，无 scope）**（来源：[Traditional Listing APIs](https://developer.ebay.com/develop/api/sell/traditional_listing_apis)、[Authorization](https://developer.ebay.com/develop/guides/sell/authorization)）

| 能力 | 调用名 | 入口 | 说明 |
|---|---|---|---|
| 上架（一口价 / 拍卖） | `AddFixedPriceItem` / `AddItem` | XML：`POST https://api.ebay.com/ws/api.dll`（生产地址待确认，见 2.6 第 13 条；指南仅给 sandbox 示例）；SOAP：`https://api.ebay.com/wsapi`（WSDL） | 需 `X-EBAY-API-CALL-NAME`、`X-EBAY-API-SITEID`、`X-EBAY-API-COMPATIBILITY-LEVEL`、`X-EBAY-API-IAF-TOKEN` 等头 |
| 修改 listing | `ReviseFixedPriceItem` / `ReviseItem` / `ReviseInventoryStatus` | 同上 | 改价 / 改数量等 |
| 下架 | `EndFixedPriceItem` / `EndItem` | 同上 | — |
| 查询 listing | `GetItem` / `GetSellerList` | 同上 | — |
| 刊登费用 / 验证 | `VerifyAddFixedPriceItem` 等 | 同上 | — |

- 注意：Trading API 的 Add 类调用（AddItem、AddFixedPriceItem、AddItems、VerifyAddItem、VerifyAddFixedPriceItem）受调用频率限制，超限会临时禁止刊登并返回 ErrorCode 21919144（[AddFixedPriceItem](https://developer.ebay.com/devzone/xml/docs/reference/ebay/AddFixedPriceItem.html)、[KB 2137](https://developer.ebay.com/support/knowledge-base/2137)）。
- 新 GraphQL Listing API（`/develop/api/sell/listing`）：迁移指南明确「GraphQL API 仅可用于 Trading API 创建的 listing；Inventory API 创建的 listing 必须继续用 Inventory API 操作」（[Modern APIs Migration Guide](https://developer.ebay.com/develop/guides/sell/modern-apis-migration-guide)）。Listing API 提供 `createListing` / `updateListing` / `relistListing` / `endListing` / `bulkUpdateInventory` 等（[Listing Management Guide](https://developer.ebay.com/develop/guides/sell/listing-management)）。

#### 2.3.4 订单拉取

**Fulfillment API**（base `https://apiz.ebay.com/sell/fulfillment/v1`（spec）；scope `sell.fulfillment` / `sell.fulfillment.readonly`；来源：[fulfillment_api.json](https://developer.ebay.com/develop/api/spec/fulfillment_api.json)、[Fulfillment API](https://developer.ebay.com/develop/api/sell/fulfillment_api)）

| 能力 | 操作名 | HTTP 方法 + 路径 | 说明 |
|---|---|---|---|
| 按条件拉取订单列表 | `getOrders` | `GET /order` | 订单资源；限额 100,000 次/天（Order resource 全部方法） |
| 拉取单个订单 | `getOrder` | `GET /order/{orderId}` | — |
| 查询发货记录 | `getShippingFulfillments` | `GET /order/{orderId}/shipping_fulfillment` | — |
| 创建发货记录（回传运单号） | `createShippingFulfillment` | `POST /order/{orderId}/shipping_fulfillment` | 需 `sell.fulfillment` |
| 查询单个发货记录 | `getShippingFulfillment` | `GET /order/{orderId}/shipping_fulfillment/{fulfillmentId}` | — |
| 退款 | `issueRefund` | `POST /order/{order_id}/issue_refund` | scope 为 `sell.finances`；EU/UK 卖家需数字签名 |
| 支付纠纷 | `getPaymentDisputeSummaries` / `getPaymentDispute` / `contestPaymentDispute` / `acceptPaymentDispute` / `addEvidence` 等 | `GET /payment_dispute_summary`、`GET /payment_dispute/{payment_dispute_id}` 等 | scope `sell.payment.dispute` 等（见 spec） |

**传统 Trading API（订单）**：`GetOrders`、`GetItemTransactions`、`GetSellerTransactions`、`CompleteSale`、`AddOrder`、`SendInvoice`（[Traditional Sell Order Management APIs](https://developer.ebay.com/develop/api/sell/traditional_sell_order_management_apis)）。

**异步通知（可选）**：存在 [Notification API](https://developer.ebay.com/develop/api/sell/notification_api)（管理 eBay 异步通知的 topic、destination、subscription、公钥验签）；订单类 topic 细节本次未核实（见 2.6）。

#### 2.3.5 库存更新

| 能力 | API / 操作名 | HTTP 方法 + 路径 | 说明 | 来源 URL |
|---|---|---|---|---|
| 更新 SKU 库存数量/价格（整体替换） | Inventory API — `createOrReplaceInventoryItem` | `PUT /sell/inventory/v1/inventory_item/{sku}` | 重传 quantityAvailable 等字段；scope `sell.inventory` | [inventory_api.json](https://developer.ebay.com/develop/api/spec/inventory_api.json) |
| 批量改价 / 改数量（一次调用仅 1 个 SKU，可更新该 SKU 关联的最多 25 个 offer 的价格/数量） | Inventory API — `bulkUpdatePriceQuantity` | `POST /sell/inventory/v1/bulk_update_price_quantity` | 每个 listing 每自然日最多修订 250 次 | [inventory_api.json](https://developer.ebay.com/develop/api/spec/inventory_api.json) |
| 批量创建/替换库存 | Inventory API — `bulkCreateOrReplaceInventoryItem` | `POST /sell/inventory/v1/bulk_create_or_replace_inventory_item` | — | [inventory_api.json](https://developer.ebay.com/develop/api/spec/inventory_api.json) |
| 读取库存 | Inventory API — `getInventoryItem` / `getInventoryItems` / `bulkGetInventoryItem` | `GET /inventory_item/{sku}` / `GET /inventory_item` / `POST /bulk_get_inventory_item` | — | [inventory_api.json](https://developer.ebay.com/develop/api/spec/inventory_api.json) |
| 传统：改库存/改价 | Trading API — `ReviseInventoryStatus` / `ReviseFixedPriceItem` | 入口同 2.3.3 Trading API（XML / SOAP `https://api.ebay.com/wsapi`） | 受卖家级限流（Revise 类 1200 次/30 秒） | [Traditional Listing APIs](https://developer.ebay.com/develop/api/sell/traditional_listing_apis)、[KB 2137](https://developer.ebay.com/support/knowledge-base/2137) |

#### 2.3.6 结算 / 财务（可选）

**Finances API**（spec base `https://apiz.ebay.com/sell/finances/v1`；scope `sell.finances`；来源：[finances_api.json](https://developer.ebay.com/develop/api/spec/finances_api.json)、[Finances API](https://developer.ebay.com/develop/api/sell/finances_api)）

| 能力 | 操作名 | HTTP 方法 + 路径 |
|---|---|---|
| 交易流水 | `getTransactions` | `GET /transaction` |
| 交易汇总 | `getTransactionSummary` | `GET /transaction_summary` |
| 放款列表 / 单笔放款 | `getPayouts` / `getPayout` | `GET /payout` / `GET /payout/{payout_id}` |
| 放款汇总 | `getPayoutSummary` | `GET /payout_summary` |
| 卖家资金汇总 | `getSellerFundsSummary` | `GET /seller_funds_summary` |
| 转账 | `getTransfer` | `GET /transfer/{transfer_id}` |
| 账单活动（新） | `getBillingActivities` | `GET /billing_activity`（base `https://api.ebay.com/sell/finances/v1/billing_activity`） |
| 订单收益（新） | `getOrderEarnings` / `getOrderEarningsById` / `getOrderEarningsSummary` | `GET /order_earnings`、`GET /order_earnings/{order_id}`、`GET /order_earnings_summary`（scope `sell.finances.earnings.read`） |

- **数字签名要求**：Finances API 全部方法对 EU/UK 卖家必须加数字签名（头：`x-ebay-signature-key`、`Content-Digest`、`Signature`、`Signature-Input`，遵循 RFC9421 / RFC9530）；Fulfillment API 的 `issueRefund` 与 Trading API 的 `GetAccount` 同样在范围内（[Digital Signatures for APIs](https://developer.ebay.com/develop/guides/sell/digital-signatures-for-apis)）。

#### 2.3.7 广告（Marketing API）

**Marketing API** 官方描述：支持 Promoted Listings（广告）、Discounts Manager、Store Email Campaigns 三块（[API 索引页](https://developer.ebay.com/develop/api/sell) 内 `marketing_api` 描述；参考页 [Marketing API](https://developer.ebay.com/develop/api/sell/marketing_api)）。base `https://api.ebay.com/sell/marketing/v1`，scope `sell.marketing` / `sell.marketing.readonly`（[marketing_api.json](https://developer.ebay.com/develop/api/spec/marketing_api.json)）。

| 能力 | 操作名 | HTTP 方法 + 路径 |
|---|---|---|
| 广告活动（Promoted Listings campaign） | `getCampaigns` / `createCampaign` / `getCampaign` / `deleteCampaign` / `endCampaign` / `cloneCampaign` / `getCampaignByName` / `findCampaignByAdReference` | `GET /ad_campaign`、`POST /ad_campaign`、`GET /ad_campaign/{campaign_id}`、`DELETE /ad_campaign/{campaign_id}`、`POST /ad_campaign/{campaign_id}/end` 等 |
| 广告组 | `getAdGroups` / `createAdGroup` / `getAdGroup` / `updateAdGroup` / `suggestBids` / `suggestKeywords` | `GET/POST /ad_campaign/{campaign_id}/ad_group`、`PUT /ad_campaign/{campaign_id}/ad_group/{ad_group_id}` 等 |
| 广告（按 listing / inventory reference） | `createAdByListingId` / `getAds` / `getAd` / `deleteAd` / `updateBid` / `createAdsByInventoryReference` / `bulkCreateAdsByListingId` / `bulkCreateAdsByInventoryReference` / `bulkUpdateAdsBidByListingId` / `bulkUpdateAdsBidByInventoryReference` / `bulkUpdateAdsStatus` 等 | `POST /ad_campaign/{campaign_id}/ad`、`GET /ad_campaign/{campaign_id}/ad`、`POST /ad_campaign/{campaign_id}/ad/{ad_id}/update_bid` 等 |
| 折扣 / 促销（Discounts） | `createItemPromotion` / `getItemPromotion` / `updateItemPromotion` / `deleteItemPromotion` / `getPromotions` 等 | `POST /item_promotion`、`GET/PUT/DELETE /item_promotion/{promotion_id}`、`GET /promotion` 等 |

- 说明：在 2027-01-01 的 Sell API 索引（[develop/api/sell](https://developer.ebay.com/develop/api/sell)）中**未发现**独立名为 "Advertising API" 的卖家 API；卖家广告能力落在 Marketing API。`marketing_beta_api` 属于 Buy APIs（[develop/api/sell](https://developer.ebay.com/develop/api/sell) 索引内描述）。

### 2.4 限流 / 配额与错误响应、重试建议

#### 2.4.1 默认 API 调用限额（按 API / 资源，每日）

来源：[API Call Limits](https://developer.ebay.com/develop/api/sell/api_call_limits)（页面说明：以下为面向个人与小型企业的默认限额，可通过 [Application Growth Check](https://developer.ebay.com/grow/application-growth-check) 申请提高）。

| API | 默认限额 |
|---|---|
| Inventory API | 2,000,000 次/天 |
| Account API | 25,000 次/天 |
| Finances API | 15,000 次/天 |
| Fulfillment API | Order 资源（全部方法）100,000 次/天；`getPaymentDispute` 250,000 次/天；`getPaymentDisputeSummaries` 250,000 次/天；payment_dispute 资源其余方法合计 250,000 次/天 |
| Marketing API | Marketing Promotion API 100,000 次/天；Marketing Ads API 10,000 次/天 |
| Identity API | 5,000 次/天（† 有额外用户限制） |
| Trading API | 5,000 次/天（另受卖家级频率限制，见 2.4.2） |
| Logistics API | 2,500,000 次/天 |
| Post-Order API | Cancellation / Case Management / Inquiry / Return 各 5,000 次/天 |
| Media API | image 200,000 次/天（说明：消费者每小时最多可用总日限额的 10%）；video 5,000 次/天；document 1,000,000 次/天；POST 用户级速率 50 次/5 秒 |
| Analytics API | customer_service_metric 400 次/天；seller_standards_profile、traffic_report 各 100 次/天 |
| Feed API | 100,000 次/天 |
| Notification | 10,000 次/天 |
| Negotiation API | 1,000,000 次/天 |
| Catalog / Charity / Metadata / Taxonomy / Merchandising | 10,000 / 5,000 / 5,000 / 5,000 / 5,000 次/天 |
| Recommendation API | 5,000 次/天 |
| Business Policies API（deprecated） | 5,000 次/天 |
| App Settings & Insight 的 Analytics APIs | 5,000 次/天 |

- **OAuth token 端点限额**（按 `grant_type`，每 24 小时）：`client_credentials` 1,000 次/天；`authorization_code` 10,000 次/天；`refresh_token` 50,000 次/天（[Authorization](https://developer.ebay.com/develop/guides/sell/authorization)）。
- **Trading API 卖家级频率限制**：KB 2137 原文（抓取页面）为「…Listing calls and 1200 Revise Listing calls per 30 seconds, which equates to about 3.5 million calls per 24-hour period」，Revise 类包括 ReviseItem / ReviseFixedPriceItem / ReviseSellingManagerTemplate；超限返回 ErrorCode 21919144（[KB 2137](https://developer.ebay.com/support/knowledge-base/2137)）。Add 类调用（AddItem / AddFixedPriceItem / AddItems / VerifyAddItem / VerifyAddFixedPriceItem）同样受频率限制，超限会临时禁止刊登并返回 ErrorCode 21919144（[AddFixedPriceItem](https://developer.ebay.com/devzone/xml/docs/reference/ebay/AddFixedPriceItem.html)）。Add 类的具体次数在抓取页面中缺失（见 2.6）。
- **Listing 修订上限**：每个 active listing 每自然日最多修订 250 次（[Listing Management Guide](https://developer.ebay.com/develop/guides/sell/listing-management)）。
- **限额查询**：Developer Analytics API `getRateLimits`（`GET /developer/analytics/v1_beta/rate_limit`，client credentials + `api_scope`）查询应用级限额与用量；`getUserRateLimits`（`GET /developer/analytics/v1_beta/user_rate_limit`）查询用户级限额（[developer_analytics_api.json](https://developer.ebay.com/develop/api/spec/developer_analytics_api.json)、[Analytics and Reporting Guide](https://developer.ebay.com/develop/guides/sell/analytics-and-reporting-guide)）。另有 App Insights API `applicationApiRateLimits` / `userApiRateLimits`（[API Call Limits](https://developer.ebay.com/develop/api/sell/api_call_limits) 链接）。
- **GraphQL API**：按 operation 限流；超限返回 HTTP 200 + `extensions.errorCode = RATE_LIMITED`；查询复杂度超限返回 HTTP 422 + `extensions.errorCode = MAX_COMPLEXITY_EXCEEDED`（复杂度上限：query depth 15、总字段 2,000、根字段 11、根字段别名 0）（[API Call Limits](https://developer.ebay.com/develop/api/sell/api_call_limits)）。

#### 2.4.2 错误响应结构（REST）

响应体 `errors` / `warnings` 为 `ErrorData`（= `ErrorType`）数组（[Using eBay RESTful APIs](https://developer.ebay.com/develop/guides/sell/using-ebay-restful-apis)、[Response Status and Error Codes](https://developer.ebay.com/develop/api/sell/error_codes)）：

| 字段 | 类型 | 说明 |
|---|---|---|
| `errorId` | long | 唯一标识错误条件；官方建议应用可把 errorId 作为自定义错误处理算法的标识符 |
| `domain` | string | 服务/应用所在域（如 OAuth、ACCESS、ROUTING） |
| `subDomain` | string | 子域 |
| `category` | ErrorCategory | `APPLICATION` / `BUSINESS` / `REQUEST` |
| `message` | string | 面向用户/开发者的简短消息 |
| `longMessage` | string | 扩展消息 |
| `inputRefIds` | string[] | 关联的请求元素 |
| `outputRefIds` | string[] | 关联的响应元素 |
| `parameters` | ErrorParameter[] | 上下文参数（`name` / `value`） |

- 有 warnings 无 errors 时 HTTP 200；有 errors 时按 HTTP 状态码返回（[Using eBay RESTful APIs](https://developer.ebay.com/develop/guides/sell/using-ebay-restful-apis)）。
- 常用错误码（[Using eBay RESTful APIs](https://developer.ebay.com/develop/guides/sell/using-ebay-restful-apis)、[Response Status and Error Codes](https://developer.ebay.com/develop/api/sell/error_codes)）：
  - 1001 Invalid access token → 401；1002 Missing access token → 400；1003 token type 无效 → 400；1004 token 处理内部错误 → 500；1100 Access denied（权限不足）→ 403
  - **2001 `Too many requests` / `The request limit has been reached for the resource.` / domain `ACCESS` → HTTP 429**
  - 2002 Resource not resolved → 404；2003 Internal error → 500；2004 Invalid request → 400；2005 Personal data transfer threshold reached → 429 章节列出
  - 3001 Request rejected → 400；3002 Malformed request → 400；3003 Resource not found → 404；3004/3005 Internal error → 500/502

#### 2.4.3 429、Retry-After 与重试建议

- **429 已核实**：HTTP 429 Too Many Requests 对应 errorId `2001`（domain `ACCESS`，category `REQUEST`，message "Too many requests"，longMessage "The request limit has been reached for the resource."），另列有 2005（personal data transfer threshold）（[Response Status and Error Codes](https://developer.ebay.com/develop/api/sell/error_codes)、[Using eBay RESTful APIs](https://developer.ebay.com/develop/guides/sell/using-ebay-restful-apis)）。
- **Retry-After**：在本次抓取的所有官方页面中（authorization、using-ebay-restful-apis、api_call_limits、error_codes、sandbox、listing guide、devzone 参考页等）**均未出现** `Retry-After` 或 `X-RateLimit-*` 响应头文档 → **未核实**（见 2.6 第 1 条）。不要把「按 Retry-After 等待」写成已核实的官方契约。
- **重试建议（官方原文）**：
  - Trading API 错误处理：若为 eBay 系统侧错误，应用可原样重试「a reasonable number of times (eBay recommends twice)」；若为发送应用或输入数据问题，**不要重试**，必须先修正请求（[EndItems 参考](https://developer.ebay.com/devzone/xml/docs/reference/ebay/EndItems.html)）。
  - Listing 指南：不要对所有失败使用同一条自动重试策略；先修正阻塞性业务违规再重试；结果不明确的请求先对账状态并遵循各操作的幂等性说明；开发者消息仅作诊断，不应作为分支/展示给终端用户的稳定文本；不要从一个 eBay API 推断另一个 API 的 exactly-once、重试窗口或限流（[Listing Management Guide](https://developer.ebay.com/develop/guides/sell/listing-management)）。
  - 官方没有在已抓取页面中给出 REST 429 的统一退避算法（指数退避 / 抖动等）→ 属于工程自行决定，不要声称官方规定（见 2.6）。

### 2.5 沙箱环境

#### 2.5.1 Sandbox endpoint

| 用途 | Sandbox 地址 | 来源 |
|---|---|---|
| REST 通用规则 | 生产 `https://api.ebay.com` → 沙箱 `https://api.sandbox.ebay.com`（"Generally, the base URI paths are very similar"） | [Using eBay RESTful APIs](https://developer.ebay.com/develop/guides/sell/using-ebay-restful-apis) |
| OAuth 授权页 | `GET https://auth.sandbox.ebay.com/oauth2/authorize` | [Authorization](https://developer.ebay.com/develop/guides/sell/authorization) |
| OAuth token 端点 | `POST https://api.sandbox.ebay.com/identity/v1/oauth2/token` | [Authorization](https://developer.ebay.com/develop/guides/sell/authorization) |
| Identity / Fulfillment（spec 声明） | `https://apiz.sandbox.ebay.com/commerce/identity/v1`、`https://apiz.sandbox.ebay.com/sell/fulfillment/v1` | [identity_api.json](https://developer.ebay.com/develop/api/spec/identity_api.json)、[fulfillment_api.json](https://developer.ebay.com/develop/api/spec/fulfillment_api.json) |
| Marketing API（spec 声明） | `https://api.sandbox.ebay.com/sell/marketing/v1` | [marketing_api.json](https://developer.ebay.com/develop/api/spec/marketing_api.json) |
| Developer Analytics API | `https://api.sandbox.ebay.com/developer/analytics/v1_beta` | [developer_analytics_api.json](https://developer.ebay.com/develop/api/spec/developer_analytics_api.json) |
| Inventory / Account API | spec 未声明 sandbox server；按通用规则为 `https://api.sandbox.ebay.com/sell/inventory/v1`、`/sell/account/v1`（见 2.6） | [inventory_api.json](https://developer.ebay.com/develop/api/spec/inventory_api.json)、[account_api_v1.json](https://developer.ebay.com/develop/api/spec/account_api_v1.json) |
| Trading API（SOAP） | `POST https://api.sandbox.ebay.com/wsapi?callname=GetUser&version=1085&siteid=0`（示例） | [Authorization](https://developer.ebay.com/develop/guides/sell/authorization) |
| Trading API（XML） | `POST https://api.sandbox.ebay.com/ws/api.dll` | [Authorization](https://developer.ebay.com/develop/guides/sell/authorization) |
| 沙箱站点 | `https://sandbox.ebay.com/`（用于验证沙箱 listing） | [eBay Sandbox Overview](https://developer.ebay.com/develop/tools/sandbox) |
| 沙箱登录 | `https://signin.sandbox.ebay.com/ws/eBayISAPI.dll` | [Authorization](https://developer.ebay.com/develop/guides/sell/authorization) |
| 沙箱 API 状态 | `https://developer.ebay.com/support/api-status/sandbox` | [eBay Sandbox Overview](https://developer.ebay.com/develop/tools/sandbox) |

#### 2.5.2 沙箱 keyset / 测试账号 / RuName 申请方式

- **keyset**：Sandbox 与 Production 各自独立的一套 application keyset；必须生成 Sandbox keyset 才能在沙箱调用 API，Production keyset 在沙箱不可用。入口：登录 Developer Program → Application Keys 页 → 在 Sandbox 或 Production 下点 `Create a keyset`（[Get Started](https://developer.ebay.com/develop/guides/sell/get-started-with-ebay-apis)、[eBay Sandbox Overview](https://developer.ebay.com/develop/tools/sandbox)）。
- **RuName**：应用在 Sandbox 与 Production 各有一个 RuName；在 Application Keys → User Tokens → Redirect URL 配置（[Authorization](https://developer.ebay.com/develop/guides/sell/authorization)）。
- **测试用户**：Sandbox 测试用户是仅存在于沙箱的虚拟 eBay 账号；登录 Developer Program → Develop > Tools > eBay Sandbox > Create Test Users（[Create Test Users](https://developer.ebay.com/sandbox/register)）填写注册表单；用户名强制 `TESTUSER_` 前缀、邮箱需唯一、密码 8–64 位且含字母+数字+允许符号之一（`! @ # $ % ^ * - _ + =`）、注册站点应与要测试的 eBay 站点一致（[Get Started](https://developer.ebay.com/develop/guides/sell/get-started-with-ebay-apis)）。建议至少创建 1 个卖家和 1 个买家测试用户（同页）。
- **用户 token**：用 Sandbox 测试用户账号走同意流程（consent），获得的 token 只对 Sandbox 生效；测试完成后需用 Production 凭据与 URL 重走流程获取生产 token（[Authorization](https://developer.ebay.com/develop/guides/sell/authorization)）。
- **Production keyset 前置条件**：启用 Production keyset 前必须先订阅或退出 eBay marketplace account deletion/closure notifications（[Get Started](https://developer.ebay.com/develop/guides/sell/get-started-with-ebay-apis)）。

#### 2.5.3 沙箱限制

- 不要把 Sandbox 用于测试 eBay 服务性能或负载：高调用量可能导致账号服务中断（[Get Started](https://developer.ebay.com/develop/guides/sell/get-started-with-ebay-apis)）。
- 官方建议搜索能力与 metadata 调用在 Production 测试（同页）。
- KB 684 列出的沙箱不支持特性（部分）：Seller dashboard 不工作；Shipping Label Flows 不工作；Selling Manager Pro 自动化偏好不生效；INR 纠纷自动状态更新不完整；部分 ISBN/UPC 映射的 ProductID 在沙箱不可用；ViewItem 计数可能不工作；Premium/Anchor Store 不支持（仅 Basic Store）；CharityIDs 与生产不同；自定义邮件不工作；修改注册邮箱不可用等（[KB 684](https://developer.ebay.com/support/knowledge-base/684)）。
- 沙箱概览页列出防火墙/代理/白名单场景需放行的 IP 段（页面原文列出若干 IP 段；本次抓取该列表被脱敏，具体数值请在页面查看，见 2.6）（[eBay Sandbox Overview](https://developer.ebay.com/develop/tools/sandbox)）。

### 2.6 未核实项 / 待确认清单

1. **429 响应是否带 `Retry-After`（或 `X-RateLimit-*` 头）**
   - 未核实什么：eBay REST API 在 HTTP 429 / errorId 2001 时是否返回 `Retry-After` 头及语义。
   - 为什么没核实到：抓取的官方页面（authorization、using-ebay-restful-apis、api_call_limits、error_codes、sandbox、listing guide、devzone 参考页等）均无 `Retry-After` / `X-RateLimit` 字样；WebSearch 在 developer.ebay.com 也未找到明确文档（第三方博客/SDK 提到但不可作为依据）。
   - 需要什么：在 sandbox 或生产用真实 429 响应抓取响应头，或 eBay 官方支持确认。
2. **Identity / Fulfillment / Finances 的正式 host 是 `apiz.ebay.com` 还是 `api.ebay.com`**
   - 未核实什么：生产调用应使用 spec 声明的 `apiz.ebay.com`，还是指南示例/旧文档的 `api.ebay.com`。
   - 为什么没核实到：新版 spec `servers` 写 `https://apiz.ebay.com{basePath}`（Identity / Fulfillment / Finances），而《Using eBay RESTful APIs》的 URI 示例写 `https://api.ebay.com/sell/fulfillment/v1/order/{orderId}`；两者都来自官方。
   - 需要什么：方法参考页的 Production URI 文本、或实际调用验证、或 eBay 支持确认。
3. **Identity API `getUser` 的路径是 `/user/` 还是 `/user`**
   - 未核实什么：实际调用路径。
   - 为什么没核实到：`identity_api.json`（spec v2.0.0）只声明 `GET /user/`；而页面内嵌的 endpoints 数据同时列出 `GET /user/`（sandboxEnabled=true）与 `GET /user`（sandboxEnabled=false），疑似文档产物。
   - 需要什么：实际调用验证或方法参考页确认。
4. **Trading API Add 类调用的具体频率上限**
   - 未核实什么：KB 2137 中「…Listing calls and 1200 Revise Listing calls per 30 seconds」句首的 Add 类次数缺失。
   - 为什么没核实到：抓取到的 KB 2137 HTML 正文该数字缺失（仅有 Revise 的 1200 次/30 秒与 errorCode 21919144）。
   - 需要什么：在浏览器查看 KB 2137 原文或 eBay 支持确认。
5. **Application access token 能否调用 Sell 侧 API（Inventory / Fulfillment 等）**
   - 未核实什么：client credentials 产出的 Application token 是否被 Sell API 接受。
   - 为什么没核实到：文档只说 Application token 用于「不特定于某个 eBay 用户」的资源，Sell API 的 scope 为 `sell.*`（由 authorization code grant 取得），未见明确「禁止」或「允许」的逐条说明。
   - 需要什么：方法参考页 OAuth scope 小节或 sandbox 实测。
6. **给 keyset 追加新 scope 的官方自助流程**
   - 未核实什么：是否可在 Application Keys 页自助增删 scope，还是需提交申请/联系支持。
   - 为什么没核实到：授权指南只说明 scope 在 keyset 创建时分配、可在 Application Keys 页查看，以及新增 scope 需用户重新 consent；未描述「申请新 scope」流程。
   - 需要什么：登录 Developer Program 查看 Application Keys 页实际操作，或 Developer Technical Support 确认。
7. **Inventory / Account API 的 sandbox host**
   - 未核实什么：`api.sandbox.ebay.com/sell/inventory/v1`、`api.sandbox.ebay.com/sell/account/v1` 是否为官方 sandbox 地址。
   - 为什么没核实到：这两个 API 的 spec `servers` 只声明 Production（`api.ebay.com`）；通用规则说 sandbox 基地址为 `api.sandbox.ebay.com`。
   - 需要什么：方法参考页的 Sandbox URI 或 sandbox 实测。
8. **Finances API 的 sandbox 可用性**
   - 未核实什么：Finances API 是否有 sandbox 环境及地址。
   - 为什么没核实到：finances_api.json 只列生产 server（`apiz.ebay.com` 与 `api.ebay.com/.../billing_activity`）。
   - 需要什么：方法参考页 / sandbox 实测。
9. **是否存在独立的 eBay "Advertising API"（卖家侧）**
   - 未核实什么：卖家广告能力是否只由 Marketing API 提供。
   - 为什么没核实到：Sell API 索引（develop/api/sell）中未出现 "Advertising API"；Marketing API 描述覆盖 Promoted Listings；`marketing_beta_api` 属 Buy APIs。可能存在更名/新入口未在本次抓取范围内。
   - 需要什么：eBay Developer 公告 / API 索引再次确认。
10. **Notification API 的订单相关 topic 与订阅细节**
    - 未核实什么：订单事件推送 topic 名称、payload、订阅与验签流程。
    - 为什么没核实到：本次只确认了 Notification API 存在与官方简介，未展开其 topic 列表与操作。
    - 需要什么：抓取 [Notification API](https://developer.ebay.com/develop/api/sell/notification_api) 参考页与 topic 文档。
11. **「seller id」字段的官方口径**
    - 未核实什么：平台账号服务应把哪个字段当作 seller id（`userId` 还是 `username`）。
    - 为什么没核实到：Identity API `getUser` 响应字段为 `userId`（不可变）、`username`（可改）、`registrationMarketplaceId`、`accountType`、`status` 等，无名为 `sellerId` 的字段；未找到官方对「seller id」的单独定义。
    - 需要什么：官方术语表/账号文档确认，或与业务侧约定以 `userId` 为主键、`username` 为展示名。
12. **沙箱 IP 白名单具体 IP 段**
    - 未核实什么：沙箱概览页列出的 allowlist IP 段数值。
    - 为什么没核实到：本次抓取的页面文本中该列表被脱敏为占位符，未拿到原始 IP。
    - 需要什么：在浏览器打开 [eBay Sandbox Overview](https://developer.ebay.com/develop/tools/sandbox) 查看原始列表。
13. **Trading API 生产环境 XML POST（`/ws/api.dll`）地址**
    - 未核实什么：非 SOAP 的 XML 调用在生产环境的 URL。
    - 为什么没核实到：授权指南只给了 sandbox 示例 `https://api.sandbox.ebay.com/ws/api.dll`（其示例 Host 头写 `api.ebay.com`，前后不一致）；WSDL 的 `soap:address` 只给 SOAP 地址 `https://api.ebay.com/wsapi`。
    - 需要什么：Trading API 调用指南或实测确认。
14. **OAuth refresh token 的官方保证有效期**
    - 未核实什么：refresh token 确切有效期（是否 18 个月）。
    - 为什么没核实到：文档正文只写「long-lived / extended period」；响应示例给出 `refresh_token_expires_in: 47304000` 秒（约 548 天 ≈ 18 个月，为数值换算）；「18 months」文字属于同页 Auth'n'Auth token 小节。
    - 需要什么：eBay 官方支持确认，或长期实测；实现上应按返回字段 `refresh_token_expires_in` 记录。
15. **部分 Finances / Fulfillment 操作的 `eBayUser` scope 语义**
    - 未核实什么：spec 中部分操作 security 同时列出 `eBayUser` scope（如 Finances 的 `getTransactions`、`getPayouts`、`getSellerFundsSummary` 等），其与 `sell.finances` 的关系。
    - 为什么没核实到：spec 仅列出 scope 名与简述，未找到 `eBayUser` 的官方说明文档。
    - 需要什么：eBay 官方 scope 文档或 sandbox 实测。
16. **Sandbox 是否支持全部 Sell 方法（逐个方法）**
    - 未核实什么：每个方法在 sandbox 的实际可用性。
    - 为什么没核实到：新版页面内嵌数据对多数操作标 `sandboxEnabled=true`，但 spec 未声明 sandbox server；未做实测。
    - 需要什么：sandbox 实测或方法参考页的 Sandbox URI。

---

### 2.7 来源清单

- https://developer.ebay.com/develop/guides/sell/authorization
- https://developer.ebay.com/develop/guides/sell/using-ebay-restful-apis
- https://developer.ebay.com/develop/api/sell/api_call_limits
- https://developer.ebay.com/develop/api/sell/error_codes
- https://developer.ebay.com/develop/guides/sell/get-started-with-ebay-apis
- https://developer.ebay.com/develop/tools/sandbox
- https://developer.ebay.com/support/knowledge-base/684
- https://developer.ebay.com/support/knowledge-base/2137
- https://developer.ebay.com/develop/guides/sell/listing-management
- https://developer.ebay.com/develop/guides/sell/modern-apis-migration-guide
- https://developer.ebay.com/develop/guides/sell/digital-signatures-for-apis
- https://developer.ebay.com/develop/guides/sell/analytics-and-reporting-guide
- https://developer.ebay.com/grow/application-growth-check
- https://developer.ebay.com/my/keys
- https://developer.ebay.com/sandbox/register
- https://developer.ebay.com/support/api-status/sandbox
- https://sandbox.ebay.com/
- https://developer.ebay.com/develop/api/sell
- https://developer.ebay.com/develop/api/sell/identity_api
- https://developer.ebay.com/develop/api/sell/inventory_api
- https://developer.ebay.com/develop/api/sell/account_api_v1
- https://developer.ebay.com/develop/api/sell/account_api_v2
- https://developer.ebay.com/develop/api/sell/fulfillment_api
- https://developer.ebay.com/develop/api/sell/finances_api
- https://developer.ebay.com/develop/api/sell/marketing_api
- https://developer.ebay.com/develop/api/sell/developer_analytics_api
- https://developer.ebay.com/develop/api/sell/listing
- https://developer.ebay.com/develop/api/sell/notification_api
- https://developer.ebay.com/api-docs/sell/inventory/overview.html
- https://developer.ebay.com/develop/api/spec/identity_api.json
- https://developer.ebay.com/develop/api/spec/inventory_api.json
- https://developer.ebay.com/develop/api/spec/account_api_v1.json
- https://developer.ebay.com/develop/api/spec/account_api_v2.json
- https://developer.ebay.com/develop/api/spec/fulfillment_api.json
- https://developer.ebay.com/develop/api/spec/finances_api.json
- https://developer.ebay.com/develop/api/spec/marketing_api.json
- https://developer.ebay.com/develop/api/spec/developer_analytics_api.json
- https://developer.ebay.com/develop/api/sell/traditional_listing_apis
- https://developer.ebay.com/develop/api/sell/traditional_sell_user_account_apis
- https://developer.ebay.com/develop/api/sell/traditional_sell_order_management_apis
- https://developer.ebay.com/develop/api/spec/traditional_listing_apis.wsdl
- https://developer.ebay.com/devzone/xml/docs/reference/ebay/AddFixedPriceItem.html
- https://developer.ebay.com/devzone/xml/docs/reference/ebay/EndItems.html
- https://developer.ebay.com/devzone/xml/docs/reference/ebay/GetUser.html
- https://github.com/eBay/ebay-oauth-python-client
- https://github.com/eBay/ebay-oauth-nodejs-client
- https://github.com/eBay/ebay-oauth-java-client
- https://github.com/eBay/ebay-oauth-csharp-client
- https://github.com/eBay/ebay-oauth-android

## 3. TikTok Shop（Open API）

> 核实日期：2027-01-01。来源均为 TikTok Shop Partner Center 官方文档站（`partner.tiktokshop.com/docv2/page/...`）公开页面，通过文档详情接口读取正文后整理。

### 3.1 官方文档链接（primary sources）

| 文档 | URL |
|---|---|
| Partner Center（开发者入口） | https://partner.tiktokshop.com |
| API 概念总览（API 分类、版本说明） | https://partner.tiktokshop.com/docv2/page/64f1990b93f5dc028e35604b |
| Authorization overview（授权与 token API 参考） | https://partner.tiktokshop.com/docv2/page/678e3a3292b0f40314a92d75 |
| Seller authorization guide | https://partner.tiktokshop.com/docv2/page/678e3a344ddec3030b238fa0 |
| Access scope（权限范围） | https://partner.tiktokshop.com/docv2/page/64f19916cb677b0286e76d9d |
| Common parameters（公共参数） | https://partner.tiktokshop.com/docv2/page/678e3a4278f4c20311b8b57e |
| Sign your API request（签名算法） | https://partner.tiktokshop.com/docv2/page/678e3a3d4ddec3030b238faf |
| Rate limits（限流规则） | https://partner.tiktokshop.com/docv2/page/64f1991d64ed2e0295f3d2c0 |
| Common errors（公共错误码） | https://partner.tiktokshop.com/docv2/page/678e3a45786253031531b942 |
| Reauthorize shops（授权续期 / 到期提醒） | https://partner.tiktokshop.com/docv2/page/67dcce3875141c049b7349a7 |
| API versioning | https://partner.tiktokshop.com/docv2/page/64f1991064ed2e0295f3cd32 |
| Sandbox Terms of Service | https://partner.tiktokshop.com/docv2/page/6506bcc7e7071002be1597cc |
| 沙箱限流变更公告（QPH=1000） | https://partner.tiktokshop.com/docv2/page/6a2fcefe4dcf9be6fd930820 |
| 沙箱限流变更公告（QPH=100） | https://partner.tiktokshop.com/docv2/page/6a0ffdce1c4e66e01e6f2362 |
| Create a test seller account（测试卖家账号） | https://partner.tiktokshop.com/docv2/page/686da7797cac2a04985d83a1 |
| Make your first API call（新手接入） | https://partner.tiktokshop.com/docv2/page/686da776c4c6e104a77d0f99 |
| Webhooks 总览 | https://partner.tiktokshop.com/docv2/page/64f1997e93f5dc028e357341 |

API Reference 均为 `https://partner.tiktokshop.com/docv2/page/<document_id>` 形式，下表逐条给出。

### 3.2 OAuth 授权流程

- **授权入口（按市场与授权类型区分，见 Authorization overview 的 "Authorization domains by market" 表）**：
  - Seller（卖家授权）：美国 `https://services.us.tiktokshop.com/open/authorize?service_id={service_id}`；其他市场（ROW）`https://services.tiktokshop.com/open/authorize?service_id={service_id}`。
  - Partner（TAP）：美国 `https://partner.us.tiktokshop.com/open/authorize?service_id={service_id}`；ROW `https://partner.tiktokshop.com/open/authorize?service_id={service_id}`。
  - Creator：`https://shop.tiktok.com/alliance/creator/auth?app_key={app_key}&state={state}`。
  - `service_id` / `app_key` 在 Partner Center 的 App & Service 应用详情页获取。
- **回调**：卖家同意后重定向到应用配置的 Redirect URL，携带 `code`（即 `auth_code`）与 `state`：`{redirect_url}?code={auth_code}&state={state}`；拒绝时 `code=null&error=auth_denied`。`auth_code` **30 分钟内有效、只能用一次**。`state` 官方推荐用于 CSRF 防护（服务端生成、单次使用、回调时校验）。
- **换取 token**：`GET https://auth.tiktok-shops.com/api/v2/token/get`，参数：`app_key`、`app_secret`、`auth_code`、`grant_type=authorized_code`（**注意不是标准 OAuth 的 `authorization_code`**，文档明确说明写错会失败）。
- **刷新 token**：`GET https://auth.tiktok-shops.com/api/v2/token/refresh`，参数：`app_key`、`app_secret`、`refresh_token`、`grant_type=refresh_token`；响应结构与换取 token 相同。
- **有效期**：`access_token` 默认 **7 天**（响应字段 `access_token_expire_in` 为 Unix 时间戳）；`refresh_token` 的有效期等于用户授予的授权时长（`refresh_token_expire_in`，文档未给出固定天数，见未核实项）。
- **token 响应字段**：`access_token`、`access_token_expire_in`、`refresh_token`、`refresh_token_expire_in`、`open_id`、`seller_name`、`seller_base_region`、`user_type`、`granted_scopes`。
  - `user_type` 枚举：0=Seller、1=Creator、2=Partner（旧）、3=Partner（现，TAP）、4/5=Global Selling seller。
- **scope / 权限申请**：分为 Public 与 Custom 两类（Custom 含敏感数据，需在 Partner Center 申请）；具体 scope 在 Partner Center → App & Service → Manage → Manage API 配置/申请。卖家授权时按 scope 勾选同意，token 响应的 `granted_scopes` 返回实际授予的 scope；缺少 scope 会返回业务码 `105005`（Access denied）。
- **调用 API 的认证**：请求需带公共参数 `app_key`、`sign`、`timestamp`（10 位秒级 Unix 时间戳，有效窗口 [当前时间-5 分钟, 当前时间+30 秒]），并在 Header 带 `x-tts-access-token`（202309 及以后版本不再用 query 传 access_token）与 `content-type: application/json`。签名算法：HMAC-SHA256，密钥为 app_secret，待签串 = `app_secret + path + 按 key 升序拼接的 key+value（不含 sign、access_token） + body（非 multipart 时） + app_secret`。来源：Common parameters、Sign your API request。
- **授权生命周期**：到期前 30 天触发 `UPCOMING_AUTHORIZATION_EXPIRATION` webhook（之后每天 00:00 重复直到重新授权）；卖家取消授权触发 `SELLER_DEAUTHORIZATION` webhook。建议本地同时以 `refresh_token_expire_in` 作为兜底。来源：Reauthorize shops。
- **API 基础域名**：官方示例为 `https://open-api.tiktokglobalshop.com`（如 Get Authorized Shops 的 Request Sample）。

### 3.3 关键 endpoint 清单（只写能核实的）

| 能力 | API 名称 | 方法 + 路径 | 说明 | 来源 URL |
|---|---|---|---|---|
| 店铺/账号身份 | Get Authorized Shops | `GET /authorization/202309/shops` | 返回已授权店铺列表：`id`、`name`、`region`、`seller_type`（CROSS_BORDER/LOCAL）、`cipher`（`shop_cipher`，店铺级接口必传）、`code` | https://partner.tiktokshop.com/docv2/page/6507ead7b99d5302be949ba9 |
| 店铺/账号身份 | Get Active Shops | `GET /seller/202309/shops` | 返回该卖家账号下所有 active 店铺的 `id` 与 `region` | https://partner.tiktokshop.com/docv2/page/650a69e24a0bb702c067291c |
| 刊登（创建） | Create Product | `POST /product/202309/products` | 本地店铺商品创建；`AS_DRAFT` 存草稿或 `LISTING` 提交审核；文档提示可能有每日刊登限额（未给出数值） | https://partner.tiktokshop.com/docv2/page/6502fc8da57708028b42b18a |
| 刊登（更新） | Edit Product | `PUT /product/202509/products/{product_id}` | 全量编辑商品 | https://partner.tiktokshop.com/docv2/page/68f597ed028a11048cff9ad7 |
| 刊登（更新） | Partial Edit Product | `POST /product/202509/products/{product_id}/partial_edit` | 局部编辑商品 | https://partner.tiktokshop.com/docv2/page/68f597ee1e45470499ff10f0 |
| 刊登（上下架/删除） | Activate Products | `POST /product/202309/products/activate` | 激活/上架 | https://partner.tiktokshop.com/docv2/page/650306ff5a12ff0294eab4a9 |
| 刊登（上下架/删除） | Deactivate Products | `POST /product/202309/products/deactivate` | 停用/下架 | https://partner.tiktokshop.com/docv2/page/6509de450fcef602bf1d087c |
| 刊登（上下架/删除） | Delete Products | `DELETE /product/202309/products` | 删除商品 | https://partner.tiktokshop.com/docv2/page/6503079ebb2a4d028d515acf |
| 刊登（查询） | Get Product | `GET /product/202309/products/{product_id}` | 商品详情 | https://partner.tiktokshop.com/docv2/page/6509d85b4a0bb702c057fdda |
| 刊登（查询） | Search Products | `POST /product/202502/products/search` | 商品搜索 | https://partner.tiktokshop.com/docv2/page/67b837b685619104a6846369 |
| 库存更新 | Update Inventory | `POST /product/202309/products/{product_id}/inventory/update` | body `skus[].id` + `inventory[].warehouse_id` + `inventory[].quantity`（[0, 999,999]）；另有 `sku_warehouse_stock_update_mode`（INCREMENTAL/FULL）等 | https://partner.tiktokshop.com/docv2/page/6503068fc20ad60284b38858 |
| 订单拉取 | Get Order List | `POST /order/202309/orders/search` | body 可传 `order_status`、`create_time_ge/lt`、`update_time_ge/lt` 等；query 支持 `page_size`（1–100）、`page_token`、`sort_field`（create_time/update_time） | https://partner.tiktokshop.com/docv2/page/650aa8094a0bb702c06df242 |
| 订单拉取 | Get Order Detail | `GET /order/202507/orders?ids=...` | 一次最多 50 个订单 ID，返回订单状态、支付、价格税费、包裹与收货地址等 | https://partner.tiktokshop.com/docv2/page/6894134ba28e5204961601a5 |
| 发货回传 | Update Order Shipping Info | `POST /fulfillment/202309/orders/{order_id}/shipping_info/update` | body：`tracking_number`、`shipping_provider_id`；须在发货后 72 小时内提交 | https://partner.tiktokshop.com/docv2/page/650ab7c40fcef602bf346f3a |
| 结算/财务 | Get Payments | `GET /finance/202605/payments` | 按日期范围查询店铺自动付款记录（对账用） | https://partner.tiktokshop.com/docv2/page/6a27b22ba6ff06049bbbd584 |
| 结算/财务 | Get Statements | `GET /finance/202611/statements` | 按日期范围/支付状态查询日结账单；仅 2023-07-01 之后数据 | https://partner.tiktokshop.com/docv2/page/6b336c3d2daa5902b0227854 |
| 结算/财务 | Get Seller Financial Transactions | `GET /finance/202309/withdrawals` | 卖家资金流水（按交易类型过滤） | https://partner.tiktokshop.com/docv2/page/650a675af1fd3102b925d283 |
| 结算/财务 | Transactions by Order / by Statement / Unsettled Transactions | `202501` / `202501` / `202507` 版本 | 订单级/SKU 级结算明细与未结算明细，入口见 Finance API overview | https://partner.tiktokshop.com/docv2/page/650b1f13c16ffe02b8012c2e |
| 广告 | —（TikTok Shop Open API 未提供广告类目） | — | API 分类清单（Product/Order/Fulfillment/Return & Refund/Logistics/Promotion/Finance/Seller/Authorization/Events/Data Reconciliation/Supply Chain）不含广告；Promotion API 是促销活动而非广告。TikTok 广告需走 TikTok Ads Manager 独立 API（本调研未核实） | https://partner.tiktokshop.com/docv2/page/64f1990b93f5dc028e35604b |

补充（从 API Reference 目录核实到的相关端点，仅列名称与路径片段，详情未逐一核实）：
- Global 商品：`POST /product/{version}/global_products`（Create Global Product，doc 6509de61bace3e02b7489cba）、Publish Global Product（650a64d6defece02be678fd6）、Edit Global Product（6509e1bcc16ffe02b8dc3cd7）、Delete Global Products（650a116fdefece02be5ebbb6）、Update Global Inventory（650a11d0defece02be5ec7a6）。
- 价格：Update Price（650307de5a12ff0294eac8b0）。
- Webhooks：Order status change（650300b8a57708028b430b4a）、Product status change（650956aff1fd3102b90b6261）、Seller deauthorization（65095746defece02be4d749d）、Upcoming authorization expiration（6509579c0fcef602bf11312c）等。

### 3.4 限流 / 配额与错误响应、重试建议

- **动态 QPS 分配**：没有统一的固定 QPS 查询接口；有效容量取决于授权店铺规模、API 资源类型（endpoint 分级）、实时平台负载与平台级保护规则；endpoint 文档若给出具体限制则以 endpoint 文档为准。来源：Rate limits。
- **容量规划基线（官方给的保守起始值，非保证配额，按 App ID × 已授权店铺）**：重型写/复杂分析 0.2–1 req/s；标准写 1–3 req/s；标准读/同步 3–10 req/s；轻量读/批量 5–20 req/s。建议从低值起，每 10–15 分钟提升 20–30%，遇限流/延迟升高立即停止爬坡。
- **隔离维度**：最小店铺级隔离单元为 `App ID × Authorized Shop`；另有 `App ID × endpoint` 级、endpoint 平台保护级、滥用/安全/网络保护级。
- **限流信号**：HTTP `429`；业务码 `36009002`（Too many requests）；两者同时出现最常见。`503` 不是限流（服务过载/不可用，应短等待后重试）。
- **重试建议（官方）**：`wait = max(Retry-After, min(base_delay * 2^retry_count + jitter, cap))`；有 `Retry-After`（秒或 HTTP 日期）时以其为最小等待；无 `Retry-After` 时 `base_delay=1s`；上限 `cap` 例如 60s；jitter 0–500ms；`max_retry_count` 例如 5，超过则告警或降级。写操作要幂等。
- **沙箱限流**：沙箱店铺按小时限流，统一 **QPH = 1000**（超限：HTTP 429 + `36009037`）；另一份 changelog 写的是 App 级 QPH 100（超限 429）——两份公告口径不一致（见未核实项）。
- **非活跃卖家/店铺访问控制（2026-07-20 生效）**：店铺/卖家状态为 `DEACTIVATED`、`REJECTED`、`WITHDRAW`、`CLOSING` 时请求被拒（401 + `36009043` 店铺 / `36009044` 卖家）；仅 `NEW_CREATE`、`PENDING`、`ACTIVE` 允许访问。
- **常见错误码（节选）**：`105005` scope 不足；`105002` token 过期；`106001` sign 无效；`36009004` 缺签名/缺凭证/参数错误（同一码复用于多种校验失败，需结合 message）；`106013` 缺 `shop_cipher`；`36009033` IP 不在白名单；`36009007` 超时；`36009014/36009004` 无效 API 版本。来源：Common errors。

### 3.5 沙箱环境

- **Development Shop Sandbox**：Partner Center → Development Kits → Development Shops 创建测试卖家账号；分「核心功能账号」（可测商品刊登、订单更新、履约）与「全功能账号」（含支付与买家侧流程，需要测试买家账号与支付/卡信息）；测试账号绑定后不可撤销。来源：Create a test seller account。
- **沙箱能力（Sandbox Terms of Service 列举）**：运营测试店铺、创建/更新/下架/删除商品、获取订单列表、安排发货、打印面单等模拟环境。来源：Sandbox Terms of Service。
- **API Testing Tool**：https://partner.tiktokshop.com/dev/api-testing-tool （API 概念总览提及）。
- **沙箱限流**：QPH=1000（429/36009037）见上；另有 App 级 QPH=100 的公告。
- **沙箱域名**：本次核实的文档未给出独立的沙箱域名/主机（未核实）。

### 3.6 未核实项 / 待确认清单

1. **未核实**：refresh token 的具体有效期天数。文档只写 `refresh_token_expire_in`「等于用户授予的授权时长」，未给出固定天数；需以实际授权页或 Partner Center 说明确认。
2. **未核实**：沙箱是否使用独立 API 域名/主机。已核实的文档中只出现生产示例域名 `open-api.tiktokglobalshop.com`。
3. **待确认**：沙箱限流两份公告不一致——`6a2fcefe...` 写 QPH=1000/`36009037`，`6a0ffdce...` 写 App 级 QPH=100。需确认以哪份为准（或分别对应不同时间点）。
4. **未核实**：各具体 endpoint 的固定 QPS 数值。官方采用动态配额且未在 endpoint 文档给出固定值。
5. **未核实**：TikTok Shop 广告 API。Open API 分类中无广告类目；TikTok Ads Manager / Marketing API 属另一平台，本次未核实。
6. **未核实**：每日刊登限额的具体数值（Create Product 文档只提示 "Daily listing limits may apply"）。
7. **未核实**：应用审核、scope 申请（Custom scope）的时效与资质要求。
8. **未核实**：Webhook 回调的签名/验签机制（本次只核实了事件类型与订阅方式）。
9. **未核实**：Global 商品各 API 的完整路径与参数（只核实到名称与部分 document_id）。
10. **未核实**：沙箱可测 API 的完整清单（core / full function 账号的边界只看到概述）。

## 4. Temu（Open API）

> 核实日期：2027-01-01。来源均为 Temu Partner Platform 官方文档（`partner.temu.com/documentation?menu_code=...`）。注意：Temu 的 API Reference 单接口详情页（doc_type=2）对未登录访客不返回内容（访问受限），本节的接口名与路径线索来自官方指南文档与文档目录；单接口字段级详情标注为「未核实」。

### 4.1 官方文档链接（primary sources）

| 文档 | URL |
|---|---|
| Partner Platform（Global）文档入口 | https://partner.temu.com/documentation |
| Partner Platform（US / EU） | https://partner-us.temu.com/ 、https://partner-eu.temu.com/ |
| Seller Authorization Guide（卖家授权指南） | https://partner.temu.com/documentation?menu_code=1e91f4383a8340c2b98780acc34fa6ec |
| Authorize and Authorization Callback（授权与回调） | https://partner.temu.com/documentation?menu_code=f7cc73be98ad431a8883c5bf73f40023 |
| Endpoints and Request Method（域名与方法） | https://partner.temu.com/documentation?menu_code=8311de2b2d434e4d805e88413ab815d8 |
| Common Parameters（公共参数） | https://partner.temu.com/documentation?menu_code=6e2b879dff9c424cbde669bf7100d1b7 |
| Signature Method for API request（签名算法） | https://partner.temu.com/documentation?menu_code=4a821c90d06442a09e061b0d4316fbf3 |
| Python 签名示例 | https://partner.temu.com/documentation?menu_code=89e9f25227e5496bbbd894cbfac9c4fa |
| Rate Limiting Rules（限流规则） | https://partner.temu.com/documentation?menu_code=f2b9f4e869784b46804fe37cea6af1c0 |
| Common Error Codes（公共错误码） | https://partner.temu.com/documentation?menu_code=3420761d5dbd4d409f0e41b67634808a |
| Sandbox Test Shops（需登录，访客 403） | https://partner.temu.com/documentation?menu_code=9cf457c922fe4b33b93c23ab1d8b15d0 |
| How to release product（商品发布指南） | https://partner.temu.com/documentation?menu_code=0366595cb7a840bcbde5ae1f24657d69 |
| Product Publishing API V3 Integration Guide | https://partner.temu.com/documentation?menu_code=d2be183c4ebe4f06b232792f0ee53310 |
| Add Products Guide V2.0 | https://partner.temu.com/documentation?menu_code=ea85c857a38d42a7a22fb6779776b166 |
| Product Update Guide（商品更新） | https://partner.temu.com/documentation?menu_code=3004a9a4b019486693fca8300e6825fb |
| Inventory Management Guide（库存） | https://partner.temu.com/documentation?menu_code=3771bcef97e54c418c1039862ebacd09 |
| Product Listing and Delisting Guide（上下架状态） | https://partner.temu.com/documentation?menu_code=6122fb56a7754a0fa52bb422400cab71 |
| Order Guide（订单模型与状态） | https://partner.temu.com/documentation?menu_code=2cb711b65e24436e8df056ba23b9ee79 |
| Order Retrieve and Management（订单查询） | https://partner.temu.com/documentation?menu_code=cddf095de18d4ee688c36c8c918a2cd5 |
| Order Fulfillment Guide（履约/发货） | https://partner.temu.com/documentation?menu_code=9ae477cc6fcf477696fbbcede0769825 |
| Return and Refund Guide（退货退款） | https://partner.temu.com/documentation?menu_code=03d26aec38a84ce5bc0e314359621c20 |
| Ads Introduction（广告 API 列表） | https://partner.temu.com/documentation?menu_code=be630d94cf2748c5a8544b50783296be |
| Webhook Integration Guide | https://partner.temu.com/documentation?menu_code=c4684d731f944e96b117dd8203724da2 |
| The event of webhook（事件字段） | https://partner.temu.com/documentation?menu_code=0cc16b077a3343d08e87bc3c0a7593a8 |

### 4.2 OAuth 授权流程

- **授权主体区分**：跨境卖家（Crossborder）与本地卖家（Local）在不同后台授权——跨境 US：`https://agentseller.temu.com/open-platform/system-manage/client-manage`；跨境 EU：`https://agentseller-eu.temu.com/open-platform/system-manage/client-manage`；本地 US：`https://seller.temu.com/open-platform/client-manage`；本地 EU：`https://seller-eu.temu.com/open-platform/client-manage`。来源：Seller Authorization Guide。
- **授权方式（三种）**：
  1. **Manual Authorization**：卖家在 Seller Center 手动授权并勾选权限（即 API scope），完成后系统直接显示 access_token，卖家复制给应用；开发者保存该 token。
  2. **Callback Authorization（推荐）**：卖家授权后，Temu 把 `code` 回调到应用预先在 Partner 平台配置的 `redirect_url`；应用后端用 `code` 调 `bg.open.accesstoken.create` 换取 `accessToken`、`mallId`、`expiredTime`、`apiScopeList` 等。
  3. **In-app Authorization（Lauch Soon）**：应用内发起授权，用 Temu 授权 URL + 回调机制。
- **应用内授权 URL 构造（文档给出 US 例）**：`https://seller.temu.com/open-platform/client-manage/authorization?appKey=XXX&redirect_uri=XXX&state=XXX`（使用对应站点 Seller Center 域名；`state` 可透传自定义参数并在回调原样返回）。来源：Seller Authorization Guide。
- **回调参数**：`app_key`、`callback_host`、`code`、`state`；示例 `callback_host=openapi-b-us.temu.com`。来源：Seller Authorization Guide。
- **换取 token 的 API**：`bg.open.accesstoken.create`（文档给出请求示例：`type=bg.open.accesstoken.create`、`app_key`、`code`、`access_token`（首次调用时 token 等于 code）、`data_type=JSON`、`timestamp`、`sign`）。响应 `result`：`accessToken`、`mallId`、`expiredTime`（Unix 秒级时间戳）、`apiScopeList`（该 token 可调用的 API 清单）、`appSubscribeEventCodeList`、`appSubscribeStatus`。来源：Authorize and Authorization Callback。
- **refresh token**：在已核实的文档与文档目录中**未发现 refresh token 机制或刷新接口**；错误码 `3000034` 提示「access_token is expired or have been refreshed, please contact seller to share the new access_token with you」——即 token 失效后需卖家重新授权/重新提供 token。另有 `bg.open.accesstoken.info.get` 用于查询 token 信息。来源：Common Error Codes、文档目录。
- **token 有效期**：`bg.open.accesstoken.create` 响应返回 `expiredTime`，但可访问文档未给出固定时长（未核实）。
- **scope / 权限**：卖家授权时勾选权限，对应 token 的 `apiScopeList`；调用未授权接口返回 `3000032`（access_token don't have this api access）；应用侧需在 Partner 平台为 app_key 申请对应 API 权限（`3000021/3000027` 表示 app_key 无该接口权限）。来源：Common Error Codes。
- **公共参数与签名（所有请求，POST JSON body）**：`type`（接口名，如 `bg.order.list.v2.get`）、`app_key`、`timestamp`（10 位秒级，允许 ±300 秒）、`sign`、`access_token`、`data_type=JSON`、`version`（可选，默认 V1）。签名：MD5（`sign_method = md5`），把所有参数按 key ASCII 升序拼成 `key+value` 字符串，首尾拼上 `app_secret`，MD5 后转大写。来源：Common Parameters、Signature Method、Python 签名示例。

### 4.3 关键 endpoint 清单（只写能核实的）

> 说明：Temu 的「接口名」（`type` 字段）在文档目录与指南中可核实；单接口的完整请求/响应 schema 因 API Reference 页面需登录，标注「未核实」。所有请求均为 `POST` 到对应站点 host 的 `/openapi/router`。

| 能力 | 接口名（type） | 说明 | 来源 URL |
|---|---|---|---|
| 基础域名 | — | 生产：US `https://openapi-b-us.temu.com/openapi/router`；EU `https://openapi-b-eu.temu.com/openapi/router`；Global（墨西哥、日本等）`https://openapi-b-global.temu.com/openapi/router`；全部使用 POST | https://partner.temu.com/documentation?menu_code=8311de2b2d434e4d805e88413ab815d8 |
| 店铺/账号身份 | `bg.open.accesstoken.create` | 用授权 code 换 accessToken / mallId / expiredTime / apiScopeList | https://partner.temu.com/documentation?menu_code=f7cc73be98ad431a8883c5bf73f40023 |
| 店铺/账号身份 | `bg.open.accesstoken.info.get` | 查询 token 信息（含 `authEventCodeList` 事件订阅状态） | https://partner.temu.com/documentation?menu_code=c4684d731f944e96b117dd8203724da2 |
| 店铺/账号身份 | `temu.local.mall.tags.get` | 店铺（mall）标签查询（仅从文档目录核实到接口名） | https://partner.temu.com/documentation?menu_code=fb16b05f7a904765aac4af3a24b87d4a |
| 刊登（创建） | `temu.local.goods.v3.add` | 商品发布 V3（文档称 "Add Products API V3.0 is now Live"）；请求含 `request.goodsBasic`（`externalGoodsId`、`goodsName`、`extCatName`、`goodsDesc`、`goodsCarouselImage`、`detailImage` 等） | https://partner.temu.com/documentation?menu_code=d2be183c4ebe4f06b232792f0ee53310 |
| 刊登（创建） | `temu.local.goods.v2.add` | V2 商品发布（推荐 V2 接口组） | https://partner.temu.com/documentation?menu_code=ea85c857a38d42a7a22fb6779776b166 |
| 刊登（创建） | `bg.local.goods.add` | V1 商品创建（Legacy） | https://partner.temu.com/documentation?menu_code=0366595cb7a840bcbde5ae1f24657d69 |
| 刊登（更新） | `bg.local.goods.partial.update` | 商品局部更新（官方推荐）；`bg.local.goods.update` 为全量更新（未提交字段会被清空） | https://partner.temu.com/documentation?menu_code=3004a9a4b019486693fca8300e6825fb |
| 刊登（上下架/删除） | `bg.local.goods.sale.status.set` | 商品上下架状态设置（从授权 scope 列表与文档目录核实到接口名） | https://partner.temu.com/documentation?menu_code=f7cc73be98ad431a8883c5bf73f40023 |
| 刊登（上下架/删除） | `temu.local.goods.delete` | 删除商品（文档目录核实到接口名） | https://partner.temu.com/documentation?menu_code=fb16b05f7a904765aac4af3a24b87d4a |
| 刊登（查询） | `bg.local.goods.detail.query` / `bg.local.goods.list.query` / `bg.local.goods.publish.status.get` / `bg.local.goods.sku.list.query` / `temu.local.goods.sku.list.query` | 商品详情/列表/发布状态/SKU 列表与状态查询 | https://partner.temu.com/documentation?menu_code=6122fb56a7754a0fa52bb422400cab71 |
| 库存更新 | `bg.local.goods.stock.edit` | 全量更新：`skuStockTargetList`（`skuId` + `stockTarget`）；增量更新：`skuStockChangeList`（`skuId` + `stockDiff`，可为负）；支持 `requestUniqueKey` 做幂等；同一 SKU 不能同时全量与增量；库存查询用 `bg.local.goods.sku.list.query` | https://partner.temu.com/documentation?menu_code=3771bcef97e54c418c1039862ebacd09 |
| 订单拉取 | `bg.order.list.v2.get` | 按 `updateTime` 增量轮询订单，分页需翻完所有页 | https://partner.temu.com/documentation?menu_code=cddf095de18d4ee688c36c8c918a2cd5 |
| 订单拉取 | `bg.order.detail.v2.get` | 订单详情 | https://partner.temu.com/documentation?menu_code=cddf095de18d4ee688c36c8c918a2cd5 |
| 订单拉取 | `bg.order.shippinginfo.v2.get` / `bg.order.decryptshippinginfo.get` | 收货地址信息 / 解密完整收货地址 | https://partner.temu.com/documentation?menu_code=cddf095de18d4ee688c36c8c918a2cd5 |
| 发货回传 | `bg.logistics.shipment.v2.confirm` / `bg.logistics.shipment.sub.confirm` / `bg.logistics.shipment.v2.get` | 自发货（Self-Fulfilled）确认发货 / 子单确认 / 查询 | https://partner.temu.com/documentation?menu_code=9ae477cc6fcf477696fbbcede0769825 |
| 发货（Buy-Shipping） | `bg.logistics.warehouse.list.get`、`bg.logistics.shippingservices.get`、`bg.logistics.shipment.create`、`bg.logistics.shipment.result.get`、`bg.logistics.shipment.update`、`bg.logistics.shipment.document.get`、`bg.order.unshipped.package.get` | 平台面单：查仓库→查推荐渠道→下单→查结果（异步）→重试→取面单 URL（10 分钟过期） | https://partner.temu.com/documentation?menu_code=9ae477cc6fcf477696fbbcede0769825 |
| 结算/财务 | `temu.order.amount.v3.query` / `temu.order.amount.v2.query` / `bg.order.amount.query` | 仅核实到「订单金额查询」；**未找到独立的结算/账单/对账 API 文档**（见未核实项） | https://partner.temu.com/documentation?menu_code=49ab02414b9a41a783d2fbb129109620 |
| 广告 | `temu.searchrec.ad.roas.pred`、`temu.searchrec.ad.reports.mall.query`、`temu.searchrec.ad.reports.goods.query`、`temu.searchrec.ad.create`、`temu.searchrec.ad.detail.query`、`temu.searchrec.ad.log.query`、`temu.searchrec.ad.goods.create.query`、`temu.searchrec.ad.modify`、`temu.searchrec.ad.batch.modify` | 广告 ROAS 建议、店铺/商品级报表、创建/查询/修改活动、批量修改（非原子、限流 1 请求/5 秒）；广告后台 https://us.ads.temu.com | https://partner.temu.com/documentation?menu_code=be630d94cf2748c5a8544b50783296be |
| 退货退款 | `bg.aftersales.aftersales.list.get`、`bg.aftersales.parentaftersales.list.get`、`temu.aftersales.parentaftersales.detail.get`、`bg.aftersales.parentreturnorder.get`、`temu.aftersales.refund.issue`、`temu.aftersales.upload.returnlabel` 等 | 官方限制：不支持拒绝退货请求、不支持部分退款或拒绝退款、不支持申诉 | https://partner.temu.com/documentation?menu_code=03d26aec38a84ce5bc0e314359621c20 |
| 促销 | `bg.promotion.activity.query`、`bg.promotion.activity.goods.enroll`、`bg.promotion.activity.goods.update` 等 | 促销活动查询与报名/改价 | https://partner.temu.com/documentation?menu_code=43785b5858214a4a97d9bf459d6b73cd |
| Webhook 事件 | `bg_order_status_change_event`、`bg_trade_logistics_address_changed`、`bg_aftersales_status_change`、`bg_cancel_order_status_change` | 需在 Partner 平台订阅、卖家授权、并调用 `bg.tmc.message.update` 订阅；回调必须 HTTPS，配置需审批（最长约一周） | https://partner.temu.com/documentation?menu_code=0cc16b077a3343d08e87bc3c0a7593a8 |

### 4.4 限流 / 配额与错误响应、重试建议

- **限流**：官方 Rate Limiting Rules 文档写明「每个 app_key 的初始限流通常为 **20 requests/second (QPS)**」，且规则可动态调整，需要提额时通过文档给出的邮箱或渠道联系 Temu。更细的每接口限流规则「在各接口文档中」（需登录，未核实）。
- **广告批量接口单独限流**：`temu.searchrec.ad.batch.modify` 明确为 1 请求/5 秒（非原子，允许部分成功）。来源：Ads Introduction。
- **限流错误码**：`4000004 RATE_LIMIT_EXCEED_EXCEPTION`（"The request exceeds the rate limit threshold."）。
- **常见错误码（节选）**：`1000000` SUCCESS；`2000000` BUSINESS_EXCEPTION；`3000000` BAD_PARAMS；`3000001` SIGN_UNVALID；`3000011/3000012` timestamp 非法/过期（> 当前时间 +300s 视为非法）；`3000019–3000028` app_key 缺失/不存在/无权限/被暂停；`3000030–3000034` access_token 缺失/不存在/无权限/与 app_key 不匹配/过期；`3000040` 缺 sign；`4000000` SYSTEM_EXCEPTION；`5000000` AUTHORIZE_NOT_ALLOW；`5000002` NOT_SUPPORT_STAGING_ENV；`5000003` NOT_IN_IP_WHITE_LIST；`7000000` BUSINESS_SERVICE_ERROR。
- **重试建议**：官方文档未给出统一的重试/退避算法（未核实）；从错误码语义可确定：`4000004`（限流）与 `4000000/7000000`（系统/业务异常）可重试，`3000001/3000011/3000012/3000013/3000014/3000019–3000040/5000003` 等参数/鉴权类错误不应重试；写操作需带幂等（如 `requestUniqueKey`，见库存接口）。

### 4.5 沙箱环境

- 文档目录中存在 **Sandbox Test Shops** 文档（menu_code `9cf457c922fe4b33b93c23ab1d8b15d0`），但**访客访问返回 403（Forbidden for Visitor）**，需开发者账号登录后查看。
- 官方 Python 签名示例提到「使用 Sandbox Test Shops 环境下的测试应用与测试店铺调用 Temu API」，示例中使用的端点是 Global 生产域名 `https://openapi-b-global.temu.com/openapi/router`。
- 错误码 `5000002 NOT_SUPPORT_STAGING_ENV` 表明存在 staging 环境校验。
- 沙箱具体域名、测试店铺申请流程、沙箱与生产的差异：**未核实**（文档需登录）。

### 4.6 未核实项 / 待确认清单

1. **未核实**：各 API Reference 单接口（doc_type=2）的请求/响应字段与逐接口限流规则——Temu 文档站对未登录访客不返回 API Reference 内容（只返回空结果），需开发者账号登录后核实。
2. **未核实**：access_token 的有效期时长。`bg.open.accesstoken.create` 响应有 `expiredTime`，但可访问文档未给出固定时长。
3. **待确认**：是否存在 refresh token / 刷新接口。可访问文档与文档目录中均未发现；错误码 `3000034` 暗示 token 失效需卖家重新提供。需登录文档确认。
4. **未核实**：沙箱环境域名、测试店铺申请流程与限制（Sandbox Test Shops 文档 403）。
5. **未核实**：结算/财务 API。文档目录中未发现独立的结算/账单/对账 API，只有订单金额查询（`temu.order.amount.v3.query` 等）。
6. **未核实**：广告 API 的字段级细节与限流（仅核实到接口名、功能描述与批量接口 1 请求/5 秒）。
7. **未核实**：提额的官方流程细节（文档只给联系邮箱/渠道）。
8. **未核实**：API 版本与 sunset 政策细节（错误码 `3000004` 提到 type 可能 sunset，但具体版本策略未核实）。
9. **未核实**：Webhook 回调的验签机制。
10. **未核实**：EU/Global 站点的应用内授权 URL 变体（文档只给 US 示例 `seller.temu.com`；推测 EU 为 `seller-eu.temu.com`，未核实）。
11. **未核实**：`temu.local.goods.v3.add` 与 V2 接口的完整字段/必填项细节（只读到 V3 指南的前半部分）。

## 5. 汇总：接入建议与未核实项

### 5.1 对 M1 平台账号服务 / PlatformAdapter 的接入建议

1. **授权与 token 生命周期按平台分策略**（`credential` 建议字段：`platform`、`shop_id`、加密的 `access_token` / `refresh_token`、`access_token_expires_at`、`refresh_token_expires_at`、`granted_scopes`、`external_account_id`、`status`、`last_refreshed_at`）：
   - **Amazon**：access token 约 1 小时；refresh token 需卖家每 365 天再授权（官方在到期前 30 天发提醒邮件）；client secret 每 180 天轮换（平台级，不是店铺级）；新增/变更角色后最长 60 分钟生效。
   - **eBay**：access token 示例 7200 秒；refresh token 以响应字段 `refresh_token_expires_in` 为准（示例约 548 天）；卖家改用户名/密码会撤销 refresh token → 需要失效告警 + 重新授权引导；token 端点有按 grant_type 的每日限额（`refresh_token` 50,000 次/天）。
   - **TikTok Shop**：access token 默认 7 天；refresh token 有效期 = 授权时长（`refresh_token_expire_in`）；到期前 30 天 `UPCOMING_AUTHORIZATION_EXPIRATION` webhook（每日 00:00 重复），`SELLER_DEAUTHORIZATION` webhook 需停用该店铺调用；`auth_code` 30 分钟一次性；`grant_type` 必须为 `authorized_code`（不是 `authorization_code`）。
   - **Temu**：可核实范围内没有 refresh token 机制；token 失效返回 `3000034`，需卖家重新授权并提供新 token。建议把 Temu 的「token 健康」做成失效检测 + 重新授权引导，而不是自动刷新。
2. **每个平台一个独立签名器**（放在 `adapter` 层，不放进通用 OAuth 模块）：
   - Amazon：`x-amz-access-token` + `x-amz-date` + `host` + `user-agent`（必填，≤500 字符）；
   - eBay：`Authorization: Bearer <token>`；token 端点 Basic 认证；
   - TikTok：`sign`（HMAC-SHA256，待签串 = `app_secret + path + 排序后的 key+value + body + app_secret`）+ `x-tts-access-token` 头 + `timestamp`（[now-5min, now+30s]）；
   - Temu：`sign`（MD5 大写，`app_secret + 按 key ASCII 升序的 key+value + app_secret`）+ `access_token` 放 body + `timestamp`（±300 秒），所有请求 POST JSON 到 `/openapi/router`。
3. **区域 / 域名路由**：Amazon 按 marketplace 选 NA / EU / FE 端点；eBay 各 API host 不同（`api.ebay.com` / `apiz.ebay.com` 差异待核实）；TikTok 单一 host；Temu 按店铺站点选 US / EU / Global 三个 host。
4. **配额与限流（`quota` 模块）按平台配置维度与响应信号**：
   - Amazon：token bucket per (operation × seller+app)；响应头 `x-amzn-RateLimit-Limit`（best-effort，可能不存在）；
   - eBay：按 API / 资源的每日配额（Inventory 2,000,000/天、Account 25,000/天、Finances 15,000/天、Fulfillment Order 资源 100,000/天…），另有 token 端点每日限额；429 = errorId `2001`；
   - TikTok：动态 QPS，按 App ID × 已授权店铺隔离；429 或业务码 `36009002`；官方退避公式 `wait = max(Retry-After, min(base_delay * 2^retry_count + jitter, cap))`（base 1s、cap 60s、jitter 0–500ms、max 5 次）；
   - Temu：每 app_key 初始 20 QPS（可申请提额）；限流错误码 `4000004`；广告批量接口 1 请求/5 秒。
5. **`PlatformAdapter` 能力映射（对应架构详细设计 §6）**：

| 接口方法 | Amazon | eBay | TikTok Shop | Temu |
|---|---|---|---|---|
| `publish_listing` / `update_listing` / `delete_listing` | Listings Items（put / patch / delete）+ Feeds `JSON_LISTINGS_FEED` | Inventory API（inventory_item / offer / publishOffer / withdrawOffer） | Create / Edit / Partial Edit Product + Activate / Deactivate / Delete | goods.v3.add / v2.add / partial.update / update / sale.status.set / delete |
| `fetch_listing_status` | Listings Items `getListingsItem` / `searchListingsItems` | `getInventoryItem` / `getOffer` | Get Product / Search Products | `bg.local.goods.publish.status.get` / `bg.local.goods.detail.query` |
| `update_inventory` | Listings Items `patchListingsItem`（`fulfillment_availability`）或 Feeds | Inventory API `createOrReplaceInventoryItem` / `bulkUpdatePriceQuantity` | Update Inventory | `bg.local.goods.stock.edit` |
| `fetch_orders` | Orders v2026-01-01 `searchOrders` / `getOrder` | Fulfillment API `getOrders` / `getOrder` | Get Order List / Get Order Detail | `bg.order.list.v2.get` / `bg.order.detail.v2.get` |
| `ship_order` | **未核实**（本次未覆盖） | Fulfillment API `createShippingFulfillment` | Update Order Shipping Info | `bg.logistics.shipment.v2.confirm`（自发货）/ `bg.logistics.shipment.create`（Buy-Shipping） |
| `fetch_settlements` | Finances v2024-06-19（`listTransactions` / `listBalances` / `listSummary`） | Finances API（`getTransactions` / `getPayouts` 等） | Finance API（payments / statements / withdrawals） | **未核实**（仅订单金额查询 `temu.order.amount.v3.query` 等） |
| `fetch_ad_report` / `update_ad` | Amazon Ads API（独立授权与独立 endpoint，本次未逐一核实） | Marketing API（Promoted Listings） | **无广告 API**（TikTok Ads 属独立平台，未核实） | `temu.searchrec.ad.*`（reports / create / modify / batch.modify） |

   - `capabilities()` 建议按「平台 × 已核实 / 未核实」登记；未核实能力不得对外承诺（设计约束）。
6. **版本与弃用纳入基线**：Amazon Orders v0 于 2027-03-27 移除（新接入直接用 Orders v2026-01-01）、Finances v0 于 2027-08-27 移除、旧 XML / Flat File 刊登 feed 已停用（用 `JSON_LISTINGS_FEED` 或 Listings Items）；TikTok API 版本在路径中，每个 endpoint 独立演进，不要硬编码版本；eBay 优先现代 REST，Trading API 仅作存量兼容。
7. **幂等**：四平台都要求调用方自己做幂等（TikTok 写操作幂等；Temu `bg.local.goods.stock.edit` 支持 `requestUniqueKey`；eBay 提醒按操作幂等性说明；Amazon 建议队列错峰 + 批量 API）。PlatformAdapter 的幂等键建议落到各平台天然键：Amazon `sellerId + sku`、eBay `sku + offerId`、TikTok `product_id / sku_id`、Temu `goodsId / skuId / requestUniqueKey`。
8. **沙箱与验收**（对应设计 §7.1 三档验收「契约验证 → 沙箱验证 → 真实店铺验证」）：Amazon sandbox（Static / Dynamic / AI）、eBay sandbox keyset + 测试用户、TikTok Development Shop Sandbox（测试卖家账号）、Temu Sandbox Test Shops（文档需登录）。沙箱不能替代真实店铺验证；四平台开发者资质是否具备仍是前置事实（未确认）。

### 5.2 未核实项汇总

| 平台 | 条数 | 最影响 M1 的未核实项（前 3） |
|---|---|---|
| Amazon（SP-API） | 17 | ① 官方两处限速数值不一致（`putListingsItem` burst 10 vs 5 等）；② 动态 usage plan 具体数值无法静态获知；③ 5xx 重试无官方指引、RDT 最大有效期未明 |
| eBay（Sell APIs） | 16 | ① 429 是否带 `Retry-After` 未核实；② Identity / Fulfillment / Finances 正式 host 是 `apiz.ebay.com` 还是 `api.ebay.com`；③ Identity `getUser` 路径是 `/user/` 还是 `/user` |
| TikTok Shop（Open API） | 10 | ① refresh token 固定有效期天数；② 沙箱 QPH 两份公告不一致（100 vs 1000）；③ 沙箱是否独立域名、各 endpoint 固定 QPS |
| Temu（Open API） | 11 | ① API Reference 单接口字段与限流对未登录访客不可见；② access_token 有效期与是否有 refresh 机制；③ 结算 / 财务 API 未找到 |
| **合计** | **54** | 另：Amazon 的 `ship_order` 发货回传、Amazon Ads API 业务 endpoint 与限流，本次未核实 |

逐条清单见：Amazon §1.6、eBay §2.6、TikTok Shop §3.6、Temu §4.6。

### 5.3 建议的下一步核实动作

1. **确认四平台开发者资质**（是否有开发者账号 / 能否创建应用 / 是否需要企业资质）——设计文档 §7.1 已标为「前置事实（未确认）」。
2. **登录 Temu 开发者账号**补看 API Reference 单接口详情与 Sandbox Test Shops（补全 Temu 的 11 条未核实项）。
3. **抓真实响应头与错误体**：Amazon `x-amzn-RateLimit-Limit`；eBay 429 是否带 `Retry-After`；TikTok 429 / `36009002`；Temu `4000004`。
4. **补核实 Amazon 发货回传（`ship_order`）与 Amazon Ads API 的 endpoint / 限流**。
5. **版本基线核对**：Amazon Orders v2026-01-01 / Finances v2024-06-19；TikTok 各 endpoint 的最新支持版本以 Reference 页版本下拉为准；eBay 以 spec `servers` 为准。
