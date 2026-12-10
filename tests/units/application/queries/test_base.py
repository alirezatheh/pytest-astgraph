"""Unit tests for synchronous and asynchronous CQRS query base classes."""

import asyncio
from typing import Any, cast

import pytest

from pytest_astgraph.application.queries.base import (
    AsyncQueryHandler,
    QueryHandler,
)


def test_query_handler_bases_are_abstract_and_raise_not_implemented() -> None:
    """Both `QueryHandler` and `AsyncQueryHandler` require overrides."""
    with pytest.raises(TypeError):
        QueryHandler()  # type: ignore[abstract]

    with pytest.raises(TypeError):
        AsyncQueryHandler()  # type: ignore[abstract]

    with pytest.raises(NotImplementedError):
        QueryHandler.handle(cast(Any, None), object())

    with pytest.raises(NotImplementedError):
        asyncio.run(AsyncQueryHandler.handle(cast(Any, None), object()))
