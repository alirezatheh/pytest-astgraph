"""Unit tests for the `ISourceParser` abstract port contract."""

from pathlib import Path
from typing import Any, cast

import pytest

from pytest_astgraph.application.interfaces.source_parser import ISourceParser


def test_isource_parser_is_abstract_and_raises_not_implemented() -> None:
    """`ISourceParser` cannot be instantiated directly and enforces overrides."""
    with pytest.raises(TypeError):
        ISourceParser()  # type: ignore[abstract]

    with pytest.raises(NotImplementedError):
        ISourceParser.load_pyproject(cast(Any, None), Path("."))

    with pytest.raises(NotImplementedError):
        ISourceParser.get_test_file_patterns(cast(Any, None), {})

    with pytest.raises(NotImplementedError):
        ISourceParser.parse_module(
            cast(Any, None),
            Path("mod.py"),
            "mod.py",
            ("mod",),
            ("test_*.py",),
        )
