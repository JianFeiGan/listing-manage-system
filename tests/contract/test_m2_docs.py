from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_readme_marks_m2_done() -> None:
    zh = (ROOT / "README.md").read_text(encoding="utf-8")
    en = (ROOT / "README.en.md").read_text(encoding="utf-8")
    zh_m2 = [line for line in zh.splitlines() if line.startswith("| **M2")][0]
    en_m2 = [line for line in en.splitlines() if line.startswith("| **M2")][0]
    assert "✅ 已完成" in zh_m2
    assert "✅ Done" in en_m2


def test_changelog_has_m2_release() -> None:
    text = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    assert "## [0.3.0] - 2027-01-01" in text
    assert "supply" in text


def test_indexes_link_m2_docs() -> None:
    plans_idx = (ROOT / "docs/project/plans/README.md").read_text(encoding="utf-8")
    proj_idx = (ROOT / "docs/project/README.md").read_text(encoding="utf-8")
    assert "2027-01-01-m2-supply.md" in plans_idx
    assert "2027-01-01-m2-supply-requirements.md" in proj_idx
