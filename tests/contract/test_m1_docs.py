from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_readme_marks_m1_done() -> None:
    zh = (ROOT / "README.md").read_text(encoding="utf-8")
    en = (ROOT / "README.en.md").read_text(encoding="utf-8")
    assert "⏳ 下一步" not in zh
    assert "⏳ Next" not in en
    assert "✅ 已完成" in zh.split("**M1")[1].splitlines()[0]
    assert "✅ Done" in en.split("**M1")[1].splitlines()[0]


def test_changelog_has_m1_release() -> None:
    text = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    assert "## [0.2.0] - 2027-01-01" in text
    assert "product" in text and "platform" in text


def test_project_docs_index_lists_m1_plan() -> None:
    text = (ROOT / "docs" / "project" / "README.md").read_text(encoding="utf-8")
    assert "2027-01-01-m1-products-and-platform-accounts.md" in text
