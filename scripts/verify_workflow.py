#!/usr/bin/env python3
"""工作流规范与文档更新验收校验。

用法：
  python3 scripts/verify_workflow.py                  # 人类可读输出
  python3 scripts/verify_workflow.py --json           # JSON 输出
  python3 scripts/verify_workflow.py --session-start  # SessionStart hook：输出 additionalContext
  python3 scripts/verify_workflow.py --stop           # Stop hook：失败时 exit 2（阻断并回传原因）
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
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

LINK_RE = re.compile(r"\[[^\]]*\]\(([^)]+)\)")
STATUS_RE = re.compile(r"^\|\s*状态\s*\|\s*(.+?)\s*\|", re.M)


@dataclass
class Check:
    name: str
    ok: bool
    detail: str = ""


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _design_docs() -> list[Path]:
    return sorted((ROOT / "docs" / "superpowers" / "specs").glob("*-design.md"))


def _plans() -> list[Path]:
    return sorted((ROOT / "docs" / "superpowers" / "plans").glob("*.md"))


def _has_code() -> bool:
    for name in ("services", "apps", "packages"):
        d = ROOT / name
        if d.is_dir() and any(d.iterdir()):
            return True
    return (ROOT / "pyproject.toml").exists()


def _design_status(text: str) -> str:
    m = STATUS_RE.search(text)
    return m.group(1) if m else ""


def check_required_docs() -> Check:
    missing = [p for p in REQUIRED_DOCS if not (ROOT / p).is_file()]
    if missing:
        return Check("required-docs", False, "缺少: " + ", ".join(missing))
    return Check("required-docs", True, f"{len(REQUIRED_DOCS)} 个必填文档存在")


def check_design_doc() -> Check:
    docs = _design_docs()
    if not docs:
        return Check("design-doc", False, "docs/superpowers/specs/ 下没有 *-design.md")
    latest = docs[-1]
    text = _read(latest)
    missing = [s for s in DESIGN_REQUIRED_SECTIONS if s not in text]
    if missing:
        return Check("design-doc", False, f"{latest.name} 缺章节: {missing}")
    if "V1 全量" not in text:
        return Check("design-doc", False, f"{latest.name} 缺「V1 全量」范围声明")
    return Check("design-doc", True, f"{latest.name}：章节齐全，V1 全量")


def check_design_approved() -> Check:
    docs = _design_docs()
    if not docs:
        return Check("design-approved", False, "没有设计文档")
    status = _design_status(_read(docs[-1]))
    if "已批准" in status:
        return Check("design-approved", True, f"状态：{status}")
    if _plans() or _has_code():
        return Check("design-approved", False, f"设计文档状态「{status}」，但已有计划/代码：设计未批准不能进下一步")
    return Check("design-approved", True, f"状态：{status}")


def check_plan() -> Check:
    plans = _plans()
    if not plans:
        return Check("plan", False, "docs/superpowers/plans/ 下没有实施计划")
    latest = plans[-1]
    text = _read(latest)
    missing = [h for h in PLAN_REQUIRED_HEADER if h not in text]
    if missing:
        return Check("plan", False, f"{latest.name} 缺头部字段: {missing}")
    blocks = re.split(r"^### Task ", text, flags=re.M)[1:]
    if not blocks:
        return Check("plan", False, f"{latest.name} 没有 ### Task")
    problems = []
    for i, block in enumerate(blocks, 1):
        if "- [ ]" not in block and "- [x]" not in block:
            problems.append(f"Task {i} 无 checkbox 步骤")
        if "Expected:" not in block:
            problems.append(f"Task {i} 无 Expected 验证")
    if problems:
        return Check("plan", False, "; ".join(problems[:5]))
    return Check("plan", True, f"{latest.name}：{len(blocks)} 个 Task，步骤/验证齐全")


def check_plan_spec() -> Check:
    plans = _plans()
    if not plans:
        return Check("plan-spec", False, "没有计划")
    m = re.search(r"\*\*Spec:\*\*\s*(\S+)", _read(plans[-1]))
    if not m:
        return Check("plan-spec", False, "计划缺 **Spec:** 路径")
    if not (ROOT / m.group(1)).is_file():
        return Check("plan-spec", False, f"Spec 指向的文件不存在: {m.group(1)}")
    return Check("plan-spec", True, f"Spec -> {m.group(1)}")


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
    if not any(l in design_docs for l in _links_in(ROOT / "docs/project/design/README.md")):
        problems.append("docs/project/design/README.md 没有链接到设计文档")
    if not any(l in plans for l in _links_in(ROOT / "docs/project/plans/README.md")):
        problems.append("docs/project/plans/README.md 没有链接到实施计划")
    if problems:
        return Check("index-sync", False, "; ".join(problems))
    return Check("index-sync", True, "design/plans 索引已链接到当前文档")


def check_links() -> Check:
    bad = []
    files = [ROOT / "AGENTS.md"] + sorted((ROOT / "docs").rglob("*.md"))
    for f in files:
        if not f.is_file():
            continue
        for m in LINK_RE.finditer(_read(f)):
            t = m.group(1).split("#")[0].strip()
            if not t or t.startswith(("http://", "https://", "mailto:")):
                continue
            if not (f.parent / t).exists():
                bad.append(f"{f.relative_to(ROOT)} -> {t}")
    if bad:
        return Check("links", False, "断链: " + "; ".join(bad[:5]))
    return Check("links", True, "所有相对链接可解析")


def check_standards() -> Check:
    readme = _read(ROOT / "docs/standards/README.md")
    testing = _read(ROOT / "docs/standards/testing.md")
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
    approved = bool(docs and "已批准" in _design_status(_read(docs[-1])))
    if has_plan and not approved:
        return Check("workflow-gate", False, "已有实施计划但设计文档未批准")
    if has_code and not (approved and has_plan):
        return Check("workflow-gate", False, "已有代码但设计未批准或没有实施计划")
    return Check("workflow-gate", True, "阶段门禁一致")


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
        doc_lines = [l for l in st.splitlines() if "docs/" in l or "AGENTS.md" in l]
        if doc_lines:
            warns.append(f"有未提交的文档变更：{len(doc_lines)} 个")
    return warns


def current_stage() -> str:
    docs = _design_docs()
    if not docs:
        return "需求/设计阶段（brainstorming）"
    if "已批准" not in _design_status(_read(docs[-1])):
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
        check_doc_tracking(),
    ]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--session-start", action="store_true")
    ap.add_argument("--stop", action="store_true")
    args = ap.parse_args()

    checks = run_all()
    failures = [c for c in checks if not c.ok]

    if args.session_start:
        lines = [
            f"[verify_workflow] {'PASS' if not failures else 'FAIL'} "
            f"{len(checks) - len(failures)}/{len(checks)}"
        ]
        for c in failures:
            lines.append(f"- FAIL {c.name}: {c.detail}")
        for w in collect_warnings():
            lines.append(f"- WARN {w}")
        lines.append(f"当前阶段：{current_stage()}")
        print(json.dumps({
            "hookSpecificOutput": {
                "hookEventName": "SessionStart",
                "additionalContext": "\n".join(lines),
            }
        }, ensure_ascii=False))
        return 0

    if args.stop:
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


if __name__ == "__main__":
    raise SystemExit(main())
