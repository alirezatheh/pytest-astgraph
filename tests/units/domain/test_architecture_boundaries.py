"""AST tests enforcing Clean Architecture inward dependency boundaries."""

import ast
from pathlib import Path

import pytest_astgraph

PACKAGE_ROOT = Path(pytest_astgraph.__file__).resolve().parent


def _imported_roots(layer: str) -> dict[str, set[str]]:
    """Collect every imported top-level and `pytest_astgraph.<layer>` module."""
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


def test_domain_imports_no_outer_layers_or_io_frameworks() -> None:
    """`domain/` depends only on Python stdlib, never outer layers or I/O."""
    imported = _imported_roots("domain")
    forbidden = (
        "pytest_astgraph.application",
        "pytest_astgraph.infrastructure",
        "pytest_astgraph.presentation",
        "os",
        "subprocess",
        "pytest",
        "typer",
    )

    assert _violating_imports(imported, forbidden) == []


def test_application_imports_only_domain_and_interfaces() -> None:
    """`application/` never imports `infrastructure/`, `presentation/`, or frameworks."""
    imported = _imported_roots("application")
    forbidden = (
        "pytest_astgraph.infrastructure",
        "pytest_astgraph.presentation",
        "subprocess",
        "pytest",
        "typer",
    )

    assert _violating_imports(imported, forbidden) == []


def test_infrastructure_never_imports_presentation_or_cli_frameworks() -> None:
    """`infrastructure/` never imports `presentation/`, `pytest`, or `typer`."""
    imported = _imported_roots("infrastructure")
    forbidden = (
        "pytest_astgraph.presentation",
        "pytest",
        "typer",
    )

    assert _violating_imports(imported, forbidden) == []
