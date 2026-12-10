"""Unit tests for the top-level `pytest_astgraph` facade and `__main__`."""

import runpy
from pathlib import Path

import pytest

import pytest_astgraph
from pytest_astgraph.infrastructure.git_diff import GitDiffReader, get_changed_files
from pytest_astgraph.infrastructure.parser import AstSourceParser, parse_project


def _write(root: Path, rel: str, content: str) -> Path:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


def test_package_lazy_exports_and_missing_attribute() -> None:
    """Lazy top-level exports resolve symbols and reject unknown names."""
    assert pytest_astgraph.parse_project is parse_project
    assert pytest_astgraph.AstSourceParser is AstSourceParser
    assert pytest_astgraph.GitDiffReader is GitDiffReader
    assert pytest_astgraph.get_changed_files is get_changed_files
    assert pytest_astgraph.SelectionResult.__name__ == "SelectionResult"
    assert pytest_astgraph.ISourceParser.__name__ == "ISourceParser"
    assert callable(pytest_astgraph.build_graph)
    assert callable(pytest_astgraph.build_dependency_graph)
    assert callable(pytest_astgraph.select_affected_tests)
    assert callable(pytest_astgraph.explain_test_impact)

    with pytest.raises(AttributeError, match="has no attribute"):
        getattr(pytest_astgraph, "nonexistent_symbol_xyz")


def test_package_facade_wires_default_adapters(tmp_path: Path) -> None:
    """Facade functions build graphs, select tests, and explain impacts."""
    _write(tmp_path, "src/demo/__init__.py", "")
    _write(tmp_path, "src/demo/core.py", "VAL = 1\n")
    _write(
        tmp_path,
        "tests/test_core.py",
        "from demo.core import VAL\ndef test_val(): assert VAL == 1\n",
    )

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


def test_python_module_main_entrypoint(monkeypatch: pytest.MonkeyPatch) -> None:
    """Importing and running `pytest_astgraph.__main__` delegates cleanly."""
    import pytest_astgraph.__main__ as main_module

    assert callable(main_module.main)

    main_file = Path(pytest_astgraph.__file__).with_name("__main__.py")
    monkeypatch.setattr("sys.argv", ["pytest_astgraph", "--help"])
    with pytest.raises(SystemExit) as exc_info:
        runpy.run_path(str(main_file), run_name="__main__")
    assert exc_info.value.code == 0
