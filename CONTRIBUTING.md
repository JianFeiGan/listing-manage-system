# 贡献指南

感谢你关注 **listing-manage-system**（跨境多平台商品管理系统）！欢迎报告问题、提出需求、改进文档或提交代码。

> 中文 / English are both welcome in Issues and Pull Requests.

## 目录

- [行为准则](#行为准则)
- [如何贡献](#如何贡献)
- [开发环境搭建](#开发环境搭建)
- [提交前质量门禁](#提交前质量门禁)
- [分支与提交规范](#分支与提交规范)
- [Pull Request 规范](#pull-request-规范)
- [设计文档与工程规范](#设计文档与工程规范)
- [开源协议](#开源协议)

---

## 行为准则

参与本项目即表示你同意遵守 [行为准则（Code of Conduct）](CODE_OF_CONDUCT.md)。

## 如何贡献

### 报告 Bug

使用 [Bug Report](https://github.com/JianFeiGan/listing-manage-system/issues/new?template=bug_report.yml) 模板提交 Issue，尽量附上复现步骤、期望结果、实际结果与环境信息。

### 提交功能建议

使用 [Feature Request](https://github.com/JianFeiGan/listing-manage-system/issues/new?template=feature_request.yml) 模板提交 Issue，说明要解决的问题与使用场景。

> 安全漏洞请不要开公开 Issue，按 [SECURITY.md](SECURITY.md) 私下报告。

### 提交代码

1. Fork 本仓库
2. 从 `master` 创建分支（`feature/<topic>` 或 `fix/<topic>`）
3. 先写失败测试，再写实现（TDD）
4. 本地跑通全部质量门禁
5. 提交 Pull Request 并说明变更与验证证据

---

## 开发环境搭建

### 环境要求

- Python 3.12+ 与 [uv](https://docs.astral.sh/uv/)
- Node.js 22+ 与 pnpm 10
- Docker（`pytest` 中的 testcontainers 会拉起 PostgreSQL 16 容器）

### 安装依赖

```bash
git clone https://github.com/JianFeiGan/listing-manage-system.git
cd listing-manage-system

uv sync --all-packages        # 后端 workspace 全部依赖
pnpm install --frozen-lockfile
```

### 运行测试

```bash
uv run pytest                 # 后端测试（默认附带覆盖率统计，< 80% 失败）
pnpm --filter web test        # 前端测试（v8 覆盖率阈值 80%）
pnpm --filter web dev         # 前端本地开发 http://localhost:5173
```

---

## 提交前质量门禁

与 CI 一致，全部为**阻断门禁**：

```bash
uv run ruff check .
uv run mypy packages services
uv run pytest
pnpm --filter web test
```

- 测试覆盖率 ≥ 80% 是硬约束：不得降低阈值、不得绕过门禁
- 没有新鲜验证证据，不要声称完成（先跑测试再提交）

---

## 分支与提交规范

- 分支：从 `master` 切出，`feature/<topic>` 或 `fix/<topic>`
- 提交信息：遵循 Conventional Commits（`feat:` / `fix:` / `docs:` / `refactor:` / `test:` / `chore:`）
- 一个提交只做一件事
- 不提交 secrets、`.env`、凭据等敏感信息
- 改动与目标无关的代码不要顺手修改

---

## Pull Request 规范

- 写清：改了什么、为什么、如何验证（附命令与输出）
- 关联相关 Issue（如 `Closes #123`）
- 检查清单见 [PR 模板](.github/PULL_REQUEST_TEMPLATE.md)
- 保持现有代码风格，补充/更新对应测试与文档

---

## 设计文档与工程规范

- 工程规范：[docs/standards/README.md](docs/standards/README.md) — 编码、测试、Git、API、架构、文档、工作流
- 设计文档：[docs/superpowers/specs/](docs/superpowers/specs/)
- 研发流程：需求 → 设计 → 计划 → TDD 实现 → 测试 → 评审 → 发布（见 [docs/standards/workflow.md](docs/standards/workflow.md)）

**硬约束**（任何贡献都不可违反）：

- 业务表带 `tenant_id`，PostgreSQL RLS 兜底
- 服务间不直连数据库：同步走内部 API，异步走 outbox 事件
- 插件只走 `plugin-runner`（进程外），扩展点版本化
- 测试覆盖率 ≥ 80%，阻断门禁
- 中文注释、中文交流

---

## 开源协议

提交贡献即表示你同意以 [Apache License 2.0](LICENSE) 授权你的贡献。
