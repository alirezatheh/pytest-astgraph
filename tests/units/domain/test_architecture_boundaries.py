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
from pytest_astgraph.application.mediator import Mediator, ensure_handlers_registered
from pytest_astgraph.application.queries.base import (
    AsyncQueryHandler,
    QueryHandler,
)

PACKAGE_ROOT = Path(pytest_astgraph.__file__).resolve().parent

_FORBIDDEN_DOMAIN_IO_METHODS: frozenset[str] = frozenset(
    {
        "exists",
        "glob",
        "is_dir",
        "is_file",
        "iterdir",
        "lstat",
        "mkdir",
        "open",
        "read_bytes",
        "read_text",
        "rename",
        "replace",
        "resolve",
        "rglob",
        "rmdir",
        "stat",
        "touch",
        "unlink",
        "write_bytes",
        "write_text",
    }
)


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
    """`domain/` depends only on pure stdlib, never outer layers or I/O."""
    imported = _imported_roots("domain")
    forbidden = (
        "pytest_astgraph.application",
        "pytest_astgraph.presentation",
        "inject",
        "io",
        "os",
        "shutil",
        "subprocess",
        "pytest",
        "typer",
    )

    assert _violating_imports(imported, forbidden) == []


def test_domain_performs_no_filesystem_io() -> None:
    """`domain/` never calls `open(...)` or filesystem `Path` I/O methods."""
    domain_dir = PACKAGE_ROOT / "domain"
    violations: list[str] = []

    for path in sorted(domain_dir.rglob("*.py")):
        rel = path.relative_to(PACKAGE_ROOT).as_posix()
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            if isinstance(func, ast.Name) and func.id == "open":
                violations.append(f"{rel}:{node.lineno} calls open()")
            elif (
                isinstance(func, ast.Attribute)
                and func.attr in _FORBIDDEN_DOMAIN_IO_METHODS
            ):
                # Allow `str.replace(...)` string transformations in domain.
                if func.attr == "replace":
                    continue
                violations.append(f"{rel}:{node.lineno} calls .{func.attr}()")

    assert violations == []


def test_application_imports_no_presentation_or_di() -> None:
    """`application/` never imports `presentation/`, frameworks, or DI."""
    imported = _imported_roots("application")
    forbidden = (
        "pytest_astgraph.presentation",
        "inject",
        "pytest",
        "typer",
    )

    assert _violating_imports(imported, forbidden) == []


def test_presentation_dispatches_via_mediator_not_services() -> None:
    """`presentation/` uses `Mediator` and never imports `services`."""
    imported = _imported_roots("presentation")
    forbidden = (
        "pytest_astgraph.application.services",
        "inject",
    )

    assert _violating_imports(imported, forbidden) == []
    for entry in (
        "presentation/cli.py",
        "presentation/plugin.py",
        "presentation/mcp_server.py",
    ):
        assert "pytest_astgraph.application.mediator" in imported[entry]


def test_only_three_clean_layers_exist_without_fake_layers() -> None:
    """Package has only pure Clean Architecture and pure CQRS directories."""
    subpackages = {
        path.name
        for path in PACKAGE_ROOT.iterdir()
        if path.is_dir() and not path.name.startswith("__")
    }
    assert subpackages == {"domain", "application", "presentation"}
    assert not (PACKAGE_ROOT / "di.py").exists()
    assert not (PACKAGE_ROOT / "infrastructure").exists()
    assert not (PACKAGE_ROOT / "application" / "repositories").exists()
    assert not (PACKAGE_ROOT / "application" / "interfaces").exists()
    assert not (PACKAGE_ROOT / "application" / "services").exists()

    application_entries = {
        path.name
        for path in (PACKAGE_ROOT / "application").iterdir()
        if path.name != "__pycache__"
    }
    assert application_entries == {
        "__init__.py",
        "mediator.py",
        "commands",
        "queries",
    }


def test_every_command_and_query_handler_is_registered_in_mediator() -> None:
    """Every concrete command and query handler is registered in `Mediator`."""
    ensure_handlers_registered()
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
