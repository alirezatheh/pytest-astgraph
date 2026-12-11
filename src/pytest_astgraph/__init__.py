"""Stateless AST source and pytest fixture dependency graph."""

from collections.abc import Iterable
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, cast

if TYPE_CHECKING:
    from pytest_astgraph.application.commands.export_graph_command import (
        ExportGraphCommandRequest,
    )
    from pytest_astgraph.application.mediator import (
        Mediator,
        ensure_handlers_registered,
    )
    from pytest_astgraph.application.queries.build_dependency_graph_query import (
        BuildDependencyGraphQueryRequest,
    )
    from pytest_astgraph.application.queries.explain_test_impact_query import (
        ExplainTestImpactQueryRequest,
    )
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
    from pytest_astgraph.application.queries.select_affected_tests_query import (
        SelectAffectedTestsQueryRequest,
    )
    from pytest_astgraph.domain.ast_parser import (
        parse_fail_open_toml,
        parse_python_source,
    )
    from pytest_astgraph.domain.dependency_graph_domain_service import (
        DependencyGraph,
        build_graph,
    )
    from pytest_astgraph.domain.enums import EdgeKind, NodeKind
    from pytest_astgraph.domain.exceptions import GitDiffError, TargetNotFoundError
    from pytest_astgraph.domain.graph_serializer import (
        serialize_graph_dot,
        serialize_graph_json,
    )
    from pytest_astgraph.domain.module import (
        Edge,
        FixtureDef,
        ModuleInfo,
        ProjectIndex,
        TestItemDef,
    )
    from pytest_astgraph.domain.selection import (
        FailOpenConfig,
        ImpactExplanation,
        SelectionResult,
    )

__version__ = "0.0.0"

__all__ = [
    "BuildDependencyGraphQueryRequest",
    "DependencyGraph",
    "Edge",
    "EdgeKind",
    "ExplainTestImpactQueryRequest",
    "ExportGraphCommandRequest",
    "FailOpenConfig",
    "FixtureDef",
    "GetGitChangedFilesQuery",
    "GetGitChangedFilesQueryRequest",
    "GetGitChangedFilesQueryResponse",
    "GitDiffError",
    "ImpactExplanation",
    "Mediator",
    "ModuleInfo",
    "NodeKind",
    "ProjectIndex",
    "ScanProjectQuery",
    "ScanProjectQueryRequest",
    "ScanProjectQueryResponse",
    "SelectAffectedTestsQueryRequest",
    "SelectionResult",
    "TargetNotFoundError",
    "TestItemDef",
    "__version__",
    "build_dependency_graph",
    "build_graph",
    "ensure_handlers_registered",
    "explain_test_impact",
    "export_graph",
    "get_changed_files",
    "parse_fail_open_toml",
    "parse_project",
    "parse_python_source",
    "scan_project",
    "select_affected_tests",
    "serialize_graph_dot",
    "serialize_graph_json",
]

_LAZY_EXPORTS: dict[str, tuple[str, str]] = {
    "BuildDependencyGraphQueryRequest": (
        "pytest_astgraph.application.queries.build_dependency_graph_query",
        "BuildDependencyGraphQueryRequest",
    ),
    "DependencyGraph": (
        "pytest_astgraph.domain.dependency_graph_domain_service",
        "DependencyGraph",
    ),
    "Edge": ("pytest_astgraph.domain.module", "Edge"),
    "EdgeKind": ("pytest_astgraph.domain.enums", "EdgeKind"),
    "ExplainTestImpactQueryRequest": (
        "pytest_astgraph.application.queries.explain_test_impact_query",
        "ExplainTestImpactQueryRequest",
    ),
    "ExportGraphCommandRequest": (
        "pytest_astgraph.application.commands.export_graph_command",
        "ExportGraphCommandRequest",
    ),
    "FailOpenConfig": ("pytest_astgraph.domain.selection", "FailOpenConfig"),
    "FixtureDef": ("pytest_astgraph.domain.module", "FixtureDef"),
    "GetGitChangedFilesQuery": (
        "pytest_astgraph.application.queries.get_git_changed_files_query",
        "GetGitChangedFilesQuery",
    ),
    "GetGitChangedFilesQueryRequest": (
        "pytest_astgraph.application.queries.get_git_changed_files_query",
        "GetGitChangedFilesQueryRequest",
    ),
    "GetGitChangedFilesQueryResponse": (
        "pytest_astgraph.application.queries.get_git_changed_files_query",
        "GetGitChangedFilesQueryResponse",
    ),
    "GitDiffError": ("pytest_astgraph.domain.exceptions", "GitDiffError"),
    "ImpactExplanation": (
        "pytest_astgraph.domain.selection",
        "ImpactExplanation",
    ),
    "Mediator": ("pytest_astgraph.application.mediator", "Mediator"),
    "ModuleInfo": ("pytest_astgraph.domain.module", "ModuleInfo"),
    "NodeKind": ("pytest_astgraph.domain.enums", "NodeKind"),
    "ProjectIndex": ("pytest_astgraph.domain.module", "ProjectIndex"),
    "ScanProjectQuery": (
        "pytest_astgraph.application.queries.scan_project_query",
        "ScanProjectQuery",
    ),
    "ScanProjectQueryRequest": (
        "pytest_astgraph.application.queries.scan_project_query",
        "ScanProjectQueryRequest",
    ),
    "ScanProjectQueryResponse": (
        "pytest_astgraph.application.queries.scan_project_query",
        "ScanProjectQueryResponse",
    ),
    "SelectAffectedTestsQueryRequest": (
        "pytest_astgraph.application.queries.select_affected_tests_query",
        "SelectAffectedTestsQueryRequest",
    ),
    "SelectionResult": ("pytest_astgraph.domain.selection", "SelectionResult"),
    "TargetNotFoundError": (
        "pytest_astgraph.domain.exceptions",
        "TargetNotFoundError",
    ),
    "TestItemDef": ("pytest_astgraph.domain.module", "TestItemDef"),
    "build_graph": (
        "pytest_astgraph.domain.dependency_graph_domain_service",
        "build_graph",
    ),
    "ensure_handlers_registered": (
        "pytest_astgraph.application.mediator",
        "ensure_handlers_registered",
    ),
    "parse_fail_open_toml": (
        "pytest_astgraph.domain.ast_parser",
        "parse_fail_open_toml",
    ),
    "parse_python_source": (
        "pytest_astgraph.domain.ast_parser",
        "parse_python_source",
    ),
    "serialize_graph_dot": (
        "pytest_astgraph.domain.graph_serializer",
        "serialize_graph_dot",
    ),
    "serialize_graph_json": (
        "pytest_astgraph.domain.graph_serializer",
        "serialize_graph_json",
    ),
}


def _dispatch(request: Any) -> Any:
    from pytest_astgraph.application.mediator import (
        Mediator,
        ensure_handlers_registered,
    )

    ensure_handlers_registered()
    return Mediator.send(request)


def parse_project(
    root: str | Path,
    *,
    exclude_dirs: "frozenset[str] | None" = None,
) -> "ProjectIndex":
    """Walk and AST-parse all Python files in a repository.

    Args:
        root: Path to the repository root directory.
        exclude_dirs: Optional directory names excluded from traversal.

    Returns:
        A populated `ProjectIndex` for the repository.
    """
    from pytest_astgraph.application.queries.scan_project_query import (
        ScanProjectQueryRequest,
        ScanProjectQueryResponse,
    )
    from pytest_astgraph.domain.module import DEFAULT_EXCLUDE_DIRS

    effective_excludes = DEFAULT_EXCLUDE_DIRS if exclude_dirs is None else exclude_dirs
    response = cast(
        ScanProjectQueryResponse,
        _dispatch(
            ScanProjectQueryRequest(
                repo_root=root,
                exclude_dirs=effective_excludes,
            )
        ),
    )
    return response.index


def scan_project(
    root: str | Path,
    *,
    exclude_dirs: "frozenset[str] | None" = None,
) -> "ProjectIndex":
    """Scan and AST-parse all Python files in a repository via `Mediator`.

    Args:
        root: Path to the repository root directory.
        exclude_dirs: Optional directory names excluded from traversal.

    Returns:
        A populated `ProjectIndex` for the repository.
    """
    return parse_project(root, exclude_dirs=exclude_dirs)


def get_changed_files(
    repo_root: str | Path,
    *,
    diff_ref: str | None = None,
    include_working_tree: bool = True,
) -> list[str]:
    """Collect changed file paths relative to `repo_root` via `Mediator`.

    Args:
        repo_root: Path to the git repository or subdirectory root.
        diff_ref: Optional git diff ref or commit range.
        include_working_tree: Include staged, unstaged, and untracked files.

    Returns:
        Sorted list of POSIX paths relative to `repo_root`.
    """
    from pytest_astgraph.application.queries.get_git_changed_files_query import (
        GetGitChangedFilesQueryRequest,
        GetGitChangedFilesQueryResponse,
    )

    response = cast(
        GetGitChangedFilesQueryResponse,
        _dispatch(
            GetGitChangedFilesQueryRequest(
                repo_root=repo_root,
                diff_ref=diff_ref,
                include_working_tree=include_working_tree,
            )
        ),
    )
    return list(response.changed_files)


def build_dependency_graph(
    repo_root: str | Path,
    *,
    include_type_checking: bool = False,
) -> "DependencyGraph":
    """Parse a repository and build its unified AST dependency graph.

    Args:
        repo_root: Path to the Python repository root.
        include_type_checking: Include imports inside `if TYPE_CHECKING:`.

    Returns:
        Populated `DependencyGraph` for `repo_root`.
    """
    from pytest_astgraph.application.queries.build_dependency_graph_query import (
        BuildDependencyGraphQueryRequest,
    )

    return cast(
        "DependencyGraph",
        _dispatch(
            BuildDependencyGraphQueryRequest(
                repo_root=repo_root,
                include_type_checking=include_type_checking,
            )
        ),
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

    Returns:
        `SelectionResult` containing selected/skipped tests and diagnostics.
    """
    from pytest_astgraph.application.queries.select_affected_tests_query import (
        SelectAffectedTestsQueryRequest,
    )

    return cast(
        "SelectionResult",
        _dispatch(
            SelectAffectedTestsQueryRequest(
                repo_root=repo_root,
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
        ),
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
) -> "ImpactExplanation":
    """Explain why `target` is or is not impacted by a set of changed files.

    Args:
        repo_root: Path to the Python repository root.
        target: Test file path or pytest node ID to explain.
        changed_files: Optional explicit changed paths bypassing git.
        diff_ref: Optional git diff ref or range.
        include_working_tree: Include staged, unstaged, and untracked files.
        include_type_checking: Include imports inside `if TYPE_CHECKING:`.
        graph: Optional pre-built `DependencyGraph` to reuse.

    Returns:
        `ImpactExplanation` detailing whether and why `target` is impacted.
    """
    from pytest_astgraph.application.queries.explain_test_impact_query import (
        ExplainTestImpactQueryRequest,
    )

    return cast(
        "ImpactExplanation",
        _dispatch(
            ExplainTestImpactQueryRequest(
                repo_root=repo_root,
                target=target,
                changed_files=changed_files,
                diff_ref=diff_ref,
                include_working_tree=include_working_tree,
                include_type_checking=include_type_checking,
                graph=graph,
            )
        ),
    )


def export_graph(
    repo_root: str | Path,
    *,
    output_format: Literal["json", "dot"] = "json",
    output_path: str | Path | None = None,
    include_type_checking: bool = False,
) -> str:
    """Serialize a repository dependency graph and optionally save it.

    Args:
        repo_root: Path to the Python repository root.
        output_format: Output format (`json` or `dot`).
        output_path: Optional file path where the serialized graph is written.
        include_type_checking: Include imports inside `if TYPE_CHECKING:`.

    Returns:
        Serialized JSON or Graphviz DOT graph text.
    """
    from pytest_astgraph.application.commands.export_graph_command import (
        ExportGraphCommandRequest,
    )

    return cast(
        str,
        _dispatch(
            ExportGraphCommandRequest(
                repo_root=repo_root,
                output_format=output_format,
                output_path=output_path,
                include_type_checking=include_type_checking,
            )
        ),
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
    import importlib

    spec = _LAZY_EXPORTS.get(name)
    if spec is not None:
        module_name, attr_name = spec
        module = importlib.import_module(module_name)
        return getattr(module, attr_name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
