# 安全策略

## 报告漏洞

**请不要在公开 Issue、Discussion 或 Pull Request 中披露安全漏洞。**

请通过 GitHub 的私有漏洞报告提交：

<https://github.com/JianFeiGan/listing-manage-system/security/advisories/new>

报告中请尽量包含：

1. 漏洞描述与影响范围
2. 复现步骤（PoC）
3. 受影响的版本 / 提交
4. 建议的修复方案（如有）

我们会在 48 小时内确认收到，并尽快给出评估、修复与披露计划。

## 支持的版本

| 版本 | 支持状态 |
|---|---|
| 0.1.x（M0 工程底座） | ✅ 支持 |

## 安全设计要点

- **多租户隔离**：业务表带 `tenant_id`，PostgreSQL RLS（ENABLE + FORCE）兜底；应用连接使用受限角色 `app_user`（非 superuser、无 BYPASSRLS），连接建立时强制校验
- **凭据**：`JWT_SECRET`、数据库口令等仅通过环境变量注入；仓库不提交 `.env` 与凭据（见 `.gitignore`）
- **插件**：插件只在独立进程 `plugin-runner` 中执行；handler 模块 allowlist、最小化环境变量、超时中止进程组
- **网关**：JWT 校验（仅接受 access token、租户 token 必须带 `tenant_id`）、租户上下文注入、限流

## 已知限制

- 完整的插件沙箱、服务间 scope token 与权限码校验按设计文档在 **M7（插件体系完善）** 补齐；M0 阶段 `plugin-runner` 仅在内部网络，不经 nginx 对外暴露
- `infra/docker-compose.yml` 是本地开发脚手架，**严禁直接用于生产**（含 dev 默认口令）

## 非安全问题

使用、部署或功能建议请通过 [Issues](https://github.com/JianFeiGan/listing-manage-system/issues) 反馈。
