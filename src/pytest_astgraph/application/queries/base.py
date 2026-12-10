"""Abstract base classes for synchronous and asynchronous CQRS queries."""

from abc import ABC, abstractmethod
from typing import Generic, TypeVar

IRequest = TypeVar("IRequest")
IResponse = TypeVar("IResponse")


class QueryHandler(ABC, Generic[IRequest, IResponse]):
    """Base class for synchronous query handlers in the Application layer."""

    @abstractmethod
    def handle(self, request: IRequest) -> IResponse:
        """Handle a query request.

        Args:
            request: Query request payload.

        Returns:
            Query result payload.
        """
        raise NotImplementedError


class AsyncQueryHandler(ABC, Generic[IRequest, IResponse]):
    """Base class for asynchronous query handlers in the Application layer."""

    @abstractmethod
    async def handle(self, request: IRequest) -> IResponse:
        """Handle an asynchronous query request.

        Args:
            request: Query request payload.

        Returns:
            Awaited query result payload.
        """
        raise NotImplementedError
