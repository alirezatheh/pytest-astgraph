"""Filesystem repository for persisting serialized dependency graph files."""

from pathlib import Path

from pytest_astgraph.application.repositories.graph_artifact_repository import (
    IGraphArtifactRepository,
)


class FileGraphArtifactRepository(IGraphArtifactRepository):
    """Filesystem implementation of `IGraphArtifactRepository`."""

    def save_text(self, path: str | Path, content: str) -> Path:
        """Implementation of abstract method."""
        target = Path(path).resolve()
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        return target
