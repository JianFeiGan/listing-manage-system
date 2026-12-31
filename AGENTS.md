# AGENTS.md

跨境多平台商品管理系统（listing-manage-system）：对外 SaaS、多租户；Vue 3 前端 + Python 后端；多个可独立启动的服务。

## 读什么

| 触发 | 读 |
|---|---|
| 做设计 / 需求 / 架构 | `docs/project/design/` |
| 写代码 / 写测试 / 提交 | `docs/standards/README.md` |
| 写文档 | `docs/standards/docs.md` |
| 写计划 / ADR / 评审 | `docs/project/` |

文档冲突时，按 `docs/standards/README.md` 的「约束优先级」执行。

## 硬约束

- V1 = 全量 12 个业务模块 + 多租户 + 插件机制 + 高可用；讨论过的必须做，不存在「以后再做」。
- 测试覆盖率 ≥ 80%，阻断门禁，不得降低阈值。
- 业务表带 `tenant_id`，PostgreSQL RLS 兜底。
- 插件只走 `plugin-runner`（进程外）；平台适配器与租户插件分开。
- 服务间不直连数据库：同步走内部 API，异步走 outbox 事件。
- 中文交流、中文注释。

## 工作流

需求 → 设计文档（用户批准）→ 实施计划 → TDD 实现 → 测试 + 覆盖率门禁 → 评审 → 发布。

没有新鲜验证证据，不声称完成。
