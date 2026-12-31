# M0 Task 评审记录（Task 1–2 + deferred minor）

> 来源：SDD ledger `.superpowers/sdd/2026-12-31-m0-engineering-foundation/progress.md`（gitignored，此处外置摘要）。

## Task 1 — monorepo 骨架与质量门禁（`dc95ec0..31c884c`）

- 评审：Spec compliance ✅；Task quality **Approved**
- Important [plan-mandated]：CI 中间态必红（scripts lint、`mypy services` 未建、coverage 0）→ controller 裁定：lint + 安全项单独修（`9e9711a`）；其余待后续 task 自然解除；阈值 / CI 文本不改
- Minor（deferred）：
  1. `[tool.coverage.run] source` 列了尚不存在的包 → `--cov` 有 no-data 噪音
  2. `tests/contract/test_quality_gate.py` 只断言 `continue-on-error: true` 不存在；`if: false` / `|| true` 仍会通过

## Task 2 — shared kernel：config / errors / context / logging（`4cc2c2d..8f59938`）

- 评审：Spec compliance ✅；Task quality **Approved**
- Minor（deferred）：
  1. `logging.JsonFormatter` 忽略 `exc_info` → `logger.exception` 丢 traceback
  2. `configure_logging` / `get_logger` 无测试覆盖
  3. `test_settings_requires_jwt_secret` 未断言缺的是 `jwt_secret`
  4. `context.py` 的 `ContextVar` 定义在 `RequestContext` 之前（依赖 postponed annotations）

## Task 3 — shared kernel：db / tenant / RLS（`0ca3b23`）

- 实现已提交；评审待做（review package → task reviewer）

## 待办（跨 Task）

- Task 4–13 未做
- 平台 API 能力矩阵 / AI 供应商清单 / 财务口径等未核实（见设计文档 §11 / §7.1）
