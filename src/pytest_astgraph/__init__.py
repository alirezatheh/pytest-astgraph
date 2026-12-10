"""Stateless AST source and pytest fixture dependency graph."""

from collections.abc import Iterable
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, cast

if TYPE_CHECKING:
    from pytest_astgraph.application.commands.export_graph_command import (
        ExportGraphCommandRequest,
    )
    from pytest_astgraph.application.interfaces.git_diff_reader import IGitDiffReader
    from pytest_astgraph.application.interfaces.source_parser import ISourceParser
    from pytest_astgraph.application.mediator import Mediator
    from pytest_astgraph.application.queries.build_dependency_graph_query import (
        BuildDependencyGraphQueryRequest,
    )
    from pytest_astgraph.application.queries.explain_test_impact_query import (
        ExplainTestImpactQueryRequest,
    )
    from pytest_astgraph.application.queries.select_affected_tests_query import (
        SelectAffectedTestsQueryRequest,
    )
    from pytest_astgraph.application.repositories.graph_artifact_repository import (
        IGraphArtifactRepository,
    )
    from pytest_astgraph.application.repositories.project_index_repository import (
        IProjectIndexRepository,
    )
    from pytest_astgraph.di import (
        DIContainer,
        ensure_configured,
        override_dependencies,
    )
    from pytest_astgraph.domain.dependency_graph_domain_service import (
        DependencyGraph,
        build_graph,
    )
    from pytest_astgraph.domain.enums import EdgeKind, NodeKind
    from pytest_astgraph.domain.exceptions import GitDiffError, TargetNotFoundError
    from pytest_astgraph.domain.module import Edge, ProjectIndex
    from pytest_astgraph.domain.selection import (
        FailOpenConfig,
        ImpactExplanation,
        SelectionResult,
    )
    from pytest_astgraph.infrastructure.repositories.file_graph_artifact_repository import (  # noqa: E501
        FileGraphArtifactRepository,
    )
    from pytest_astgraph.infrastructure.repositories.filesystem_project_index_repository import (  # noqa: E501
        FilesystemProjectIndexRepository,
    )
    from pytest_astgraph.infrastructure.services.ast_source_parser import (
        AstSourceParser,
    )
    from pytest_astgraph.infrastructure.services.git_diff_reader import (
        GitDiffReader,
        get_changed_files,
    )

__version__ = "0.1.0"

__all__ = [
    "AstSourceParser",
    "BuildDependencyGraphQueryRequest",
    "DIContainer",
    "DependencyGraph",
    "Edge",
    "EdgeKind",
    "ExplainTestImpactQueryRequest",
    "ExportGraphCommandRequest",
    "FailOpenConfig",
    "FileGraphArtifactRepository",
    "FilesystemProjectIndexRepository",
    "GitDiffError",
    "GitDiffReader",
    "IGitDiffReader",
    "IGraphArtifactRepository",
    "IProjectIndexRepository",
    "ISourceParser",
    "ImpactExplanation",
    "Mediator",
    "NodeKind",
    "ProjectIndex",
    "SelectAffectedTestsQueryRequest",
    "SelectionResult",
    "TargetNotFoundError",
    "__version__",
    "build_dependency_graph",
    "build_graph",
    "ensure_configured",
    "explain_test_impact",
    "get_changed_files",
    "override_dependencies",
    "parse_project",
    "select_affected_tests",
]

_LAZY_EXPORTS: dict[str, tuple[str, str]] = {
    "AstSourceParser": (
        "pytest_astgraph.infrastructure.services.ast_source_parser",
        "AstSourceParser",
    ),
    "BuildDependencyGraphQueryRequest": (
        "pytest_astgraph.application.queries.build_dependency_graph_query",
        "BuildDependencyGraphQueryRequest",
    ),
    "DIContainer": ("pytest_astgraph.di", "DIContainer"),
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
    "FileGraphArtifactRepository": (
        "pytest_astgraph.infrastructure.repositories.file_graph_artifact_repository",
        "FileGraphArtifactRepository",
    ),
    "FilesystemProjectIndexRepository": (
        (
            "pytest_astgraph.infrastructure.repositories"
            ".filesystem_project_index_repository"
        ),
        "FilesystemProjectIndexRepository",
    ),
    "GitDiffError": ("pytest_astgraph.domain.exceptions", "GitDiffError"),
    "GitDiffReader": (
        "pytest_astgraph.infrastructure.services.git_diff_reader",
        "GitDiffReader",
    ),
    "IGitDiffReader": (
        "pytest_astgraph.application.interfaces.git_diff_reader",
        "IGitDiffReader",
    ),
    "IGraphArtifactRepository": (
        "pytest_astgraph.application.repositories.graph_artifact_repository",
        "IGraphArtifactRepository",
    ),
    "IProjectIndexRepository": (
        "pytest_astgraph.application.repositories.project_index_repository",
        "IProjectIndexRepository",
    ),
    "ISourceParser": (
        "pytest_astgraph.application.interfaces.source_parser",
        "ISourceParser",
    ),
    "ImpactExplanation": (
        "pytest_astgraph.domain.selection",
        "ImpactExplanation",
    ),
    "Mediator": ("pytest_astgraph.application.mediator", "Mediator"),
    "NodeKind": ("pytest_astgraph.domain.enums", "NodeKind"),
    "ProjectIndex": ("pytest_astgraph.domain.module", "ProjectIndex"),
    "SelectAffectedTestsQueryRequest": (
        "pytest_astgraph.application.queries.select_affected_tests_query",
        "SelectAffectedTestsQueryRequest",
    ),
    "SelectionResult": ("pytest_astgraph.domain.selection", "SelectionResult"),
    "TargetNotFoundError": (
        "pytest_astgraph.domain.exceptions",
        "TargetNotFoundError",
    ),
    "build_graph": (
        "pytest_astgraph.domain.dependency_graph_domain_service",
        "build_graph",
    ),
    "ensure_configured": ("pytest_astgraph.di", "ensure_configured"),
    "get_changed_files": (
        "pytest_astgraph.infrastructure.services.git_diff_reader",
        "get_changed_files",
    ),
    "override_dependencies": ("pytest_astgraph.di", "override_dependencies"),
}


def _dispatch(
    request: Any,
    *,
    index_repository: "IProjectIndexRepository | None" = None,
    source_parser: "ISourceParser | None" = None,
    diff_reader: "IGitDiffReader | None" = None,
) -> Any:
    from pytest_astgraph.application.interfaces.git_diff_reader import IGitDiffReader
    from pytest_astgraph.application.mediator import Mediator
    from pytest_astgraph.application.repositories.project_index_repository import (
        IProjectIndexRepository,
    )
    from pytest_astgraph.di import ensure_configured, override_dependencies

    base = ensure_configured()
    overrides: dict[type[Any], Any] = {}
    if index_repository is not None:
        overrides[IProjectIndexRepository] = index_repository
    elif source_parser is not None:
        from pytest_astgraph.infrastructure.repositories import (
            filesystem_project_index_repository as fs_repo_mod,
        )

        overrides[IProjectIndexRepository] = (
            fs_repo_mod.FilesystemProjectIndexRepository(source_parser=source_parser)
        )
    if diff_reader is not None:
        overrides[IGitDiffReader] = diff_reader

    if overrides:
        with override_dependencies(base.override(overrides)):
            return Mediator.send(request)
    return Mediator.send(request)


def parse_project(
    root: str | Path,
    *,
    exclude_dirs: "frozenset[str] | None" = None,
    index_repository: "IProjectIndexRepository | None" = None,
) -> "ProjectIndex":
    """Walk and AST-parse all Python files in a repository.

    Args:
        root: Path to the repository root directory.
        exclude_dirs: Optional directory names excluded from traversal.
        index_repository: Optional `IProjectIndexRepository` override.

    Returns:
        A populated `ProjectIndex` for the repository.
    """
    import inject

    from pytest_astgraph.application.repositories.project_index_repository import (
        IProjectIndexRepository,
    )
    from pytest_astgraph.di import ensure_configured
    from pytest_astgraph.domain.module import DEFAULT_EXCLUDE_DIRS

    if index_repository is None:
        ensure_configured()
        repo = cast(
            "IProjectIndexRepository",
            inject.instance(IProjectIndexRepository),
        )
    else:
        repo = index_repository
    effective_excludes = DEFAULT_EXCLUDE_DIRS if exclude_dirs is None else exclude_dirs
    return repo.load_index(root, exclude_dirs=effective_excludes)


def build_dependency_graph(
    repo_root: str | Path,
    *,
    index_repository: "IProjectIndexRepository | None" = None,
    source_parser: "ISourceParser | None" = None,
    include_type_checking: bool = False,
) -> "DependencyGraph":
    """Parse a repository and build its unified AST dependency graph.

    Args:
        repo_root: Path to the Python repository root.
        index_repository: Optional `IProjectIndexRepository` override.
        source_parser: Optional `ISourceParser` override.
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
            ),
            index_repository=index_repository,
            source_parser=source_parser,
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
    index_repository: "IProjectIndexRepository | None" = None,
    source_parser: "ISourceParser | None" = None,
    diff_reader: "IGitDiffReader | None" = None,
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
        index_repository: Optional `IProjectIndexRepository` override.
        source_parser: Optional `ISourceParser` override.
        diff_reader: Optional `IGitDiffReader` override.
        git_diff_reader: Backwards-compatible alias for `diff_reader`.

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
            ),
            index_repository=index_repository,
            source_parser=source_parser,
            diff_reader=diff_reader or git_diff_reader,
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
    index_repository: "IProjectIndexRepository | None" = None,
    source_parser: "ISourceParser | None" = None,
    diff_reader: "IGitDiffReader | None" = None,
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
        index_repository: Optional `IProjectIndexRepository` override.
        source_parser: Optional `ISourceParser` override.
        diff_reader: Optional `IGitDiffReader` override.
        git_diff_reader: Backwards-compatible alias for `diff_reader`.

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
            ),
            index_repository=index_repository,
            source_parser=source_parser,
            diff_reader=diff_reader or git_diff_reader,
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
