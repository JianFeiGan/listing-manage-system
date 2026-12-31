# 编码规范

## 通用

- 最小代码解决问题；不做未被要求的功能、抽象、配置
- 外科手术式修改：只改与任务相关的行
- 中文注释、中文交流
- 命名清晰；不留死代码

## Python

- Python 3.12；`uv` 管理依赖与虚拟环境
- FastAPI + Pydantic v2 + SQLAlchemy 2.0（async）+ Alembic + httpx
- 服务内分层：`api / application / domain / infrastructure`
- 类型注解齐全；ruff、mypy 通过
- 异步 I/O；不在 async 函数里做阻塞调用
- 时间一律 UTC 存储

## Vue

- Vue 3 + TypeScript + Vite + Pinia + Vue Router + Element Plus + Axios + Vue I18n
- Composition API（`<script setup lang="ts">`）
- `pnpm` 管理依赖
- 类型完整，不用 `any`
- 组件测试 Vitest；E2E Playwright
