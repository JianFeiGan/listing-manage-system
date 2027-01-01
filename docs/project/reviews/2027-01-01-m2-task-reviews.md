# M2 任务评审记录（Task 1–13 + 全分支最终评审 + 裁定与 deferred minors）

> 来源：SDD ledger `.superpowers/sdd/2027-01-01-m2-supply/progress.md`（gitignored，此处外置摘要）。
> 分支：`feat/m2-supply`；merge-base(master) = `9c4f29f`（分支从 M1 HEAD `7afea36` 切出，M1 提交评审见 `2027-01-01-m1-task-reviews.md`）；代码最终 HEAD = `4ead58a`（评审记录归档提交紧随其后）。

## 结论先行

- M2 全部 13 个 Task 完成；分组评审：Group A/B2/B3 各 1 轮 fix round、Group B1/C APPROVE；全分支最终评审（模型 `group/high-model:max[1m]`，范围 `7afea36..d1ca093`）0 Critical / 2 Important + 4 新发现 Minor，26 条 deferred Minor 全部 `ACCEPTABLE TO MERGE`；2 个 Important 在唯一一轮 final fix wave（`4ead58a`）修复，scoped re-review 判定全部 ADDRESSED、无新破坏。
- 最终门禁（HEAD `4ead58a` 独立复跑）：`uv run pytest -q` **317 passed / 覆盖率 96.15%**（≥80% 阻断门禁达标）；`ruff check .` All checks passed；`mypy packages services` Success（93 source files）；`python3 scripts/verify_workflow.py` 11/11 PASS；`docker compose config -q` exit 0；`git status --short` 空。
- 无残留阻断项。

## 分组评审

### Group A — Task 1–4：identity 权限 / shared relay 与内部令牌 / product 迁移 + internal SKU / SPU 导入导出（`fa5c934`..`38a1db3`）

- 评审（`f9dba1c..cc9d5bc`）REQUEST FIXES：3 Important（I-1 CSV 公式注入；I-2 空白 INTERNAL_API_TOKEN fail-open；I-3 import_spus 并发冲突 rollback 丢租户上下文致幂等回查 409）+ 4 Minor。
- Fix Round 1（`38a1db3`）：I-1/I-2/I-3/M-1 修复；scoped re-review 全部 ADDRESSED。

### Group B1 — Task 5–6：supply 骨架、21 表初始迁移与 RLS、仓库/库存调整/append-only 账本（`6b0d26c`、`5ab3beb`）

- 评审 APPROVE（0 Critical / 0 Important / 6 Minor deferred），无 fix loop。

### Group B2 — 索引补建 + Task 7–9：供应商与货源、采购单/退货、调拨与盘点（`86b2577`..`90db0c5`）

- 评审（`5ab3beb..8bc2a4a`）REQUEST FIXES：I-1 `PurchaseOrderCreate.lines` 缺 `max_length=500`；M-1 `PurchaseOrderCreate.currency` 接受 1 位币种（Ruling M2-4）→ Fix Round 1（`90db0c5`）修复；scoped re-review 全部 ADDRESSED。

### Group B3 — Task 10–11：期初导入/库存预警/平台对账、物流渠道与物流单（`c6a3f44`、`aaf613d`、`3953751`）

- 评审（`90db0c5..aaf613d`）REQUEST FIXES：I-1 期初导入幂等先查后插并发同 `import_key` 无 `IntegrityError` 兜底→500；I-2 物流单写接口无锁 → Fix Round 1（`3953751`）修复；scoped re-review 全部 ADDRESSED。

### Group C — Task 12–13：gateway 路由、部署与迁移契约、文档验收（`67364a7`、`d1ca093`）

- 评审 APPROVE（0 Critical / 0 Important / 4 Minor deferred）；报告偏离 1–9 全部接受。

## 全分支最终评审（final review）

- 评审范围：`7afea36..d1ca093`（17 个提交、74 个文件、约 11.5k 行新增）；模型 `group/high-model:max[1m]`；结论 REQUEST FIXES（Ready to merge: With fixes）；0 Critical / 2 Important / 4 新发现 Minor。
- Important I-1：`clients.py` 的 `resolve_skus_batch`/`ensure_sku_ids_exist` 未按 product `/internal/skus/resolve` 的 500 上限分片 → 期初导入/盘点明细/平台对账三个允许 1000 条的接口在 >500 SKU 时整单 502 → 修复（`4ead58a`）：按 ≤500 串行分片合并结果 + respx/API 级测试。
- Important I-2：`PurchaseOrderTransitionRequest.comment` 缺 `max_length=500` → 超长审批意见落库 `varchar(500)` 抛 DataError → 500 → 修复（`4ead58a`）：`Field(default=None, max_length=500)` + 501 字符 approve/reject → 422 测试。
- 新发现 Minor：N-1 金额/数量字段未对齐 DB 上限（`max_digits=18, decimal_places=4` / `le=2_147_483_647`）；N-2 `WarehouseUpdate` 显式 null 静默忽略；N-3 `GET /inventory-warnings` 无分页；N-4 `resolve_skus` 暂无 API 调用点。均 deferred。
- Deferred Minors Triage：26 条全部 `ACCEPTABLE TO MERGE`（MUST FIX BEFORE MERGE 0 条）。
- final fix wave scoped re-review（区间 `d1ca093..4ead58a`）：I-1、I-2 ADDRESSED，无新 Critical/Important 破坏；3 条非阻断 Out-of-Scope 观察（实施报告增删行统计小偏差；`verify_workflow` 代码提交未改文档 WARN 属预期；`ensure_sku_ids_exist` 先于调用方去重致重复缺失 ID 404 文案可能重复）。

## 裁定（Rulings，含若错的代价）

- Ruling M2-0（分支）：M1 收尾菜单待用户决定期间，M2 在从 M1 HEAD 切出的本地分支 `feat/m2-supply` 上推进；不合并 master、不 push，待用户授权 — 后续已获用户授权合并 master 并 push。
- Ruling M2-1（worker ask）：Task 2 的 `test_identity_relay_reexports_shared_relay` 追加到 `services/identity/tests/test_outbox.py`（验证 `lms_identity.relay` 对 `lms_shared.relay` 的 re-export 契约）— 若错代价：仅测试文件位置，可迁移。
- Ruling M2-2：按设计细化 §4.2 补齐 `inventory_ledger (tenant_id, ref_type, ref_id)` 与 `tracking_event (tenant_id, shipment_id, happened_at)` 两个索引；因分支未发布，直接在 `0001_supply_init` 与 ORM 模型追加（`86b2577`），不改版本头 — 若错代价：多 2 个索引写入放大微小。
- Ruling M2-3：`POST /inventory-adjustments` 的 `reason` 入参不落库，不新增列 — 若错代价：后续需按 reason 审计时补迁移加列（未发布，代价低）。
- Ruling M2-4：Task 8 评审 M-1 经核实为真实 brief 偏差（`PurchaseOrderCreate.currency` 应为 3 位），并入 Fix Round 1 修 `min_length=3` + 测试 — 若错代价：若设计本意允许 1 位币种会误拒；但 brief 明写 str(3)。
- Ruling M2-5：M2 全分支 final review 范围定为 `7afea36..HEAD`（只评审 M2 自身提交，避免重复评审已在 M1 归档的 M1 变更）— 若错代价：若 M2 分支改动过 M1 已评审逻辑会漏评；实际未改动。

## Deferred minors 与已知限制

- Group A：M-2 product conftest 顶部 `INTERNAL_API_TOKEN` setdefault 对宿主环境敏感；M-3 `spu_import_record` 缺 `tenant_id` 单列索引（复合唯一约束已覆盖查询）；M-4 identity 0003 回填 / product 0002 授权 DO 块零行/后置角色路径无专门测试。
- Group B1：M-3 `updated_at` 可空性、`logistics_channel` 无 `deleted_at` 与设计细化 §1 口径差异；M-4 余额行不存在且 delta<0 路径缺直接测试；M-5 `main.py` lifespan/relay 启动路径无测试覆盖；M-6 仓库唯一约束 IntegrityError 宽泛映射 409。
- Group B2：M-2 PATCH suppliers/sourcing-offers 非 name 字段显式 null 静默忽略；M-3 `list_suppliers` keyword 未转义 LIKE 通配符；M-4 盘点 complete diff 基准无锁读（brief 算法如此）；M-5 `add_in_transit` 无余额行且 delta<0 先 INSERT 0 行再抛 409、在途不足分支无直接测试；M-6 列表 status 过滤参数类型不一致；M-7 `GET /purchase-orders/{id}/approvals` 返回裸数组；M-8 原地改 0001 初始迁移（已升级旧库需重建；迁移测试只断言索引名）。
- Group B3：M-1 `LogisticsChannelUpdate` 对 type/status 显式 null 静默忽略；M-2 渠道/物流单列表 type/status 过滤参数未约束枚举；M-3 期初导入逐行调 `apply_on_hand_change` 1000 行 N+1；M-4 `warehouse_map` 同名多 active 仓结果不确定；M-5 `update_logistics_channel` 全部 IntegrityError 统一报名称已存在；M-6 `pack_shipment` 省略 `carton_no` 清空已有箱号。
- Group C：test_deploy 循环元组风格；README/README.en「4 个应用服务」文案过期（M0/M1 遗留）；test_migrations count 循环未追加 supply 表；代理测试命名。
- final review 新发现 Minor N-1..N-4 全部 deferred。
- 已知限制（final review「Declined to judge」）：Web 前端 M3 起；`inventory_balance.reserved/frozen` 占用释放归 M4；平台库存自动拉取/自动调库存不在本地可验证范围；手工调整/安全库存不校验 sku_id 存在（design §5.1）；仅持 `supply:approve` 可执行采购单全部 transition（计划 Task 8 原文口径）；真实跨进程联调以 respx 契约 mock 替代；gateway 概率性限流测试跨分钟边界偶发（既有）。

## 待办（跨里程碑）

- M3 刊登：复用 product 内部 SKU 解析；supply 的库存/成本字段可作刊登数据来源。
- M4 订单：`inventory_balance.reserved/frozen` 占用/释放 API（ADR 0001 只预留表结构）与订单出库扣减。
- 后续硬化（非阻断）：金额/数量字段 DB 上限对齐（N-1）；统一各 PATCH 显式 null 语义；`GET /inventory-warnings` 分页；README「4 个应用服务」文案更新；期初导入批量落账优化；补 `complete` 并发与 `add_in_transit` 在途不足测试；M1 归档跨里程碑待办仍有效。
- V1 发布前：平台开发者资质与真实店铺/跨服务联调。
