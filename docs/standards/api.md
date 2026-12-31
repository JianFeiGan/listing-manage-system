# API 规范

- REST + OpenAPI（FastAPI 自动生成）
- URL：`/api/v1/{resource}`，复数、kebab-case
- 认证：JWT Bearer；租户上下文由 gateway 透传
- 统一响应与错误模型：`{ "code": "...", "message": "...", "data": ... }`
- 错误码可枚举、可检索
- 分页：`page` / `page_size`，返回 `total`
- 写接口支持 `Idempotency-Key`
- 内部接口 `/internal/*` 仅服务间调用
- 时间：ISO 8601 UTC
- 破坏性变更升 `/api/v2`
