"""Query for explaining why a test target is impacted by changed files."""

from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import cast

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
    explain_from_graph,
)
from pytest_astgraph.domain.exceptions import TargetNotFoundError
from pytest_astgraph.domain.module import DEFAULT_EXCLUDE_DIRS
from pytest_astgraph.domain.selection import ImpactExplanation


@dataclass(frozen=True)
class ExplainTestImpactQueryRequest:
    """Validated query request for explaining test impact or upstream paths."""

    repo_root: str | Path
    target: str
    changed_files: Iterable[str] | None = None
    diff_ref: str | None = None
    include_working_tree: bool = True
    include_type_checking: bool = False
    exclude_dirs: frozenset[str] = DEFAULT_EXCLUDE_DIRS
    graph: DependencyGraph | None = None

    def __post_init__(self) -> None:
        if not str(self.repo_root).strip():
            raise ValueError("`repo_root` must not be empty.")
        if not self.target.strip():
            raise ValueError("`target` must not be empty.")


@Mediator.register
class ExplainTestImpactQuery(
    QueryHandler[ExplainTestImpactQueryRequest, ImpactExplanation]
):
    """Explain whether and why a test target is impacted by changed files."""

    def handle(self, request: ExplainTestImpactQueryRequest) -> ImpactExplanation:
        """Compute an `ImpactExplanation` for `request.target`.

        Args:
            request: Validated impact explanation query parameters.

        Returns:
            `ImpactExplanation` detailing shortest paths or upstream graph.

        Raises:
            TargetNotFoundError: If `request.target` is absent from the graph.
            GitDiffError: If `changed_files` is omitted and git diff fails.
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

        if request.changed_files is not None:
            return explain_from_graph(
                graph,
                request.target,
                changed_files=resolve_changed_paths(request.changed_files),
            )

        if request.diff_ref is None:
            return explain_from_graph(graph, request.target)

        if request.target not in graph.node_kinds:
            raise TargetNotFoundError(
                f"Target '{request.target}' was not found in AST dependency graph."
            )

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
        return explain_from_graph(
            graph,
            request.target,
            changed_files=git_response.changed_files,
        )
