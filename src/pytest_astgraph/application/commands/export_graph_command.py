"""Command for serializing and optionally persisting a dependency graph."""

from dataclasses import dataclass
from pathlib import Path
from typing import Literal, cast

from pytest_astgraph.application.commands.base import CommandHandler
from pytest_astgraph.application.mediator import Mediator
from pytest_astgraph.application.queries.scan_project_query import (
    ScanProjectQueryRequest,
    ScanProjectQueryResponse,
)
from pytest_astgraph.domain.dependency_graph_domain_service import build_graph
from pytest_astgraph.domain.graph_serializer import (
    serialize_graph_dot,
    serialize_graph_json,
)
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

    def handle(self, request: ExportGraphCommandRequest) -> str:
        """Build, serialize, and optionally persist the dependency graph.

        Args:
            request: Validated export parameters.

        Returns:
            Serialized JSON or Graphviz DOT graph text.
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
        graph = build_graph(
            scan_response.index,
            include_type_checking=request.include_type_checking,
        )
        rendered = (
            serialize_graph_json(graph)
            if request.output_format == "json"
            else serialize_graph_dot(graph)
        )
        if request.output_path is not None:
            destination = Path(request.output_path)
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_text(rendered, encoding="utf-8")
        return rendered
