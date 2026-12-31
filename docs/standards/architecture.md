# 架构规范

来源：`docs/superpowers/specs/2026-12-31-listing-manage-system-design.md`

## 服务边界

- 服务：gateway、identity、product、supply、listing、trade、finance、ads、ai、platform、worker、plugin-runner；前端 apps/web
- 每个服务独立项目、独立启动、独立数据库 schema
- 不跨服务直连数据库；不跨服务写事务

## 通信

- 同步：内部 HTTP API（httpx），只用于需要即时结果的查询 / 校验
- 异步：领域事件 → outbox 表 → RabbitMQ → 消费者
- 事件命名 `{domain}.{aggregate}.{verb}`；至少一次投递；消费者按 `(consumer, event_id)` 幂等
- 事件信封：`event_id`、`event_type`、`event_version`、`tenant_id`、`aggregate_type`、`aggregate_id`、`occurred_at`、`trace_id`、`payload`

## 多租户

- 所有业务表 `tenant_id UUID NOT NULL`
- PostgreSQL RLS 兜底：`USING (tenant_id = current_setting('app.tenant_id')::uuid)`
- 请求链：JWT 校验 → `X-Tenant-Id` → 事务内 `SET LOCAL app.tenant_id`
- 跨租户能力（平台运营）走单独控制面

## 任务与补偿

- 任务主表 + 明细表
- 状态：`pending → running → succeeded | partially_succeeded | failed → retrying → dead`
- 幂等键唯一约束
- 自动重试（指数退避 + 抖动）+ 手动重试 + 死信

## 插件

- 扩展点版本化（`api_version`），分 sync / async 两类
- 插件在 `plugin-runner` 进程外执行：超时、资源限制、无数据库直连、scope token
- 租户级安装 / 启停 / 升级 / 回滚；manifest 声明权限
- 每个扩展点声明 fail-open 或 fail-closed
- 平台适配器 ≠ 租户插件，两者分开

## 平台适配器

- `PlatformAdapter` 接口统一封装：发布 / 更新 / 下架、库存、订单、发货、结算、广告报表、广告写操作：预算/出价/活动状态
- 限流（Redis 令牌桶）、重试（指数退避 + 抖动）、幂等键、错误归一化
- 平台能力矩阵按官方文档核实后登记

## AI 中心

- `ai` 服务：统一 AI 能力（图片生成、图片处理、视频生成、文案生成、翻译、视觉理解）
- 业务服务经内部 API `POST /internal/ai/generations` 调用；事件 `ai.generation.completed` / `ai.generation.failed`
- 模型接入走供应商适配器；模型路由、用量配额、内容审核、素材资产归 `ai` 服务

## 服务内分层

`api → application → domain → infrastructure`

## 部署

- nginx + 服务进程（systemd 或 Docker Compose）；不上 Kubernetes、服务编排、容灾
- nginx：`/api/` → gateway；静态资源 → web 构建产物
