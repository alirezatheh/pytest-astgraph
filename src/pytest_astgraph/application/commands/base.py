"""Abstract base classes for synchronous and asynchronous CQRS commands."""

from abc import ABC, abstractmethod
from typing import Generic, TypeVar

IRequest = TypeVar("IRequest")
IResponse = TypeVar("IResponse")


class CommandHandler(ABC, Generic[IRequest, IResponse]):
    """Base class for synchronous command handlers in the Application layer."""

    @abstractmethod
    def handle(self, request: IRequest) -> IResponse:
        """Handle a command request.

        Args:
            request: Command request payload.

        Returns:
            Command execution response.
        """
        raise NotImplementedError


class AsyncCommandHandler(ABC, Generic[IRequest, IResponse]):
    """Base class for asynchronous command handlers in the Application layer."""

    @abstractmethod
    async def handle(self, request: IRequest) -> IResponse:
        """Handle an asynchronous command request.

        Args:
            request: Command request payload.

        Returns:
            Awaited command execution response.
        """
        raise NotImplementedError
