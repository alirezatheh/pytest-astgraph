"""Unit tests for the `IProjectIndexRepository` abstract repository port."""

from pathlib import Path
from typing import Any, cast

import pytest

from pytest_astgraph.application.repositories.project_index_repository import (
    IProjectIndexRepository,
)


def test_iproject_index_repository_is_abstract_and_raises_not_implemented() -> None:
    """`IProjectIndexRepository` enforces abstract subclass implementation."""
    with pytest.raises(TypeError):
        IProjectIndexRepository()  # type: ignore[abstract]

    with pytest.raises(NotImplementedError):
        IProjectIndexRepository.load_index(cast(Any, None), Path("."))
