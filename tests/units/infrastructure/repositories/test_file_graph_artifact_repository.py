"""Unit tests for `FileGraphArtifactRepository`."""

from pathlib import Path

from pytest_astgraph.infrastructure.repositories.file_graph_artifact_repository import (
    FileGraphArtifactRepository,
)


def test_file_graph_artifact_repository_creates_parents_and_writes_utf8(
    tmp_path: Path,
) -> None:
    """`FileGraphArtifactRepository.save_text` creates parent dirs and writes."""
    repo = FileGraphArtifactRepository()
    destination = tmp_path / "nested" / "dir" / "graph.json"

    saved = repo.save_text(destination, '{"ok": true}\n')

    assert saved == destination.resolve()
    assert saved.read_text(encoding="utf-8") == '{"ok": true}\n'
