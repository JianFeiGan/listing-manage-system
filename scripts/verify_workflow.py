#!/usr/bin/env python3
"""工作流规范与文档更新验收校验。

用法：
  python3 scripts/verify_workflow.py                  # 人类可读输出
  python3 scripts/verify_workflow.py --json           # JSON 输出
  python3 scripts/verify_workflow.py --session-start  # SessionStart hook：输出 additionalContext
  python3 scripts/verify_workflow.py --stop           # Stop hook：失败时 exit 2（阻断并回传原因）

已知限制：全部是字符串/正则匹配，不解析 Markdown 语法；结构约定变了要同步改这里。
自测：python3 -m unittest scripts/test_verify_workflow.py
"""

from __future__ import annotations

import argparse
import json
import re
import shlex
import subprocess
import sys
import unicodedata
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

REQUIRED_DOCS = [
    "AGENTS.md",
    "docs/README.md",
    "docs/standards/README.md",
    "docs/standards/workflow.md",
    "docs/standards/architecture.md",
    "docs/standards/coding.md",
    "docs/standards/testing.md",
    "docs/standards/git.md",
    "docs/standards/api.md",
    "docs/standards/docs.md",
    "docs/project/README.md",
    "docs/project/requirements/README.md",
    "docs/project/design/README.md",
    "docs/project/plans/README.md",
    "docs/project/adr/README.md",
    "docs/project/reviews/README.md",
]

DESIGN_REQUIRED_SECTIONS = [
    "## 1. 背景与意图",
    "## 3. 需求分析",
    "## 5. 架构设计",
    "## 7. 关键决策记录",
    "## 8. 全流程阶段规划",
    "### 8.3 V1 发布标准",
    "## 9. 风险与待核实事项",
]

PLAN_REQUIRED_HEADER = [
    "**For agentic workers:**",
    "**Goal:**",
    "**Architecture:**",
    "**Tech Stack:**",
    "**Spec:**",
    "## Global Constraints",
    "## Review Focus",
]

TASK_REQUIRED_MARKERS = [
    ("- [ ]", "checkbox 步骤"),
    ("**Files:**", "Files 块"),
    ("**Interfaces:**", "Interfaces 块"),
    ("Expected:", "Expected 验证"),
    ("Expected: FAIL", "TDD 红灯步骤"),
    ("git commit", "提交步骤"),
]

LINK_RE = re.compile(r"\[[^\[\]]*\]\(([^)\n]+)\)")
STATUS_RE = re.compile(r"^\|\s*状态\s*\|\s*(.+?)\s*\|", re.M)
MAX_FILE_BYTES = 1_000_000


@dataclass
class Check:
    name: str
    ok: bool
    detail: str = ""


def _clean(value: str, limit: int = 80) -> str:
    """仓库内容进输出前清洗：去掉 Unicode 控制 / 格式字符（含 bidi、零宽），截断。"""
    return "".join(
        ch if unicodedata.category(ch) not in ("Cc", "Cf") and ch.isprintable() else " "
        for ch in value
    )[:limit]


def _inside(path: Path, base: Path) -> bool:
    try:
        return path.resolve().is_relative_to(base.resolve())
    except OSError:
        return False


def _read(path: Path) -> str:
    if not _inside(path, ROOT):
        raise ValueError(f"path escapes repo: {_clean(str(path))}")
    if path.stat().st_size > MAX_FILE_BYTES:
        raise ValueError(f"file too large: {_clean(str(path))}")
    return path.read_text(encoding="utf-8")


def _design_docs() -> list[Path]:
    d = ROOT / "docs" / "superpowers" / "specs"
    return sorted(p for p in d.glob("*-design.md") if p.is_file() and not p.is_symlink())


def _plans() -> list[Path]:
    d = ROOT / "docs" / "superpowers" / "plans"
    return sorted(p for p in d.glob("*.md") if p.is_file() and not p.is_symlink())


def _has_code() -> bool:
    for name in ("services", "apps", "packages"):
        d = ROOT / name
        if d.is_dir() and any(d.iterdir()):
            return True
    return (ROOT / "pyproject.toml").exists()


def _design_status(text: str) -> str:
    m = STATUS_RE.search(text)
    return m.group(1) if m else ""


def _is_approved(text: str) -> bool:
    return _design_status(text).startswith("已批准")


def _approved_label(text: str) -> str:
    return "已批准" if _is_approved(text) else "未批准"


def _task_blocks(text: str) -> list[str]:
    return re.split(r"^### Task ", text, flags=re.M)[1:]


def check_required_docs() -> Check:
    missing = [p for p in REQUIRED_DOCS if not (ROOT / p).is_file()]
    if missing:
        return Check("required-docs", False, "缺少: " + ", ".join(missing))
    return Check("required-docs", True, f"{len(REQUIRED_DOCS)} 个必填文档存在")


def check_design_doc() -> Check:
    docs = _design_docs()
    if not docs:
        return Check("design-doc", False, "docs/superpowers/specs/ 下没有 *-design.md")
    problems = []
    for d in docs:
        text = _read(d)
        missing = [s for s in DESIGN_REQUIRED_SECTIONS if s not in text]
        if missing:
            problems.append(f"{_clean(d.name)} 缺章节 {missing}")
        if "V1 全量" not in text:
            problems.append(f"{_clean(d.name)} 缺「V1 全量」范围声明")
    if problems:
        return Check("design-doc", False, "; ".join(problems[:5]))
    return Check("design-doc", True, f"{len(docs)} 个设计文档：章节齐全，V1 全量")


def check_design_approved() -> Check:
    docs = _design_docs()
    if not docs:
        return Check("design-approved", False, "没有设计文档")
    bad = [_clean(d.name) for d in docs if not _is_approved(_read(d))]
    if not bad:
        return Check("design-approved", True, f"状态：{_approved_label(_read(docs[-1]))}")
    if _plans() or _has_code():
        return Check(
            "design-approved",
            False,
            f"设计文档未批准: {bad}，但已有计划/代码：设计未批准不能进下一步",
        )
    return Check("design-approved", True, f"未批准（尚未进入下一步）: {bad}")


def _plan_problems(text: str, name: str) -> list[str]:
    problems = [f"{name} 缺头部字段 {h}" for h in PLAN_REQUIRED_HEADER if h not in text]
    blocks = _task_blocks(text)
    if not blocks:
        problems.append(f"{name} 没有 ### Task")
    for i, block in enumerate(blocks, 1):
        for needle, label in TASK_REQUIRED_MARKERS:
            if needle not in block:
                problems.append(f"{name} Task {i} 缺 {label}（{needle}）")
    if "## Self-Review" not in text:
        problems.append(f"{name} 缺 Self-Review")
    return problems


def check_plan() -> Check:
    plans = _plans()
    if not plans:
        return Check("plan", False, "docs/superpowers/plans/ 下没有实施计划")
    problems: list[str] = []
    for p in plans:
        problems.extend(_plan_problems(_read(p), _clean(p.name)))
    if problems:
        return Check("plan", False, "; ".join(problems[:6]))
    total = sum(len(_task_blocks(_read(p))) for p in plans)
    return Check("plan", True, f"{len(plans)} 个计划，共 {total} 个 Task，步骤/验证齐全")


def check_plan_spec() -> Check:
    plans = _plans()
    if not plans:
        return Check("plan-spec", False, "没有计划")
    problems = []
    for p in plans:
        m = re.search(r"\*\*Spec:\*\*\s*(\S+)", _read(p))
        if not m:
            problems.append(f"{_clean(p.name)} 缺 **Spec:** 路径")
        else:
            target = ROOT / m.group(1)
            if not _inside(target, ROOT):
                problems.append(f"{_clean(p.name)} 的 Spec 路径越出仓库: {_clean(m.group(1))}")
            elif not target.is_file():
                problems.append(f"{_clean(p.name)} 的 Spec 指向不存在: {_clean(m.group(1))}")
    if problems:
        return Check("plan-spec", False, "; ".join(problems))
    return Check("plan-spec", True, f"{len(plans)} 个计划的 Spec 路径存在")


def _links_in(path: Path) -> list[Path]:
    if not path.is_file():
        return []
    out = []
    for m in LINK_RE.finditer(_read(path)):
        t = m.group(1).split("#")[0].strip()
        if not t or t.startswith(("http://", "https://", "mailto:")):
            continue
        out.append((path.parent / t).resolve())
    return out


def check_index_sync() -> Check:
    problems = []
    design_docs = {p.resolve() for p in _design_docs()}
    plans = {p.resolve() for p in _plans()}
    design_links = _links_in(ROOT / "docs/project/design/README.md")
    plan_links = _links_in(ROOT / "docs/project/plans/README.md")
    if not any(link in design_docs for link in design_links):
        problems.append("docs/project/design/README.md 没有链接到设计文档")
    if not any(link in plans for link in plan_links):
        problems.append("docs/project/plans/README.md 没有链接到实施计划")
    if problems:
        return Check("index-sync", False, "; ".join(problems))
    return Check("index-sync", True, "design/plans 索引已链接到当前文档")


def check_links() -> Check:
    bad = []
    files = [ROOT / "AGENTS.md"] + sorted((ROOT / "docs").rglob("*.md"))
    for f in files:
        if not f.is_file() or f.is_symlink():
            continue
        for m in LINK_RE.finditer(_read(f)):
            t = m.group(1).split("#")[0].strip()
            if not t or t.startswith(("http://", "https://", "mailto:")):
                continue
            cand = f.parent / t
            if not _inside(cand, ROOT) or not cand.exists():
                bad.append(_clean(f"{f.relative_to(ROOT)} -> {t}"))
    if bad:
        return Check("links", False, "断链: " + "; ".join(bad[:5]))
    return Check("links", True, "所有相对链接可解析")


def check_standards() -> Check:
    readme_p = ROOT / "docs/standards/README.md"
    testing_p = ROOT / "docs/standards/testing.md"
    if not readme_p.is_file() or not testing_p.is_file():
        return Check("standards", False, "docs/standards/README.md 或 testing.md 缺失")
    readme = _read(readme_p)
    testing = _read(testing_p)
    problems = []
    if "约束优先级" not in readme:
        problems.append("standards/README.md 缺「约束优先级」")
    if "硬约束" not in readme:
        problems.append("standards/README.md 缺「硬约束」")
    if "80%" not in testing or "阻断" not in testing:
        problems.append("testing.md 缺覆盖率 ≥ 80% 阻断门禁")
    if problems:
        return Check("standards", False, "; ".join(problems))
    return Check("standards", True, "规范必填项齐全")


def check_workflow_gate() -> Check:
    has_plan = bool(_plans())
    has_code = _has_code()
    docs = _design_docs()
    approved = bool(docs) and all(_is_approved(_read(d)) for d in docs)
    if has_plan and not approved:
        return Check("workflow-gate", False, "已有实施计划但设计文档未批准")
    if has_code and not (approved and has_plan):
        return Check("workflow-gate", False, "已有代码但设计未批准或没有实施计划")
    return Check("workflow-gate", True, "阶段门禁一致")


_INTERPRETER_RE = re.compile(r"python3?(?:\.\d+)?")
_SHELL_META_RE = re.compile(r"[;&|<>`$()\n\r\\]")
_PROJECT_VAR = "$CLAUDE_PROJECT_DIR"


def _hook_command_matches(cmd: str, flag: str) -> bool:
    """只接受单条 python 调用：python3 <repo>/scripts/verify_workflow.py <flag>。

    先做字符类白名单（除 $CLAUDE_PROJECT_DIR 外不允许任何 shell 元字符），
    再要求解释器是裸名 python / python3 / python3.x，脚本路径精确等于仓库内脚本。
    """
    normalized = cmd.replace("${CLAUDE_PROJECT_DIR}", _PROJECT_VAR).replace(
        _PROJECT_VAR, "@PROJECT@"
    )
    if _SHELL_META_RE.search(normalized):
        return False
    try:
        tokens = shlex.split(normalized)
    except ValueError:
        return False
    if len(tokens) != 3:
        return False
    if not _INTERPRETER_RE.fullmatch(tokens[0]):
        return False
    script = tokens[1].replace("@PROJECT@", str(ROOT))
    script_path = Path(script)
    if not script_path.is_absolute():
        return False
    if not _inside(script_path, ROOT):
        return False
    expected = (ROOT / "scripts" / "verify_workflow.py").resolve()
    if script_path.resolve() != expected:
        return False
    return tokens[2] == flag


def _hook_command_present(hooks: object, event: str, flag: str) -> bool:
    if not isinstance(hooks, dict):
        return False
    entries = hooks.get(event)
    if not isinstance(entries, list):
        return False
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        for h in entry.get("hooks", []) if isinstance(entry.get("hooks"), list) else []:
            if not isinstance(h, dict) or h.get("type") != "command":
                continue
            cmd = h.get("command")
            if isinstance(cmd, str) and _hook_command_matches(cmd, flag):
                return True
    return False


def check_hooks_configured() -> Check:
    p = ROOT / ".claude" / "settings.json"
    if not p.is_file():
        return Check("hooks", False, ".claude/settings.json 不存在")
    try:
        data = json.loads(_read(p))
    except ValueError:
        return Check("hooks", False, ".claude/settings.json 不是合法 JSON")
    hooks = data.get("hooks") if isinstance(data, dict) else None
    ok = _hook_command_present(hooks, "SessionStart", "--session-start") and _hook_command_present(
        hooks, "Stop", "--stop"
    )
    if not ok:
        return Check(
            "hooks",
            False,
            ".claude/settings.json 未配置 verify_workflow.py 的 SessionStart/Stop hook",
        )
    return Check("hooks", True, "SessionStart/Stop hook 已配置")


def _git(*args: str) -> str | None:
    try:
        r = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True)
    except OSError:
        return None
    if r.returncode != 0:
        return None
    return r.stdout


def check_doc_tracking() -> Check:
    tracked = _git("ls-files", "docs", "AGENTS.md")
    if tracked is None:
        return Check("doc-tracking", False, "git 不可用")
    tracked_set = set(tracked.splitlines())
    required = list(REQUIRED_DOCS) + [
        str(p.relative_to(ROOT)) for p in _design_docs() + _plans()
    ]
    missing = [p for p in required if p not in tracked_set]
    if missing:
        return Check("doc-tracking", False, "未纳入 git: " + ", ".join(missing[:5]))
    return Check("doc-tracking", True, "文档已纳入 git 跟踪")


def collect_warnings() -> list[str]:
    warns: list[str] = []
    out = _git("diff", "--name-only", "HEAD~1", "HEAD")
    if out:
        changed = out.splitlines()
        code = [c for c in changed if c.startswith(("services/", "apps/", "packages/"))]
        docs = [c for c in changed if c.startswith("docs/") or c == "AGENTS.md"]
        if code and not docs:
            warns.append("最近一次提交改了代码但没有改文档（规范：文档与代码同提交）")
    st = _git("status", "--porcelain")
    if st:
        doc_lines = [line for line in st.splitlines() if "docs/" in line or "AGENTS.md" in line]
        if doc_lines:
            warns.append(f"有未提交的文档变更：{len(doc_lines)} 个")
    return warns


def current_stage() -> str:
    docs = _design_docs()
    if not docs:
        return "需求/设计阶段（brainstorming）"
    if not _is_approved(_read(docs[-1])):
        return "设计评审中"
    if not _plans():
        return "写实施计划（writing-plans）"
    if not _has_code():
        return "计划已写 → 待用户审计划并选执行方式（subagent-driven / native）"
    return "实现阶段"


def run_all() -> list[Check]:
    return [
        check_required_docs(),
        check_design_doc(),
        check_design_approved(),
        check_plan(),
        check_plan_spec(),
        check_index_sync(),
        check_links(),
        check_standards(),
        check_workflow_gate(),
        check_hooks_configured(),
        check_doc_tracking(),
    ]


def _stdin_stop_hook_active() -> bool:
    """Stop hook 输入里 stop_hook_active=true 时不再阻断，避免死循环。"""
    try:
        raw = sys.stdin.read()
    except Exception:
        return False
    if not raw or not raw.strip():
        return False
    try:
        data = json.loads(raw)
    except ValueError:
        return False
    return isinstance(data, dict) and bool(data.get("stop_hook_active"))


def _session_start_context(checks: list[Check]) -> str:
    failures = [c for c in checks if not c.ok]
    lines = [
        f"[verify_workflow] {'PASS' if not failures else 'FAIL'} "
        f"{len(checks) - len(failures)}/{len(checks)}"
    ]
    for c in failures:
        lines.append(f"- FAIL {c.name}: {c.detail}")
    for w in collect_warnings():
        lines.append(f"- WARN {w}")
    docs = _design_docs()
    if docs:
        lines.append(f"设计文档：{_clean(str(docs[-1].relative_to(ROOT)))}（{_approved_label(_read(docs[-1]))}）")
    plans = _plans()
    if plans:
        lines.append(
            f"实施计划：{_clean(str(plans[-1].relative_to(ROOT)))}"
            f"（{len(_task_blocks(_read(plans[-1])))} Task）"
        )
    lines.append(f"当前阶段：{current_stage()}")
    return "\n".join(lines)


def _main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--session-start", action="store_true")
    ap.add_argument("--stop", action="store_true")
    args = ap.parse_args()

    checks = run_all()
    failures = [c for c in checks if not c.ok]

    if args.session_start:
        print(json.dumps({
            "hookSpecificOutput": {
                "hookEventName": "SessionStart",
                "additionalContext": _session_start_context(checks),
            }
        }, ensure_ascii=False))
        return 0

    if args.stop:
        if _stdin_stop_hook_active():
            return 0
        if not failures:
            return 0
        for c in failures:
            print(f"[verify_workflow] FAIL {c.name}: {c.detail}", file=sys.stderr)
        print("[verify_workflow] 工作流/文档校验未通过：修正后再结束。", file=sys.stderr)
        return 2

    if args.json:
        print(json.dumps({
            "ok": not failures,
            "stage": current_stage(),
            "checks": [c.__dict__ for c in checks],
            "warnings": collect_warnings(),
        }, ensure_ascii=False, indent=2))
        return 0 if not failures else 1

    for c in checks:
        print(f"{'PASS' if c.ok else 'FAIL'}  {c.name:<16} {c.detail}")
    for w in collect_warnings():
        print(f"WARN  {w}")
    print(f"当前阶段：{current_stage()}")
    return 0 if not failures else 1


def main() -> int:
    try:
        return _main()
    except Exception as exc:  # 校验脚本自身崩了也要显形：exit 2 让 Stop hook 阻断
        print(f"[verify_workflow] ERROR {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
