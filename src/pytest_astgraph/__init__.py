"""Stateless AST source and pytest fixture dependency graph."""

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from pytest_astgraph.graph import (
        DependencyGraph,
        Edge,
        EdgeKind,
        NodeKind,
        build_graph,
    )
    from pytest_astgraph.parser import ProjectIndex, parse_project
    from pytest_astgraph.selector import (
        FailOpenConfig,
        GitDiffError,
        SelectionResult,
        get_changed_files,
        select_affected_tests,
    )

__version__ = "0.1.0"

__all__ = [
    "DependencyGraph",
    "Edge",
    "EdgeKind",
    "FailOpenConfig",
    "GitDiffError",
    "NodeKind",
    "ProjectIndex",
    "SelectionResult",
    "__version__",
    "build_graph",
    "get_changed_files",
    "parse_project",
    "select_affected_tests",
]

_GRAPH_EXPORTS = frozenset(
    {"DependencyGraph", "Edge", "EdgeKind", "NodeKind", "build_graph"}
)
_PARSER_EXPORTS = frozenset({"ProjectIndex", "parse_project"})
_SELECTOR_EXPORTS = frozenset(
    {
        "FailOpenConfig",
        "GitDiffError",
        "SelectionResult",
        "get_changed_files",
        "select_affected_tests",
    }
)


def __getattr__(name: str) -> Any:
    """Lazily resolve top-level package exports on first attribute access.

    Args:
        name: Public attribute name requested on `pytest_astgraph`.

    Returns:
        The exported class or function matching `name`.

    Raises:
        AttributeError: If `name` is not a public export of this package.
    """
    if name in _GRAPH_EXPORTS:
        from pytest_astgraph import graph

        return getattr(graph, name)
    if name in _PARSER_EXPORTS:
        from pytest_astgraph import parser

        return getattr(parser, name)
    if name in _SELECTOR_EXPORTS:
        from pytest_astgraph import selector

        return getattr(selector, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
