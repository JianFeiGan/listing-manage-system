# M1 任务评审记录（Task 1–14 + 全分支最终评审 + 裁定与 deferred minors）

> 来源：SDD ledger `.superpowers/sdd/2027-01-01-m1-products-and-accounts/progress.md`（gitignored，此处外置摘要）。
> 分支：`feat/m1-products-and-accounts`；merge-base(master) = `9c4f29f`；代码最终 HEAD = `5503cc6`（评审记录归档提交紧随其后）。

## 结论先行

- M1 全部 14 个 Task 完成；各组评审通过，全分支最终评审（高能力模型）的 1 Critical + 1 Important + 5 个可修 Minor 已在单次 final fix wave 修复，scoped re-review 判定全部 ADDRESSED、无新 Critical/Important 破坏。
- 最终门禁（HEAD `5503cc6` 独立复跑）：`uv run pytest -q` **243 passed / 覆盖率 94.74%**（≥80% 阻断门禁达标）；`ruff check .` All checks passed；`mypy packages services` Success（74 source files）；`pnpm --dir apps/web test` 通过（views 100%，17 个前端测试，前端未改动）；`python3 scripts/verify_workflow.py` 11/11 PASS；`git status --short` 空。
- 无残留阻断项；final review 列出的 deferred Minor 全部判定 `ACCEPTABLE TO MERGE`。

## 分组评审

### Task 1–2 — shared auth 与 identity 权限迁移（`340b02e`、`8a49129`）

- 评审结论：SPEC PASS / CODE QUALITY APPROVED / VERDICT APPROVE；6 条 Minor parked（见下）。
- Ruling M1-7（worker ask）：允许把 `tests/contract/test_migrations.py` 期望值改为 `0002_m1_permissions`（随 Task 2 提交）。

### Task 3–7 — product 服务（`0fe85ba`..`d6ffa00`）

- 首轮评审后 Fix Round 1 修复 `PATCH /skus/{id}` 的 `status` null/空串缺陷（Ruling M1-13，提交 `d6ffa00`），scoped re-review 判定 ADDRESSED。
- deferred Minor：非 convert transitions 响应多 `spu_id: null, sku_ids: null`；状态机流转无 `SELECT FOR UPDATE` 行锁（极端并发可多出孤儿 draft SPU）；`PATCH /skus/{id}` 跨租户 404 与 converted 后 409 未单独断言。

### Task 8–11 — 平台服务（`b609f92`..`9a5ca45`）

- 实施报告 concern 1/2/3/5 经裁定 M1-16 在评审前修复（`9a5ca45`：TikTok `authorize_url` 用 `service_id`、TikTok `fetch_shop` 按调研 R1099 签名且无 credentials 抛 `MISSING_CREDENTIALS`、Amazon 传 `external_id` 优先作为店铺 ID、`complete_authorization` 换 token 失败转 502 `UPSTREAM_ERROR`）。
- 评审结论：APPROVE（SPEC PASS / QUALITY APPROVED；0 Critical / 0 Important / 7 Minor deferred）。

### Task 12–14 — gateway 路由 / 部署与迁移契约 / 文档验收（`c7bc053`、`06017fb`、`889caa1`、`86f2e51`、`7172194`）

- 预审修复：M1-17（迁移契约扩为 6 服务）、M1-18（eBay RuName 与 OAuth 回调 URL 分离配置，提交 `86f2e51`）。
- 首轮评审 REQUEST FIXES：Important 发现 1（README 进度 callout 测试数/覆盖率过期）与 Minor 发现 2（CHANGELOG 缺 `EBAY_OAUTH_REDIRECT_URI`）在 Fix Round 1 修复（`7172194`，仅 3 个文档文件）；发现 4（M1-18 新测试未断言 token 落库字段）记 deferred；发现 3 经核实为 controller 邮件笔误，计划与 brief 无需修改（见 Ruling）。
- scoped re-review：All findings addressed, no new Critical/Important breakage。

## 全分支最终评审（final review）

- 评审范围：`9c4f29f..7172194`（31 个 commit、84 个文件）；模型 `group/high-model:max[1m]`；结论 REQUEST FIXES（Ready to merge: With fixes）。
- Critical #1：TikTok token 请求的 `app_secret`/`auth_code`/`refresh_token` 在 GET query 中，httpx 默认 INFO 请求日志会把完整 URL 写入平台服务日志 → 修复：`configure_logging` 统一把 `httpx`/`httpcore` 压到 WARNING + 两个回归测试（RED 2 failed → GREEN 33 passed）。
- Important #2：类目 `path` 超 `varchar(500)` 触发 DB 长度错误 → 500 → 修复：`CategoryPathTooLongError`（422 `CATEGORY_PATH_TOO_LONG`）落库前校验 + 500/501 边界测试。
- Minor #1 README 旧数字同步；#2 计划 Self-Review 表名笔误（`spu_image`→`product_image`、`category_attribute`→`attribute`）；#3 identity 迁移测试重命名为 `test_m1_permissions_seeded`；#4 HTTP 429 归为可重试；#5 `ProductImageCreate.sort` 限定 32 位整数范围；#6 `complete_authorization` 并发首次授权唯一冲突转 409；#7 M2 规划文档保留在本分支（见 Ruling）。以上 #1–#6 已在 final fix wave（5 个提交 `6eaabe0`..`5503cc6`）修复。
- Deferred Minors Triage：`MUST FIX BEFORE MERGE` 0 条；既有 deferred/parked 项全部 `ACCEPTABLE TO MERGE`。
- final fix wave scoped re-review（区间 `7172194..5503cc6`）：Critical #1、Important #2、Minor #1–#6 全部 ADDRESSED；Minor #7 确认 M2 文档未被改动；无新破坏；`Fix round: All findings addressed, no new Critical/Important breakage`。

## 裁定（Rulings，含若错的代价）

- Ruling M1-1：M1 只交付后端服务 + 网关路由 + 部署 + 文档，不做 Web 页面（design §8.2 M1 验收只含后端能力）— 若错需在 M3 前补前端页面。
- Ruling M1-2：「token 自动刷新」= 按需刷新（`get_valid_access_token` 在剩余有效期 < `token_refresh_skew_seconds` 时自动 refresh）+ 手动刷新接口 `POST /api/v1/shops/{id}/authorize/refresh`；不做跨租户后台定时刷新（RLS 下无法跨租户枚举）；刷新失败置 `status=invalid` + `last_error`（截断 ≤500）。
- Ruling M1-3：PlatformAdapter 在 M1 只实现 OAuth 子集（capabilities / authorize_url / exchange_code / refresh_access_token / fetch_shop）；刊登/订单/结算/广告方法归 M3–M5 — 若错 M3 扩展接口。
- Ruling M1-4：批量导入导出不列入 M1 计划范围（design §3.2.1 M1 验收未涉及）— 已在 M2 计划 Task 3–4/10 承接。
- Ruling M1-5：Task 10 的平台 OAuth endpoint/参数以调研文档已核实内容为准；未核实项在代码注释标明，不得编造。
- Ruling M1-6（执行方式）：M1 使用 Orca worker 按 Task 组顺序执行（同一 worktree 顺序执行避免写冲突），每组完成后控制器生成 review package 并派只读 Orca reviewer 复核；Critical/Important 发现由控制器发回原 worker 修复。
- Ruling M1-7：允许把 `tests/contract/test_migrations.py` 期望的 identity 迁移版本改为 `0002_m1_permissions`（新增迁移 0002 的必然结果，计划遗漏）— 若错回滚该行即可。
- Ruling M1-8：pytest 模块同名冲突 → 重命名 product 迁移测试为 `test_product_migrations.py`、平台服务为 `test_platform_migrations.py`，删除 conftest 的 `sys.modules.pop` 变通（计划已同步 `f40bcb1`）— 理由：变通依赖收集顺序，反向运行会再冲突。
- Ruling M1-9：422 保持 FastAPI 默认 `detail` 数组（与 identity 一致）；SKU status 保持 `str`；`owner_id`/`assignee_id` 跨服务成员校验记为 M1 已知限制（无 identity 内部成员 API）；httpx dev 依赖、`updated_at` Python onupdate 接受。
- Ruling M1-10：Temu 无已核实 refresh token 机制 → `refresh_access_token` 抛 `PlatformError(code="UNSUPPORTED_REFRESH", retryable=False)`（调研 §4.2/§5.1：token 失效码 3000034 需重新授权）— 若错仅影响 Temu refresh 分支。
- Ruling M1-11：`capabilities()` 未核实不承诺：amazon/ebay 全 True；tiktok_shop `ads=False`；temu `settlements=False`（调研 §0.2/§5.1）— 若错后续核实后改布尔值。
- Ruling M1-12：`AppError.__init__` 只收 `message`（code/status_code 为 ClassVar）→ Task 11 用 `UpstreamError(AppError)`（code=UPSTREAM_ERROR，status_code=502）；已写回计划 `36da856`。
- Ruling M1-13：Task 7 `PATCH /skus/{id}` 的 `status` 明确为非空 `str(1..32)`（显式 `null`/`""`/超长 → 422）— 已补计划并修复 `d6ffa00`。
- Ruling M1-14（流程教训）：M2–M8 计划草稿未完成前一律放在 `/tmp` 起草，写完 Self-Review 并 `git add` 后再移入 `docs/superpowers/plans/` — 未跟踪计划文件会让 `verify_workflow.py` 失败并卡住 worker 的 Stop hook。
- Ruling M1-15（显示层脱敏说明）：宿主工具回显会把部分普通英文单词替换为双花括号占位符，但磁盘文件内容是正常英文（已用字节 hex 核实）；worker/reviewer 禁止做 base64/hex/exec 绕过或建探针文件。
- Ruling M1-16：Task 8–11 报告 concern 1/2/3/5 属正确性与失败显形问题，在评审前按调研 R1088/R1099/R143/R230 与 M1-12 修复：① TikTok `authorize_url` query 用 `service_id`（= client_id）而非 `app_key`（两者是否恒等未核实，注释与已知限制写明）；② `PlatformAdapter.fetch_shop` 增可选 `credentials`/`external_id`，TikTok 传 credentials 时按 R1099 带 `app_key`/`timestamp`/`sign`（HMAC-SHA256 hexdigest，hex 编码注释标未逐字核实），未传抛 `MISSING_CREDENTIALS`（retryable=False）不发未签名请求；③ Amazon `fetch_shop` 传入 `external_id`（回调 `selling_partner_id`）时优先作为店铺 ID，未传保留 marketplace id 回退；④ `complete_authorization` 的 `exchange_code` 抛 `PlatformError` → 回滚 + `UpstreamError("平台授权码换取 token 失败")`（502，不泄露平台响应，不写脏授权）。已写回计划 `6dd093a` — 代价：后续 M2/M3 拉店须传 credentials/external_id。
- Ruling M1-17：`infra/migrate.sh` 迁移链扩为 6 个服务后，`tests/contract/test_migrations.py` 同步扩展为 shared/identity/worker/plugin-runner/product/平台服务 6 个迁移与 2 个新 schema 的 `app_user` 授权断言（计划 `6dd093a`）— 代价：契约测试多跑 2 个 alembic 迁移（秒级）。
- Ruling M1-18：`OAUTH_REDIRECT_URI` 单值无法同时满足 eBay RuName 与 Amazon 回调 URL → `PlatformSettings.ebay_oauth_redirect_uri`（env `EBAY_OAUTH_REDIRECT_URI`），`oauth.py` 的 `_redirect_uri_for` 仅对 ebay 优先取它（空串/None 回退 `oauth_redirect_uri`）；compose/env.example/README 同步（计划 `909e0bf`、代码 `86f2e51`）— 代价：多一个可选环境变量，未配置时行为与原契约一致。
- Ruling（Task 12-14 Minor #3）：评审称计划/brief 写了 `-k redirect_uri` 致 RED 选择器漏命中，经核实计划与 `task-13-brief.md` 均无 `-k` 字样（该命令仅出自 controller 预审邮件）；implementer 已自行用 `-k "ru_name or redirect_uri"` 得到真实 RED，计划/brief 无需修改 — 代价：无，仅澄清归属。
- Ruling（final review Minor #7）：M2 规划文档（需求/设计/ADR）保留在 M1 分支随本次合入 master，不拆分支 — 理由：M2 紧随 M1 推进，文档为 M2 计划与实现前置 — 若错代价：master 提前出现 M2 已采纳 ADR，无运行时影响，可在 M2 首提交前整理。

## Deferred minors 与已知限制

- Task 1–2 parked：权限回填无自动化迁移测试（临时脚本已验；final review triage 判定 ACCEPTABLE TO MERGE）；`decode_token` 对 permissions/scope 的宽容回落（原样迁移）；test_auth 折行风格；lms-shared 未声明 fastapi 依赖（既有缺口）；迁移回填依赖迁移账号为超级用户绕过 RLS（现行 migrate.sh 满足，作为部署约束：不得用受限角色跑迁移）；Task 14 前 verify_workflow 文档同提交 WARN（已消除）。
- Task 3–7 deferred：见各组评审小节（全部 ACCEPTABLE TO MERGE，建议 M3 硬化时对状态机 convert 加行锁）。
- Task 8–11 deferred（全部 ACCEPTABLE TO MERGE）：eBay 授权 scope 未含 `sell.marketing`（M5 启用 eBay 广告前须补 scope 并重新 consent）；TikTok 业务错误 `retryable` 一律 False（M3 接入重试前补已核实限流业务码）；TikTok/Temu 业务错误 `code`/`errorCode` 未复用 `_safe_code` 过滤（502 固定文案不泄露，`last_error` 不经 API 返回）；Amazon `marketplace.id` 未按 brief 注释标明调研 §1.6 #10 未核实；部分请求 schema 与 brief 字面类型细微收紧/放宽；Amazon 回退路径测试未断言 `ShopIdentity.external_id` 回退值、能力矩阵测试仅抽样；实施报告 §4/§7 残留修复前描述（仅未跟踪材料）。
- Task 12–14 deferred：发现 4（M1-18 新测试只断言 redirect_uri 与 200，未断言 token 落库字段）— ACCEPTABLE TO MERGE（token 落库由既有用例覆盖）。
- 其他已知限制：真实平台沙箱/店铺联调（平台开发者资质）不在本地可验证范围；TikTok `service_id` 与 `app_key` 是否恒等、HMAC hex 编码细节、Temu `fetch_shop` 字段未核实；`state` JWT 10 分钟内可重放（无状态签名设计）；`get_valid_access_token`/`_do_refresh` 内部会 `commit()` 当前 session（M3 注意事务边界）；gateway 概率性限流测试跨分钟边界偶发（既有测试，非 M1 引入）。

## 待办（跨里程碑）

- M2 供应（13 个 Task）：计划草稿在 `/tmp/m2-supply-plan-draft.md`（按 M1-14 暂行保管），M1 收尾后移入 `docs/superpowers/plans/`。
- M3 前：eBay `sell.marketing` scope 评估、TikTok 限流业务码 `retryable`、`_safe_code` 复用、`get_valid_access_token` 事务边界、状态机 convert 行锁。
- V1 发布前：平台开发者资质与真实店铺验证。
