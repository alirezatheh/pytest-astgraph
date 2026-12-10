"""pytest-astgraph: Stateless AST source and pytest fixture dependency graph."""

from __future__ import annotations

from pytest_astgraph.graph import DependencyGraph, Edge, EdgeKind, NodeKind, build_graph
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
