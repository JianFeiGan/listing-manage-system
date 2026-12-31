# 技术方案评审记录（ganjianfei 视角）· 2026-12-31

评审对象：
- `docs/superpowers/specs/2026-12-31-architecture-detailed.md`
- `docs/superpowers/specs/2026-12-31-prototype.md`
- `docs/superpowers/prototypes/index.html`

## 第一轮结论：不批准（4 条必须改）

| # | 发现 | 坐标 | 要求 |
|---|---|---|---|
| 1 | 容量基线 vs 部署形态对不上：100 租户 × 10 万 SKU，但 §8 已改成 nginx + 单机进程，没算单机容量 | architecture-detailed §10 / §8 | 改基线为「单机起步，上限压测定」，写扩容触发 |
| 2 | 接口契约只到路径，无字段；事件只有「载荷要点」；适配器 `ctx, req` 无类型 | §4.3 / §4.4 / §6 / §7 | 补核心接口 request/response 字段；未列出的写明由 Task brief 定 |
| 3 | 权限校验路径未定：§1.4「各域服务 → identity 权限校验」+ `/internal/authorize` 与 p95 预算冲突 | §1.4 / §2.2 / §4.3 | 定稿：JWT `permissions` claim + 服务本地校验，不设 `/internal/authorize` |
| 4 | 扩展点 fail 策略 / timeout 无归属（代码 / DB / manifest） | §5.1 / §5.3 | 定稿：契约在 `packages/plugin-sdk` 代码；租户只配启停 / priority / config |

## 已改（同轮闭环）

1. §10 租户规模改为「单机起步；上限由压测确定（不预设 100 租户）；超限先升配，再按服务拆机」。
2. 新增 §4.5 核心接口字段（9 个主干接口 request / response）。
3. 新增 §2.2.1 权限校验（定稿）；§1.4 行改；删 `/internal/authorize`；M0 计划 Task 6 `create_access_token` 加 `permissions`，Task 7 `require_permission` 读 claim。
4. §5.3 加扩展点契约归属；§2.6 加审核拒绝 / 配额不足的终止态；§3.3 加库存防超卖条件更新；§4.4 加消费者幂等键 `(consumer, event_id)`。

## 第二轮结论：批准

4 条必须项全部闭环；非阻断项已记录。

## 非阻断记录

- 原型 7 个页面可接受（页面清单已覆盖全部 12 模块）；空态 / 错误态示例缺。
- 平台 API 能力矩阵、AI 供应商价格：待按官方文档核实（§11）。
- 跨域报表读模型的量级阈值：压测后定。
