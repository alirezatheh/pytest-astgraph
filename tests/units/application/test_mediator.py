"""Unit tests for the CQRS `Mediator` registration and dispatch engine."""

import asyncio
from dataclasses import dataclass

import pytest

import pytest_astgraph.application.mediator as mediator_module
from pytest_astgraph.application.mediator import (
    HandlerNotFoundError,
    InvalidHandlerError,
    InvalidRequestError,
    Mediator,
    ensure_handlers_registered,
    register_handlers,
)


@dataclass(frozen=True)
class _EchoRequest:
    value: str


@dataclass(frozen=True)
class _AsyncEchoRequest:
    value: str


@dataclass(frozen=True)
class _UnregisteredRequest:
    value: str


def test_mediator_register_send_and_send_async(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`Mediator` dispatches sync/async requests and keeps first handler."""
    monkeypatch.setattr(mediator_module, "__handlers__", {})

    @Mediator.register
    class _EchoHandler:
        def handle(self, request: _EchoRequest) -> str:
            return f"echo:{request.value}"

    @Mediator.register
    class _AsyncEchoHandler:
        async def handle(self, request: _AsyncEchoRequest) -> str:
            return f"async:{request.value}"

    assert Mediator.send(_EchoRequest("hi")) == "echo:hi"
    assert asyncio.run(Mediator.send_async(_AsyncEchoRequest("yo"))) == "async:yo"
    assert Mediator.registered_handlers() == {
        _EchoRequest: _EchoHandler,
        _AsyncEchoRequest: _AsyncEchoHandler,
    }


def test_mediator_validation_and_error_cases(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`Mediator` rejects invalid handlers, `None`, and unknown requests."""
    monkeypatch.setattr(mediator_module, "__handlers__", {})

    with pytest.raises(InvalidHandlerError):
        Mediator.register("not-a-class")

    class _NoHandle:
        pass

    with pytest.raises(InvalidHandlerError):
        Mediator.register(_NoHandle)

    class _WrongArity:
        def handle(self) -> None:
            return None

    with pytest.raises(InvalidHandlerError):
        Mediator.register(_WrongArity)

    class _MissingAnnotation:
        def handle(self, request):  # type: ignore  # noqa: ANN001, ANN201
            return request

    with pytest.raises(InvalidHandlerError):
        Mediator.register(_MissingAnnotation)

    with pytest.raises(InvalidRequestError):
        Mediator.send(None)

    with pytest.raises(InvalidRequestError):
        asyncio.run(Mediator.send_async(None))

    with pytest.raises(HandlerNotFoundError):
        Mediator.send(_UnregisteredRequest("x"))

    with pytest.raises(HandlerNotFoundError):
        asyncio.run(Mediator.send_async(_UnregisteredRequest("x")))


def test_register_and_ensure_handlers_registered(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`ensure_handlers_registered` registers all CQRS handlers once."""
    monkeypatch.setattr(mediator_module, "_handlers_registered", False)
    ensure_handlers_registered()
    assert mediator_module._handlers_registered is True

    # Calling a second time is a fast no-op.
    ensure_handlers_registered()
    register_handlers()
    assert len(Mediator.registered_handlers()) >= 4
