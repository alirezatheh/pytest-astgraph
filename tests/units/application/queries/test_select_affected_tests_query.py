"""Unit tests for `SelectAffectedTestsQuery` and request validation."""

from pathlib import Path
from typing import Any, cast

import pytest

from pytest_astgraph.application.mediator import Mediator
from pytest_astgraph.application.queries.build_dependency_graph_query import (
    BuildDependencyGraphQueryRequest,
)
from pytest_astgraph.application.queries.select_affected_tests_query import (
    SelectAffectedTestsQueryRequest,
)
from pytest_astgraph.di import ensure_configured
from pytest_astgraph.domain.exceptions import GitDiffError
from pytest_astgraph.domain.selection import FailOpenConfig


def _write(root: Path, rel: str, content: str) -> Path:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


def test_select_affected_tests_query_validation() -> None:
    """`SelectAffectedTestsQueryRequest` validates `repo_root` and `granularity`."""
    with pytest.raises(ValueError, match="repo_root"):
        SelectAffectedTestsQueryRequest(repo_root="")

    with pytest.raises(ValueError, match="granularity"):
        SelectAffectedTestsQueryRequest(
            repo_root=".",
            granularity=cast(Any, "module"),
        )


def test_select_affected_tests_query_execution_and_git_error_policy(
    tmp_path: Path,
) -> None:
    """`SelectAffectedTestsQuery` reuses prebuilt graphs and applies fail-open."""
    _write(tmp_path, "src/demo/__init__.py", "")
    _write(tmp_path, "src/demo/core.py", "VAL = 1\n")
    _write(
        tmp_path,
        "tests/test_core.py",
        "from demo.core import VAL\ndef test_val(): assert VAL == 1\n",
    )

    ensure_configured()
    prebuilt = Mediator.send(BuildDependencyGraphQueryRequest(repo_root=tmp_path))

    res_prebuilt = Mediator.send(
        SelectAffectedTestsQueryRequest(
            repo_root=tmp_path,
            changed_files=["src/demo/core.py"],
            graph=prebuilt,
            fail_open_config=FailOpenConfig(enabled=True),
        )
    )
    assert res_prebuilt.selected_items == ["tests/test_core.py::test_val"]

    res_fo = Mediator.send(
        SelectAffectedTestsQueryRequest(
            repo_root=tmp_path,
            diff_ref="HEAD~1",
            fail_open=True,
        )
    )
    assert res_fo.fallback_triggered is True
    assert "not a git repository" in (res_fo.fallback_reason or "")

    with pytest.raises(GitDiffError):
        Mediator.send(
            SelectAffectedTestsQueryRequest(
                repo_root=tmp_path,
                diff_ref="HEAD~1",
                fail_open=False,
            )
        )
