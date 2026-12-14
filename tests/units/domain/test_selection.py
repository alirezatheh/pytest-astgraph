"""Unit tests for domain value objects, enums, exceptions, and selection."""

from pytest_astgraph.domain.enums import EdgeKind, NodeKind
from pytest_astgraph.domain.exceptions import GitDiffError, TargetNotFoundError
from pytest_astgraph.domain.module import DynamicImport, DynamicImportRef
from pytest_astgraph.domain.selection import (
    FailOpenConfig,
    ImpactExplanation,
    SelectionResult,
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
                    "fail_open_on_package_data": False,
                    "extra_sentinel_patterns": ["db/*.sql", "", 123],
                }
            }
        }
    )

    assert cfg.enabled is False
    assert cfg.fail_open_on_root_conftest is False
    assert cfg.fail_open_on_dynamic_imports is True
    assert cfg.fail_open_on_package_data is False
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


def test_selection_result_compact_dict_and_pytest_args() -> None:
    """Compact output collapses full files and spells out partial ones."""
    result = SelectionResult(
        repo_root="/repo",
        changed_files=["src/a.py"],
        selected_files=["tests/test_a.py", "tests/test_b.py"],
        selected_items=[
            "tests/test_a.py::test_one",
            "tests/test_a.py::test_two",
            "tests/test_b.py::test_three",
        ],
        skipped_files=["tests/test_c.py"],
        skipped_items=["tests/test_b.py::test_four", "tests/test_c.py::test_five"],
        total_test_files=3,
        total_test_items=5,
        formatted_explanations={"tests/test_a.py::test_one": "src/a.py -> ..."},
        warnings=[f"w{i}" for i in range(7)],
    )

    compact = result.to_compact_dict(include_explanations=True)
    assert compact["pytest_args"] == [
        "tests/test_a.py",
        "tests/test_b.py::test_three",
    ]
    assert compact["action"] == "Run pytest with `pytest_args`."
    assert compact["selected_items"] == 3
    assert compact["skipped_item_pct"] == 40.0
    assert compact["warnings"] == ["w0", "w1", "w2", "w3", "w4"]
    assert compact["warnings_truncated"] == 2
    assert compact["explanations"] == {"tests/test_a.py::test_one": "src/a.py -> ..."}

    result.granularity = "file"
    assert result.pytest_args() == ["tests/test_a.py", "tests/test_b.py"]

    result.fallback_triggered = True
    result.fallback_reason = "Sentinel file changed"
    fallback = result.to_compact_dict()
    assert fallback["run_full_suite"] is True
    assert fallback["pytest_args"] == []
    assert "Sentinel file changed" in fallback["action"]
    assert "explanations" not in fallback

    nothing = SelectionResult(
        repo_root="/repo",
        changed_files=["README.md"],
        selected_files=[],
        selected_items=[],
        skipped_files=["tests/test_a.py"],
        skipped_items=["tests/test_a.py::test_one"],
        total_test_files=1,
        total_test_items=1,
    ).to_compact_dict()
    assert nothing["action"] == "No tests are impacted by the changed files."
    assert nothing["pytest_args"] == []
    assert "warnings_truncated" not in nothing


def test_domain_enums_exceptions_and_aliases() -> None:
    """Domain enums, exceptions, `DynamicImport`, and explanations work."""
    assert NodeKind.TEST_ITEM.value == "test_item"
    assert EdgeKind.IMPORTS.value == "imports"
    assert DynamicImport is DynamicImportRef
    assert issubclass(GitDiffError, RuntimeError)
    assert issubclass(TargetNotFoundError, LookupError)

    exp = ImpactExplanation(
        repo_root="/repo",
        target="tests/test_a.py::test_x",
        changed_files=("src/a.py",),
        impacted=False,
        summary="not impacted",
    )
    assert exp.to_dict()["impacted"] is False
