# Architecture

`pytest-astgraph` follows Clean Architecture organized into four concentric layers inside a single Python package (`src/pytest_astgraph/`). The design keeps static dependency-graph algorithms completely independent of filesystem walking, `git` subprocess calls, CLI argument parsing, pytest hooks, and MCP JSON-RPC transport.

---

## Core Principle: The Dependency Rule
Source code dependencies point strictly inward toward the domain:

```text
+-------------------------------------------------------------------+
|  Presentation (cli.py, plugin.py, mcp_server.py)                  |
|  Infrastructure (parser.py, git_diff.py)                          |
|  +-------------------------------------------------------------+  |
|  |  Application (interfaces.py, selector.py)                   |  |
|  |  +-------------------------------------------------------+  |  |
|  |  |  Domain (models.py, graph.py)                         |  |  |
|  |  +-------------------------------------------------------+  |  |
|  +-------------------------------------------------------------+  |
+-------------------------------------------------------------------+
```

- **Domain** imports only Python standard library modules (`collections`, `dataclasses`, `enum`, `pathlib.PurePosixPath`, `typing`). It never imports `application`, `infrastructure`, `presentation`, `os`, `subprocess`, `pytest`, or `typer`.
- **Application** imports only `domain` and its own `application.interfaces` ports (plus standard library utilities). It never imports `infrastructure`, `presentation`, `subprocess`, `pytest`, or `typer`.
- **Infrastructure** implements the abstract ports declared in `application.interfaces` and maps external inputs (filesystem ASTs and `git` CLI output) into `domain` models. It never imports `presentation`, `pytest`, or `typer`.
- **Presentation** adapts external entry points (Typer CLI, pytest `pytest11` hooks, and MCP stdio JSON-RPC) to `application` use cases and composes them with concrete `infrastructure` adapters.
- **Top-level package facade** (`src/pytest_astgraph/__init__.py`) acts as the library's backwards-compatible composition root, re-exporting public domain types, ports, and convenience functions wired with default infrastructure adapters.

Boundary rules are enforced continuously by AST inspection in `tests/units/domain/test_architecture_boundaries.py`.

---

## Layers and Responsibilities

### Domain (`src/pytest_astgraph/domain/`)
Pure data structures and graph algorithms that model Python imports, package re-exports, and pytest fixture scoping without touching disk, processes, or frameworks.

- Value objects, enums, configuration, and domain exceptions live in `domain/models.py` (`ImportRef`, `DynamicImportRef`, `PatchRef`, `FixtureDef`, `TestItemDef`, `ModuleInfo`, `ProjectIndex`, `NodeKind`, `EdgeKind`, `Edge`, `FailOpenConfig`, `SelectionResult`, `ImpactExplanation`, `GitDiffError`, `TargetNotFoundError`).
- Graph construction, multi-source BFS impact propagation, shortest-path reconstruction, upstream dependency walking, and DOT/JSON serialization live in `domain/graph.py` (`DependencyGraph`, `build_graph`).

### Application (`src/pytest_astgraph/application/`)
Use-case orchestration and abstract ports that define what external capabilities the core workflows require without coupling to how they are implemented.

- Abstract interfaces (`ISourceParser`, `IGitDiffReader`) live in `application/interfaces.py` with full Google-style docstrings defining contracts, return shapes, and error semantics.
- Use cases (`build_dependency_graph`, `select_affected_tests`, `explain_test_impact`) live in `application/selector.py`. They enforce fail-open sentinel and root `conftest.py` rules, map deleted modules to dependent files, drive `DependencyGraph` reachability, and return structured `SelectionResult` or `ImpactExplanation` objects.

### Infrastructure (`src/pytest_astgraph/infrastructure/`)
Concrete adapters that talk to the operating system and external tools while implementing `application.interfaces`.

- `infrastructure/parser.py` provides `AstSourceParser(ISourceParser)` and `parse_project`, walking directories, loading `pyproject.toml`, detecting source roots, and parsing Python files with `ast`.
- `infrastructure/git_diff.py` provides `GitDiffReader(IGitDiffReader)` and `get_changed_files`, invoking `git` subcommands with `shell=False` and translating non-zero exit codes or missing binaries into `GitDiffError`.
- Concrete overrides of abstract methods carry `"""Implementation of abstract method."""` per [CONTRIBUTING.md](../CONTRIBUTING.md), keeping interface contracts defined in one place.

### Presentation (`src/pytest_astgraph/presentation/`)
Thin delivery adapters for every user-facing interface.

- `presentation/cli.py` defines the Typer CLI (`astgraph` / `pytest-astgraph`) with `select`, `explain`, `graph`, `stats`, and `mcp` commands.
- `presentation/plugin.py` registers pytest's `pytest11` plugin (`--astgraph*` options), lazily importing application and infrastructure modules inside `pytest_configure` only when the plugin is enabled so disabled runs add zero startup overhead.
- `presentation/mcp_server.py` implements the zero-dependency newline-delimited JSON-RPC 2.0 stdio server exposing `select_affected_tests` and `explain_test_impact`.

---

## Module Map
| Module                                           | Layer          | Responsibilities                                                                         |
|--------------------------------------------------|----------------|------------------------------------------------------------------------------------------|
| `src/pytest_astgraph/__init__.py`                | Facade         | Lazy public re-exports and default-wired library entry points                            |
| `src/pytest_astgraph/__main__.py`                | Entry Point    | Delegates `python -m pytest_astgraph` to `presentation.cli.main`                         |
| `src/pytest_astgraph/domain/models.py`           | Domain         | Immutable value objects, enums, fail-open config, results, and domain errors             |
| `src/pytest_astgraph/domain/graph.py`            | Domain         | Pure `DependencyGraph`, `build_graph`, BFS impact tracing, path formatting, and DOT/JSON |
| `src/pytest_astgraph/application/interfaces.py`  | Application    | `ISourceParser` and `IGitDiffReader` abstract ports                                      |
| `src/pytest_astgraph/application/selector.py`    | Application    | `build_dependency_graph`, `select_affected_tests`, and `explain_test_impact` use cases   |
| `src/pytest_astgraph/infrastructure/parser.py`   | Infrastructure | `AstSourceParser` implementation, source-root detection, and AST module analysis         |
| `src/pytest_astgraph/infrastructure/git_diff.py` | Infrastructure | `GitDiffReader` implementation and `git diff --name-status` parsing                      |
| `src/pytest_astgraph/presentation/cli.py`        | Presentation   | Typer CLI wiring `AstSourceParser` and `GitDiffReader` into application use cases        |
| `src/pytest_astgraph/presentation/plugin.py`     | Presentation   | Pytest `pytest11` hooks and session-scoped collection filter                             |
| `src/pytest_astgraph/presentation/mcp_server.py` | Presentation   | Stdio JSON-RPC 2.0 MCP server delegating tool calls to application use cases             |

---

## Interfaces and Dependency Injection
`pytest-astgraph` uses explicit constructor/parameter injection rather than a heavyweight runtime container:

- Application use cases accept `source_parser: ISourceParser` and `git_diff_reader: IGitDiffReader` as explicit keyword arguments.
- Presentation modules (`cli.py`, `plugin.py`, `mcp_server.py`) construct concrete `AstSourceParser()` and `GitDiffReader()` instances at the boundary and pass them inward.
- Library consumers importing from the top-level package (`from pytest_astgraph import select_affected_tests`) get the default concrete adapters automatically while still being able to supply custom `ISourceParser` or `IGitDiffReader` implementations when needed.

---

## Read More
- [The Clean Architecture](https://blog.cleancoder.com/uncle-bob/2012/08/13/the-clean-architecture.html) — foundational overview of concentric layers and the dependency rule.
- [Testing Guide](testing.md) — TDD workflow, 100% line and branch coverage, per-test time budgets, and mirrored test suites.
- [CONTRIBUTING.md](../CONTRIBUTING.md) — Python style, typing, docstring, git, and pre-commit conventions.
