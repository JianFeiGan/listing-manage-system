# M2 供应链设计细化（supply 服务 + 商品期初导入导出）

- 日期：2027-01-01
- 上游需求：`docs/project/requirements/2027-01-01-m2-supply-requirements.md`
- 上游主设计：`docs/superpowers/specs/2026-12-31-listing-manage-system-design.md`（已批准）、`docs/superpowers/specs/2026-12-31-architecture-detailed.md`
- ADR：`docs/project/adr/0001-supply-inventory-ledger-and-outbox.md`

## 1. 服务与通用约定

- 新服务目录 `services/supply`，包名 `lms_supply`，distribution `lms-supply`；数据库 schema `supply`；Alembic `version_table = "alembic_version_supply"`，初始迁移 `0001_supply_init`。
- 本地开发默认端口约定（gateway `*_url` 默认值）：identity=8001、product=8002、platform=8003、supply=8004、listing=8005、trade=8006、finance=8007、ads=8008、ai=8009；容器内 uvicorn 均监听 `8000`（compose 用 `http://<service>:8000`）。
- 鉴权复用 `lms_shared.auth`（`CurrentUser` / `get_current_user` / `require_permission`）；新增权限码 `supply:read`、`supply:write`、`supply:approve`（identity 迁移 `0003_supply_permissions` + `TENANT_ADMIN_PERMISSIONS` 追加 + `tests/contract/test_migrations.py` 版本期望同步改为 `0003_supply_permissions`）。
- 通用列：`id uuid`（默认 `gen_random_uuid()`）、`tenant_id uuid not null`、`created_at timestamptz not null default now()`、`updated_at timestamptz not null`（Python 侧 `onupdate=_utcnow`）、`deleted_at timestamptz null`（软删仅主档类如 supplier/warehouse/logistics_channel 使用，单据不软删）。所有表（含明细子表）都带 `tenant_id` 并启用 RLS ENABLE + FORCE + NULLIF policy；父子关联用 composite FK `(tenant_id, parent_id) REFERENCES <parent>(tenant_id, id)`（父表需有 `unique(tenant_id, id)`）。
- 跨服务引用（`sku_id`）不建跨 schema 外键（服务间不直连数据库）。
- 错误体 `{code, message}`（AppError handler）；Pydantic 422 保持 FastAPI 默认 `detail`（裁定 M1-9）；成功裸 JSON；分页 `{items, total, page, page_size}`（`page` 默认 1，`page_size` 默认 20 最大 200，超限 422）；金额 `Numeric(18, 4)`，币种 `String(3)` 大写。

## 2. outbox relay 抽取（`lms_shared.relay`）

- 新建 `packages/shared/src/lms_shared/relay.py`：把 `services/identity/src/lms_identity/relay.py` 的 `EVENTS_EXCHANGE`、`publish_to_rabbitmq`、`run_relay_forever` 原样迁入。
- `services/identity/src/lms_identity/relay.py` 改为 re-export（identity 既有测试与 `main.py` import 不变）。
- 新域服务 `main.py` lifespan 照 identity 模式启动 `run_relay_forever(_session_factory_for(app.state), settings.rabbitmq_url, stop=stop)` 后台任务，关闭时 `stop.set()` 并 `await task`（suppress CancelledError）+ `engine.dispose()`。
- 写事件：`await add_event(session, make_event("inventory.balance.changed", tenant_id, "InventoryBalance", balance.id, payload={...}))`（`shared.outbox` 无 RLS、全局共享，`FOR UPDATE SKIP LOCKED` 支持多服务并发 relay，至少一次投递，消费方用 `worker.processed_event` 幂等）。

## 3. 内部 API 约定（服务间同步调用，§5.4）

- `lms_shared.config.BaseServiceSettings` 增加可选字段 `internal_api_token: str | None = None`（默认 `None` 向后兼容）。
- 内部鉴权依赖（放在 `lms_shared.auth` 新增 `require_internal_token` 或各服务 `internal.py`，**统一放 `lms_shared.auth`**）：
  ```python
  async def require_internal_token(
      x_internal_token: Annotated[str | None, Header()] = None,
  ) -> None:
      expected = BaseServiceSettings().internal_api_token
      if expected is None or not x_internal_token or not hmac.compare_digest(x_internal_token, expected):
          raise UnauthenticatedError("内部接口令牌无效")
  ```
  即**强制要求配置并匹配** `INTERNAL_API_TOKEN`（`None` 时不放行，失败显形，不做 dev 旁路）；compose 中为相关服务注入 `INTERNAL_API_TOKEN: ${INTERNAL_API_TOKEN:?set INTERNAL_API_TOKEN}`，`infra/env.example` 增加该项；测试 conftest 固定设置一个测试 token。
- gateway `_STRIPPED_HEADERS` 追加 `"X-Internal-Token"`（防止外部客户端伪造内部令牌头；nginx `/internal/` 已 `return 404`，gateway 仅转发 `/api/v1/*`）。
- product 新增内部接口：
  - `POST /internal/skus/resolve`（依赖 `require_internal_token`）：header 带 `X-Tenant-Id: <uuid>`（服务先用 `set_tenant` 设置 RLS 租户），body `{"codes": ["SKU1", ...]}`（≤500 个）；响应 `{"items": [{"id": ..., "code": ..., "status": ...}], "missing_codes": [...]}`。
- supply 侧客户端 `supply/clients.py`：`async def resolve_skus(codes: list[str]) -> dict[str, UUID]` 用 `httpx.AsyncClient` 调 `settings.product_url`（`SupplySettings.product_url: str = "http://localhost:8002"`，compose 中 `PRODUCT_URL: http://product:8000`）的 `/internal/skus/resolve`，带 `X-Internal-Token` 与 `X-Tenant-Id`；缺 `missing_codes` 非空或请求失败抛 `ConflictError("SKU 不存在或商品服务不可用")`（网络/5xx 可在 `PlatformError` 类似归一化后报 502，统一用 `ConflictError` 412/409 不合适——定义 `UpstreamServiceError(AppError)` code=`UPSTREAM_ERROR` status=502 用于远端不可用，SKU 不存在用 `ValidationError` 无此类则用 `ConflictError` 或自定义 `SkuNotFoundError(NotFoundError)` code=`SKU_NOT_FOUND`；**定稿**：SKU 不存在抛 `NotFoundError("SKU 不存在: ...")` 404，远端异常抛 `SupplyUpstreamError` 502）。测试中 `respx` mock product 内部接口，避免测试强依赖跨服务进程。

## 4. 数据模型（schema `supply`）

### 4.1 采购货源

- `supplier`：`name varchar(200)`、`contact jsonb`（默认 `{}`）、`qualifications jsonb`（默认 `{}`）、`rating numeric(2,1)`（0–5，默认 0）、`status varchar(32)`（`active`/`disabled`，默认 `active`）、`created_at/updated_at/deleted_at`；`unique(tenant_id, id)`、`unique(tenant_id, name)`。
- `sourcing_offer`：`supplier_id uuid`（FK 到 supplier composite）、`sku_id uuid`、`price numeric(18,4)`、`currency char(3)`、`moq integer`（默认 1）、`lead_time_days integer`（默认 0）、`created_at/updated_at`；`unique(tenant_id, id)`、`unique(tenant_id, supplier_id, sku_id)`。
- `purchase_order`：`code varchar(64)`、`supplier_id uuid`、`status varchar(32)`（默认 `draft`）、`total_amount numeric(18,4)`、`currency char(3)`、`expected_at timestamptz null`、`remark varchar(500) null`、`idempotency_key varchar(128) null`、`created_at/updated_at`；`unique(tenant_id, id)`、`unique(tenant_id, code)`、`unique(tenant_id, idempotency_key)`（PostgreSQL unique 允许多个 NULL）。
- `purchase_order_line`：`po_id uuid`（composite FK `(tenant_id, po_id)` → `purchase_order(tenant_id, id)`）、`sku_id uuid`、`qty integer`（>0）、`price numeric(18,4)`、`received_qty integer`（默认 0）、`created_at`；`unique(tenant_id, id)`；CHECK `(qty > 0 AND received_qty >= 0 AND received_qty <= qty)`。
- `approval_record`（通用固定审批记录表，design §7.1 #5）：`biz_type varchar(32)`（`purchase_order` 等）、`biz_id uuid`、`node varchar(32)`（如 `pending_approval`）、`approver_id uuid`、`decision varchar(32)`（`approved`/`rejected`）、`comment varchar(500) null`、`created_at`；索引 `(tenant_id, biz_type, biz_id)`。（预留 M4 售后审批节点复用，但本期只落表 + purchase_order 使用。）
- `purchase_return`：`code varchar(64)`、`po_id uuid`、`warehouse_id uuid`、`status varchar(32)`（`draft`/`confirmed`/`completed`/`cancelled`，默认 `draft`；`confirm` 执行库存扣减后即为 `completed`——简化状态：`draft → completed` / `cancelled`，确认即完成扣库存，接口 action `confirm`/`cancel`）、`reason varchar(500) null`、`created_at/updated_at`；`unique(tenant_id, id)`、`unique(tenant_id, code)`。
- `purchase_return_line`：`return_id uuid`（composite FK）、`sku_id uuid`、`qty integer`（>0）、`price numeric(18,4)`、`created_at`。

### 4.2 库存

- `warehouse`：`name varchar(200)`、`type varchar(32)`（`self`/`platform`/`third_party`）、`status varchar(32)`（`active`/`disabled`）、`created_at/updated_at/deleted_at`；`unique(tenant_id, name)`。
- `inventory_balance`：`warehouse_id uuid`、`sku_id uuid`、`on_hand integer`（默认 0）、`available integer`（默认 0）、`reserved integer`（默认 0）、`in_transit integer`（默认 0）、`frozen integer`（默认 0）、`safety_stock integer`（默认 0）、`version integer`（默认 1）、`updated_at`；`unique(tenant_id, warehouse_id, sku_id)`；CHECK 各数量列 `>= 0` 且 `on_hand = available + reserved + frozen`。
  - 并发控制：变更库存时使用 `SELECT ... FOR UPDATE` 锁定 `(tenant_id, warehouse_id, sku_id)` 行（不存在则插入后加锁或捕获 `IntegrityError` 重试），在同事务内完成 balance 更新 + ledger 插入 + outbox 写入。
- `inventory_ledger`：`warehouse_id uuid`、`sku_id uuid`、`change_type varchar(32)`（`inbound`/`outbound`/`manual_adjust`/`transfer_out`/`transfer_in`/`count_adjust`/`purchase_return_out`/`opening`/`reserve`/`release`/`freeze`/`unfreeze`）、`qty_delta integer`（非 0）、`before_qty integer`（变动前 on_hand）、`after_qty integer`（变动后 on_hand）、`ref_type varchar(64)`、`ref_id uuid`、`occurred_at timestamptz`；索引 `(tenant_id, warehouse_id, sku_id, occurred_at)`、`(tenant_id, ref_type, ref_id)`。**迁移末尾对 `app_user` 执行 `REVOKE UPDATE, DELETE ON supply.inventory_ledger`**（其他表照常 GRANT SELECT/INSERT/UPDATE/DELETE），downgrade 先 GRANT 回或 drop 表即可。
- `stock_transfer`：`code varchar(64)`、`from_warehouse_id uuid`、`to_warehouse_id uuid`、`status varchar(32)`（`draft`/`in_transit`/`received`/`cancelled`，默认 `draft`）、`created_at/updated_at`；`unique(tenant_id, code)`。
- `stock_transfer_line`：`transfer_id uuid`（composite FK）、`sku_id uuid`、`qty integer`（>0）、`created_at`。
- `stock_count`：`code varchar(64)`、`warehouse_id uuid`、`status varchar(32)`（`draft`/`counting`/`completed`/`cancelled`，默认 `draft`）、`created_at/updated_at`；`unique(tenant_id, code)`。
- `stock_count_line`：`count_id uuid`（composite FK）、`sku_id uuid`、`book_qty integer`、`counted_qty integer null`、`created_at`。
- `inventory_reconciliation`：`warehouse_id uuid`、`source varchar(32)`（默认 `platform`）、`status varchar(32)`（默认 `completed`）、`total integer`、`mismatched integer`、`created_at`；明细 `inventory_reconciliation_item`：`reconciliation_id uuid`（composite FK）、`sku_id uuid`、`local_qty integer`、`platform_qty integer`、`diff_qty integer`、`status varchar(32)`（`matched`/`mismatched`）。

### 4.3 供应链物流

- `logistics_channel`：`name varchar(200)`、`carrier varchar(200)`、`type varchar(32)`（`first_leg`/`express`/`last_mile`）、`status varchar(32)`（默认 `active`）、`created_at/updated_at`；`unique(tenant_id, name)`。
- `shipment`：`shipment_no varchar(64)`、`channel_id uuid`、`ref_type varchar(32)`（如 `purchase_order`/`stock_transfer`/`manual`）、`ref_id uuid null`、`tracking_no varchar(128) null`、`status varchar(32)`（`planned`/`packing`/`shipped`/`in_transit`/`delivered`/`cancelled`，默认 `planned`）、`cost numeric(18,4)`（默认 0）、`currency char(3)`（默认 `CNY`）、`created_at/updated_at`；`unique(tenant_id, id)`、`unique(tenant_id, shipment_no)`。
- `shipment_item`：`shipment_id uuid`（composite FK）、`sku_id uuid`、`planned_qty integer`（>0）、`packed_qty integer`（默认 0）、`carton_no varchar(64) null`、`created_at`。
- `tracking_event`：`shipment_id uuid`（composite FK）、`happened_at timestamptz`、`description varchar(500)`、`location varchar(200) null`、`created_at`；索引 `(tenant_id, shipment_id, happened_at)`。

### 4.4 product 表扩展（迁移 `0002_product_m1_fields.py`，revision `0002_product_m1_fields`，down_revision `0001_product_init`）

- `spu` 增列：`i18n JSONB`（server_default `'{}'::jsonb`，not null）、`cost_price Numeric(18,4)`（nullable）、`sale_price Numeric(18,4)`（nullable）、`currency String(3)`（server_default `'CNY'`，not null）。
- `sku` 增列：`cost_price Numeric(18,4)`（nullable）、`sale_price Numeric(18,4)`（nullable）、`currency String(3)`（nullable）。
- 新增 `spu_import_record`：`id, tenant_id, import_key varchar(128), total int, succeeded int, failed int, failures jsonb, created_at`；`unique(tenant_id, import_key)`（导入幂等与失败行留痕）。
- product `alembic_version_product` 升 `0002_product_m1_fields`；`tests/contract/test_migrations.py` 如断言 product 版本也同步（当前只断言 identity/shared/worker/plugin-runner，按实际核对）。

## 5. 接口契约（全部 `/api/v1` 前缀，除内部接口）

### 5.1 supply 路由与权限

- 供应商 `supply:read`/`supply:write`：
  - `POST /suppliers`、`GET /suppliers?keyword=&status=&page=&page_size=`、`GET /suppliers/{id}`、`PATCH /suppliers/{id}`
- 报价 `supply:read`/`supply:write`：
  - `POST /sourcing-offers`、`GET /sourcing-offers?supplier_id=&sku_id=&page=&page_size=`、`PATCH /sourcing-offers/{id}`
- 采购单：
  - `POST /purchase-orders`（`supply:write`；body `{code, supplier_id, currency, expected_at?, remark?, lines:[{sku_id, qty, price}], idempotency_key?}`；创建前调 product `/internal/skus/resolve` 校验 SKU 存在 → 不存在 404；`total_amount = sum(qty*price)`；重复 code 409）
  - `GET /purchase-orders?status=&supplier_id=&page=&page_size=`（`supply:read`）、`GET /purchase-orders/{id}`（详情含 `lines`）
  - `POST /purchase-orders/{id}/transitions`（`approve`/`reject` 需 `supply:approve`，其余需 `supply:write`；在路由内判断 action 或拆依赖——实现：`current: Depends(get_current_user)` 后函数内对 approve/reject 检查 `current.has_permission("supply:approve")`，缺则抛 `PermissionDeniedError`，并同样要求 `supply:read`/`write` 基础权限）：
    - body `{action: Literal["submit","approve","reject","order","cancel","close","receive"], comment?, warehouse_id?（receive 必填，缺 422）, lines?: [{line_id, qty}]}`
    - `submit`: draft→pending_approval
    - `approve`: pending_approval→approved，写 `approval_record(decision=approved)`
    - `reject`: pending_approval→draft，写 `approval_record(decision=rejected)`
    - `order`: approved→ordered
    - `receive`: ordered/partially_received（也允许 approved 直接收货→跳到 ordered 流程合并，或直接定义允许 approved/ordered/partially_received 收货；**定稿**：仅 `ordered`/`partially_received` 可 `receive`，须先 `order`，严格贴合 §4.2 状态机）→ 更新各行 `received_qty`（单行累计不得超 `qty`，否则 409），对每行写入库（仓库 `warehouse_id` 必填）：`on_hand += qty, available += qty`，写 `inbound` 流水（`ref_type="purchase_order"`, `ref_id=po.id`）+ outbox `inventory.balance.changed`；全部行 `received_qty == qty` → `received`，否则 → `partially_received`
    - `close`: received→closed（存在未收货行时不允许，状态本就只在全收齐时进 received）
    - `cancel`: draft/pending_approval/approved→cancelled（`ordered` 及之后不可 cancel → 409）
    - 其他任意状态/action 组合 → `ConflictError` 409
  - `GET /purchase-orders/{id}/approvals`（`supply:read`）返回审批记录列表
- 采购退货：
  - `POST /purchase-returns`（`supply:write`；`{code, po_id, warehouse_id, reason?, lines:[{sku_id, qty, price}]}`，状态 `draft`）
  - `GET /purchase-returns?po_id=&page=&page_size=`、`GET /purchase-returns/{id}`
  - `POST /purchase-returns/{id}/transitions`（`supply:write`；`{action: "confirm"|"cancel"}`；`confirm`（draft→completed）逐行扣减库存：`available -= qty, on_hand -= qty`（库存不足 409），写 `purchase_return_out` 流水 + outbox；`cancel`（draft→cancelled）；其他 409）
- 仓库：
  - `POST /warehouses`、`GET /warehouses`、`PATCH /warehouses/{id}`、`POST /warehouses/{id}/balances/{sku_id}/safety-stock`（或 `PATCH /inventory-balances` body `{warehouse_id, sku_id, safety_stock}` 设置安全库存——**定稿**：`PUT /inventory-balances/safety-stock` body `{warehouse_id, sku_id, safety_stock}`）
- 库存余额与流水：
  - `GET /inventory-balances?warehouse_id=&sku_id=&page=&page_size=`（`supply:read`）
  - `GET /inventory-ledger?warehouse_id=&sku_id=&change_type=&page=&page_size=`（`supply:read`）
  - `POST /inventory-adjustments`（`supply:write`）：`{warehouse_id, sku_id, change_type: Literal["inbound","outbound","manual_adjust","freeze","unfreeze","reserve","release"], qty: int (>0), reason?: str}`：
    - `inbound`: `on_hand += qty, available += qty`，`delta = qty`
    - `outbound`: `on_hand -= qty, available -= qty`（要求 `available >= qty`，否则 409），`delta = -qty`
    - `manual_adjust`: 允许 `qty` 为正（`inbound` 语义）或负（`outbound` 语义）——统一 `qty` 字段含义：`manual_adjust` 时 `qty` 可正可负但不为 0（`qty: int`，其他 change_type 要求 `qty > 0`，`manual_adjust` 用 validator 允许非零整数；调整 `on_hand` 与 `available` 同步加 `qty`，且结果非负）
    - `reserve`: `available -= qty, reserved += qty`（`available >= qty`），`on_hand` 不变，ledger `qty_delta = 0`？——`qty_delta` 定义为「`on_hand` 变化量」时 reserve 为 0 违反 `qty_delta != 0` CHECK。解决：**ledger 增加 `field` 或统一约定 ledger 记 `available` 还是 `on_hand`**？定稿：`qty_delta` 表示 `on_hand` 的变动（`before_qty`/`after_qty` 对应 `on_hand`），因此 `reserve`/`release`/`freeze`/`unfreeze` 改变的是可售/占用/冻结结构，`change_type` 限定为 **`inbound`/`outbound`/`transfer_out`/`transfer_in`/`count_adjust`/`purchase_return_out`/`opening`/`manual_adjust`**（这些都改变 `on_hand`，`qty_delta` 非 0，`before_qty + qty_delta == after_qty` 恒成立，「余额 = 流水聚合」对 `on_hand` 严格成立！）。`reserve`/`release`/`freeze`/`unfreeze` 仍通过 `POST /inventory-adjustments` 支持（修改 `available`/`reserved`/`frozen` 并记录一条 `inventory_ledger` 用 `change_type` 分别为 `reserve`/`release`/`freeze`/`unfreeze` 但 `qty_delta` 记录**可用量 `available` 的变化**会导致口径混淆——**最简方案**：`inventory_ledger` 同时记 `qty_delta`（on_hand 变化）与 `available_delta`（available 变化），均非 0 校验改为 `CHECK (qty_delta <> 0 OR available_delta <> 0)`，`before_qty`/`after_qty` 仍记 `on_hand` 并加 `before_available`/`after_available`？太繁。**最终简化（YAGNI）**：M2 手工调整接口只支持改变 `on_hand` 的类型 `inbound` / `outbound` / `manual_adjust`（正负），`reserve`/`release` 留给 M4 订单占用内部接口（届时若记录流水按 `on_hand` 口径记 0 加 `reserved` 列——现在不为未来建列）。本期 ledger 只记 `on_hand` 变动，CHECK 只约束 `qty_delta <> 0 AND before_qty + qty_delta = after_qty AND on_hand >= 0`，M4 占用不碰 `on_hand` 不写 `on_hand` 流水（或届时加列，属新需求）。
  - 验收「余额 = 流水聚合」即：任意 `(tenant_id, warehouse_id, sku_id)` 的 `on_hand == sum(inventory_ledger.qty_delta)`！干净、可测、无歧义。
- 调拨：
  - `POST /stock-transfers`（`supply:write`；`{code, from_warehouse_id, to_warehouse_id, lines:[{sku_id, qty}]}`，`from != to` 否则 422）
  - `GET /stock-transfers`、`GET /stock-transfers/{id}`（含 lines）
  - `POST /stock-transfers/{id}/transitions`（`{action: "ship"|"receive"|"cancel"}`）：
    - `ship`（draft→in_transit）：from 仓每行 `on_hand -= qty, available -= qty`（不足 409），写 `transfer_out` 流水（`ref_type="stock_transfer"`, `ref_id=transfer.id`，负数 delta）；to 仓 `in_transit += qty`（不改 to 仓 `on_hand`，故 `on_hand` 流水只在 from 仓写，to 仓 `in_transit` 变化不产生 `on_hand` 流水 → `on_hand = sum(qty_delta)` 仍严格成立！）
    - `receive`（in_transit→received）：to 仓 `in_transit -= qty, on_hand += qty, available += qty`，写 `transfer_in` 流水（正数 delta）。守恒：两仓 `on_hand` 之和净增 0（from 减 qty、to 加 qty），`in_transit` 净增 0。
    - `cancel`：draft→cancelled
- 盘点：
  - `POST /stock-counts`（`supply:write`；`{code, warehouse_id}`：创建 `draft` 并自动快照该仓当前全部 `inventory_balance` 行为 `stock_count_line(book_qty=on_hand)`，或直接进 `counting`？状态 `draft → counting → completed`：`POST` 建 `draft`（无行或按 body `sku_ids` 建行），`POST /stock-counts/{id}/transitions` action `start`（draft→counting，若行为空则快照全部库存行）→ `enter`（counting 状态录入，或 `PATCH /stock-counts/{id}/lines` body `{lines:[{sku_id, counted_qty}]}` 更新 `counted_qty`）→ `complete`（counting→completed：对每行 `counted_qty` 非空的行按 `counted_qty - 当前 on_hand` 差异调整 `on_hand`/`available`（结果非负，否则 409），差异非 0 写 `count_adjust` 流水，`book_qty` 保留盘点开始时账面，`diff = counted_qty - book_qty` 仅作展示或另加 `actual_diff`——响应明细返回 `book_qty, counted_qty` 即可）→ `cancel`（draft/counting→cancelled）。
  - `GET /stock-counts`、`GET /stock-counts/{id}`（含 lines）
- 期初库存导入：
  - `POST /inventory-opening-imports`（`supply:write`；body `{import_key: str, rows: [{warehouse_name, sku_code, qty}]}`）：逐行校验（仓库存在且 active、`sku_code` 经 product `/internal/skus/resolve` 解析、`qty > 0`）；合法行写 `on_hand`/`available` 增加 + `opening` 流水（`ref_type="opening_import"`, `ref_id=import 批次 UUID`）+ outbox；返回 `{import_id, import_key, total, succeeded, failed, failures:[{row, warehouse_name, sku_code, reason}]}`；相同 `(tenant_id, import_key)` 重复提交直接返回已存记录（需持久化 `inventory_opening_import` 表：`import_key, total, succeeded, failed, failures jsonb`）不重复加库存。
- 预警与对账：
  - `GET /inventory-warnings?warehouse_id=&type=`（`supply:read`；`type` ∈ `safety_stock`（`available < safety_stock`）/`out_of_stock`（`available == 0`）/空=全部；返回 `warehouse_id, sku_id, available, on_hand, safety_stock, warning_type` 列表）
  - `POST /inventory-reconciliations`（`supply:read` 或 write？写库用 `supply:write`；body `{warehouse_id, items:[{sku_id, platform_qty}]}`）→ 对比本地 `on_hand` 与 `platform_qty` 写主表+明细（`diff_qty = platform_qty - local_qty`，`status` matched/mismatched），返回汇总与明细；`GET /inventory-reconciliations` 查询。
- 物流：
  - 渠道：`POST /logistics-channels`、`GET /logistics-channels`、`PATCH /logistics-channels/{id}`（`supply:read`/`write`）
  - 物流单：
    - `POST /shipments`（`supply:write`；`{shipment_no, channel_id, ref_type?, ref_id?, tracking_no?, currency?, cost?, items:[{sku_id, planned_qty}]}` → `planned`）
    - `GET /shipments?status=&channel_id=&page=&page_size=`、`GET /shipments/{id}`（含 `items` 与 `tracking_events`）
    - `POST /shipments/{id}/pack`（`supply:write`；`{items:[{item_id, packed_qty, carton_no?}]}`，`planned`/`packing` → `packing`，校验 `0 <= packed_qty <= planned_qty`）
    - `PATCH /shipments/{id}`（`supply:write`；`{tracking_no?, cost?, currency?}`，仅 `planned`/`packing`/`shipped`/`in_transit` 可改）
    - `POST /shipments/{id}/transitions`（`supply:write`；`{action: "ship"|"start_transit"|"deliver"|"cancel", description?}`）：`ship`（planned/packing→shipped，要求已装箱数量 > 0）、`start_transit`（shipped→in_transit）、`deliver`（in_transit 或 shipped→delivered——严格 `in_transit → delivered`，`shipped` 只能先 `start_transit`）、`cancel`（planned/packing/shipped→cancelled，`in_transit`/`delivered` 不可取消）；每次合法流转写一条 `tracking_event`（`description` 默认「物流状态变更为 xxx」）
    - `POST /shipments/{id}/tracking-events`（`supply:write`；`{happened_at?, description, location?}` 追加轨迹）

### 5.2 product 补充接口（M2 中实现）

- 内部接口 `POST /internal/skus/resolve`（`require_internal_token` + `X-Tenant-Id`）
- 商品批量导入导出：
  - `POST /api/v1/spus/import`（`product:write`；body `{import_key: str, items: [{code, name, category_id?, status?, i18n?, cost_price?, sale_price?, currency?, skus?: [{code, barcode?, spec?, cost_price?, sale_price?}]}]}`；逐行独立事务/Savepoint 校验：code 非空且不重复、category_id 若给则本租户存在、SKU code 非空不重复 → 写 SPU+SKU；失败行进 `failures`（含 `row`（1 起序号）、`code`、`reason`），其他行照常 commit；结果落 `spu_import_record` 并返回；同 `import_key` 重复调用返回原记录不重复创建）
  - `GET /api/v1/spus/export`（`product:read`；query `keyword`/`status` → `text/csv; charset=utf-8` 响应，表头 `id,code,name,category_id,status,currency,cost_price,sale_price`）
  - SPU/SKU schemas 同步扩展 `i18n`、`cost_price`、`sale_price`、`currency` 字段

## 6. gateway 与部署集成

- gateway `settings.py` 加 `supply_url: str = "http://localhost:8004"`；`routing.py` 的 `SUPPLY_PREFIXES = ("/api/v1/suppliers", "/api/v1/sourcing-offers", "/api/v1/purchase-orders", "/api/v1/purchase-returns", "/api/v1/warehouses", "/api/v1/inventory-balances", "/api/v1/inventory-ledger", "/api/v1/inventory-adjustments", "/api/v1/inventory-warnings", "/api/v1/inventory-reconciliations", "/api/v1/inventory-opening-imports", "/api/v1/stock-transfers", "/api/v1/stock-counts", "/api/v1/logistics-channels", "/api/v1/shipments")` 路由到 `supply_url`；`_STRIPPED_HEADERS` 加 `"X-Internal-Token"`。
- `tests/contract/test_migrations.py`：当前 `test_all_services_migrate_on_one_database_with_app_user_grants` 硬编码 4 个 version table；M2 迁移测试扩展该测试加入 `alembic_version_product`（`0002_product_m1_fields`）与 `alembic_version_supply`（`0001_supply_init`）以及未来新服务的 version table（并确认迁移顺序把 product/supply 加进迁移命令列表）。先读该测试文件确认结构再改。
- compose 新增 `supply` 服务（不发布 ports，`DATABASE_URL`/`REDIS_URL`/`RABBITMQ_URL`/`JWT_SECRET`/`PRODUCT_URL: http://product:8000`/`INTERNAL_API_TOKEN`）；identity/product 等需要内部接口的服务在 compose 注入 `INTERNAL_API_TOKEN`；`infra/migrate.sh` 在 identity 后加 `cd /app/services/product && alembic upgrade head && cd /app/services/supply && alembic upgrade head`（product 排在 supply 前，platform 也保留）；`tests/contract/test_deploy.py` 更新服务清单与新增断言。
