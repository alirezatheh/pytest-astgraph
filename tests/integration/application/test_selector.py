"""Integration tests for test selection against real git repositories."""

import subprocess
from pathlib import Path

from pytest_astgraph.application.selector import select_affected_tests
from pytest_astgraph.infrastructure.git_diff import GitDiffReader
from pytest_astgraph.infrastructure.parser import AstSourceParser


def _write(root: Path, rel: str, content: str) -> Path:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


def _git(root: Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", *args],
        cwd=root,
        capture_output=True,
        text=True,
        check=True,
    )
    return proc.stdout.strip()


def _init_sample_git_repo(root: Path) -> None:
    _git(root, "init", "-b", "main")
    _git(root, "config", "user.email", "dev@example.com")
    _git(root, "config", "user.name", "Dev")

    _write(root, "pyproject.toml", '[project]\nname = "demo"\n')
    _write(root, "src/demo/__init__.py", "")
    _write(root, "src/demo/math_ops.py", "def add(a, b): return a + b\n")
    _write(root, "src/demo/text_ops.py", "def upper(s): return s.upper()\n")
    _write(
        root,
        "tests/conftest.py",
        """
import pytest
from demo.math_ops import add

@pytest.fixture
def adder():
    return add
""",
    )
    _write(
        root,
        "tests/test_math.py",
        """
def test_add_one(adder):
    assert adder(1, 2) == 3

def test_math_plain():
    assert 2 * 2 == 4
""",
    )
    _write(
        root,
        "tests/test_text.py",
        """
from demo.text_ops import upper

def test_upper():
    assert upper("hi") == "HI"
""",
    )
    _git(root, "add", "-A")
    _git(root, "commit", "-m", "initial")


def test_select_with_git_history_commit_range_and_working_tree(
    tmp_path: Path,
) -> None:
    """Selection tracks commit history, commit ranges, and working tree."""
    _init_sample_git_repo(tmp_path)
    parser = AstSourceParser()
    diff_reader = GitDiffReader()

    _write(tmp_path, "src/demo/math_ops.py", "def add(a, b): return a + b + 0\n")
    _git(tmp_path, "add", "src/demo/math_ops.py")
    _git(tmp_path, "commit", "-m", "tweak add")

    res = select_affected_tests(
        tmp_path,
        source_parser=parser,
        git_diff_reader=diff_reader,
        diff_ref="HEAD~1",
        explain=True,
    )
    assert not res.fallback_triggered
    assert res.changed_files == ["src/demo/math_ops.py"]
    assert res.selected_items == ["tests/test_math.py::test_add_one"]
    assert res.selected_files == ["tests/test_math.py"]
    assert "tests/test_text.py::test_upper" in res.skipped_items
    assert "tests/test_math.py::test_math_plain" in res.skipped_items
    assert "tests/test_math.py::test_add_one" in res.formatted_explanations

    res_file = select_affected_tests(
        tmp_path,
        source_parser=parser,
        git_diff_reader=diff_reader,
        diff_ref="HEAD~1",
        granularity="file",
    )
    assert res_file.selected_files == ["tests/test_math.py"]
    assert res_file.selected_items == [
        "tests/test_math.py::test_add_one",
        "tests/test_math.py::test_math_plain",
    ]

    # Commit range syntax (`HEAD~1..HEAD`) uses git diff directly.
    res_range = select_affected_tests(
        tmp_path,
        source_parser=parser,
        git_diff_reader=diff_reader,
        diff_ref="HEAD~1..HEAD",
        include_working_tree=True,
    )
    assert res_range.changed_files == ["src/demo/math_ops.py"]

    # Add unstaged change and an untracked test file.
    _write(tmp_path, "src/demo/text_ops.py", "def upper(s): return str(s).upper()\n")
    _write(tmp_path, "tests/test_new.py", "def test_brand_new(): assert True\n")

    res_wt = select_affected_tests(
        tmp_path,
        source_parser=parser,
        git_diff_reader=diff_reader,
        include_working_tree=True,
    )
    assert res_wt.selected_items == [
        "tests/test_new.py::test_brand_new",
        "tests/test_text.py::test_upper",
    ]

    # Excluding working tree with diff_ref=HEAD~1 ignores unstaged/untracked.
    res_no_wt = select_affected_tests(
        tmp_path,
        source_parser=parser,
        git_diff_reader=diff_reader,
        diff_ref="HEAD~1",
        include_working_tree=False,
    )
    assert res_no_wt.changed_files == ["src/demo/math_ops.py"]
    assert res_no_wt.selected_items == ["tests/test_math.py::test_add_one"]


def test_select_with_git_rename_and_extra_sentinel(tmp_path: Path) -> None:
    """Selection catches git renames and `pyproject.toml` extra sentinels."""
    _init_sample_git_repo(tmp_path)
    parser = AstSourceParser()
    diff_reader = GitDiffReader()
    _write(
        tmp_path,
        "pyproject.toml",
        """
[project]
name = "demo"

[tool.astgraph]
extra_sentinel_patterns = ["migrations/*.sql"]
""",
    )
    _git(tmp_path, "add", "pyproject.toml")
    _git(tmp_path, "commit", "-m", "configure extra sentinel")

    res_extra = select_affected_tests(
        tmp_path,
        source_parser=parser,
        git_diff_reader=diff_reader,
        changed_files=["migrations/001_init.sql"],
    )
    assert res_extra.fallback_triggered is True
    assert "migrations/001_init.sql" in (res_extra.fallback_reason or "")

    _git(tmp_path, "mv", "src/demo/text_ops.py", "src/demo/string_ops.py")
    _git(tmp_path, "commit", "-m", "rename text_ops")

    res_rename = select_affected_tests(
        tmp_path,
        source_parser=parser,
        git_diff_reader=diff_reader,
        diff_ref="HEAD~1",
        include_working_tree=False,
    )
    assert "tests/test_text.py::test_upper" in res_rename.selected_items
