"""Unit tests for the `di` Composition Root container and lifecycle."""

import inject

import pytest_astgraph.di as di_module
from pytest_astgraph.application.interfaces.git_diff_reader import IGitDiffReader
from pytest_astgraph.application.interfaces.source_parser import ISourceParser
from pytest_astgraph.application.repositories.graph_artifact_repository import (
    IGraphArtifactRepository,
)
from pytest_astgraph.application.repositories.project_index_repository import (
    IProjectIndexRepository,
)
from pytest_astgraph.di import (
    DIContainer,
    ensure_configured,
    get_bindings,
    get_default_container,
    override_dependencies,
    register_handlers,
)
from pytest_astgraph.infrastructure.repositories.file_graph_artifact_repository import (
    FileGraphArtifactRepository,
)
from pytest_astgraph.infrastructure.repositories.filesystem_project_index_repository import (  # noqa: E501
    FilesystemProjectIndexRepository,
)
from pytest_astgraph.infrastructure.services.ast_source_parser import AstSourceParser
from pytest_astgraph.infrastructure.services.git_diff_reader import GitDiffReader


def test_di_container_default_bindings_and_ensure_configured() -> None:
    """`DIContainer` wires all four ports and `ensure_configured` is idempotent."""
    inject.clear()
    di_module._active_container = None

    bindings = get_bindings()
    assert isinstance(bindings[ISourceParser], AstSourceParser)
    assert isinstance(bindings[IGitDiffReader], GitDiffReader)
    assert isinstance(
        bindings[IProjectIndexRepository],
        FilesystemProjectIndexRepository,
    )
    assert isinstance(
        bindings[IGraphArtifactRepository],
        FileGraphArtifactRepository,
    )

    default_from_ctor = DIContainer()
    assert set(default_from_ctor.bindings) == set(bindings)

    configured = ensure_configured()
    assert ensure_configured() is configured
    assert isinstance(inject.instance(ISourceParser), AstSourceParser)
    assert isinstance(inject.instance(IGitDiffReader), GitDiffReader)

    explicit = get_default_container()
    assert ensure_configured(explicit) is explicit


def test_override_dependencies_restores_previous_and_clears_when_unconfigured() -> None:
    """`override_dependencies` restores prior state or clears cleanly."""
    register_handlers()

    # Case 1: unconfigured prior state is cleared on context exit.
    inject.clear()
    di_module._active_container = None
    replacement_parser = AstSourceParser()
    replacement_container = get_default_container().override(
        {ISourceParser: replacement_parser}
    )

    with override_dependencies(replacement_container) as active:
        assert active is replacement_container
        assert inject.instance(ISourceParser) is replacement_parser

    assert not inject.is_configured()
    assert di_module._active_container is None

    # Case 2: configured prior state is restored on context exit.
    base = ensure_configured()
    original_parser = inject.instance(ISourceParser)
    override_parser = AstSourceParser()

    with override_dependencies(base.override({ISourceParser: override_parser})):
        assert inject.instance(ISourceParser) is override_parser

    assert inject.is_configured()
    assert inject.instance(ISourceParser) is original_parser
