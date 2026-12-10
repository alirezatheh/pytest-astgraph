"""Unit tests for application-layer selection, fail-open, and explanations."""

from pathlib import Path

import pytest

from pytest_astgraph.application.selector import (
    _normalize_changed_paths,
    build_dependency_graph,
    explain_test_impact,
    select_affected_tests,
)
from pytest_astgraph.domain.graph import build_graph
from pytest_astgraph.domain.models import (
    FailOpenConfig,
    GitDiffError,
    SelectionResult,
    TargetNotFoundError,
)
from pytest_astgraph.infrastructure.git_diff import GitDiffReader
from pytest_astgraph.infrastructure.parser import AstSourceParser, parse_project


def _write(root: Path, rel: str, content: str) -> Path:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


def _make_sample_project(root: Path) -> None:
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


def test_fail_open_config_from_pyproject_variants() -> None:
    """`FailOpenConfig.from_pyproject` parses options and overrides."""
    cfg = FailOpenConfig.from_pyproject(
        {
            "tool": {
                "astgraph": {
                    "fail_open": False,
                    "fail_open_on_root_conftest": False,
                    "fail_open_on_dynamic_imports": True,
                    "extra_sentinel_patterns": ["db/*.sql", "", 123],
                }
            }
        }
    )

    assert cfg.enabled is False
    assert cfg.fail_open_on_root_conftest is False
    assert cfg.fail_open_on_dynamic_imports is True
    assert "db/*.sql" in cfg.sentinel_patterns

    override = FailOpenConfig.from_pyproject(
        {"tool": "not-a-dict"},
        enabled=True,
        fail_open_on_dynamic_imports=True,
    )
    assert override.enabled is True
    assert override.fail_open_on_dynamic_imports is True

    custom_sentinels = FailOpenConfig.from_pyproject(
        {
            "tool": {
                "astgraph": {
                    "sentinel_patterns": ["custom.ini"],
                }
            }
        }
    )
    assert custom_sentinels.sentinel_patterns == ("custom.ini",)

    bad_astgraph = FailOpenConfig.from_pyproject({"tool": {"astgraph": "bad"}})
    assert bad_astgraph.enabled is True


def test_selection_result_ratios_and_serialization() -> None:
    """`SelectionResult` computes zero-safe ratios and serializes to dict."""
    empty = SelectionResult(
        repo_root="/repo",
        changed_files=[],
        selected_files=[],
        selected_items=[],
        skipped_files=[],
        skipped_items=[],
        total_test_files=0,
        total_test_items=0,
        granularity="item",
    )

    assert empty.skipped_file_ratio == 0.0
    assert empty.skipped_item_ratio == 0.0
    data = empty.to_dict(include_explanations=False)
    assert "explanations" not in data

    non_empty = SelectionResult(
        repo_root="/repo",
        changed_files=["a.py"],
        selected_files=["tests/test_a.py"],
        selected_items=["tests/test_a.py::test_one"],
        skipped_files=["tests/test_b.py"],
        skipped_items=["tests/test_b.py::test_two"],
        total_test_files=2,
        total_test_items=2,
        granularity="item",
    )
    assert non_empty.skipped_file_ratio == 0.5
    assert non_empty.skipped_item_ratio == 0.5


def test_normalize_changed_paths_handles_edge_cases(tmp_path: Path) -> None:
    """Path normalization handles blank, relative, absolute, and outside."""
    inside = tmp_path / "src" / "a.py"
    outside = tmp_path.parent / "outside_file.py"
    normalized = _normalize_changed_paths(
        tmp_path.resolve(),
        ["", "  ", "./src/a.py", str(inside), str(outside), "src/b.py"],
    )
    assert normalized == ["src/a.py", "src/b.py"]


def test_fail_open_sentinels_root_conftest_and_reused_graph(
    tmp_path: Path,
) -> None:
    """Sentinels, root conftest states, and pre-built graph reuse work."""
    _make_sample_project(tmp_path)
    parser = AstSourceParser()
    diff_reader = GitDiffReader()

    res_cfg = select_affected_tests(
        tmp_path,
        source_parser=parser,
        git_diff_reader=diff_reader,
        changed_files=["pyproject.toml"],
    )
    assert res_cfg.fallback_triggered is True
    assert "pyproject.toml" in (res_cfg.fallback_reason or "")
    assert len(res_cfg.selected_items) == res_cfg.total_test_items

    res_no_fo = select_affected_tests(
        tmp_path,
        source_parser=parser,
        git_diff_reader=diff_reader,
        changed_files=["pyproject.toml"],
        fail_open=False,
    )
    assert res_no_fo.fallback_triggered is False
    assert res_no_fo.selected_items == []

    # Clean root conftest without hooks/autouse stays narrow.
    res_cf_clean = select_affected_tests(
        tmp_path,
        source_parser=parser,
        git_diff_reader=diff_reader,
        changed_files=["tests/conftest.py"],
    )
    assert res_cf_clean.fallback_triggered is False
    assert res_cf_clean.selected_items == ["tests/test_math.py::test_add_one"]

    # Root conftest with hooks only (no autouse fixtures) fails open cleanly.
    _write(
        tmp_path,
        "tests/conftest.py",
        "def pytest_configure(config):\n    pass\n",
    )
    res_hook_only = select_affected_tests(
        tmp_path,
        source_parser=parser,
        git_diff_reader=diff_reader,
        changed_files=["tests/conftest.py"],
    )
    assert res_hook_only.fallback_triggered is True
    assert "pytest hooks" in (res_hook_only.fallback_reason or "")
    assert "autouse fixtures" not in (res_hook_only.fallback_reason or "")

    # Disabling fail_open_on_root_conftest allows narrow root conftest diffs.
    res_no_root_fo = select_affected_tests(
        tmp_path,
        source_parser=parser,
        git_diff_reader=diff_reader,
        changed_files=["tests/conftest.py"],
        fail_open_config=FailOpenConfig(
            enabled=True,
            fail_open_on_root_conftest=False,
        ),
    )
    assert res_no_root_fo.fallback_triggered is False

    # Root conftest with hooks AND autouse fails open with combined reason.
    _write(
        tmp_path,
        "tests/conftest.py",
        """
import pytest

def pytest_configure(config):
    pass

@pytest.fixture(autouse=True)
def global_setup():
    return True
""",
    )
    res_both = select_affected_tests(
        tmp_path,
        source_parser=parser,
        git_diff_reader=diff_reader,
        changed_files=["tests/conftest.py"],
    )
    assert res_both.fallback_triggered is True
    assert "autouse fixtures" in (res_both.fallback_reason or "")
    assert "pytest hooks" in (res_both.fallback_reason or "")

    # Root conftest with syntax error fails open.
    _write(tmp_path, "tests/conftest.py", "def bad(:\n    pass\n")
    res_err = select_affected_tests(
        tmp_path,
        source_parser=parser,
        git_diff_reader=diff_reader,
        changed_files=["tests/conftest.py"],
    )
    assert res_err.fallback_triggered is True
    assert "parse error" in (res_err.fallback_reason or "")

    # Deleted root conftest fails open.
    (tmp_path / "tests/conftest.py").unlink()
    res_del = select_affected_tests(
        tmp_path,
        source_parser=parser,
        git_diff_reader=diff_reader,
        changed_files=["tests/conftest.py"],
    )
    assert res_del.fallback_triggered is True
    assert "deleted or unreadable" in (res_del.fallback_reason or "")

    # Top-level conftest.py at repo root is also recognized as root conftest.
    _write(
        tmp_path,
        "conftest.py",
        "@pytest.fixture(autouse=True)\ndef root_auto(): return True\n",
    )
    prebuilt = build_graph(parse_project(tmp_path))
    res_top = select_affected_tests(
        tmp_path,
        source_parser=parser,
        git_diff_reader=diff_reader,
        changed_files=["conftest.py"],
        graph=prebuilt,
    )
    assert res_top.fallback_triggered is True

    # Non-Python non-sentinel docs change selects 0 tests.
    res_docs = select_affected_tests(
        tmp_path,
        source_parser=parser,
        git_diff_reader=diff_reader,
        changed_files=["README.md"],
    )
    assert res_docs.fallback_triggered is False
    assert res_docs.selected_items == []


def test_dynamic_import_warning_and_strict_fail_open(tmp_path: Path) -> None:
    """Unresolved dynamic imports warn by default and fail open when strict."""
    _write(
        tmp_path,
        "src/app/plugins.py",
        "import importlib\ndef load(name): return importlib.import_module(name)\n",
    )
    _write(tmp_path, "src/app/other.py", "X = 1\n")
    _write(
        tmp_path,
        "tests/test_other.py",
        "from app.other import X\ndef test_x(): assert X == 1\n",
    )
    parser = AstSourceParser()
    diff_reader = GitDiffReader()

    res = select_affected_tests(
        tmp_path,
        source_parser=parser,
        git_diff_reader=diff_reader,
        changed_files=["src/app/other.py"],
    )
    assert not res.fallback_triggered
    assert len(res.warnings) == 1
    assert "importlib.import_module" in res.warnings[0]

    res_strict = select_affected_tests(
        tmp_path,
        source_parser=parser,
        git_diff_reader=diff_reader,
        changed_files=["src/app/other.py"],
        fail_open_config=FailOpenConfig(
            enabled=True,
            fail_open_on_dynamic_imports=True,
        ),
    )
    assert res_strict.fallback_triggered is True
    assert "dynamic import" in (res_strict.fallback_reason or "").lower()


def test_deleted_modules_conftest_and_explanations(tmp_path: Path) -> None:
    """Deleted modules, deleted subdir conftest, and file explanations work."""
    _write(tmp_path, "src/pkg/__init__.py", "from . import alive\n")
    _write(tmp_path, "src/pkg/gone.py", "X = 1\n")
    _write(tmp_path, "src/pkg/sub/__init__.py", "Y = 2\n")
    _write(tmp_path, "src/pkg/alive.py", "Z = 3\n")
    _write(
        tmp_path,
        "tests/sub/test_uses_gone.py",
        """
from pkg.gone import X
from pkg import sub

def test_gone():
    assert X == 1

def test_sub():
    assert sub.Y == 2
""",
    )
    _write(tmp_path, "tests/test_empty.py", "from pkg.gone import X\n")
    _write(tmp_path, "tests/test_keep.py", "def test_keep(): assert True\n")

    (tmp_path / "src/pkg/gone.py").unlink()
    (tmp_path / "src/pkg/sub/__init__.py").unlink()
    parser = AstSourceParser()
    diff_reader = GitDiffReader()

    res = select_affected_tests(
        tmp_path,
        source_parser=parser,
        git_diff_reader=diff_reader,
        changed_files=[
            "src/pkg/gone.py",
            "src/pkg/sub/__init__.py",
            "notes/deleted.txt",
            "bad-dir/not_ident.py",
        ],
        explain=True,
    )
    assert "tests/sub/test_uses_gone.py::test_gone" in res.selected_items
    assert "tests/sub/test_uses_gone.py::test_sub" in res.selected_items
    assert "tests/test_empty.py" in res.formatted_explanations

    # Deleted non-root conftest selects all tests in its directory subtree.
    res_sub_cf = select_affected_tests(
        tmp_path,
        source_parser=parser,
        git_diff_reader=diff_reader,
        changed_files=["tests/sub/conftest.py"],
        fail_open=False,
    )
    assert res_sub_cf.selected_files == ["tests/sub/test_uses_gone.py"]

    # File-granularity explanation skips unaffected items to find the hit.
    _write(
        tmp_path,
        "tests/test_alive.py",
        """
from pkg.alive import Z

def test_unrelated_first():
    assert True

def test_z():
    assert Z == 3
""",
    )
    res_file_exp = select_affected_tests(
        tmp_path,
        source_parser=parser,
        git_diff_reader=diff_reader,
        changed_files=["src/pkg/alive.py"],
        granularity="file",
        explain=True,
    )
    assert "tests/test_alive.py" in res_file_exp.formatted_explanations
    assert (
        "src/pkg/alive.py" in res_file_exp.formatted_explanations["tests/test_alive.py"]
    )

    # Direct test-item seed in file granularity yields direct file explanation.
    res_item_seed = select_affected_tests(
        tmp_path,
        source_parser=parser,
        git_diff_reader=diff_reader,
        changed_files=["tests/test_alive.py::test_z"],
        granularity="file",
        explain=True,
    )
    assert (
        "directly modified"
        in res_item_seed.formatted_explanations["tests/test_alive.py"]
    )

    # Directly modified test file produces direct explanation.
    res_direct = select_affected_tests(
        tmp_path,
        source_parser=parser,
        git_diff_reader=diff_reader,
        changed_files=["tests/test_keep.py"],
        granularity="file",
        explain=True,
    )
    assert (
        "directly modified" in res_direct.formatted_explanations["tests/test_keep.py"]
    )


def test_explain_test_impact_use_case_and_errors(tmp_path: Path) -> None:
    """`explain_test_impact` handles impacted, unimpacted, upstream, missing."""
    _make_sample_project(tmp_path)
    parser = AstSourceParser()
    diff_reader = GitDiffReader()
    graph = build_dependency_graph(tmp_path, source_parser=parser)

    impacted = explain_test_impact(
        tmp_path,
        target="tests/test_math.py::test_add_one",
        source_parser=parser,
        git_diff_reader=diff_reader,
        changed_files=["src/demo/math_ops.py"],
        graph=graph,
    )
    assert impacted.impacted is True
    assert impacted.to_dict()["impacted"] is True

    not_impacted = explain_test_impact(
        tmp_path,
        target="tests/test_math.py::test_add_one",
        source_parser=parser,
        git_diff_reader=diff_reader,
        changed_files=["src/demo/text_ops.py"],
    )
    assert not_impacted.impacted is False

    upstream = explain_test_impact(
        tmp_path,
        target="tests/test_math.py::test_add_one",
        source_parser=parser,
        git_diff_reader=diff_reader,
    )
    assert "src/demo/math_ops.py" in upstream.upstream
    assert "upstream" in upstream.to_dict()

    with pytest.raises(TargetNotFoundError):
        explain_test_impact(
            tmp_path,
            target="tests/missing.py",
            source_parser=parser,
            git_diff_reader=diff_reader,
            changed_files=["src/demo/math_ops.py"],
        )


def test_non_git_error_handling_in_selector(tmp_path: Path) -> None:
    """Non-git dirs fail open when enabled or raise `GitDiffError`."""
    _write(tmp_path, "tests/test_one.py", "def test_one(): assert True\n")
    parser = AstSourceParser()
    diff_reader = GitDiffReader()

    res_fo = select_affected_tests(
        tmp_path,
        source_parser=parser,
        git_diff_reader=diff_reader,
        diff_ref="HEAD~1",
        fail_open=True,
    )
    assert res_fo.fallback_triggered is True
    assert "not a git repository" in (res_fo.fallback_reason or "")

    with pytest.raises(GitDiffError):
        select_affected_tests(
            tmp_path,
            source_parser=parser,
            git_diff_reader=diff_reader,
            diff_ref="HEAD~1",
            fail_open=False,
        )
