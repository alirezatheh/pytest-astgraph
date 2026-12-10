"""Stateless AST source and pytest fixture dependency graph."""

from collections.abc import Iterable
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

if TYPE_CHECKING:
    from pytest_astgraph.application.interfaces import IGitDiffReader, ISourceParser
    from pytest_astgraph.domain.graph import DependencyGraph, build_graph
    from pytest_astgraph.domain.models import (
        Edge,
        EdgeKind,
        FailOpenConfig,
        GitDiffError,
        ImpactExplanation,
        NodeKind,
        ProjectIndex,
        SelectionResult,
        TargetNotFoundError,
    )
    from pytest_astgraph.infrastructure.git_diff import (
        GitDiffReader,
        get_changed_files,
    )
    from pytest_astgraph.infrastructure.parser import AstSourceParser, parse_project

__version__ = "0.1.0"

__all__ = [
    "AstSourceParser",
    "DependencyGraph",
    "Edge",
    "EdgeKind",
    "FailOpenConfig",
    "GitDiffError",
    "GitDiffReader",
    "IGitDiffReader",
    "ISourceParser",
    "ImpactExplanation",
    "NodeKind",
    "ProjectIndex",
    "SelectionResult",
    "TargetNotFoundError",
    "__version__",
    "build_dependency_graph",
    "build_graph",
    "explain_test_impact",
    "get_changed_files",
    "parse_project",
    "select_affected_tests",
]

_DOMAIN_MODEL_EXPORTS = frozenset(
    {
        "Edge",
        "EdgeKind",
        "FailOpenConfig",
        "GitDiffError",
        "ImpactExplanation",
        "NodeKind",
        "ProjectIndex",
        "SelectionResult",
        "TargetNotFoundError",
    }
)
_DOMAIN_GRAPH_EXPORTS = frozenset({"DependencyGraph", "build_graph"})
_INTERFACE_EXPORTS = frozenset({"IGitDiffReader", "ISourceParser"})
_PARSER_EXPORTS = frozenset({"AstSourceParser", "parse_project"})
_GIT_DIFF_EXPORTS = frozenset({"GitDiffReader", "get_changed_files"})


def build_dependency_graph(
    repo_root: str | Path,
    *,
    source_parser: "ISourceParser | None" = None,
    include_type_checking: bool = False,
) -> "DependencyGraph":
    """Parse a repository and build its unified AST dependency graph.

    Args:
        repo_root: Path to the Python repository root.
        source_parser: Optional `ISourceParser` implementation; defaults to
            `AstSourceParser()`.
        include_type_checking: Include imports inside `if TYPE_CHECKING:`.

    Returns:
        Populated `DependencyGraph` for `repo_root`.
    """
    from pytest_astgraph.application import selector as app_selector
    from pytest_astgraph.infrastructure.parser import AstSourceParser

    return app_selector.build_dependency_graph(
        repo_root,
        source_parser=source_parser or AstSourceParser(),
        include_type_checking=include_type_checking,
    )


def select_affected_tests(
    repo_root: str | Path,
    *,
    diff_ref: str | None = None,
    changed_files: Iterable[str] | None = None,
    include_working_tree: bool = True,
    granularity: Literal["item", "file"] = "item",
    explain: bool = False,
    fail_open: bool | None = None,
    fail_open_config: "FailOpenConfig | None" = None,
    fail_open_on_dynamic_imports: bool | None = None,
    include_type_checking: bool = False,
    graph: "DependencyGraph | None" = None,
    source_parser: "ISourceParser | None" = None,
    git_diff_reader: "IGitDiffReader | None" = None,
) -> "SelectionResult":
    """Build or reuse the AST graph and select impacted pytest tests.

    Args:
        repo_root: Path to the Python repository root.
        diff_ref: Optional git diff ref or commit range.
        changed_files: Optional explicit changed paths bypassing git.
        include_working_tree: Include staged, unstaged, and untracked files.
        granularity: Selection granularity (`item` or `file`).
        explain: Compute shortest dependency paths for selected targets.
        fail_open: Optional override for fail-open fallback rules.
        fail_open_config: Optional explicit `FailOpenConfig` instance.
        fail_open_on_dynamic_imports: Fail open on unresolved dynamic imports.
        include_type_checking: Include imports inside `if TYPE_CHECKING:`.
        graph: Optional pre-built `DependencyGraph` to reuse.
        source_parser: Optional `ISourceParser` implementation; defaults to
            `AstSourceParser()`.
        git_diff_reader: Optional `IGitDiffReader` implementation; defaults to
            `GitDiffReader()`.

    Returns:
        `SelectionResult` containing selected/skipped tests and diagnostics.
    """
    from pytest_astgraph.application import selector as app_selector
    from pytest_astgraph.infrastructure.git_diff import GitDiffReader
    from pytest_astgraph.infrastructure.parser import AstSourceParser

    return app_selector.select_affected_tests(
        repo_root,
        source_parser=source_parser or AstSourceParser(),
        git_diff_reader=git_diff_reader or GitDiffReader(),
        diff_ref=diff_ref,
        changed_files=changed_files,
        include_working_tree=include_working_tree,
        granularity=granularity,
        explain=explain,
        fail_open=fail_open,
        fail_open_config=fail_open_config,
        fail_open_on_dynamic_imports=fail_open_on_dynamic_imports,
        include_type_checking=include_type_checking,
        graph=graph,
    )


def explain_test_impact(
    repo_root: str | Path,
    target: str,
    *,
    changed_files: Iterable[str] | None = None,
    diff_ref: str | None = None,
    include_working_tree: bool = True,
    include_type_checking: bool = False,
    graph: "DependencyGraph | None" = None,
    source_parser: "ISourceParser | None" = None,
    git_diff_reader: "IGitDiffReader | None" = None,
) -> "ImpactExplanation":
    """Explain why `target` is or is not impacted by a set of changed files.

    Args:
        repo_root: Path to the Python repository root.
        target: Test file path or pytest node ID to explain.
        changed_files: Optional explicit changed paths bypassing git.
        diff_ref: Optional git diff ref or commit range.
        include_working_tree: Include staged, unstaged, and untracked files.
        include_type_checking: Include imports inside `if TYPE_CHECKING:`.
        graph: Optional pre-built `DependencyGraph` to reuse.
        source_parser: Optional `ISourceParser` implementation; defaults to
            `AstSourceParser()`.
        git_diff_reader: Optional `IGitDiffReader` implementation; defaults to
            `GitDiffReader()`.

    Returns:
        `ImpactExplanation` detailing whether and why `target` is impacted.
    """
    from pytest_astgraph.application import selector as app_selector
    from pytest_astgraph.infrastructure.git_diff import GitDiffReader
    from pytest_astgraph.infrastructure.parser import AstSourceParser

    return app_selector.explain_test_impact(
        repo_root,
        target,
        source_parser=source_parser or AstSourceParser(),
        git_diff_reader=git_diff_reader or GitDiffReader(),
        changed_files=changed_files,
        diff_ref=diff_ref,
        include_working_tree=include_working_tree,
        include_type_checking=include_type_checking,
        graph=graph,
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
    if name in _DOMAIN_MODEL_EXPORTS:
        from pytest_astgraph.domain import models

        return getattr(models, name)
    if name in _DOMAIN_GRAPH_EXPORTS:
        from pytest_astgraph.domain import graph

        return getattr(graph, name)
    if name in _INTERFACE_EXPORTS:
        from pytest_astgraph.application import interfaces

        return getattr(interfaces, name)
    if name in _PARSER_EXPORTS:
        from pytest_astgraph.infrastructure import parser

        return getattr(parser, name)
    if name in _GIT_DIFF_EXPORTS:
        from pytest_astgraph.infrastructure import git_diff

        return getattr(git_diff, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
