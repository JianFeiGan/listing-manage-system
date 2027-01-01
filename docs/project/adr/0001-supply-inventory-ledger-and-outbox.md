# 0001. 库存账本 append-only 与库存变动 outbox 同事务

- 日期：2027-01-01
- 状态：已采纳

## 背景

M2 供应链要求库存流水 append-only（design §3.2.4）、「余额 = 流水聚合」（§4.2），并要求采购入库联动库存、库存变动可被下游（订单占用、成本归集、预警）消费。RLS 下服务连接使用受限角色 `app_user`，表拥有者与受限角色分离；跨服务事件要求「不直连数据库，异步走 outbox 事件」（AGENTS.md 硬约束）。

## 决策

1. `supply.inventory_ledger` 记录 `on_hand`（在库数量）变动：`qty_delta <> 0` 且 `before_qty + qty_delta = after_qty`，`inventory_balance.on_hand = sum(qty_delta)` 恒成立。只改变 `available`/`reserved`/`frozen` 内部结构的预留/冻结操作不写 `on_hand` 流水（避免破坏该不变量）；M2 手工调整接口只开放影响 `on_hand` 的 `inbound`/`outbound`/`manual_adjust`。
2. 数据库层强制 append-only：迁移在授权 `app_user` 后执行 `REVOKE UPDATE, DELETE ON supply.inventory_ledger FROM app_user`，受限应用角色物理上无法改删流水（仅有表 owner/超级用户迁移账号可维护结构）。
3. 每次库存变动在同一数据库事务内：行锁（`SELECT ... FOR UPDATE`）更新 `inventory_balance` → 插入 `inventory_ledger` → 调 `lms_shared.outbox.add_event` 写 `shared.outbox`（事件 `inventory.balance.changed`）。事务提交后由各服务的 outbox relay（统一抽取到 `lms_shared.relay`）投递到 RabbitMQ `lms.events`。
4. 采购单状态机严格按 design §4.2（`draft → pending_approval → approved → ordered → partially_received → received → closed`，`cancelled` 旁路）；`receive` 只在 `ordered`/`partially_received` 状态开放并必须指定入库仓库。

## 备选方案与取舍

- 备选 A：流水同时记录 `available`/`reserved`/`frozen` 多列 delta 以覆盖所有库存维度变动。否决理由：M2 阶段预留/占用主要来自未来订单域（M4），提前抽象多列 delta 属于推测性设计；`on_hand` 单一口径先保证「余额=流水聚合」可验证，M4 需要占用流水时按新迁移扩展。
- 备选 B：仅靠应用层代码约定不更新流水（不 REVOKE）。否决理由：代码 bug 或被绕过的内部接口仍可篡改账本；`REVOKE` 让受限角色在数据库层失败显形（ganjianfei「失败必须显形」），测试可用 `app_user` 执行 UPDATE 验证报错。
- 备选 C：各服务复制一份 `relay.py`。否决理由：重复代码易漂移；抽到 `lms_shared.relay`、identity re-export 保持兼容。

## 影响

- `app_user` 对 `inventory_ledger` 只有 SELECT/INSERT；测试中直接用 ORM 修改流水会失败，测试不得依赖改流水清理数据（conftest TRUNCATE 由超级用户连接执行，不受影响）。
- `inventory.balance.changed` 事件消费方需按 `(consumer, event_id)` 幂等（沿用 worker `processed_event`）。
