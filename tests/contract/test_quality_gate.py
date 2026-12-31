import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_coverage_threshold_matches_ci_and_is_blocking() -> None:
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")

    m_py = re.search(r"fail_under\s*=\s*(\d+)", pyproject)
    m_ci = re.search(r"--cov-fail-under=(\d+)", ci)
    assert m_py is not None and m_ci is not None
    assert m_py.group(1) == m_ci.group(1)
    assert int(m_py.group(1)) >= 80


def test_ci_test_step_is_blocking() -> None:
    ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert "continue-on-error: true" not in ci
