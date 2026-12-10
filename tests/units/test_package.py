"""Unit tests for the top-level `pytest_astgraph` facade and `__main__`."""

import json
import runpy
from pathlib import Path

import pytest

import pytest_astgraph
from pytest_astgraph.application.mediator import Mediator, ensure_handlers_registered
from pytest_astgraph.application.queries.get_git_changed_files_query import (
    GetGitChangedFilesQuery,
    GetGitChangedFilesQueryRequest,
    GetGitChangedFilesQueryResponse,
)
from pytest_astgraph.application.queries.scan_project_query import (
    ScanProjectQuery,
    ScanProjectQueryRequest,
    ScanProjectQueryResponse,
)
from pytest_astgraph.domain.ast_parser import (
    parse_fail_open_toml,
    parse_python_source,
)
from pytest_astgraph.domain.exceptions import GitDiffError
from pytest_astgraph.domain.graph_serializer import (
    serialize_graph_dot,
    serialize_graph_json,
)


def _write(root: Path, rel: str, content: str) -> Path:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


def test_package_lazy_exports_and_missing_attribute() -> None:
    """Lazy top-level exports resolve public symbols and reject old ones."""
    assert pytest_astgraph.ScanProjectQuery is ScanProjectQuery
    assert pytest_astgraph.ScanProjectQueryRequest is ScanProjectQueryRequest
    assert pytest_astgraph.ScanProjectQueryResponse is ScanProjectQueryResponse
    assert pytest_astgraph.GetGitChangedFilesQuery is GetGitChangedFilesQuery
    assert (
        pytest_astgraph.GetGitChangedFilesQueryRequest is GetGitChangedFilesQueryRequest
    )
    assert (
        pytest_astgraph.GetGitChangedFilesQueryResponse
        is GetGitChangedFilesQueryResponse
    )
    assert pytest_astgraph.Mediator is Mediator
    assert pytest_astgraph.ensure_handlers_registered is ensure_handlers_registered
    assert pytest_astgraph.parse_python_source is parse_python_source
    assert pytest_astgraph.parse_fail_open_toml is parse_fail_open_toml
    assert pytest_astgraph.serialize_graph_json is serialize_graph_json
    assert pytest_astgraph.serialize_graph_dot is serialize_graph_dot
    assert pytest_astgraph.SelectionResult.__name__ == "SelectionResult"
    assert pytest_astgraph.ModuleInfo.__name__ == "ModuleInfo"
    assert pytest_astgraph.TestItemDef.__name__ == "TestItemDef"
    assert callable(pytest_astgraph.parse_project)
    assert callable(pytest_astgraph.scan_project)
    assert callable(pytest_astgraph.get_changed_files)
    assert callable(pytest_astgraph.build_graph)
    assert callable(pytest_astgraph.build_dependency_graph)
    assert callable(pytest_astgraph.select_affected_tests)
    assert callable(pytest_astgraph.explain_test_impact)
    assert callable(pytest_astgraph.export_graph)

    for removed in (
        "nonexistent_symbol_xyz",
        "DIContainer",
        "AstSourceParser",
        "ISourceParser",
        "IProjectIndexRepository",
    ):
        with pytest.raises(AttributeError, match="has no attribute"):
            getattr(pytest_astgraph, removed)


def test_package_facade_dispatches_queries_and_commands(
    tmp_path: Path,
) -> None:
    """Facade functions scan, build graphs, select, explain, and export."""
    _write(tmp_path, "src/demo/__init__.py", "")
    _write(tmp_path, "src/demo/core.py", "VAL = 1\n")
    _write(
        tmp_path,
        "tests/test_core.py",
        "from demo.core import VAL\ndef test_val(): assert VAL == 1\n",
    )

    index_default = pytest_astgraph.parse_project(tmp_path)
    assert "src/demo/core.py" in index_default.modules

    index_scanned = pytest_astgraph.scan_project(tmp_path, exclude_dirs=frozenset())
    assert "src/demo/core.py" in index_scanned.modules

    with pytest.raises(GitDiffError):
        pytest_astgraph.get_changed_files(tmp_path)

    graph = pytest_astgraph.build_dependency_graph(tmp_path)
    assert graph.all_test_items == ("tests/test_core.py::test_val",)

    selection = pytest_astgraph.select_affected_tests(
        tmp_path,
        changed_files=["src/demo/core.py"],
    )
    assert selection.selected_items == ["tests/test_core.py::test_val"]

    explanation = pytest_astgraph.explain_test_impact(
        tmp_path,
        target="tests/test_core.py::test_val",
        changed_files=["src/demo/core.py"],
    )
    assert explanation.impacted is True
    assert "src/demo/core.py" in explanation.summary

    exported = pytest_astgraph.export_graph(tmp_path, output_format="json")
    payload = json.loads(exported)
    assert "tests/test_core.py::test_val" in {n["id"] for n in payload["nodes"]}


def test_python_module_main_entrypoint(monkeypatch: pytest.MonkeyPatch) -> None:
    """Importing and running `pytest_astgraph.__main__` delegates cleanly."""
    import pytest_astgraph.__main__ as main_module

    assert callable(main_module.main)

    main_file = Path(pytest_astgraph.__file__).with_name("__main__.py")
    monkeypatch.setattr("sys.argv", ["pytest_astgraph", "--help"])
    with pytest.raises(SystemExit) as exc_info:
        runpy.run_path(str(main_file), run_name="__main__")
    assert exc_info.value.code == 0
