"""Unit tests for synchronous and asynchronous CQRS command base classes."""

import asyncio
from typing import Any, cast

import pytest

from pytest_astgraph.application.commands.base import (
    AsyncCommandHandler,
    CommandHandler,
)


def test_command_handler_bases_are_abstract_and_raise_not_implemented() -> None:
    """Both `CommandHandler` and `AsyncCommandHandler` require overrides."""
    with pytest.raises(TypeError):
        CommandHandler()  # type: ignore[abstract]

    with pytest.raises(TypeError):
        AsyncCommandHandler()  # type: ignore[abstract]

    with pytest.raises(NotImplementedError):
        CommandHandler.handle(cast(Any, None), object())

    with pytest.raises(NotImplementedError):
        asyncio.run(AsyncCommandHandler.handle(cast(Any, None), object()))
