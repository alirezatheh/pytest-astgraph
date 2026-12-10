"""Unit tests for `ExportGraphCommand` and `ExportGraphCommandRequest`."""

import json
from pathlib import Path
from typing import Any, cast

import pytest

from pytest_astgraph.application.commands.export_graph_command import (
    ExportGraphCommandRequest,
)
from pytest_astgraph.application.mediator import Mediator
from pytest_astgraph.di import ensure_configured


def _write(root: Path, rel: str, content: str) -> Path:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


def test_export_graph_command_request_validation() -> None:
    """`ExportGraphCommandRequest` rejects empty root, invalid format, empty path."""
    with pytest.raises(ValueError, match="repo_root"):
        ExportGraphCommandRequest(repo_root="   ")

    with pytest.raises(ValueError, match="output_format"):
        ExportGraphCommandRequest(
            repo_root=".",
            output_format=cast(Any, "xml"),
        )

    with pytest.raises(ValueError, match="output_path"):
        ExportGraphCommandRequest(repo_root=".", output_path="  ")


def test_export_graph_command_renders_json_dot_and_persists_artifact(
    tmp_path: Path,
) -> None:
    """`ExportGraphCommand` renders JSON and DOT and saves when path is given."""
    _write(tmp_path, "src/demo/__init__.py", "")
    _write(tmp_path, "src/demo/core.py", "VAL = 1\n")
    _write(
        tmp_path,
        "tests/test_core.py",
        "from demo.core import VAL\ndef test_val(): assert VAL == 1\n",
    )

    ensure_configured()

    json_text = Mediator.send(
        ExportGraphCommandRequest(repo_root=tmp_path, output_format="json")
    )
    payload = json.loads(json_text)
    node_ids = {node["id"] for node in payload["nodes"]}
    assert "tests/test_core.py::test_val" in node_ids

    artifact_path = tmp_path / "artifacts" / "graph.dot"
    dot_text = Mediator.send(
        ExportGraphCommandRequest(
            repo_root=tmp_path,
            output_format="dot",
            output_path=artifact_path,
        )
    )
    assert "digraph astgraph" in dot_text
    assert artifact_path.read_text(encoding="utf-8") == dot_text
