"""Unit tests for the `IGraphArtifactRepository` abstract repository port."""

from pathlib import Path
from typing import Any, cast

import pytest

from pytest_astgraph.application.repositories.graph_artifact_repository import (
    IGraphArtifactRepository,
)


def test_igraph_artifact_repository_is_abstract_and_raises_not_implemented() -> None:
    """`IGraphArtifactRepository` enforces abstract subclass implementation."""
    with pytest.raises(TypeError):
        IGraphArtifactRepository()  # type: ignore[abstract]

    with pytest.raises(NotImplementedError):
        IGraphArtifactRepository.save_text(cast(Any, None), Path("out.json"), "{}")
