"""Query for building a repository's unified AST dependency graph."""

from dataclasses import dataclass
from pathlib import Path

import inject

from pytest_astgraph.application.mediator import Mediator
from pytest_astgraph.application.queries.base import QueryHandler
from pytest_astgraph.application.repositories.project_index_repository import (
    IProjectIndexRepository,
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
    """Load a project index and construct its unified `DependencyGraph`."""

    @inject.autoparams()
    def __init__(
        self,
        project_index_repository: IProjectIndexRepository,
    ) -> None:
        self._project_index_repository = project_index_repository

    def handle(self, request: BuildDependencyGraphQueryRequest) -> DependencyGraph:
        """Build and return the unified dependency graph for `request`.

        Args:
            request: Validated build query parameters.

        Returns:
            Populated `DependencyGraph` for `request.repo_root`.
        """
        root_path = Path(request.repo_root).resolve()
        index = self._project_index_repository.load_index(
            root_path,
            exclude_dirs=request.exclude_dirs,
        )
        return build_graph(
            index,
            include_type_checking=request.include_type_checking,
        )
