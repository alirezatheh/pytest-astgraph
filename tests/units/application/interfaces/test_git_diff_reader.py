"""Unit tests for the `IGitDiffReader` abstract port contract."""

from pathlib import Path
from typing import Any, cast

import pytest

from pytest_astgraph.application.interfaces.git_diff_reader import IGitDiffReader


def test_igit_diff_reader_is_abstract_and_raises_not_implemented() -> None:
    """`IGitDiffReader` cannot be instantiated directly and enforces override."""
    with pytest.raises(TypeError):
        IGitDiffReader()  # type: ignore[abstract]

    with pytest.raises(NotImplementedError):
        IGitDiffReader.get_changed_files(cast(Any, None), Path("."))
