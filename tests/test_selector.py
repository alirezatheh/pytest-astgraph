"""Unit and git integration tests for selector, git diff, and fail-open sentinel rules."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from pytest_astgraph.selector import (
    FailOpenConfig,
    GitDiffError,
    get_changed_files,
    select_affected_tests,
)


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


def test_git_diff_working_tree_and_history_selection(tmp_path: Path) -> None:
    _init_sample_git_repo(tmp_path)

    # Commit 2: modify math_ops.py
    _write(tmp_path, "src/demo/math_ops.py", "def add(a, b): return a + b + 0\n")
    _git(tmp_path, "add", "src/demo/math_ops.py")
    _git(tmp_path, "commit", "-m", "tweak add")

    res = select_affected_tests(tmp_path, diff_ref="HEAD~1", explain=True)
    assert not res.fallback_triggered
    assert res.changed_files == ["src/demo/math_ops.py"]
    assert res.selected_items == ["tests/test_math.py::test_add_one"]
    assert res.selected_files == ["tests/test_math.py"]
    assert "tests/test_text.py::test_upper" in res.skipped_items
    assert "tests/test_math.py::test_math_plain" in res.skipped_items
    assert "tests/test_math.py::test_add_one" in res.formatted_explanations

    # File-level granularity includes all items in tests/test_math.py
    res_file = select_affected_tests(tmp_path, diff_ref="HEAD~1", granularity="file")
    assert res_file.selected_files == ["tests/test_math.py"]
    assert res_file.selected_items == [
        "tests/test_math.py::test_add_one",
        "tests/test_math.py::test_math_plain",
    ]

    # Add unstaged change to text_ops.py and an untracked test file
    _write(tmp_path, "src/demo/text_ops.py", "def upper(s): return str(s).upper()\n")
    _write(tmp_path, "tests/test_new.py", "def test_brand_new(): assert True\n")

    changed_wt = get_changed_files(tmp_path, include_working_tree=True)
    assert changed_wt == ["src/demo/text_ops.py", "tests/test_new.py"]

    res_wt = select_affected_tests(tmp_path, include_working_tree=True)
    assert res_wt.selected_items == [
        "tests/test_new.py::test_brand_new",
        "tests/test_text.py::test_upper",
    ]

    # Excluding working tree with diff_ref=HEAD~1 ignores unstaged/untracked files
    res_no_wt = select_affected_tests(tmp_path, diff_ref="HEAD~1", include_working_tree=False)
    assert res_no_wt.changed_files == ["src/demo/math_ops.py"]
    assert res_no_wt.selected_items == ["tests/test_math.py::test_add_one"]


def test_fail_open_sentinels_and_root_conftest_hooks(tmp_path: Path) -> None:
    _init_sample_git_repo(tmp_path)

    # 1. pyproject.toml change triggers fail-open
    res_cfg = select_affected_tests(tmp_path, changed_files=["pyproject.toml"])
    assert res_cfg.fallback_triggered is True
    assert res_cfg.fallback_reason is not None
    assert "pyproject.toml" in res_cfg.fallback_reason
    assert len(res_cfg.selected_items) == res_cfg.total_test_items
    assert res_cfg.skipped_items == []

    # Disabling fail-open returns 0 tests for pyproject.toml
    res_no_fo = select_affected_tests(tmp_path, changed_files=["pyproject.toml"], fail_open=False)
    assert res_no_fo.fallback_triggered is False
    assert res_no_fo.selected_items == []

    # 2. Root tests/conftest.py WITHOUT autouse or hooks does NOT fail open; selects only fixture users
    res_cf_clean = select_affected_tests(tmp_path, changed_files=["tests/conftest.py"])
    assert res_cf_clean.fallback_triggered is False
    assert res_cf_clean.selected_items == ["tests/test_math.py::test_add_one"]

    # 3. Root tests/conftest.py WITH pytest_configure hook DOES fail open
    _write(
        tmp_path,
        "tests/conftest.py",
        """
import pytest
from demo.math_ops import add

def pytest_configure(config):
    pass

@pytest.fixture
def adder():
    return add
""",
    )
    res_cf_hook = select_affected_tests(tmp_path, changed_files=["tests/conftest.py"])
    assert res_cf_hook.fallback_triggered is True
    assert "pytest hooks" in (res_cf_hook.fallback_reason or "")
    assert len(res_cf_hook.selected_items) == res_cf_hook.total_test_items

    # 3b. Root tests/conftest.py WITH autouse=True fixture DOES fail open
    _write(
        tmp_path,
        "tests/conftest.py",
        """
import pytest
from demo.math_ops import add

@pytest.fixture(autouse=True)
def global_setup():
    return True

@pytest.fixture
def adder():
    return add
""",
    )
    res_cf_autouse = select_affected_tests(tmp_path, changed_files=["tests/conftest.py"])
    assert res_cf_autouse.fallback_triggered is True
    assert "autouse fixtures" in (res_cf_autouse.fallback_reason or "")
    assert len(res_cf_autouse.selected_items) == res_cf_autouse.total_test_items

    # 4. Non-Python non-sentinel docs change selects 0 tests
    res_docs = select_affected_tests(tmp_path, changed_files=["README.md"])
    assert res_docs.fallback_triggered is False
    assert res_docs.selected_items == []


def test_git_rename_and_pyproject_astgraph_config(tmp_path: Path) -> None:
    _init_sample_git_repo(tmp_path)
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

    # Extra sentinel from pyproject.toml triggers fail-open
    res_extra = select_affected_tests(tmp_path, changed_files=["migrations/001_init.sql"])
    assert res_extra.fallback_triggered is True
    assert "migrations/001_init.sql" in (res_extra.fallback_reason or "")

    # Git rename includes both old and new paths so importers of old path are caught
    _git(tmp_path, "mv", "src/demo/text_ops.py", "src/demo/string_ops.py")
    _git(tmp_path, "commit", "-m", "rename text_ops")

    changed = get_changed_files(tmp_path, diff_ref="HEAD~1", include_working_tree=False)
    assert "src/demo/text_ops.py" in changed
    assert "src/demo/string_ops.py" in changed

    res_rename = select_affected_tests(tmp_path, diff_ref="HEAD~1", include_working_tree=False)
    assert "tests/test_text.py::test_upper" in res_rename.selected_items


def test_dynamic_import_warning_and_strict_fail_open(tmp_path: Path) -> None:
    _write(
        tmp_path,
        "src/app/plugins.py",
        "import importlib\ndef load(name): return importlib.import_module(name)\n",
    )
    _write(tmp_path, "src/app/other.py", "X = 1\n")
    _write(tmp_path, "tests/test_other.py", "from app.other import X\ndef test_x(): assert X == 1\n")

    # Default: emits warning, does not fail open
    res = select_affected_tests(tmp_path, changed_files=["src/app/other.py"])
    assert not res.fallback_triggered
    assert len(res.warnings) == 1
    assert "importlib.import_module" in res.warnings[0]

    # Strict mode: fails open with reason
    res_strict = select_affected_tests(
        tmp_path,
        changed_files=["src/app/other.py"],
        fail_open_config=FailOpenConfig(enabled=True, fail_open_on_dynamic_imports=True),
    )
    assert res_strict.fallback_triggered is True
    assert "dynamic import" in (res_strict.fallback_reason or "").lower()


def test_deleted_module_selects_importers_and_bad_git_ref_handling(tmp_path: Path) -> None:
    _write(tmp_path, "src/pkg/gone.py", "X = 1\n")
    _write(tmp_path, "tests/test_uses_gone.py", "from pkg.gone import X\ndef test_gone(): assert X == 1\n")
    _write(tmp_path, "tests/test_keep.py", "def test_keep(): assert True\n")

    # Delete src/pkg/gone.py from disk
    (tmp_path / "src/pkg/gone.py").unlink()

    res = select_affected_tests(tmp_path, changed_files=["src/pkg/gone.py"])
    assert res.selected_items == ["tests/test_uses_gone.py::test_gone"]

    # Non-git directory fails open by default, raises GitDiffError when fail_open=False
    res_git_fo = select_affected_tests(tmp_path, diff_ref="HEAD~1", fail_open=True)
    assert res_git_fo.fallback_triggered is True
    with pytest.raises(GitDiffError):
        select_affected_tests(tmp_path, diff_ref="HEAD~1", fail_open=False)
