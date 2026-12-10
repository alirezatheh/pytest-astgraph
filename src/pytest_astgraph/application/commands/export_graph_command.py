"""Command for serializing and optionally persisting a dependency graph."""

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import inject

from pytest_astgraph.application.commands.base import CommandHandler
from pytest_astgraph.application.mediator import Mediator
from pytest_astgraph.application.repositories.graph_artifact_repository import (
    IGraphArtifactRepository,
)
from pytest_astgraph.application.repositories.project_index_repository import (
    IProjectIndexRepository,
)
from pytest_astgraph.domain.dependency_graph_domain_service import build_graph
from pytest_astgraph.domain.module import DEFAULT_EXCLUDE_DIRS

VALID_EXPORT_FORMATS: frozenset[str] = frozenset({"json", "dot"})


@dataclass(frozen=True)
class ExportGraphCommandRequest:
    """Validated request for exporting a repository dependency graph."""

    repo_root: str | Path
    output_format: Literal["json", "dot"] = "json"
    output_path: str | Path | None = None
    exclude_dirs: frozenset[str] = DEFAULT_EXCLUDE_DIRS
    include_type_checking: bool = False

    def __post_init__(self) -> None:
        if not str(self.repo_root).strip():
            raise ValueError("`repo_root` must not be empty.")
        if self.output_format not in VALID_EXPORT_FORMATS:
            raise ValueError(
                "`output_format` must be one of ('dot', 'json'), "
                f"got {self.output_format!r}."
            )
        if self.output_path is not None and not str(self.output_path).strip():
            raise ValueError("`output_path` must not be empty when provided.")


@Mediator.register
class ExportGraphCommand(CommandHandler[ExportGraphCommandRequest, str]):
    """Serialize a repository dependency graph and optionally write it."""

    @inject.autoparams()
    def __init__(
        self,
        project_index_repository: IProjectIndexRepository,
        graph_artifact_repository: IGraphArtifactRepository,
    ) -> None:
        self._project_index_repository = project_index_repository
        self._graph_artifact_repository = graph_artifact_repository

    def handle(self, request: ExportGraphCommandRequest) -> str:
        """Build, serialize, and optionally persist the dependency graph.

        Args:
            request: Validated export parameters.

        Returns:
            Serialized JSON or Graphviz DOT graph text.
        """
        root_path = Path(request.repo_root).resolve()
        index = self._project_index_repository.load_index(
            root_path,
            exclude_dirs=request.exclude_dirs,
        )
        graph = build_graph(
            index,
            include_type_checking=request.include_type_checking,
        )
        rendered = (
            json.dumps(graph.to_dict(), indent=2)
            if request.output_format == "json"
            else graph.to_dot()
        )
        if request.output_path is not None:
            self._graph_artifact_repository.save_text(
                Path(request.output_path),
                rendered,
            )
        return rendered
