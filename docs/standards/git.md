# Git 规范

- 主分支受保护；功能开发用 `feature/<topic>`，修复用 `fix/<topic>`
- 提交信息：Conventional Commits（`feat` / `fix` / `docs` / `refactor` / `test` / `chore`）
- 提交前：lint、类型检查、测试通过
- 提交前看 `git log --oneline -3` 与 `git status`：有并发 / 他人提交先核对，防止覆盖
- 不提交 secrets / `.env` / 凭据
- 提交与推送需用户明确授权
- 一个提交只做一件事
