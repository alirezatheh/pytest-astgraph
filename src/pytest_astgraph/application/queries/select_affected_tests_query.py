"""Query for selecting pytest tests impacted by changed repository files."""

from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, cast

from pytest_astgraph.application.mediator import Mediator
from pytest_astgraph.application.queries.base import QueryHandler
from pytest_astgraph.application.queries.get_git_changed_files_query import (
    GetGitChangedFilesQueryRequest,
    GetGitChangedFilesQueryResponse,
)
from pytest_astgraph.application.queries.scan_project_query import (
    ScanProjectQueryRequest,
    ScanProjectQueryResponse,
    resolve_changed_paths,
)
from pytest_astgraph.domain.dependency_graph_domain_service import (
    DependencyGraph,
    build_graph,
    select_from_graph,
)
from pytest_astgraph.domain.exceptions import GitDiffError
from pytest_astgraph.domain.module import DEFAULT_EXCLUDE_DIRS
from pytest_astgraph.domain.selection import FailOpenConfig, SelectionResult


@dataclass(frozen=True)
class SelectAffectedTestsQueryRequest:
    """Validated query request for impact-based pytest test selection."""

    repo_root: str | Path
    diff_ref: str | None = None
    changed_files: Iterable[str] | None = None
    include_working_tree: bool = True
    granularity: Literal["item", "file"] = "item"
    explain: bool = False
    fail_open: bool | None = None
    fail_open_config: FailOpenConfig | None = None
    fail_open_on_dynamic_imports: bool | None = None
    include_type_checking: bool = False
    exclude_dirs: frozenset[str] = DEFAULT_EXCLUDE_DIRS
    graph: DependencyGraph | None = None

    def __post_init__(self) -> None:
        if not str(self.repo_root).strip():
            raise ValueError("`repo_root` must not be empty.")
        if self.granularity not in ("item", "file"):
            raise ValueError(
                f"`granularity` must be 'item' or 'file', got {self.granularity!r}."
            )


@Mediator.register
class SelectAffectedTestsQuery(
    QueryHandler[SelectAffectedTestsQueryRequest, SelectionResult]
):
    """Orchestrate project scanning, git diff lookup, and test selection."""

    def handle(self, request: SelectAffectedTestsQueryRequest) -> SelectionResult:
        """Select impacted pytest tests for `request`.

        Args:
            request: Validated selection query parameters.

        Returns:
            `SelectionResult` with selected/skipped tests and diagnostics.

        Raises:
            GitDiffError: If reading git diff fails and fail-open is disabled.
        """
        root_path = Path(request.repo_root).resolve()

        if request.graph is None:
            scan_response = cast(
                ScanProjectQueryResponse,
                Mediator.send(
                    ScanProjectQueryRequest(
                        repo_root=root_path,
                        exclude_dirs=request.exclude_dirs,
                    )
                ),
            )
            graph = build_graph(
                scan_response.index,
                include_type_checking=request.include_type_checking,
            )
        else:
            graph = request.graph

        effective_config = (
            request.fail_open_config
            if request.fail_open_config is not None
            else FailOpenConfig.from_pyproject(
                graph.index.pyproject_config,
                enabled=request.fail_open,
                fail_open_on_dynamic_imports=request.fail_open_on_dynamic_imports,
            )
        )

        git_error: str | None = None
        if request.changed_files is not None:
            changed_paths: Iterable[str] = resolve_changed_paths(request.changed_files)
        else:
            try:
                git_response = cast(
                    GetGitChangedFilesQueryResponse,
                    Mediator.send(
                        GetGitChangedFilesQueryRequest(
                            repo_root=root_path,
                            diff_ref=request.diff_ref,
                            include_working_tree=request.include_working_tree,
                        )
                    ),
                )
                changed_paths = git_response.changed_files
            except GitDiffError as exc:
                if effective_config.enabled:
                    git_error = str(exc)
                    changed_paths = ()
                else:
                    raise

        return select_from_graph(
            graph,
            changed_paths,
            granularity=request.granularity,
            explain=request.explain,
            fail_open_config=effective_config,
            forced_fallback_reason=git_error,
        )
