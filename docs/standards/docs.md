# 文档规范

## 放哪

| 文档 | 位置 |
|---|---|
| 设计文档 | `docs/superpowers/specs/YYYY-MM-DD-<topic>-design.md` |
| 需求 | `docs/project/requirements/` |
| 实施计划 | `docs/project/plans/YYYY-MM-DD-<topic>-plan.md` |
| ADR | `docs/project/adr/NNNN-<title>.md` |
| 评审 / 复盘 | `docs/project/reviews/` |
| 规范 | `docs/standards/` |

## 规则

- 单一事实来源：一个事实只在一处维护，别处引用
- 文档与代码同提交；设计变了先改设计文档
- 命名：日期前缀 + 主题；ADR 用 4 位编号
- 文档中不写敏感信息（密钥、token）
