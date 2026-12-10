"""Unit tests for `BuildDependencyGraphQuery` and request validation."""

from pathlib import Path

import pytest

from pytest_astgraph.application.mediator import Mediator
from pytest_astgraph.application.queries.build_dependency_graph_query import (
    BuildDependencyGraphQueryRequest,
)
from pytest_astgraph.di import ensure_configured


def _write(root: Path, rel: str, content: str) -> Path:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


def test_build_dependency_graph_query_validation_and_execution(
    tmp_path: Path,
) -> None:
    """`BuildDependencyGraphQuery` validates request and builds graph via DI."""
    with pytest.raises(ValueError, match="repo_root"):
        BuildDependencyGraphQueryRequest(repo_root="  ")

    _write(tmp_path, "src/demo/__init__.py", "")
    _write(tmp_path, "src/demo/core.py", "VAL = 1\n")
    _write(
        tmp_path,
        "tests/test_core.py",
        "from demo.core import VAL\ndef test_val(): assert VAL == 1\n",
    )

    ensure_configured()
    graph = Mediator.send(BuildDependencyGraphQueryRequest(repo_root=tmp_path))
    assert graph.all_test_items == ("tests/test_core.py::test_val",)
