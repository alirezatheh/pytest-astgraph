"""Composition Root wiring `inject` DI bindings and CQRS Mediator handlers."""

import importlib
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import inject

from pytest_astgraph.application.interfaces.git_diff_reader import IGitDiffReader
from pytest_astgraph.application.interfaces.source_parser import ISourceParser
from pytest_astgraph.application.repositories.graph_artifact_repository import (
    IGraphArtifactRepository,
)
from pytest_astgraph.application.repositories.project_index_repository import (
    IProjectIndexRepository,
)
from pytest_astgraph.infrastructure.repositories.file_graph_artifact_repository import (
    FileGraphArtifactRepository,
)
from pytest_astgraph.infrastructure.repositories.filesystem_project_index_repository import (  # noqa: E501
    FilesystemProjectIndexRepository,
)
from pytest_astgraph.infrastructure.services.ast_source_parser import AstSourceParser
from pytest_astgraph.infrastructure.services.git_diff_reader import GitDiffReader

_HANDLER_MODULES: tuple[str, ...] = (
    "pytest_astgraph.application.commands.export_graph_command",
    "pytest_astgraph.application.queries.build_dependency_graph_query",
    "pytest_astgraph.application.queries.select_affected_tests_query",
    "pytest_astgraph.application.queries.explain_test_impact_query",
)


def get_bindings() -> dict[type[Any], Any]:
    """Create the default interface-to-implementation bindings dictionary.

    Returns:
        Mapping from Application layer ports to default Infrastructure
        implementations.
    """
    source_parser = AstSourceParser()
    return {
        ISourceParser: source_parser,
        IGitDiffReader: GitDiffReader(),
        IProjectIndexRepository: FilesystemProjectIndexRepository(
            source_parser=source_parser
        ),
        IGraphArtifactRepository: FileGraphArtifactRepository(),
    }


class DIContainer:
    """Container holding interface-to-implementation bindings for `inject`."""

    def __init__(self, bindings: dict[type[Any], Any] | None = None) -> None:
        self._bindings: dict[type[Any], Any] = (
            dict(bindings) if bindings is not None else get_bindings()
        )

    @property
    def bindings(self) -> dict[type[Any], Any]:
        """Return a shallow copy of the configured bindings."""
        return dict(self._bindings)

    def bind(self, binder: inject.Binder) -> None:
        """Apply all configured bindings to an `inject.Binder`.

        Args:
            binder: Active `inject.Binder` instance.
        """
        for interface, implementation in self._bindings.items():
            binder.bind(interface, implementation)

    def override(self, overrides: dict[type[Any], Any]) -> "DIContainer":
        """Return a new `DIContainer` merging `overrides` over current bindings.

        Args:
            overrides: Interface-to-implementation replacements.

        Returns:
            New `DIContainer` with merged bindings.
        """
        merged = dict(self._bindings)
        merged.update(overrides)
        return DIContainer(merged)


_active_container: DIContainer | None = None


def get_default_container() -> DIContainer:
    """Build a fresh `DIContainer` using the default bindings.

    Returns:
        Default `DIContainer` configured with filesystem and git adapters.
    """
    return DIContainer(get_bindings())


def register_handlers() -> None:
    """Import all CQRS command and query modules to register Mediator handlers."""
    for module_name in _HANDLER_MODULES:
        importlib.import_module(module_name)


def ensure_configured(container: DIContainer | None = None) -> DIContainer:
    """Ensure CQRS handlers are registered and `inject` has active bindings.

    Args:
        container: Optional explicit `DIContainer` to install immediately.

    Returns:
        The active `DIContainer`.
    """
    global _active_container
    register_handlers()
    if container is not None:
        inject.configure(container.bind, clear=True)
        _active_container = container
        return container

    if not inject.is_configured() or _active_container is None:
        default_container = get_default_container()
        inject.configure(default_container.bind, clear=True)
        _active_container = default_container
    return _active_container


@contextmanager
def override_dependencies(container: DIContainer) -> Iterator[DIContainer]:
    """Temporarily replace `inject` bindings with `container` and restore after.

    Args:
        container: Replacement `DIContainer` active inside the context.

    Yields:
        The active replacement `DIContainer`.
    """
    global _active_container
    register_handlers()
    previous_container = _active_container
    was_configured = inject.is_configured()
    inject.configure(container.bind, clear=True)
    _active_container = container
    try:
        yield container
    finally:
        if previous_container is not None and was_configured:
            inject.configure(previous_container.bind, clear=True)
            _active_container = previous_container
        else:
            inject.clear()
            _active_container = None
