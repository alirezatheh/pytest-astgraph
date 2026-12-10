"""Unit tests for `ExplainTestImpactQuery` and request validation."""

from pathlib import Path

import pytest

from pytest_astgraph.application.mediator import Mediator
from pytest_astgraph.application.queries.build_dependency_graph_query import (
    BuildDependencyGraphQueryRequest,
)
from pytest_astgraph.application.queries.explain_test_impact_query import (
    ExplainTestImpactQueryRequest,
)
from pytest_astgraph.di import ensure_configured
from pytest_astgraph.domain.exceptions import GitDiffError, TargetNotFoundError


def _write(root: Path, rel: str, content: str) -> Path:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


def test_explain_test_impact_query_validation() -> None:
    """`ExplainTestImpactQueryRequest` rejects empty `repo_root` or `target`."""
    with pytest.raises(ValueError, match="repo_root"):
        ExplainTestImpactQueryRequest(repo_root=" ", target="tests/test_a.py")

    with pytest.raises(ValueError, match="target"):
        ExplainTestImpactQueryRequest(repo_root=".", target="   ")


def test_explain_test_impact_query_modes_and_errors(tmp_path: Path) -> None:
    """`ExplainTestImpactQuery` handles impacted, upstream, missing, and git errors."""
    _write(tmp_path, "src/demo/__init__.py", "")
    _write(tmp_path, "src/demo/math_ops.py", "def add(a, b): return a + b\n")
    _write(tmp_path, "src/demo/text_ops.py", "def upper(s): return s.upper()\n")
    _write(
        tmp_path,
        "tests/test_math.py",
        "from demo.math_ops import add\ndef test_add(): assert add(1, 2) == 3\n",
    )

    ensure_configured()
    graph = Mediator.send(BuildDependencyGraphQueryRequest(repo_root=tmp_path))

    impacted = Mediator.send(
        ExplainTestImpactQueryRequest(
            repo_root=tmp_path,
            target="tests/test_math.py::test_add",
            changed_files=["src/demo/math_ops.py"],
            graph=graph,
        )
    )
    assert impacted.impacted is True
    assert impacted.to_dict()["impacted"] is True

    not_impacted = Mediator.send(
        ExplainTestImpactQueryRequest(
            repo_root=tmp_path,
            target="tests/test_math.py::test_add",
            changed_files=["src/demo/text_ops.py"],
        )
    )
    assert not_impacted.impacted is False

    upstream = Mediator.send(
        ExplainTestImpactQueryRequest(
            repo_root=tmp_path,
            target="tests/test_math.py::test_add",
        )
    )
    assert upstream.upstream is not None
    assert "src/demo/math_ops.py" in upstream.upstream
    assert "upstream" in upstream.to_dict()

    with pytest.raises(TargetNotFoundError):
        Mediator.send(
            ExplainTestImpactQueryRequest(
                repo_root=tmp_path,
                target="tests/missing.py",
                changed_files=["src/demo/math_ops.py"],
            )
        )

    with pytest.raises(TargetNotFoundError):
        Mediator.send(
            ExplainTestImpactQueryRequest(
                repo_root=tmp_path,
                target="tests/missing.py",
                diff_ref="HEAD~1",
            )
        )

    with pytest.raises(GitDiffError):
        Mediator.send(
            ExplainTestImpactQueryRequest(
                repo_root=tmp_path,
                target="tests/test_math.py::test_add",
                diff_ref="HEAD~1",
            )
        )
