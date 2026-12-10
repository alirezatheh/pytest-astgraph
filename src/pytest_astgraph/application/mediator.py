"""Mediator pattern dispatching CQRS command and query requests to handlers."""

import importlib
import inspect
from typing import Any, TypeVar

__handlers__: dict[Any, type[Any]] = {}

_HANDLER_MODULES: tuple[str, ...] = (
    "pytest_astgraph.application.commands.export_graph_command",
    "pytest_astgraph.application.queries.scan_project_query",
    "pytest_astgraph.application.queries.get_git_changed_files_query",
    "pytest_astgraph.application.queries.build_dependency_graph_query",
    "pytest_astgraph.application.queries.select_affected_tests_query",
    "pytest_astgraph.application.queries.explain_test_impact_query",
)

_handlers_registered = False

HandlerT = TypeVar("HandlerT")


class InvalidHandlerError(Exception):
    """Raised when registering a handler that lacks a valid `handle` method."""

    def __init__(self, handler: Any) -> None:
        super().__init__(
            f"Incorrect handler: '{handler}'. "
            "Handler must be a class with a 'handle(self, request: RequestType)' "
            "method whose request parameter carries a type annotation."
        )


class HandlerNotFoundError(Exception):
    """Raised when no handler is registered for the given request type."""

    def __init__(self, request: Any) -> None:
        super().__init__(f"Handler for request '{request}' is not registered")


class InvalidRequestError(Exception):
    """Raised when `Mediator.send` or `send_async` receives `None`."""

    def __init__(self) -> None:
        super().__init__("Request must be an object of a defined class")


class Mediator:
    """In-process CQRS mediator mapping request classes to handler classes."""

    @staticmethod
    def _resolve_handler(request: Any) -> type[Any]:
        if request is None:
            raise InvalidRequestError()

        handler = __handlers__.get(request.__class__)
        if handler is None:
            raise HandlerNotFoundError(request)
        return handler

    @staticmethod
    def send(request: Any) -> Any:
        """Dispatch `request` to its registered synchronous handler.

        Args:
            request: Command or query request dataclass instance.

        Returns:
            Result returned by the handler's `handle` method.

        Raises:
            InvalidRequestError: If `request` is `None`.
            HandlerNotFoundError: If no handler is registered for `request`.
        """
        handler = Mediator._resolve_handler(request)
        handler_obj = handler()
        return handler_obj.handle(request)

    @staticmethod
    async def send_async(request: Any) -> Any:
        """Dispatch `request` to its registered asynchronous handler.

        Args:
            request: Command or query request dataclass instance.

        Returns:
            Awaited result returned by the handler's async `handle` method.

        Raises:
            InvalidRequestError: If `request` is `None`.
            HandlerNotFoundError: If no handler is registered for `request`.
        """
        handler = Mediator._resolve_handler(request)
        handler_obj = handler()
        return await handler_obj.handle(request)

    @staticmethod
    def register(handler: HandlerT) -> HandlerT:
        """Register a command or query handler class by its request type.

        Args:
            handler: Concrete command or query handler class exposing
                `handle(self, request: SomeRequestType)`.

        Returns:
            The registered `handler` class unchanged.

        Raises:
            InvalidHandlerError: If `handler` lacks a two-parameter `handle`
                method with an annotated request parameter.
        """
        if not isinstance(handler, type):
            raise InvalidHandlerError(handler)

        func = getattr(handler, "handle", None)
        if not inspect.isfunction(func):
            raise InvalidHandlerError(handler)

        signature = inspect.signature(func)
        params = list(signature.parameters.values())
        if len(params) != 2:
            raise InvalidHandlerError(handler)

        request_type = params[1].annotation
        if request_type is inspect.Parameter.empty:
            raise InvalidHandlerError(handler)

        __handlers__.setdefault(request_type, handler)
        return handler

    @staticmethod
    def registered_handlers() -> dict[Any, type[Any]]:
        """Return a shallow copy of the registered request-to-handler map.

        Returns:
            Dictionary mapping request classes to handler classes.
        """
        return dict(__handlers__)


def register_handlers() -> None:
    """Import CQRS command and query modules to register Mediator handlers."""
    global _handlers_registered
    for module_name in _HANDLER_MODULES:
        importlib.import_module(module_name)
    _handlers_registered = True


def ensure_handlers_registered() -> None:
    """Ensure all built-in CQRS command and query handlers are registered."""
    if not _handlers_registered:
        register_handlers()
