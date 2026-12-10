"""AST and reflection tests enforcing Clean Architecture and CQRS rules."""

import ast
import importlib
import inspect
from pathlib import Path

import pytest_astgraph
from pytest_astgraph.application.commands.base import (
    AsyncCommandHandler,
    CommandHandler,
)
from pytest_astgraph.application.mediator import Mediator
from pytest_astgraph.application.queries.base import (
    AsyncQueryHandler,
    QueryHandler,
)
from pytest_astgraph.di import register_handlers

PACKAGE_ROOT = Path(pytest_astgraph.__file__).resolve().parent


def _imported_roots(layer: str) -> dict[str, set[str]]:
    """Collect every imported module prefix under `layer`."""
    results: dict[str, set[str]] = {}
    layer_dir = PACKAGE_ROOT / layer
    for path in sorted(layer_dir.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        found: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    found.add(alias.name)
            elif isinstance(node, ast.ImportFrom) and node.module:
                found.add(node.module)
        results[path.relative_to(PACKAGE_ROOT).as_posix()] = found
    return results


def _violating_imports(
    imported_by_file: dict[str, set[str]],
    forbidden_prefixes: tuple[str, ...],
) -> list[str]:
    violations: list[str] = []
    for rel_path, names in imported_by_file.items():
        for name in sorted(names):
            if any(
                name == prefix or name.startswith(f"{prefix}.")
                for prefix in forbidden_prefixes
            ):
                violations.append(f"{rel_path} imports {name}")
    return violations


def _load_classes_under(
    subdir: str,
    *,
    skip_names: frozenset[str] = frozenset({"__init__.py"}),
) -> list[type[object]]:
    """Import modules under `subdir` and return classes defined in them."""
    classes: list[type[object]] = []
    base_dir = PACKAGE_ROOT / subdir
    for path in sorted(base_dir.rglob("*.py")):
        if path.name in skip_names:
            continue
        rel_parts = path.relative_to(PACKAGE_ROOT).with_suffix("").parts
        module_name = ".".join(["pytest_astgraph", *rel_parts])
        module = importlib.import_module(module_name)
        for _name, obj in inspect.getmembers(module, inspect.isclass):
            if obj.__module__ == module_name:
                classes.append(obj)
    return classes


def test_domain_imports_no_outer_layers_or_io_frameworks() -> None:
    """`domain/` depends only on stdlib, never outer layers, DI, or I/O."""
    imported = _imported_roots("domain")
    forbidden = (
        "pytest_astgraph.application",
        "pytest_astgraph.infrastructure",
        "pytest_astgraph.presentation",
        "pytest_astgraph.di",
        "inject",
        "os",
        "subprocess",
        "pytest",
        "typer",
    )

    assert _violating_imports(imported, forbidden) == []


def test_application_imports_only_domain_stdlib_and_inject() -> None:
    """`application/` never imports outer layers or `di`."""
    imported = _imported_roots("application")
    forbidden = (
        "pytest_astgraph.infrastructure",
        "pytest_astgraph.presentation",
        "pytest_astgraph.di",
        "subprocess",
        "pytest",
        "typer",
    )

    assert _violating_imports(imported, forbidden) == []


def test_infrastructure_never_imports_presentation_or_cli_frameworks() -> None:
    """`infrastructure/` never imports `presentation` or CLI frameworks."""
    imported = _imported_roots("infrastructure")
    forbidden = (
        "pytest_astgraph.presentation",
        "pytest",
        "typer",
    )

    assert _violating_imports(imported, forbidden) == []


def test_presentation_never_imports_infrastructure() -> None:
    """`presentation/` uses `di` and `Mediator`, never `infrastructure/`."""
    imported = _imported_roots("presentation")
    forbidden = ("pytest_astgraph.infrastructure",)

    assert _violating_imports(imported, forbidden) == []


def test_every_application_interface_is_implemented_in_infrastructure_services() -> (
    None
):
    """Every ABC port in `application/interfaces/` has a concrete service."""
    interfaces = [
        cls
        for cls in _load_classes_under("application/interfaces")
        if inspect.isabstract(cls)
    ]
    services = [
        cls
        for cls in _load_classes_under("infrastructure/services")
        if not inspect.isabstract(cls)
    ]

    assert interfaces
    for iface in interfaces:
        implementors = [svc for svc in services if issubclass(svc, iface)]
        assert implementors, f"{iface.__name__} has no service implementation"


def test_every_application_repository_is_implemented_in_infrastructure() -> None:
    """Every ABC repository has a concrete infrastructure repository."""
    repo_interfaces = [
        cls
        for cls in _load_classes_under("application/repositories")
        if inspect.isabstract(cls)
    ]
    repos = [
        cls
        for cls in _load_classes_under("infrastructure/repositories")
        if not inspect.isabstract(cls)
    ]

    assert repo_interfaces
    for iface in repo_interfaces:
        implementors = [repo for repo in repos if issubclass(repo, iface)]
        assert implementors, f"{iface.__name__} has no repository implementation"


def test_every_command_and_query_handler_is_registered_in_mediator() -> None:
    """Every concrete command and query handler is registered in `Mediator`."""
    register_handlers()
    registered = set(Mediator.registered_handlers().values())

    command_handlers = [
        cls
        for cls in _load_classes_under(
            "application/commands",
            skip_names=frozenset({"__init__.py", "base.py"}),
        )
        if issubclass(cls, (CommandHandler, AsyncCommandHandler))
    ]
    query_handlers = [
        cls
        for cls in _load_classes_under(
            "application/queries",
            skip_names=frozenset({"__init__.py", "base.py"}),
        )
        if issubclass(cls, (QueryHandler, AsyncQueryHandler))
    ]

    assert command_handlers
    assert query_handlers
    for handler_cls in [*command_handlers, *query_handlers]:
        assert (
            handler_cls in registered
        ), f"{handler_cls.__name__} is not registered in Mediator"
