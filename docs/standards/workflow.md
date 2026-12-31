# 工作流规范

## 阶段

需求分析 → 设计 → 计划 → 实现 → 测试 → 评审 → 发布

| 阶段 | 产出 | 存放位置 | 完成标准 |
|---|---|---|---|
| 需求分析 | 需求文档 | `docs/project/requirements/` | 需求可验收 |
| 设计 | 设计文档 | `docs/superpowers/specs/YYYY-MM-DD-<topic>-design.md` | 用户批准 |
| 计划 | 实施计划 | `docs/project/plans/YYYY-MM-DD-<topic>-plan.md` | 可执行、每步有验证标准 |
| 实现 | 代码 + 测试 | `services/`、`apps/`、`packages/` | TDD、代码评审 |
| 测试 | 测试结果 | `docs/project/reviews/` | 覆盖率 ≥ 80% 门禁通过 |
| 评审 | 评审记录 | `docs/project/reviews/` | 无阻塞问题 |
| 发布 | 发布说明 | `docs/project/reviews/` | V1 发布标准全部通过 |

## 规则

- 设计未批准，不写实现代码。
- 详细设计（C4 / 数据模型 / 接口契约）与原型先于实施计划。
- 实施前必须有计划；计划里每个任务有验证标准。
- 先写失败测试，再写实现（TDD）。
- 没有新鲜验证证据，不声称完成。
- 需求或设计变化 → 先改设计文档（并在「修订记录」记一行），再改代码。
- 未回答的问题不得写成「按推荐默认采纳」；未确认项标「未确认假设」。
- 讨论过的内容必须落地，不做范围裁剪。

## 自动校验

`scripts/verify_workflow.py` 校验工作流规范与文档更新验收（必填文档、设计文档状态与章节、计划头部与任务步骤、索引同步、链接、阶段门禁、文档已入 git）：

- SessionStart hook：注入校验结果与当前阶段
- Stop hook：校验失败时阻断结束并回传原因

配置：`.claude/settings.json`。
