# M2 供应链需求细化（采购货源 + 库存 + 供应链物流）

- 日期：2027-01-01
- 上游依据：`docs/superpowers/specs/2026-12-31-listing-manage-system-design.md`（§3.2.3–3.2.5、§4.2、§7.1 #1/#5/#6、§8.2 M2）与 `docs/superpowers/specs/2026-12-31-architecture-detailed.md`（§3.2 supply、§4.3 supply、§4.4 事件）
- 里程碑验收（设计 §8.2）：**采购单 → 入库 → 库存流水 → 调拨/盘点；物流单**

## 1. 背景

V1 采用「12 模块全量交付，按 M1–M8 里程碑推进」路线。M1 交付 product（开发与商品主数据）与 platform（平台账号与授权）。M2 交付 supply 服务，覆盖采购货源、库存、供应链物流三个限界子域，并把库存变动通过 outbox 事件（`inventory.balance.changed`）外发，供后续 M4 订单占用、M5 成本归集与对账使用。

同时，M1 计划未包含的商品批量导入/导出（design §3.2.2）与「首批租户存量走期初导入（验收：导入条数对账、失败行可见）」（design §7.1 #1）在本里程碑内一并关闭：在 product 服务补商品期初导入/导出，在 supply 服务做期初库存导入。

## 2. 角色

| 角色 | 权限码 | 说明 |
|---|---|---|
| 采购专员 / 采购主管 | `supply:read` / `supply:write` / `supply:approve` | 供应商、报价、采购单录入与审批、收货与退货 |
| 仓库管理员 | `supply:read` / `supply:write` | 仓库、入库/出库/调整、调拨、盘点、期初库存导入 |
| 物流专员 | `supply:read` / `supply:write` | 物流渠道、发货计划、装箱、物流单与轨迹、物流费用 |
| 商品管理员 | `product:read` / `product:write` | 商品批量导入导出（沿用 M1 权限码，不新增码） |

- 权限码新增 `supply:read`、`supply:write`、`supply:approve`（identity 迁移 `0003_supply_permissions`，回填 `tenant_admin` 并自动授予新建 `tenant_admin`）。

## 3. 功能点与验收标准

### 3.1 采购货源（design §3.2.3）

- 供应商档案：名称、联系方式（`contact` JSON）、资质（`qualifications` JSON）、评级（`rating` 0–5）、状态（`active` / `disabled`）。CRUD + 分页。
  - 验收：CRUD 正常；同名 `(tenant_id, name)` 重复返回 409；跨租户详情/更新 404；缺 `supply:read` 返回 403。
- 货源/报价：关联 `supplier_id` 与 `sku_id`（商品 SKU 外部引用 UUID，不跨库外键），价格 `price numeric(18,4)`、`currency char(3)`、`moq`（起订量）、`lead_time_days`（交期天数）。CRUD + 按 supplier_id / sku_id 过滤分页。
  - 验收：同一 `(tenant_id, supplier_id, sku_id)` 报价重复 409；price ≥ 0、moq ≥ 1、lead_time_days ≥ 0，否则 422；跨租户供应商不可挂报价（404）。
- 采购单：编码 `code`、供应商、`total_amount`（由明细汇总或显式传入校验）、`currency`、`expected_at`（交期）、明细行 `purchase_order_line`（`sku_id`, `qty`, `price`, `received_qty`）、审批记录（复用统一审批记录表 `approval_record`：节点 `purchase_order` / `after_sale` 预留，记录 `approver_id`、`decision`、`comment`）。
  - 状态机（design §4.2）：`draft → pending_approval → approved → ordered → partially_received → received → closed`，旁路 `cancelled`。
  - 动作接口：`POST /api/v1/purchase-orders/{id}/transitions`，action 枚举：`submit`（draft→pending_approval）、`approve`（pending_approval→approved，需 `supply:approve`，写 approval_record）、`reject`（pending_approval→draft 或 rejected 备注退回，写 approval_record，回到 draft 以便修改重提）、`order`（approved→ordered）、`cancel`（draft/pending_approval/approved → cancelled；已 ordered 且有收货不允许取消）、`close`（received→closed）、`receive`（approved/ordered/partially_received 下收货，body 带 `lines:[{line_id, qty}]`）。
  - 收货（`receive`）：一次事务内更新 `received_qty`、按累计收货更新主单状态（全部行收齐→`received`，部分→`partially_received`）、按行生成入库（见 §3.2 库存联动），写 outbox 事件。
  - 采购退货：`purchase_return` + `purchase_return_line`（状态 `draft → completed` / `cancelled`；`confirm` 在同一事务内按退货行扣减对应仓库库存、写 `purchase_return_out` 流水并置为 `completed`（库存不足 409 整体回滚））。
  - 幂等：创建采购单支持请求头 `Idempotency-Key` 或 body `idempotency_key`，`(tenant_id, idempotency_key)` 唯一约束（§5.5）。
  - 验收：全状态机合法流转通过；非法流转（如 draft 直接 approve、closed 后 receive、未收货直接 close）一律 409；缺审批权限返回 403；并发/重复收货不超额（累计 `received_qty` 不超过 `qty`，超出 409）；`purchase_order → receive → 入库 → 库存流水 → 余额` 端到端测试通过。

### 3.2 库存（design §3.2.4）

- 仓库：`warehouse`（名称、`type` ∈ `self`（自营仓）/ `platform`（平台仓如 FBA）/ `third_party`（第三方仓）、状态 `active`/`disabled`）。CRUD + 分页。
- 库存模型：`inventory_balance`（`warehouse_id`, `sku_id`, `on_hand` 在库, `available` 可售, `reserved` 占用, `in_transit` 在途, `frozen` 冻结, `safety_stock` 安全库存默认 0, `version` 乐观锁），unique `(tenant_id, warehouse_id, sku_id)`。
  - 不变量：`on_hand = available + reserved + frozen`（非负约束由 DB CHECK 兜底：各数量列 ≥ 0）。
- 流水账：`inventory_ledger`（`change_type` ∈ `inbound`/`outbound`/`transfer_out`/`transfer_in`/`count_adjust`/`manual_adjust`/`purchase_return_out`/`opening`（仅记 `on_hand` 变动，ADR 0001），`qty_delta` 非零且 `before_qty + qty_delta = after_qty`，`ref_type`, `ref_id`, `occurred_at`）。**append-only**：迁移中对 `app_user` `REVOKE UPDATE, DELETE ON supply.inventory_ledger`，API 不提供修改/删除入口。
  - 每次库存变动在同一事务内：更新 `inventory_balance` → 写 `inventory_ledger` → 写 `outbox`（事件 `inventory.balance.changed`，载荷 `sku_id, warehouse_id, delta, on_hand, available`）。
- 手工出入库/调整：`POST /api/v1/inventory-adjustments`（body `warehouse_id`, `sku_id`, `change_type`（`inbound`/`outbound`/`manual_adjust`）, `qty`（`inbound`/`outbound` 要求 >0，`manual_adjust` 允许非零正负整数）, `reason`）；调整同步改变 `on_hand` 与 `available`，不得使任一为负（违反返回 409）；`reserved`/`frozen` 的占用/释放在 M4 订单占用内部接口落地（ADR 0001）。
- 调拨：`stock_transfer` + `stock_transfer_line`（状态 `draft → in_transit → received` / `cancelled`）：
  - 发货（`draft→in_transit`）：from 仓 `on_hand`/`available` 扣减，`to` 仓 `in_transit` 增加；写 `transfer_out` 流水（负数）。
  - 收货（`in_transit→received`）：to 仓 `in_transit` 转 `available`/`on_hand`；写 `transfer_in` 流水（正数）。
  - 验收：调拨全程两仓总 `on_hand + in_transit` 守恒；库存不足发货 409。
- 盘点：`stock_count` + `stock_count_line`（状态 `draft → counting → completed` / `cancelled`）：创建明细快照 `book_qty`，录入 `counted_qty`，完成（`counting→completed`）时按 `counted_qty - 当前 on_hand` 计算差异写 `count_adjust` 流水并修正 `on_hand`/`available`（冻结/占用不动）。
  - 验收：盘盈盘亏生成对应正负 `count_adjust` 流水，完成后 `on_hand` 等于 `counted_qty`（无并发其他调整前提下）；余额始终等于流水聚合（提供对账自检测试）。
- 期初库存导入（design §7.1 #1）：`POST /api/v1/inventory-opening-imports`（body `{import_key, rows: [{warehouse_name, sku_code, qty}]}`）：逐行校验（仓库存在且 active、SKU 经 product 内部接口 `POST /internal/skus/resolve`（带 `X-Internal-Token` + `X-Tenant-Id`）校验存在、`qty > 0`）。返回 `{import_id, import_key, total, succeeded, failed, failures:[{row, warehouse_name, sku_code, reason}]}`，成功行写 `opening` 流水（重复导入同一 `import_key` 幂等返回原结果，不重复加库存）。
  - 验收：导入条数对账（`succeeded + failed == total`）；失败行及原因可见；库存与流水一致。
- 预警：`GET /api/v1/inventory-warnings?warehouse_id=` 返回安全库存预警（`available < safety_stock`）与断货（`available == 0`）列表。
- 平台库存对账（§3.2.4）：`POST /api/v1/inventory-reconciliations`（body `warehouse_id` + `items:[{sku_id, platform_qty}]`）比对本地 `on_hand` 与 `platform_qty`，落 `inventory_reconciliation` + 明细（`local_qty`, `platform_qty`, `diff_qty`, `status`），可查询差异列表。
- 库存流水查询：`GET /api/v1/inventory-ledger`（按 warehouse_id / sku_id / change_type / 时间过滤分页）；`GET /api/v1/inventory-balances` 分页查询。

### 3.3 供应链物流（design §3.2.5）

- 物流渠道/货代：`logistics_channel`（`name`, `carrier`（货代）, `type` ∈ `first_leg`/`express`/`last_mile`, `status`）。CRUD + 分页。
- 头程/货件（发货计划、装箱、货件）：`shipment`（`shipment_no`, `channel_id`, `ref_type`, `ref_id`, `tracking_no`, `status`, `cost numeric(18,4)`, `currency char(3)`）+ `shipment_item`（`sku_id`, `planned_qty`, `packed_qty`, `carton_no`）。
  - 状态机：`planned → packing → shipped → in_transit → delivered`（旁路 `cancelled`）。
  - 动作：`POST /api/v1/shipments`（创建 `planned` 及发货计划明细）、`POST /api/v1/shipments/{id}/pack`（提交装箱：`shipment_item` 的 `packed_qty` 与 `carton_no`，状态 `planned/packing → packing`）、`POST /api/v1/shipments/{id}/transitions`（`ship`/`start_transit`/`deliver`/`cancel`），状态变更写 `tracking_event`（描述 + 时间）并可手工追加轨迹 `POST /api/v1/shipments/{id}/tracking-events`。
  - 物流费用：更新 `cost`/`currency`（在 `delivered` 前可修改或登记），作为后续 M5 应付/成本归集的来源字段（M2 只存物流单费用与查询，跨服务财务归集在 M5 落地）。
  - 验收：创建物流单 → 装箱 → 发货 → 轨迹查询全链路；`GET /api/v1/shipments/{id}` 返回明细与轨迹列表；非法流转 409；跨租户 404。

### 3.4 商品期初批量导入导出（补齐 design §3.2.2，M1 收尾遗留）

- product 服务新增：
  - `POST /api/v1/spus/import`：接收结构化行（或 CSV 文本，`format: "csv" | "json"`），每行含 `code, name, category_id?, status?` 及可选 `skus:[{code, barcode?, spec?}]`；逐行校验并部分提交（失败行不影响其他行成功，满足「失败行可见」），返回 `{import_id, total, succeeded, failed, failures:[{row, code, reason}]}`；`import_key` 幂等。
  - `GET /api/v1/spus/export?status=&keyword=`：导出 CSV（含 UTF-8 BOM 以便 Excel 打开或纯 UTF-8 CSV，测试断言表头与行内容一致），行数与筛选结果一致。
  - 多语言与价格字段（§3.2.2）：SPU 增加 `i18n jsonb`（默认 `{}`，存各语言 title/description/bullets/keywords）与 `cost_price`/`sale_price numeric(18,4)` + `currency char(3)`（成本/售价/币种），SKU 增加 `cost_price`/`sale_price`（可空），平台价存 `channel_mapping.channel_fields`；汇率在 M5 `finance.exchange_rate`（设计 §3.2 finance 表已定义）统一管理与换算。同步扩展 SPU/SKU 创建/PATCH/响应与导入导出字段。
  - 验收：导入混合合法/非法行时 `succeeded + failed == total`、失败行含行号与原因、导入成功数据可通过列表/导出查回；多语言与价格字段写入读回一致；汇率换算在 M5 finance 验收。

## 4. 非功能要求

- 多租户隔离：supply schema 下所有表（含子表与流水表）带 `tenant_id uuid NOT NULL` + RLS ENABLE + FORCE + `NULLIF(current_setting('app.tenant_id', true), '')` policy；跨租户测试覆盖全部核心资源。
- 权限：所有路由本地校验 JWT 权限码；`supply:approve` 独立于 `supply:write`（制单与审批权限分离）。
- 可靠性：库存变更 + 流水 + outbox 同事务；`inventory_ledger` 对 `app_user` 禁 UPDATE/DELETE；采购单幂等键与期初导入幂等键防重。
- 服务间边界：不直连其他服务 schema；supply 校验 SKU 通过 product 内部 API（`POST /internal/skus/resolve`，仅集群内 + 内部 token，nginx `/internal/` 已 404 拦截）。
- 覆盖率 ≥ 80% 阻断门禁；ruff、mypy 全绿；中文注释。
