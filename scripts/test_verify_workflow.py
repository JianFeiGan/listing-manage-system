#!/usr/bin/env python3
"""verify_workflow.py 的自测：证明绿灯，也证明改坏后会红。

运行：python3 scripts/test_verify_workflow.py
"""

from __future__ import annotations

import importlib.util
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent


def _load_module():
    spec = importlib.util.spec_from_file_location("verify_workflow", HERE / "verify_workflow.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


vw = _load_module()


class VerifyWorkflowTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        shutil.copytree(REPO / "docs", self.root / "docs")
        shutil.copy(REPO / "AGENTS.md", self.root / "AGENTS.md")
        (self.root / ".claude").mkdir()
        shutil.copy(REPO / ".claude" / "settings.json", self.root / ".claude" / "settings.json")
        self._old_root = vw.ROOT
        vw.ROOT = self.root
        subprocess.run(["git", "init", "-q"], cwd=self.root, check=True)
        subprocess.run(["git", "add", "-A"], cwd=self.root, check=True)
        subprocess.run(
            ["git", "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "init"],
            cwd=self.root,
            check=True,
        )

    def tearDown(self) -> None:
        vw.ROOT = self._old_root
        self._tmp.cleanup()

    def failing(self) -> list[str]:
        return [c.name for c in vw.run_all() if not c.ok]

    def test_fixture_is_green(self) -> None:
        self.assertEqual(self.failing(), [])

    def test_real_repo_is_green(self) -> None:
        old = vw.ROOT
        vw.ROOT = REPO
        try:
            self.assertEqual([c.name for c in vw.run_all() if not c.ok], [])
        finally:
            vw.ROOT = old

    def test_design_not_approved_is_red(self) -> None:
        p = next((self.root / "docs/superpowers/specs").glob("*-design.md"))
        p.write_text(p.read_text(encoding="utf-8").replace("已批准", "待评审"), encoding="utf-8")
        f = self.failing()
        self.assertIn("design-approved", f)
        self.assertIn("workflow-gate", f)

    def test_missing_task_checkbox_is_red(self) -> None:
        p = next((self.root / "docs/superpowers/plans").glob("*.md"))
        text = p.read_text(encoding="utf-8")
        head, rest = text.split("### Task 1", 1)
        block, tail = rest.split("### Task 2", 1)
        p.write_text(
            head + "### Task 1" + block.replace("- [ ]", "•") + "### Task 2" + tail,
            encoding="utf-8",
        )
        self.assertIn("plan", self.failing())

    def test_missing_expected_fail_is_red(self) -> None:
        p = next((self.root / "docs/superpowers/plans").glob("*.md"))
        p.write_text(
            p.read_text(encoding="utf-8").replace("Expected: FAIL", "Expected: PASS", 1),
            encoding="utf-8",
        )
        self.assertIn("plan", self.failing())

    def test_missing_required_doc_is_red(self) -> None:
        (self.root / "docs/standards/testing.md").unlink()
        self.assertIn("required-docs", self.failing())

    def test_broken_link_is_red(self) -> None:
        p = self.root / "docs/README.md"
        p.write_text(p.read_text(encoding="utf-8") + "\n[x](no-such-file.md)\n", encoding="utf-8")
        self.assertIn("links", self.failing())

    def test_missing_hooks_is_red(self) -> None:
        (self.root / ".claude/settings.json").unlink()
        self.assertIn("hooks", self.failing())

    def test_untracked_doc_is_red(self) -> None:
        subprocess.run(
            ["git", "rm", "--cached", "-q", "docs/standards/testing.md"],
            cwd=self.root,
            check=True,
        )
        self.assertIn("doc-tracking", self.failing())

    def test_malformed_hooks_json_is_red(self) -> None:
        (self.root / ".claude" / "settings.json").write_text("{not json", encoding="utf-8")
        self.assertIn("hooks", self.failing())

    def test_stop_hook_active_is_respected(self) -> None:
        import io

        old = sys.stdin
        try:
            sys.stdin = io.StringIO('{"stop_hook_active": true}')
            self.assertTrue(vw._stdin_stop_hook_active())
            sys.stdin = io.StringIO("{}")
            self.assertFalse(vw._stdin_stop_hook_active())
        finally:
            sys.stdin = old

    def test_hook_command_requires_real_python_invocation(self) -> None:
        ok = 'python3 "$CLAUDE_PROJECT_DIR/scripts/verify_workflow.py" --session-start'
        self.assertTrue(vw._hook_command_matches(ok, "--session-start"))
        self.assertFalse(vw._hook_command_matches(ok, "--stop"))
        # 伪造：echo 里带关键字
        self.assertFalse(vw._hook_command_matches("echo verify_workflow.py --stop", "--stop"))
        # shell 操作符拼接
        self.assertFalse(
            vw._hook_command_matches(
                "python3 scripts/verify_workflow.py --stop ; echo hi", "--stop"
            )
        )
        # 脚本路径越出仓库
        self.assertFalse(
            vw._hook_command_matches("python3 /tmp/verify_workflow.py --stop", "--stop")
        )

    def test_hook_command_rejects_glued_operators_and_prefixed_interpreters(self) -> None:
        script = '"$CLAUDE_PROJECT_DIR/scripts/verify_workflow.py"'
        bad = [
            f"python3;true {script} --stop",
            f"python3&&true {script} --stop",
            f"./python3 {script} --stop",
            f"evil/python3 {script} --stop",
            f"python-evil {script} --stop",
            "python3 scripts/verify_workflow.py --stop",
        ]
        for cmd in bad:
            self.assertFalse(vw._hook_command_matches(cmd, "--stop"), cmd)

    def test_clean_strips_unicode_control_and_format(self) -> None:
        cleaned = vw._clean("a\u202eb\u200bc\nd")
        self.assertNotIn("\u202e", cleaned)
        self.assertNotIn("\u200b", cleaned)
        self.assertNotIn("\n", cleaned)


if __name__ == "__main__":
    unittest.main()
