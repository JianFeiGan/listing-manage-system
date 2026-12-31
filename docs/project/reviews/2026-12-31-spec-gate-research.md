# Spec 门禁业界调研笔记（2026-12-31）

> 目的：为本仓库 `scripts/verify_workflow.py` 的评审与优化提供一手依据。
> 方法：只采信官方文档、官方仓库与源码；未检索到的内容明确标为「未验证」，不做推测补全。
> 说明：调研期间工作树里的 `scripts/verify_workflow.py` 已有更新（已含 `stop_hook_active` 防死循环、hook 配置 JSON 解析、路径越界保护、TDD 标记检查等），本文的「我们现状」以调研时工作树版本为准。

## 0. 结论先行

1. **业界没有统一的「spec gate」协议或标准**。实际存在的是几类彼此独立的门禁：结构校验 / 规范 lint（OpenSpec、Spectral、Vale 等）、跨工件分析与覆盖检查（Spec Kit、Kiro、Doorstop）、以及 agent 运行时 hook（Claude Code、Kiro Hooks）。
2. **要区分「确定性校验」和「提示词约束 agent」**。OpenSpec `validate`、Spectral、Redocly、Vale、markdownlint、lychee、oasdiff、buf 都是有退出码的确定性工具；Spec Kit 的 `analyze` / `checklist`、Kiro 的 `Analyze Requirements` 主要是写给 agent 的 Markdown 指令或 IDE 工作流能力，**不等价于可强制执行的 CI 门禁**（详见各节）。
3. **成熟工具的共同模式**：
   - 明确严重级别（error / warning / info）与失败阈值（默认只 error 失败，可 `--strict` 或 `--fail-severity` 提升）；
   - 区分「策略失败」与「工具自身失败」的退出码；
   - 机器可读输出（JSON / JUnit / SARIF / GitHub annotations）并带位置；
   - 与基线比较（git 版本、主 spec、父条目指纹）；
   - 有显式例外机制（ignore 文件、off 规则、`skip_specs`、`--err-ignore`），并保留审计；
   - 只读分析器不改文件；修复动作由用户批准或独立命令完成。
4. **对我们最关键的缺口**（详见第 ③ 节）：跨工件追溯与覆盖、相对基线的 spec drift 检查、批准证据与版本化状态、严重级别/豁免机制、以及把门禁延伸到 pre-commit / CI / PR（SessionStart/Stop 只能覆盖 Claude Code 会话内行为）。

---

## 一、业界有哪些门禁类型

| 门禁类型 | 何时跑 | 查什么 | 失败怎么办 | 代表做法（来源） |
|---|---|---|---|---|
| 前置/顺序门禁 | 命令开始前、生成计划/任务前 | 必需工件是否存在（spec/plan/tasks） | 退出码 1，stderr 报缺什么 + 下一条该跑的命令 | Spec Kit `check_prerequisites`（[源码](https://github.com/github/spec-kit/blob/main/scripts/python/check_prerequisites.py)）、OpenSpec change/delta 结构（[cli.md](https://github.com/Fission-AI/OpenSpec/blob/main/docs/cli.md)） |
| 结构/格式 lint | 提交前、CI、编辑器 | 章节/字段/状态枚举、需求句式（SHALL/MUST）、场景、Task 编号与 checkbox、delta 段类型 | 报错并退出非零；警告可按 strict 升级 | OpenSpec `validate --strict`（[validator.ts](https://github.com/Fission-AI/OpenSpec/blob/main/src/core/validation/validator.ts)）、Spectral（[CLI](https://github.com/stoplightio/spectral/blob/develop/docs/guides/2-cli.md)）、markdownlint（[cli2](https://github.com/DavidAnson/markdownlint-cli2/blob/main/README.md)） |
| 跨工件一致性/覆盖检查 | `tasks` 生成后、实现前/后 | 需求/验收标准是否被 Task 覆盖、无需求 Task、术语漂移、冲突、歧义、占位符 | 输出分级报告/覆盖率；CRITICAL 建议阻断；只读不改文件 | Spec Kit `analyze`（[analyze.md](https://github.com/github/spec-kit/blob/main/templates/commands/analyze.md)）、Kiro Analyze Requirements（[文档](https://kiro.dev/docs/specs/analyze-requirements/)）、Doorstop（[validation.md](https://github.com/doorstop-dev/doorstop/blob/develop/docs/cli/validation.md)） |
| 基线漂移 / 破坏性变更 | PR、CI、提交前 | 当前 spec/API/实现相对基线（git、主 spec、父条目）的变化；是否破坏兼容性 | `--fail-on`/`--error-all` 决定是否失败；suspect link 待人工确认 | oasdiff（[BREAKING-CHANGES.md](https://github.com/oasdiff/oasdiff/blob/main/docs/BREAKING-CHANGES.md)）、buf breaking（[文档](https://buf.build/docs/breaking/rules/)）、Doorstop 指纹/疑似链接（[validation.md](https://github.com/doorstop-dev/doorstop/blob/develop/docs/cli/validation.md)） |
| 阶段审批 / 生命周期门禁 | 需求→设计→任务→实现各阶段之间 | 上一阶段是否被明确批准；checklist 是否勾完；归档前校验 | 未批准不得进入下一步；未勾选则停下询问或不归档 | Kiro 阶段审批 gate（[feature-specs](https://kiro.dev/docs/specs/feature-specs/)）、Spec Kit checklist gate（[implement.md](https://github.com/github/spec-kit/blob/main/templates/commands/implement.md)）、OpenSpec archive（[archive.ts](https://github.com/Fission-AI/OpenSpec/blob/main/src/core/archive.ts)） |
| 文档质量 / 断链 | CI、pre-commit | 文风/术语规则、Markdown 规则、死链/状态码 | 按 error/warning 分级失败；工具自身故障单独退出码 | Vale（[CLI](https://vale.sh/docs/topics/cli)）、markdownlint、lychee（[README](https://github.com/lycheeverse/lychee/blob/master/README.md)） |
| Agent 运行时 hook | 会话开始、工具调用前后、回合结束 | 动态读取当前仓库状态，阻断/提示/注入上下文 | 退出码 2 阻断（按事件而定）或 JSON `decision: "block"`；否则非阻断 | Claude Code Hooks（[hooks](https://code.claude.com/docs/en/hooks)）、Kiro Hooks（[文档](https://kiro.dev/docs/hooks/)） |
| PR / 提交 / 合并门禁 | PR 事件、pre-commit、合并前 | 改动路径是否触发 ADR/spec 更新；是否满足必过检查 | 评论阻断、草稿 ADR、CI 红灯；无统一标准 | GitHub `gh-aw` ADR gate 实例（[design-decision-gate.md](https://github.com/github/gh-aw/blob/main/.github/workflows/design-decision-gate.md)）、OpenSpec `--archived` 用于 pre-commit（[cli.md](https://github.com/Fission-AI/OpenSpec/blob/main/docs/cli.md)） |

**共同规律**：强门禁通常是「确定性检查 + 明确退出码/阈值 + 机器可读报告 + 显式豁免」；LLM 分析更多承担建议、覆盖分析和草稿生成，不直接当唯一阻断依据。

---

## 二、各对象做法要点

### 2.1 GitHub Spec Kit（github/spec-kit）

**工作流顺序与可选性**
- 官方参考流程：`constitution → specify → clarify → plan → checklist → tasks → analyze → implement → converge`；仅 `specify` 是进入 `plan` 前严格必需，`clarify` / `checklist` / `analyze` 被描述为可选的「质量门」。（[agentic-sdd.md](https://github.com/github/spec-kit/blob/main/docs/reference/agentic-sdd.md)）
- 命令本身是 Markdown 指令模板（`templates/commands/*.md`），由 agent 按指令执行；不是独立校验二进制。**未发现** Spec Kit 提供类似 `specify validate` 的独立规则引擎（基于 main 分支文件树检索）。

**constitution（宪法）**
- 写入 `.specify/memory/constitution.md`，`/speckit.constitution` 维护；版本号按语义化 MAJOR/MINOR/PATCH 递增（原则删除/重定义→MAJOR，新增/扩展→MINOR，澄清→PATCH）；有 RATIFICATION_DATE / LAST_AMENDED_DATE。（[constitution.md](https://github.com/github/spec-kit/blob/main/templates/commands/constitution.md)）
- `analyze` 明确：constitution 是「non-negotiable」，违反 MUST 原则一律视为 CRITICAL；原则本身要改必须走单独的 constitution 更新流程。（[analyze.md](https://github.com/github/spec-kit/blob/main/templates/commands/analyze.md)）
- 计划模板有 `## Constitution Check`：**GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.**；违反项必须记录在 Complexity Tracking 里说明为何不能简化。（[plan-template.md](https://github.com/github/spec-kit/blob/main/templates/plan-template.md)）

**specify / clarify 的质量检查**
- `specify` 限制最多 3 个 `[NEEDS CLARIFICATION]` 标记；写完后生成 `checklists/requirements.md` 自检清单（完整性、可测试、可度量、范围、依赖、接口等）；失败则改 spec 重跑，最多 3 轮，仍有残留则记录并警告用户；`[NEEDS CLARIFICATION]` 必须逐条向用户确认后替换。（[specify.md](https://github.com/github/spec-kit/blob/main/templates/commands/specify.md)）

**analyze（跨工件一致性检查）**
- 定位：在 `tasks.md` 生成后、`implement` 前运行；**STRICTLY READ-ONLY**，不改任何文件；可提供 remediation 建议但必须用户明确批准；重跑前先回源头修复（requirement 问题回 specify/clarify，design 问题回 plan，task 问题回 tasks）直到 clean。（[analyze.md](https://github.com/github/spec-kit/blob/main/templates/commands/analyze.md)、[agentic-sdd.md](https://github.com/github/spec-kit/blob/main/docs/reference/agentic-sdd.md)）
- 检测项：A 重复 / B 歧义（fast、scalable 等模糊词，TODO/TKTK/???/placeholder）/ C 欠规格（缺验收标准、Task 引用未定义文件）/ D constitution 对齐 / E 覆盖缺口（需求零 Task、Task 无对应需求、约束字段缺引用）/ F 不一致（术语漂移、实体/冲突、Task 顺序、字段约束矛盾）。（[analyze.md](https://github.com/github/spec-kit/blob/main/templates/commands/analyze.md)）
- 严重级别：`CRITICAL`（违反 constitution MUST、缺核心工件、零覆盖且阻塞基线）、`HIGH`、`MEDIUM`、`LOW`；报告限制 50 条 findings；输出覆盖表与指标（Coverage %、Critical 数等）；有 CRITICAL 时建议在 `implement` 前解决；只有 LOW/MEDIUM 时允许继续但给改进建议。（同上）

**checklist（需求质量清单）**
- 定位：**"Unit Tests for Requirements Writing"**，测的是需求写得好不好（完整、清晰、一致、边界），**不是**验证实现是否正确；明确禁止 "Verify/Test/Confirm/Click/render/..." 这类实现测试条目。（[checklist.md](https://github.com/github/spec-kit/blob/main/templates/commands/checklist.md)）
- 所有权：自定义 checklist 是 reviewer-owned；`[x]` 表示 reviewer 认定「需求质量条件满足」，**不代表实现完成**；生成命令 MUST NOT 自动把条目标 `[x]`；agent 只有在 reviewer 明确要求时才可协助评估。（同上）
- 条目格式：`- [ ] CHK### ...`，全局递增；至少 80% 条目带追溯引用（`[Spec §X.Y]` 或 `[Gap]`/`[Ambiguity]`/`[Conflict]`/`[Assumption]`）；数量软上限约 40 条。（同上）

**implement 的 checklist 门禁（最接近「门禁」的硬规则）**
- `implement` 执行前扫描 `checklists/`：统计 total/checked/unchecked，生成状态表；全部勾选→PASS 自动继续；有未勾选→FAIL，**STOP 并询问** "Do you want to proceed with implementation anyway? (yes/no)"；用户 no/wait/stop 则停止；yes 才继续；checklist 标记只读，不得修改。（[implement.md](https://github.com/github/spec-kit/blob/main/templates/commands/implement.md)）

**converge（实现后的 spec 漂移检查）**
- `implement` 后运行；检查代码是否漏掉 spec/plan/tasks 的内容；**append-only**：不改不删代码，唯一可能写入是把缺口作为新 Task 追加到 `tasks.md`；结果只有「Converged」或「追加了 N 个 Task」；循环 `implement → converge` 直到 converged。（[agentic-sdd.md](https://github.com/github/spec-kit/blob/main/docs/reference/agentic-sdd.md)）

**前置脚本的确定性行为**
- `check_prerequisites.py` 在缺 `spec.md`/`plan.md`/`tasks.md` 时打印 `ERROR: ...` 并给出下一步命令（如 `Run /speckit.specify first...`），返回 1；`--require-spec` / `--require-tasks` 控制阶段依赖。（[check_prerequisites.py](https://github.com/github/spec-kit/blob/main/scripts/python/check_prerequisites.py)）

**扩展钩子**
- `.specify/extensions.yml` 支持命令 hooks（`before_plan` / `before_analyze` / `after_analyze` 等）；`optional: false` 为强制，必须在继续前执行完成；`optional: true` 只是展示给用户选择。（[analyze.md](https://github.com/github/spec-kit/blob/main/templates/commands/analyze.md)、[extensions/overview.md](https://github.com/github/spec-kit/blob/main/docs/extensions/overview.md)）
- 扩展还能监听 coding-agent 生命周期事件（session start、tool use）；官方文档明确「runtime events 直接执行脚本，而不像 hooks 那样把 Markdown 指令发给 agent」。（[extensions/overview.md](https://github.com/github/spec-kit/blob/main/docs/extensions/overview.md)）

### 2.2 AWS Kiro（kiro.dev）

**三阶段 spec 工件**
- 每个 spec 三个文件：`requirements.md`（或 Bugfix 的 `bugfix.md`）、`design.md`、`tasks.md`；分别承载用户故事+验收标准 / 架构+时序图+设计考虑 / 可追踪任务。（[Specs](https://kiro.dev/docs/specs/)）
- 阶段：Requirements（或 Bug Analysis）→ Design → Tasks；Feature Spec 有两种入口：Requirements-First 与 Design-First；Bugfix 同三阶段但内容为 Current/Expected/Unchanged。（[feature-specs](https://kiro.dev/docs/specs/feature-specs/)、[bugfix-specs](https://kiro.dev/docs/specs/bugfix-specs/)）

**审批 gate**
- 标准 Feature Spec 按阶段推进，官方文档表述为「approving each phase before the next begins」；「标准 Feature Spec 使用显式 review gate / approval checkpoints」；每阶段可用 Review 按钮打开 Markdown Review，对具体段落评论并一次性发给 Kiro。（[quick-spec](https://kiro.dev/docs/specs/quick-spec/)、[best-practices](https://kiro.dev/docs/specs/best-practices/)、[Specs](https://kiro.dev/docs/specs/)）
- **Quick Spec** 是明确绕过方式：一次性自动生成 requirements/design/tasks，**no approval gates between phases**，适用于非常熟悉、低风险的功能；官方建议合规敏感/高风险/不熟悉领域仍用带显式 review gates 的标准 Feature Spec。（[quick-spec](https://kiro.dev/docs/specs/quick-spec/)、[best-practices](https://kiro.dev/docs/specs/best-practices/)）
- 审批 gate 具体执行/是否可由 CLI 或 CI 强制，官方文档未说明，**未验证**。

**需求表达：EARS**
- `requirements.md` 使用 EARS（Easy Approach to Requirements Syntax）：`WHEN [condition/event] THE SYSTEM SHALL [expected behavior]`；Bugfix 的回归保护用 `WHEN ... THEN the system SHALL CONTINUE TO ...`；官方列出收益：清晰、可转测试、可追踪、完整。（[feature-specs](https://kiro.dev/docs/specs/feature-specs/)、[bugfix-specs](https://kiro.dev/docs/specs/bugfix-specs/)）

**Analyze Requirements**
- 设计前可运行：跨整个需求集分析逻辑不一致、歧义、冲突约束、缺口；每个问题列出涉及的需求、白话解释、可选修复建议，用户可选建议/自定义/标记为有意歧义并忽略；仅适用于 Feature spec 和无记录类型的 spec（已知其它类型如 Bugfix 在 IDE 1.4.215+ 会报错）。（[analyze-requirements](https://kiro.dev/docs/specs/analyze-requirements/)）

**Correctness（属性测试）**
- 属性测试作为「实现是否真的符合 spec」的证据：属性与原始需求、任务有链接，hover 可见；默认可选；失败时 Kiro 定位具体失败场景并给出实现/测试/spec 的修复选择；官方强调是 evidence 不是 proof。（[correctness](https://kiro.dev/docs/specs/correctness/)）

**任务执行**
- `tasks.md` 支持子任务，带 `*` 的为可选子任务，不计入父任务完成条件；批量执行时按依赖图分 wave 并发；可 Sync Files 自动标记已完成任务。（[Specs](https://kiro.dev/docs/specs/)、[best-practices](https://kiro.dev/docs/specs/best-practices/)）

**Kiro Hooks（运行时 gate 机制）**
- `.kiro/hooks/<id>.json` 定义 trigger、matcher、action；action 可为 shell command（通过 STDIN 接收会话上下文 JSON，默认超时 60s）或向当前会话注入 prompt；官方示例用途包括「agent 改完文件自动跑 linter/formatter/type check」「最终定稿前检查代码质量」「新建源码文件时自动建测试/文档」；会话启动即自动生效。（[hooks](https://kiro.dev/docs/hooks/)）

### 2.3 OpenSpec（Fission-AI/OpenSpec）

**工件模型**
- change 目录：`proposal.md`（为何/做什么）、`design.md`（怎么做）、`tasks.md`（实现 checklist）、`specs/<capability>/spec.md`（delta specs）；主 specs 在 `openspec/specs/` 是 source of truth；archive 时把 delta 合并进主 spec。（[concepts.md](https://github.com/Fission-AI/OpenSpec/blob/main/docs/concepts.md)、[workflows.md](https://github.com/Fission-AI/OpenSpec/blob/main/docs/workflows.md)）
- delta 段固定为 `## ADDED Requirements` / `## MODIFIED Requirements` / `## REMOVED Requirements` / `## RENAMED Requirements`；归档时 ADDED 追加、MODIFIED 整块替换、REMOVED 删除。（[concepts.md](https://github.com/Fission-AI/OpenSpec/blob/main/docs/concepts.md)、[writing-specs.md](https://github.com/Fission-AI/OpenSpec/blob/main/docs/writing-specs.md)）

**`openspec validate` 查什么**
- 结构校验 + 检查 `MODIFIED` 需求与其要替换的主动 spec 是否冲突；change 若零 spec delta 默认校验失败，除非 `.openspec.yaml` 显式 `skip_specs: true`（纯重构/工具/文档工作）；`--strict` 严格模式；`--all` / `--changes` / `--specs` / `--archived`；`--json`；`--concurrency` 默认 6；`--archived` 只校验 archive 下 change 的 `tasks.md` 是否全部勾选（可做 pre-commit）。（[cli.md](https://github.com/Fission-AI/OpenSpec/blob/main/docs/cli.md)）
- 退出码：有失败则 `process.exitCode = 1`，否则 0；`--json` 输出 `version/results/summary`。（[validate.ts](https://github.com/Fission-AI/OpenSpec/blob/main/src/commands/validate.ts)、[cli.md](https://github.com/Fission-AI/OpenSpec/blob/main/docs/cli.md)）
- 严格模式判定：`valid = strict ? errors === 0 && warnings === 0 : errors === 0`——非 strict 下 warning 不会失败。（[validator.ts](https://github.com/Fission-AI/OpenSpec/blob/main/src/core/validation/validator.ts)）

**可借鉴的具体规则（源码级）**
- 常量：Why 段最短 50 / 最长 1000；Purpose 最短 50；单条 requirement 文本最长 500；每个 change 最多 10 个 delta 的阈值常量；Purpose 占位符有单独检查。（[constants.ts](https://github.com/Fission-AI/OpenSpec/blob/main/src/core/validation/constants.ts)）
- 主 spec 规则：结构问题 ERROR；Purpose 占位符或过短 WARNING；requirement 缺正文 ERROR、正文有内容但没有 `SHALL`/`MUST` WARNING；requirement 无 scenario WARNING；scenario 步骤问题单独检查；requirement 超长 WARNING。（[validator.ts](https://github.com/Fission-AI/OpenSpec/blob/main/src/core/validation/validator.ts)）
- change 规则：delta 描述过短 WARNING；ADDED/MODIFIED 没有 requirements WARNING；delta spec 放在 `specs/spec.md` 根级 ERROR（合并时会被丢弃）；FROM/TO 不成对 ERROR；需求落在非 delta 段则 WARNING（若在未知的 `## ... Requirements` 下则 ERROR）；未随 archive 迁移的内容 WARNING；`MODIFIED` 替换整块，若漏掉当前 spec 已有的 scenario 则 ERROR（archive 拒绝丢场景）；还会预览 archive 是否会拒绝（INFO）。（[validator.ts](https://github.com/Fission-AI/OpenSpec/blob/main/src/core/validation/validator.ts)）
- 任务规则：检测 `## N.` 分组下 Task 编号前缀不匹配、重复 Task ID；检测缺少 checkbox 的任务列表（含 fenced code、缩进代码块等边界处理）。（[task-numbering.ts](https://github.com/Fission-AI/OpenSpec/blob/main/src/core/validation/task-numbering.ts)、[task-checkboxes.ts](https://github.com/Fission-AI/OpenSpec/blob/main/src/core/validation/task-checkboxes.ts)）
- 写作规范：一条需求一个可观察行为、含 `SHALL`/`MUST`；每个需求至少一个 GIVEN/WHEN/THEN scenario；避免把实现细节写进需求；一个 change 一个意图。（[writing-specs.md](https://github.com/Fission-AI/OpenSpec/blob/main/docs/writing-specs.md)）

**archive 门禁**
- `openspec archive` 会先校验 change 和 delta；校验失败报错并提示先 `openspec validate <name>`；`--no-validate` 需要确认；有未完成任务会显示 warning 并要求确认（非交互/CI 需 `--yes`）；更新主 spec 也需确认。（[archive.ts](https://github.com/Fission-AI/OpenSpec/blob/main/src/core/archive.ts)、[cli.md](https://github.com/Fission-AI/OpenSpec/blob/main/docs/cli.md)）

### 2.4 API / 规格 lint 与 docs-as-code 门禁

**Spectral（OpenAPI / AsyncAPI / Arazzo）**
- ruleset 文件（`.spectral.yaml` 等）通过 `extends: [spectral:oas]` 复用内置规则；可用 `recommended` 或 `all` 两档渐进推广新规则；规则可设 `severity: error|warn|info|hint`，`off` 关闭。（[3-rulesets.md](https://github.com/stoplightio/spectral/blob/develop/docs/getting-started/3-rulesets.md)、[4e-recommended.md](https://github.com/stoplightio/spectral/blob/develop/docs/guides/4e-recommended.md)）
- CLI 默认 `--fail-severity error`：只有 error 级别触发退出码 1；`--fail-severity=warn|info|hint` 提高阈值；`--display-only-failures` 只显示达到阈值的；输出格式含 `json`/`junit`/`sarif`/`github-actions`/`markdown` 等；找不到 ruleset 时拒绝 lint。（[2-cli.md](https://github.com/stoplightio/spectral/blob/develop/docs/guides/2-cli.md)）
- 官方 CI 示例覆盖 CircleCI / GitLab，并提供 GitHub Action；示例中 `spectral lint -D -f junit -o ...` 把结果接入 CI test 报告。（[8-continuous-integration.md](https://github.com/stoplightio/spectral/blob/develop/docs/guides/8-continuous-integration.md)）

**Redocly lint**
- `redocly lint` 支持 OpenAPI / AsyncAPI / Arazzo；规则 severity 可设 `error` / `warn` / `off`；支持 `--extends`（内置 `recommended`、`recommended-strict`）；`--max-problems` 只截断显示；`--format github-actions` 输出 file annotations，`--format junit` 供 CI；支持 `.redocly.lint-ignore.yaml` 忽略特定位置的规则；配置文件没有 rules/extends 会报错。（[lint 命令](https://redocly.com/docs/cli/commands/lint)、[rules 配置](https://redocly.com/docs/cli/configuration/rules)）
- 失败条件（源码）：累计 `totals.errors !== 0` 且未使用 `--generate-ignore-file` 时抛 `AbortFlowError('Lint failed.')`；默认 warnings 不会让命令失败。（[lint.ts](https://github.com/Redocly/redocly-cli/blob/main/packages/cli/src/commands/lint.ts)）

**AsyncAPI CLI `validate`**
- `asyncapi validate [SPEC-FILE]` 支持 `--fail-severity error|warn|info|hint`（默认 error，文档描述为达到该级别的诊断会触发 failure exit code，**未给出具体数字**）、`--diagnostics-format`（json/stylish/junit/sarif/github-actions 等）、`--suppressWarnings`、`--suppressAllWarnings`、`--score`、`--watch`。（[usage.md](https://github.com/asyncapi/cli/blob/master/docs/usage.md)、[validate.ts](https://github.com/asyncapi/cli/blob/master/src/apps/cli/commands/validate.ts)）

**Vale（文风/术语 lint）**
- 规则级别 `error` / `warning` / `suggestion`，配置 `MinAlertLevel` 或 CLI `--minAlertLevel`；`--output=JSON|line` 供脚本；`vale sync` 同步样式包。（[CLI 文档](https://vale.sh/docs/topics/cli)）
- 退出码：0 = 没有 error 级别告警（warnings/suggestions 不改变退出码）；1 = 至少一个 error；2 = Vale 自身无法运行（缺配置、规则加载失败、文档读取失败等）；`--no-exit` 把 1 变 0（只报告）；`--no-skip` 让缺失依赖/配置直接以 2 失败。（[CLI 文档](https://vale.sh/docs/topics/cli)）

**markdownlint / markdownlint-cli2**
- 所有规则默认启用；可按规则启用/禁用/配置，按 tag 批量控制；支持 HTML 注释按文件/行禁用规则；MADR 仓库自身使用 markdownlint 作为 Markdown linter。（[markdownlint README](https://github.com/DavidAnson/markdownlint/blob/main/README.md)、[MADR README](https://github.com/adr/madr/blob/develop/README.md)）
- `markdownlint-cli2` 退出码：0 = lint 成功且无 errors（可有 warnings）；1 = lint 成功但有 errors；2 = lint 未成功（工具/配置问题）；`--fix` 可自动修复可修复项。（[cli2 README](https://github.com/DavidAnson/markdownlint-cli2/blob/main/README.md)）

**lychee（断链检查）**
- 退出码：0 成功；1 缺输入/运行期失败/配置错误；2 至少一条未被排除的链接检查失败；3 配置文件出错。（[lychee README](https://github.com/lycheeverse/lychee/blob/master/README.md)）
- 关键能力：`--offline` 只查本地文件、阻断网络请求；`--accept` 接受指定状态码范围；`--accept-timeouts`；`--exclude` / `.lycheeignore` / `--exclude-path`；`--cache`（`.lycheecache`）；timeout/retries；官方 GitHub Action。（[lychee README](https://github.com/lycheeverse/lychee/blob/master/README.md)）

### 2.5 ADR 门禁与可追溯 / spec drift

**ADR 状态与格式（无统一官方门禁标准）**
- adr.github.io 定义 ADR 记录单个架构决策及其理由，项目 ADR 集合构成 decision log；官方组织目标是建立共同词汇与工具生态，**未发现统一的「ADR 必须满足什么才能合并」标准**。（[adr.github.io](https://adr.github.io/)）
- MADR 模板在 YAML front matter 给出 status 取值：`proposed | rejected | accepted | deprecated | … | superseded by ADR-0123`，另有 date / decision-makers / consulted / informed / type / tags；正文含 Context、Decision Drivers、Considered Options、Decision Outcome、Consequences、Confirmation（说明如何用自动或人工 fitness function 确认实现符合决策）等。（[adr-template.md](https://github.com/adr/madr/blob/develop/template/adr-template.md)）
- 结论：MADR 是格式/模板规范，不是门禁实现；ADR 的强门禁属于团队自定义，或借助第三方工具/自写 CI。

**GitHub `gh-aw` 的 Design Decision Gate（官方仓库实例，非行业标准）**
- 触发：PR `labeled` / `ready_for_review`，监听实现目录与 `docs/adr/**`、`.design-gate.yml`；预检查：PR 带 `implementation` label，或业务逻辑目录新增行数 > 100（阈值可被 `.design-gate.yml` 覆盖），否则跳过；API 错误时 fail-open。（[design-decision-gate.md](https://github.com/github/gh-aw/blob/main/.github/workflows/design-decision-gate.md)）
- ADR 计数门槛：必须含四节（Context、Decision、Alternatives Considered、Consequences），可在 PR 正文、分支 `docs/adr/`、关联 issue 中找到；没有 ADR 时由 AI 生成草稿提交到 `docs/adr/{NNNN}-{title}.md` 并发布「ADR Required」阻断性评论；有 ADR 时对比实现是否与决策一致，发现 deviation 也评论；要求「ADR 和实现同步后才能合并」。（同上）
- 注意：该工作流通过评论/流程约定阻断，是否挂成 GitHub required status check 取决于仓库配置，**未验证**。

**Doorstop（需求↔测试追溯 + 指纹漂移）**
- 条目以 YAML 存在版本库，文档构成树；链接可跨文档；提供 traceability 校验。（[README](https://github.com/doorstop-dev/doorstop/blob/develop/README.md)）
- 完整性检查 `doorstop`：INFO / WARNING / ERROR 三级；WARNING 含空文本、未 review 变更、子链接指向 inactive、suspect link（父条目指纹变了）、缺反向链接、循环链接等；ERROR 含父链接 inactive、无效/未知 UID、外部引用缺失；提供 `--strict-child-check`、`--no-*` 跳过某类检查、`--error-all` 把 warning 当 error 等开关；校验失败时 CLI 以 1 退出（[commands.py](https://github.com/doorstop-dev/doorstop/blob/develop/doorstop/cli/commands.py)、[main.py](https://github.com/doorstop-dev/doorstop/blob/develop/doorstop/cli/main.py)）。（[validation.md](https://github.com/doorstop-dev/doorstop/blob/develop/docs/cli/validation.md)）
- 每条 link 记录父条目指纹；父条目内容变化后该 link 变成 **suspect link**，校验时告警，需要人工 `doorstop clear` 确认；这是非常接近「spec drift + 人工复核」的机制。（[validation.md](https://github.com/doorstop-dev/doorstop/blob/develop/docs/cli/validation.md)）

**API/契约漂移：oasdiff / buf**
- oasdiff：`oasdiff breaking <base> <revision>` 报告破坏性变更；级别 `ERR`（确定破坏）、`WARN`（无法从 spec 确认）、`INFO`（非破坏）；`--fail-on ERR` 有 error 时退出 1，`--fail-on WARN` 有 error 或 warning 时退出 1；`changelog` 可接受 `--fail-on INFO`；支持 `--err-ignore` / `--warn-ignore` 记录接受的破坏性变更、`--format`、预提交指南与 GitHub Action；GitHub Action 可在 PR 评论；Pro 版可要求审批后解除 merge 阻断（Pro 属商业能力）。（[BREAKING-CHANGES.md](https://github.com/oasdiff/oasdiff/blob/main/docs/BREAKING-CHANGES.md)）
- buf：`buf breaking <input> --against <against-input>` 验证无破坏性变更；内置类别 `FILE`（默认）、`PACKAGE`、`WIRE_JSON`、`WIRE`，严格度累进；`buf.yaml` 可配 `use`/`except`/`ignore`；`--against '.git#branch=main'` 等基线；BSR 上的 breaking check（企业能力）可让违规 commit 进入 pending 或直接拒绝 push。（[buf 文档](https://buf.build/docs/breaking/)、[buf 规则](https://buf.build/docs/breaking/rules/)、[BSR breaking check](https://buf.build/docs/bsr/checks/breaking/)、[breaking.go](https://github.com/bufbuild/buf/blob/main/cmd/buf/internal/command/breaking/breaking.go)）

**封面问题「PR 是否更新 spec」**
- 未发现通用行业标准；主流是自定义 CI 策略：路径过滤 + label + 改动行数阈值 + 要求 PR 链接 ADR/spec（如上面的 gh-aw 实例）。Spec Kit `analyze` / `converge` 和 OpenSpec delta 校验提供「工件内的一致性」，但不直接检查 PR diff 是否同时改了 spec。

### 2.6 Claude Code / AI agent 的 hook 门禁

**Claude Code Hooks（官方语义）**
- 生命周期事件含 `SessionStart`、`UserPromptSubmit`、`PreToolUse`、`PostToolUse`、`Stop`、`SubagentStop`、`TaskCompleted`、`SessionEnd` 等；command hook 从 stdin 收 JSON，用退出码和 stdout 返回结果。（[hooks](https://code.claude.com/docs/en/hooks)）
- 退出码通用语义：0 = success（应用 stdout 的 JSON 字段）；2 = blocking error（在可阻断事件上停止动作）；其它非零 = non-blocking error（动作继续，除非 hook 配置了 `onFailure: "block"`）。（[hooks](https://code.claude.com/docs/en/hooks)）
- 各事件 exit 2 效果不同（官方表）：`PreToolUse` 阻断工具调用；`UserPromptSubmit` 阻断提示；`Stop` 阻止 Claude 停止、继续对话；`SubagentStop` 阻止子 agent 停止；`PostToolUse` 不能阻断（工具已执行），仅把 stderr 给 Claude 看；`SessionStart` **不能阻断**，只把 stderr 给用户看；`SessionEnd` 同样。（[hooks](https://code.claude.com/docs/en/hooks)）
- `Stop` 专项：
  - 输入含 `stop_hook_active`：当 Claude Code 已经在因 stop hook 继续回合时为 true；官方要求检查此值或处理 transcript，避免在永远不会满足的条件上无限阻断。（[hooks](https://code.claude.com/docs/en/hooks)）
  - 连续阻断上限：8 次连续 continuation 后 Claude Code 会覆盖下一次 block 并结束回合；每次 Claude 调用工具会重置计数；可用 `CLAUDE_CODE_STOP_HOOK_BLOCK_CAP` 调整。（[hooks](https://code.claude.com/docs/en/hooks)）
  - 控制方式：`decision: "block"` 阻止停止；`reason` 告诉 Claude 为何继续；`hookSpecificOutput.additionalContext` 提供非错误反馈并继续对话；exit 2 的 stderr 与 `reason` 路由相同；stdout 为空且 stderr 出现 `No such file` / `can't open` 时，exit 2 被当成脚本缺失的非阻断错误。（[hooks](https://code.claude.com/docs/en/hooks)）
- `SessionStart` 专项：可用 `hookSpecificOutput.additionalContext` 在首条 prompt 前注入上下文；也可返回 `sessionTitle`、`initialUserMessage` 等；多个 hook 的 additionalContext 会合并。（[hooks](https://code.claude.com/docs/en/hooks)）
- 理念：hooks guide 将 hooks 描述为「deterministic control」，让项目规则始终执行而不依赖 LLM 自行决定；需要判断的决策则另行处理；阻断用 exit 2 或 exit 0 + JSON 结构化控制，按事件选一种方式。（[hooks-guide](https://code.claude.com/docs/en/hooks-guide)）
- 官方示例 `examples/hooks/bash_command_validator_example.py`：作为 `PreToolUse`（matcher `Bash`）校验 bash 命令；有问题时 stderr 输出并以 exit 2 阻断，stderr 给 Claude 看；脚本内注释明确 exit 1 只给用户看、不给 Claude。（[示例源码](https://github.com/anthropics/claude-code/blob/main/examples/hooks/bash_command_validator_example.py)）

**其他 agent 侧机制**
- Kiro Hooks：见 2.2；`.kiro/hooks/*.json` 自动触发 shell 命令或注入 prompt。（[hooks](https://kiro.dev/docs/hooks/)）
- Spec Kit 扩展 runtime events：可监听 session start / tool use 并直接运行脚本（区别于把 Markdown 指令给 agent 的 commands hooks）。（[extensions/overview.md](https://github.com/github/spec-kit/blob/main/docs/extensions/overview.md)）

**hook 的边界**
- Claude Code hooks 只在 Claude Code 生命周期内生效；不会阻止用户手工 `git commit`、其它工具或 CI 合并，所以完整门禁仍需 pre-commit / CI / PR 检查。（基于 hooks 事件定义，[hooks](https://code.claude.com/docs/en/hooks)）

---

## 三、对我们 `verify_workflow.py` 可直接借鉴 / 缺失的点

> 现状基线（调研时工作树版本）：检查必填文档存在；所有设计文档章节 + 「V1 全量」；设计文档 `| 状态 | 已批准 |`；计划头部字段 + 每个 Task 的 `- [ ]` / Files / Interfaces / Expected / Expected: FAIL / git commit + Self-Review；`**Spec:**` 文件存在且不越界；索引链接；相对链接存在；规范关键词；阶段门禁（有代码需批准+有计划）；`.claude/settings.json` 中 SessionStart/Stop hook 命令存在且 JSON 合法；文档入 git；`--stop` 已读取 `stop_hook_active`；`--json` 输出；warning 仅在 SessionStart/普通输出提示。按优先级建议如下：

1. **加严重级别 + 可配置失败阈值 + 显式豁免**
   - 现在所有 check 只有 `ok` 布尔，warning 永远不阻断，也没有合法例外入口。
   - 借鉴：OpenSpec `--strict`（warnings 也失败，[validator.ts](https://github.com/Fission-AI/OpenSpec/blob/main/src/core/validation/validator.ts)）；Spectral `--fail-severity`（默认 error，可升 warn/info/hint，[2-cli.md](https://github.com/stoplightio/spectral/blob/develop/docs/guides/2-cli.md)）；oasdiff `--fail-on ERR|WARN|INFO`（[BREAKING-CHANGES.md](https://github.com/oasdiff/oasdiff/blob/main/docs/BREAKING-CHANGES.md)）；Doorstop `--error-all` / `--no-*`（[validation.md](https://github.com/doorstop-dev/doorstop/blob/develop/docs/cli/validation.md)）；markdownlint 的规则可关闭与文件级 disable、Redocly 的 `.redocly.lint-ignore.yaml`、lychee 的 `.lycheeignore`、OpenSpec 的 `skip_specs: true`、oasdiff 的 `--err-ignore`/`--warn-ignore`。
   - 落地：Check 增加 `severity: error|warn|info` 与稳定规则 ID（如 `WF001`）；`--fail-on`（默认 error）或 `--strict`；允许 `tools/verify_workflow_allow.yaml`（规则、路径/glob、理由、负责人、到期日）或 Markdown 注释豁免；豁免要在报告里计数，不能静默。

2. **不要只靠 SessionStart/Stop：补 pre-commit / CI / PR 门禁**
   - 官方语义：`Stop` 只能阻止 agent 结束本回合（`decision: "block"` 或 exit 2），且有 8 次连续 continuation 上限；`SessionStart` exit 2 甚至不能阻断、只把 stderr 给用户；`PostToolUse` 也已无法撤销工具执行。（[hooks](https://code.claude.com/docs/en/hooks)）
   - 因此 hook 是「会话内提醒/阻断」，不是提交或合并门禁。建议把同一脚本接到：
     - pre-commit：可参考 OpenSpec `validate --archived` 明说用于 pre-commit、oasdiff 的 pre-commit 指南；
     - CI/PR：`python scripts/verify_workflow.py --json` 退出非零即 red，或输出 GitHub annotations/SARIF；`--json` 已有雏形，补齐后在 CI 直接可用。
   - `stop_hook_active` 防死循环已实现（工作树版本），保留即可；还可以在阻断原因里给出「下一步该运行什么命令」。
   - 另：当前 `main()` 任何异常都 return 2，对 Stop 是 fail-closed（有意），但对 SessionStart exit 2 不等于阻断（只显示 stderr，不会输出 additionalContext）。建议区分：SessionStart 异常也输出一段 `additionalContext`（或明确记录为工具故障），Stop 是否 fail-closed 做成显式选项并写入文档。

3. **从「结构存在」升级到跨工件追溯 / 覆盖率**
   - 现状：`check_plan_spec` 只验证 `**Spec:**` 指向的文件存在；`check_plan` 只验证 Task 是否出现若干标记字符串；不检查需求是否被 Task 覆盖、Task 是否有归属、是否存在完全没任务的验收标准。
   - 借鉴：
     - Spec Kit `analyze` 的覆盖检查：每个 FR/SC 是否有 Task、是否有无需求 Task、Coverage % 指标；[analyze.md](https://github.com/github/spec-kit/blob/main/templates/commands/analyze.md)
     - Spec Kit checklist 要求绝大多数条目带 `[Spec §X.Y]` 追溯引用（至少 80%）；[checklist.md](https://github.com/github/spec-kit/blob/main/templates/commands/checklist.md)
     - OpenSpec 要求需求带 `SHALL`/`MUST`、至少一个 GIVEN/WHEN/THEN scenario；[writing-specs.md](https://github.com/Fission-AI/OpenSpec/blob/main/docs/writing-specs.md)
     - Doorstop 用 UID link 建立需求→测试链接并检查无链接/循环引用；[validation.md](https://github.com/doorstop-dev/doorstop/blob/develop/docs/cli/validation.md)
   - 落地：给设计文档需求加稳定 ID（如 `FR-001` / `SC-001` 或沿用章节号），计划 Task 增加 `Requirements: FR-001, SC-002`；脚本检查：每个需求至少 1 个 Task、每个 Task 至少 1 个需求/设计章节引用、`Spec` 指向的是当前已批准的设计文档（不只是任意文件）、覆盖率 < 100% 时按 severity 报告。这比继续加字符串检查更有价值。

4. **加「相对基线」的 spec drift 检查（含批准后变更）**
   - 现状 warn 只用 `git diff HEAD~1 HEAD` 判断「最近一次提交改了代码没改文档」，且只是 warning；没有把设计/计划与代码 diff、主 spec 或基线关联。
   - 借鉴：
     - Doorstop：链接存父条目指纹，父条目改动后 link 变 suspect，必须人工 review/clear——可直接借「批准时记录文件哈希，文件改动后批准失效」；
     - OpenSpec：MODIFIED 对照主 spec 检查场景是否被丢掉；
     - oasdiff / buf：始终与 base/基线比较并在达到阈值时失败（`--fail-on`、`--against '.git#branch=main'`）；[BREAKING-CHANGES.md](https://github.com/oasdiff/oasdiff/blob/main/docs/BREAKING-CHANGES.md)、[buf 文档](https://buf.build/docs/breaking/)。
   - 落地：用 `git merge-base HEAD origin/main`（或配置的 base）做 diff，而非仅 `HEAD~1`；若改了 `services/|apps/|packages/`、API 契约或 ADR 相关路径，则要求同一 diff 里出现对应的设计/计划/ADR 变更；把「代码改了但设计/计划未更新」从 warning 提升为可配置 error（或至少在 CI 上失败）；支持 `--base <ref>`。

5. **把「批准」从文本状态升级为可验证证据与生命周期状态**
   - 现状：只读设计文档表格里的 `| 状态 | 已批准 |`（前缀匹配），没有批准人、时间、批准的是哪个版本，也没有 `draft/approved/rejected/superseded` 等完整状态；任何能写文档的人/agent 都能把状态改成「已批准」，历史文档也会被要求保持「已批准」。
   - 借鉴：
     - MADR 的 status 枚举含 `proposed | rejected | accepted | deprecated | superseded by ADR-0123` 以及 date/decision-makers；[adr-template.md](https://github.com/adr/madr/blob/develop/template/adr-template.md)
     - Kiro 标准 Feature Spec 的显式阶段审批 gate 与 Quick Spec「跳过 gate」的显式例外；[feature-specs](https://kiro.dev/docs/specs/feature-specs/)、[quick-spec](https://kiro.dev/docs/specs/quick-spec/)
     - Spec Kit checklist `[x]` 只能由 reviewer 标、agent 不得自动勾；[checklist.md](https://github.com/github/spec-kit/blob/main/templates/commands/checklist.md)
     - Doorstop 的 review 状态与指纹（未 review 变更会告警，父条目改动使链接 suspect）；[validation.md](https://github.com/doorstop-dev/doorstop/blob/develop/docs/cli/validation.md)
   - 落地：设计文档 front matter 加 `status: draft|approved|superseded`、`approved_by`、`approved_at`、`approval_sha256`（批准时正文哈希）、`supersedes`；脚本校验状态值白名单、哈希是否与当前正文一致（正文改动→批准失效），并只对「当前生效」的设计文档要求 approved，允许历史文档为 superseded；若暂不想改格式，至少检查表格状态值精确等于受控枚举并要求批准记录文件/commit。

6. **Markdown 感知的解析 + 精确位置 + 机器可读输出**
   - 现状：`LINK_RE` / 章节字符串 / 头部字段 / marker 都是对原始文本做正则/子串匹配：会扫到 fenced code block 里的示例链接（误报）、不检查 `#anchor`、不支持 title 写法，报告也没有 `path:line:col`；而且 `TASK_REQUIRED_MARKERS` 用字面 `- [ ]` 检查，计划任务完成后变成 `- [x]` 会被判「缺 checkbox 步骤」。
   - 借鉴：
     - OpenSpec 的解析器显式跳过 fenced code / YAML front matter，task-numbering 检查重复 ID 与分组前缀，task-checkboxes 处理代码块边界；[task-numbering.ts](https://github.com/Fission-AI/OpenSpec/blob/main/src/core/validation/task-numbering.ts)、[task-checkboxes.ts](https://github.com/Fission-AI/OpenSpec/blob/main/src/core/validation/task-checkboxes.ts)
     - markdownlint 的规则/禁用语义与代码块处理；[README](https://github.com/DavidAnson/markdownlint/blob/main/README.md)
     - Spectral / OpenSpec / Redocly 的 JSON / JUnit / SARIF / GitHub annotations；[2-cli.md](https://github.com/stoplightio/spectral/blob/develop/docs/guides/2-cli.md)、[lint 命令](https://redocly.com/docs/cli/commands/lint)
     - Spec Kit implement 对 checklist 的统计是同时数 `- [ ]` 和 `- [x]`，不是要求只有未完成态；[implement.md](https://github.com/github/spec-kit/blob/main/templates/commands/implement.md)
   - 落地：实现轻量 Markdown 扫描（跳过 ``` / ~~~ fenced code 与 front matter，识别 ATX 标题与列表项，记录行号）；checkbox 正则接受 `- [ ]` / `- [x]` / `- [X]`；`Check` 结构加 `path/line/col/rule_id/remediation`；`--json` 输出规则 ID、位置和修复建议；增加 `--format github-actions` 或 SARIF 方便 CI。

7. **加入占位符 / 歧义 / 需求质量的确定性检查**
   - 现状：设计文档检查「必需章节存在」+「V1 全量」、计划检查头部字段和 marker；空白/TODO/待定/占位符不影响通过。
   - 借鉴：
     - Spec Kit analyze：标记 TODO/TKTK/???/`<placeholder>`、无度量标准的模糊形容词；[analyze.md](https://github.com/github/spec-kit/blob/main/templates/commands/analyze.md)
     - Spec Kit specify：`[NEEDS CLARIFICATION]` 上限 3 且 checklist 要求「No [NEEDS CLARIFICATION] markers remain」；[specify.md](https://github.com/github/spec-kit/blob/main/templates/commands/specify.md)
     - OpenSpec：Purpose 长度/占位符、requirement 最长 500、无 scenario 时告警、缺正文 ERROR、缺 SHALL/MUST 告警；[constants.ts](https://github.com/Fission-AI/OpenSpec/blob/main/src/core/validation/constants.ts)、[validator.ts](https://github.com/Fission-AI/OpenSpec/blob/main/src/core/validation/validator.ts)
     - Kiro Analyze Requirements：冲突/歧义/缺口（其实现由 agent 执行，可作可选补充而非阻断）。[analyze-requirements](https://kiro.dev/docs/specs/analyze-requirements/)
   - 落地：对设计/计划/需求扫描常见占位符（TODO、TBD、待定、待补、???、`<...>`）、空章节、`[NEEDS CLARIFICATION]` 残留；检查需求段是否同时有可观察句式（如 `SHALL`/`MUST` 或「必须/应当」）和至少一个场景/验收标准；可以通过 `severity: warn` 先观察误报率，再在 `--strict` 下阻断。

8. **补「需求质量 checklist」与 reviewer-owned 勾选语义**
   - 现状：没有 checklist 工件，也不区分「设计未完成」和「实现未完成」；计划的 checkbox 只被要求存在，没有「全部勾完才算完成」的门禁。
   - 借鉴：Spec Kit checklist 是「需求写作的单测」，`[x]` 是 reviewer 判定需求质量通过，不是实现完成；`implement` 开始前统计未勾选并停下询问；生成命令不得自动勾选。（[checklist.md](https://github.com/github/spec-kit/blob/main/templates/commands/checklist.md)、[implement.md](https://github.com/github/spec-kit/blob/main/templates/commands/implement.md)）
   - 落地：为设计文档建立 `checklists/requirements.md`（如 `CHK001 无占位符/无待确认项`、`CHK002 每个 FR 可测试`、`CHK003 有验收场景`、`CHK004 范围边界明确`、`CHK005 依赖/风险已列`）；脚本只统计、不自动打勾；未勾完时在 SessionStart 提醒/在 Stop 阻止「实现阶段完成」，并支持 `--allow-unchecked` 需说明理由。

9. **Task 结构校验加强（编号、依赖、文件路径、TDD 顺序）**
   - 现状：只检查每个 Task 含指定标记字符串，不检查 Task ID 唯一性/分组、文件行是否真实路径、依赖顺序、占位符；另外 `- [ ]` 字面匹配在完成后会误报。
   - 借鉴：OpenSpec 的 task-numbering 重复 ID/分组前缀检查、task-checkboxes 的代码块感知；Spec Kit tasks-template 的 `[ID] [P?] [Story]`、exact file paths、Setup/Foundational/每用户故事阶段与 Checkpoint；Kiro 子任务/依赖 wave。[task-numbering.ts](https://github.com/Fission-AI/OpenSpec/blob/main/src/core/validation/task-numbering.ts)、[tasks-template.md](https://github.com/github/spec-kit/blob/main/templates/tasks-template.md)、[Specs](https://kiro.dev/docs/specs/)
   - 落地：解析 `### Task N:` 编号并查重/连续；支持 `[P]`（可并行）与依赖说明；验证 `**Files:**` 里的路径是仓库相对路径且不越界；可选检查代码任务的第一步是红灯测试（当前已有 `Expected: FAIL`，可要求每个含代码修改的 Task 有 FAIL→PASS 证据）。

10. **模板/版本化与历史文档兼容**
    - 现状：`DESIGN_REQUIRED_SECTIONS` / `PLAN_REQUIRED_HEADER` 硬编码，所有 `*-design.md`（包括历史文档）都必须完全符合当前章节；没有 schema/版本/类型概念；未来新增 bugfix/ADR/小改动类型会误报。
    - 借鉴：Spec Kit 的模板 + presets + extension 可覆盖（[extensions/overview.md](https://github.com/github/spec-kit/blob/main/docs/extensions/overview.md)）；OpenSpec 每个 change 的 `.openspec.yaml` 可声明 `schema`，不同工作流可用不同 schema（[concepts.md](https://github.com/Fission-AI/OpenSpec/blob/main/docs/concepts.md)、[cli.md](https://github.com/Fission-AI/OpenSpec/blob/main/docs/cli.md)）；Kiro 区分 Feature Spec / Bugfix Spec 两套阶段内容（[bugfix-specs](https://kiro.dev/docs/specs/bugfix-specs/)）。
    - 落地：设计/计划 front matter 加 `schema`/`type`/`template_version`；校验按类型选择必需章节；只对「当前生效/最新」文档执行严格检查，历史/已 superseded 文档只做基本检查。

11. **检查结果的「可行动性」与输出体验**
    - 借鉴：Spec Kit `check_prerequisites` 在错误后直接打印 `Run /speckit.specify first...`（[check_prerequisites.py](https://github.com/github/spec-kit/blob/main/scripts/python/check_prerequisites.py)）；OpenSpec 校验失败输出 `Next steps:` 列表（[validate.ts](https://github.com/Fission-AI/OpenSpec/blob/main/src/commands/validate.ts)）；Kiro Analyze 每个问题给「涉及位置 + 解释 + 建议修复」；Spectral 支持 `--show-documentation-url`（[2-cli.md](https://github.com/stoplightio/spectral/blob/develop/docs/guides/2-cli.md)）。
    - 落地：每个失败项附 `rule_id` + 文件位置 + 修复命令/应编辑字段；SessionStart 输出保持短小（当前已注入阶段/设计/计划摘要，可再加「下一步唯一动作」）；Stop 阻断原因用结构化 `reason`（stdout JSON `decision: "block"` + `reason`，或保持 exit 2 + stderr，二选一并在文档注明）。（[hooks](https://code.claude.com/docs/en/hooks)）

12. **链接检查与外部文档工具（可选增强）**
    - 现状：`check_links` 仅校验仓库内相对路径存在，扫描原始文本（未跳代码块）、不校验锚点、不查外链；行内代码中的 `[..](..)` 可能误报。
    - 借鉴：lychee 的 `--offline`（本地快速检查）/缓存/状态码接受范围/忽略正则与独立退出码 0/1/2/3（[README](https://github.com/lycheeverse/lychee/blob/master/README.md)）；markdownlint 的 fenced code 处理；Vale 的 `--no-exit` 报告模式与配置错误退出 2（[CLI 文档](https://vale.sh/docs/topics/cli)）。
    - 落地：保持纯 stdlib 时先修 Markdown 感知（跳代码块、锚点可查 `#heading` 或至少不误报）；把在线外链检查、markdownlint/Vale 放到可选 CI 步骤，不放进 Stop hook（避免网络/速度拖慢会话）。

13. **自测与误报治理**
    - 现状：已有 `scripts/test_verify_workflow.py`，建议把本次调研中发现的边界固化成测试表：fenced code 中的链接/标题、`- [x]`、无 `HEAD~1` 的空仓库、非 git 目录、`stop_hook_active` true/false、SessionStart 异常路径、JSON 输出 schema、豁免到期。
    - 参考：OpenSpec 的 validation/ 测试覆盖非常细（目录中大量 `validate-*.test.ts`，[测试目录](https://github.com/Fission-AI/OpenSpec/tree/main/test)）；Spec Kit 有 `tests/hooks/` 与 prerequisites 测试（[测试目录](https://github.com/github/spec-kit/tree/main/tests)）。

---

## 四、来源列表（检索日期 2026-12-31，均为官方文档/官方仓库/源码）

**GitHub Spec Kit**
- https://github.com/github/spec-kit/blob/main/docs/reference/agentic-sdd.md
- https://github.com/github/spec-kit/blob/main/templates/commands/analyze.md
- https://github.com/github/spec-kit/blob/main/templates/commands/checklist.md
- https://github.com/github/spec-kit/blob/main/templates/commands/implement.md
- https://github.com/github/spec-kit/blob/main/templates/commands/specify.md
- https://github.com/github/spec-kit/blob/main/templates/commands/plan.md
- https://github.com/github/spec-kit/blob/main/templates/commands/constitution.md
- https://github.com/github/spec-kit/blob/main/templates/plan-template.md
- https://github.com/github/spec-kit/blob/main/templates/tasks-template.md
- https://github.com/github/spec-kit/blob/main/scripts/python/check_prerequisites.py
- https://github.com/github/spec-kit/blob/main/docs/extensions/overview.md

**AWS Kiro**
- https://kiro.dev/docs/specs/
- https://kiro.dev/docs/specs/feature-specs/
- https://kiro.dev/docs/specs/bugfix-specs/
- https://kiro.dev/docs/specs/quick-spec/
- https://kiro.dev/docs/specs/analyze-requirements/
- https://kiro.dev/docs/specs/correctness/
- https://kiro.dev/docs/specs/best-practices/
- https://kiro.dev/docs/hooks/

**OpenSpec**
- https://github.com/Fission-AI/OpenSpec/blob/main/docs/cli.md
- https://github.com/Fission-AI/OpenSpec/blob/main/docs/concepts.md
- https://github.com/Fission-AI/OpenSpec/blob/main/docs/workflows.md
- https://github.com/Fission-AI/OpenSpec/blob/main/docs/writing-specs.md
- https://github.com/Fission-AI/OpenSpec/blob/main/src/core/validation/validator.ts
- https://github.com/Fission-AI/OpenSpec/blob/main/src/core/validation/constants.ts
- https://github.com/Fission-AI/OpenSpec/blob/main/src/core/validation/task-numbering.ts
- https://github.com/Fission-AI/OpenSpec/blob/main/src/core/validation/task-checkboxes.ts
- https://github.com/Fission-AI/OpenSpec/blob/main/src/commands/validate.ts
- https://github.com/Fission-AI/OpenSpec/blob/main/src/core/archive.ts

**API lint / docs-as-code**
- https://github.com/stoplightio/spectral/blob/develop/docs/guides/2-cli.md
- https://github.com/stoplightio/spectral/blob/develop/docs/guides/8-continuous-integration.md
- https://github.com/stoplightio/spectral/blob/develop/docs/getting-started/3-rulesets.md
- https://github.com/stoplightio/spectral/blob/develop/docs/guides/4e-recommended.md
- https://redocly.com/docs/cli/commands/lint
- https://redocly.com/docs/cli/configuration/rules
- https://github.com/Redocly/redocly-cli/blob/main/packages/cli/src/commands/lint.ts
- https://github.com/asyncapi/cli/blob/master/docs/usage.md
- https://github.com/asyncapi/cli/blob/master/src/apps/cli/commands/validate.ts
- https://vale.sh/docs/topics/cli
- https://github.com/DavidAnson/markdownlint/blob/main/README.md
- https://github.com/DavidAnson/markdownlint-cli2/blob/main/README.md
- https://github.com/lycheeverse/lychee/blob/master/README.md

**ADR / 追溯 / 漂移**
- https://adr.github.io/
- https://github.com/adr/madr/blob/develop/template/adr-template.md
- https://github.com/adr/madr/blob/develop/README.md
- https://github.com/github/gh-aw/blob/main/.github/workflows/design-decision-gate.md
- https://github.com/doorstop-dev/doorstop/blob/develop/README.md
- https://github.com/doorstop-dev/doorstop/blob/develop/docs/cli/validation.md
- https://github.com/doorstop-dev/doorstop/blob/develop/doorstop/cli/main.py
- https://github.com/doorstop-dev/doorstop/blob/develop/doorstop/cli/commands.py
- https://github.com/oasdiff/oasdiff/blob/main/docs/BREAKING-CHANGES.md
- https://buf.build/docs/breaking/
- https://buf.build/docs/breaking/rules/
- https://buf.build/docs/bsr/checks/breaking/
- https://github.com/bufbuild/buf/blob/main/cmd/buf/internal/command/breaking/breaking.go

**Claude Code Hooks**
- https://code.claude.com/docs/en/hooks
- https://code.claude.com/docs/en/hooks-guide
- https://github.com/anthropics/claude-code/blob/main/examples/hooks/bash_command_validator_example.py

### 未验证事项汇总
- Spec Kit 是否存在未被发现的独立 CLI 校验器：基于 main 分支文件树检索未发现；不排除其它分支/扩展提供（**未验证**）。
- Kiro 审批 gate / Analyze Requirements 是否能由 Kiro CLI 或 CI 强制阻断：官方文档未说明（**未验证**）。
- ADR 业界统一强制门禁标准：未发现（**未验证存在**）；MADR 是模板规范，`gh-aw` 是单一官方仓库工作流实例。
- AsyncAPI `validate --fail-severity` 触发的具体退出码数字：官方 usage 文档只写 "failure exit code"（**未验证具体数字**）。
- Windows 平台 hook 行为：Claude Code 官方文档有专门章节提及 Windows 下的 hook 差异，本次未展开（**未验证**）。
