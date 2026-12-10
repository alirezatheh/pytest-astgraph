"""Query for building a repository's unified AST dependency graph."""

from dataclasses import dataclass
from pathlib import Path
from typing import cast

from pytest_astgraph.application.mediator import Mediator
from pytest_astgraph.application.queries.base import QueryHandler
from pytest_astgraph.application.queries.scan_project_query import (
    ScanProjectQueryRequest,
    ScanProjectQueryResponse,
)
from pytest_astgraph.domain.dependency_graph_domain_service import (
    DependencyGraph,
    build_graph,
)
from pytest_astgraph.domain.module import DEFAULT_EXCLUDE_DIRS


@dataclass(frozen=True)
class BuildDependencyGraphQueryRequest:
    """Validated query request for building a repository dependency graph."""

    repo_root: str | Path
    exclude_dirs: frozenset[str] = DEFAULT_EXCLUDE_DIRS
    include_type_checking: bool = False

    def __post_init__(self) -> None:
        if not str(self.repo_root).strip():
            raise ValueError("`repo_root` must not be empty.")


@Mediator.register
class BuildDependencyGraphQuery(
    QueryHandler[BuildDependencyGraphQueryRequest, DependencyGraph]
):
    """Scan a project into an index and build its unified `DependencyGraph`."""

    def handle(self, request: BuildDependencyGraphQueryRequest) -> DependencyGraph:
        """Build and return the unified dependency graph for `request`.

        Args:
            request: Validated build query parameters.

        Returns:
            Populated `DependencyGraph` for `request.repo_root`.
        """
        root_path = Path(request.repo_root).resolve()
        scan_response = cast(
            ScanProjectQueryResponse,
            Mediator.send(
                ScanProjectQueryRequest(
                    repo_root=root_path,
                    exclude_dirs=request.exclude_dirs,
                )
            ),
        )
        return build_graph(
            scan_response.index,
            include_type_checking=request.include_type_checking,
        )
