# Architecture

`pytest-astgraph` follows a three-layer Clean Architecture (`domain/`, `application/`, `presentation/`) combined with CQRS and an in-process `Mediator`. Static AST parsing, dependency-graph algorithms, fail-open selection policies, and JSON/DOT serialization live in a pure `domain/` core with zero filesystem or subprocess I/O, cleanly separated from `application/` orchestration and `presentation/` entry points (Typer CLI, pytest hooks, and MCP JSON-RPC stdio).

---

## Core Principle: the Dependency Rule
Source code dependencies point strictly inward toward the domain:

```text
+-------------------------------------------------------------------+
|  Public Facade (__init__.py)                                      |
|  Presentation (cli.py, plugin.py, mcp_server.py)                  |
|  +-------------------------------------------------------------+  |
|  |  Application (mediator.py, commands/, queries/)             |  |
|  |  +-------------------------------------------------------+  |  |
|  |  |  Domain (enums.py, exceptions.py, module.py,          |  |  |
|  |  |          selection.py, ast_parser.py,                 |  |  |
|  |  |          graph_serializer.py,                         |  |  |
|  |  |          dependency_graph_domain_service.py)          |  |  |
|  |  +-------------------------------------------------------+  |  |
|  +-------------------------------------------------------------+  |
+-------------------------------------------------------------------+
```

- **Domain** imports only pure Python standard library modules (`ast`, `collections`, `dataclasses`, `enum`, `fnmatch`, `json`, `pathlib`, `time`, `tomllib`, `typing`) and executes zero filesystem or subprocess I/O. It never imports `application`, `presentation`, `io`, `os`, `shutil`, `subprocess`, `pytest`, or `typer`.
- **Application** imports only `domain` and Python standard library modules (`os`, `pathlib`, `subprocess`, `tomllib`, etc.). It structures every use case with pure CQRS — `commands/`, `queries/`, and the in-process `Mediator` (including `register_handlers()` / `ensure_handlers_registered()`), with no `application/services/` directory. It never imports `presentation`, `pytest`, or `typer`.
- **Presentation** adapts external entry points (Typer CLI, pytest `pytest11` hooks, and MCP stdio JSON-RPC) by calling `ensure_handlers_registered()` and dispatching CQRS request objects through `Mediator.send(...)`.
- **Top-level package facade (`__init__.py`)** preserves a flat public Python API, lazily re-exporting public domain/application types and delegating helper functions (`parse_project`, `scan_project`, `get_changed_files`, `build_dependency_graph`, `select_affected_tests`, `explain_test_impact`, `export_graph`) through `Mediator`.

All boundary, zero-I/O, layer-existence, pure-CQRS, and handler-registration invariants are enforced automatically by AST and reflection tests in `tests/units/domain/test_architecture_boundaries.py`.

---

## Why There Is No `infrastructure/`, `repositories/`, or `application/services/` Layer
Clean Architecture reserves `repositories/` for persistence against a real database (such as PostgreSQL, MongoDB, or SQLite) and reserves `infrastructure/services/` for adapters wrapping third-party runtime libraries or remote systems (such as HTTP clients, vector databases, cloud SDKs, or ML trackers). In the Application layer, use cases are structured using either services or CQRS commands and queries — `pytest-astgraph` uses pure CQRS (`commands/` + `queries/` + `Mediator`).

`pytest-astgraph` is deliberately zero-database and zero-external-runtime-dependency beyond its presentation frameworks (`pytest` and `typer`):

- **No database**: Every graph is computed on the fly in memory from source files — there are no database tables, ORM models, migrations, or query adapters, so adding a `repositories/` layer would wrap simple `pathlib` directory traversal and text writes in empty indirection.
- **Only Python standard library for parsing, scanning, serialization, and git diff**: `ast`, `tomllib`, `json`, `pathlib`, `os`, and `subprocess` are built-in Python capabilities rather than third-party dependencies. Pure parsing and serialization live in `domain/` (`ast_parser.py`, `graph_serializer.py`), while stdlib I/O read use cases (`ScanProjectQuery`, `GetGitChangedFilesQuery`) live in `application/queries/` as pure CQRS queries.
- **No DI container or service-layer boilerplate**: With zero external service ports to swap at runtime, handlers register themselves with `@Mediator.register` and compose via `Mediator.send(...)`, eliminating `application/services/`, an empty `di.py` composition root, and the `inject` dependency.

If a future feature introduces a genuine database backend or a third-party external client, an `infrastructure/` layer (and `application/interfaces/` or `application/repositories/` ports for it) can be added cleanly without changing `domain/`.

---

## Layers and Responsibilities

### Domain (`src/pytest_astgraph/domain/`)
Pure entities, value objects, enums, domain exceptions, pure AST/TOML parsers, pure serializers, and the dependency-graph domain service with zero filesystem I/O or framework imports.

- `domain/enums.py` defines `NodeKind` and `EdgeKind`.
- `domain/exceptions.py` defines domain errors `GitDiffError` and `TargetNotFoundError`.
- `domain/module.py` defines immutable AST and project indexing value objects and constants (`DEFAULT_EXCLUDE_DIRS`, `DEFAULT_TEST_PATTERNS`, `BUILTIN_PYTEST_FIXTURES`, `ROOT_CONFTEST_PATHS`, `Edge`, `ImportRef`, `DynamicImportRef` / `DynamicImport`, `PatchRef`, `FixtureDef`, `TestItemDef`, `ModuleInfo`, `ProjectIndex`).
- `domain/selection.py` defines fail-open policy configuration and selection result value objects (`DEFAULT_SENTINEL_PATTERNS`, `FailOpenConfig`, `ImpactExplanation`, `SelectionResult`).
- `domain/ast_parser.py` implements pure stdlib AST and TOML parsing (`parse_python_source`, `parse_pyproject_toml`, `parse_fail_open_toml`, `get_test_file_patterns`, `is_test_filename`, `resolve_relative_module`) operating strictly on in-memory strings.
- `domain/graph_serializer.py` provides pure graph serialization (`serialize_graph_json`, `serialize_graph_dot`) returning formatted strings without writing files.
- `domain/dependency_graph_domain_service.py` provides the `DependencyGraph` aggregate, `build_graph`, multi-source BFS reachability, path reconstruction, and pure fail-open/selection/explanation domain operations (`normalize_changed_paths`, `check_fail_open`, `find_deleted_module_dependents`, `select_from_graph`, `explain_from_graph`).

### Application (`src/pytest_astgraph/application/`)
Pure CQRS commands, queries, and in-process `Mediator` orchestrating filesystem scanning, git diff discovery, and artifact writing.

- `application/mediator.py` implements `Mediator` (`@Mediator.register`, `Mediator.send`, `Mediator.send_async`, `Mediator.registered_handlers`), handler bootstrap (`register_handlers`, `ensure_handlers_registered`), and its exception hierarchy (`InvalidHandlerError`, `HandlerNotFoundError`, `InvalidRequestError`).
- `application/commands/base.py` declares `CommandHandler[IRequest, IResponse]` and `AsyncCommandHandler[IRequest, IResponse]`.
- `application/commands/export_graph_command.py` defines validated `ExportGraphCommandRequest` and `@Mediator.register` `ExportGraphCommand`, dispatching `ScanProjectQueryRequest` via `Mediator.send(...)`, building the graph, calling `domain.graph_serializer`, and optionally persisting text to `output_path` via stdlib `pathlib.Path.write_text`.
- `application/queries/base.py` declares `QueryHandler[IRequest, IResponse]` and `AsyncQueryHandler[IRequest, IResponse]`.
- `application/queries/scan_project_query.py` defines `ScanProjectQueryRequest`, `ScanProjectQueryResponse`, and `@Mediator.register` `ScanProjectQuery`, walking repository `.py` files with stdlib `os.walk` / `pathlib`, loading `pyproject.toml`, detecting `src/`/flat/monorepo source roots, resolving symlinked changed paths (`resolve_changed_paths`), and delegating source parsing to `domain.ast_parser.parse_python_source`.
- `application/queries/get_git_changed_files_query.py` defines `GetGitChangedFilesQueryRequest`, `GetGitChangedFilesQueryResponse`, and `@Mediator.register` `GetGitChangedFilesQuery`, running fixed `git` subcommands via stdlib `subprocess` (`shell=False`) and translating errors into `GitDiffError`.
- `application/queries/build_dependency_graph_query.py` defines `BuildDependencyGraphQueryRequest` and `BuildDependencyGraphQuery`, dispatching `ScanProjectQueryRequest` via `Mediator.send(...)` and calling `build_graph`.
- `application/queries/select_affected_tests_query.py` defines `SelectAffectedTestsQueryRequest` and `SelectAffectedTestsQuery`, dispatching `ScanProjectQueryRequest` and `GetGitChangedFilesQueryRequest` via `Mediator.send(...)`, resolving explicit paths with `resolve_changed_paths`, and calling `select_from_graph`.
- `application/queries/explain_test_impact_query.py` defines `ExplainTestImpactQueryRequest` and `ExplainTestImpactQuery`, dispatching `ScanProjectQueryRequest` and `GetGitChangedFilesQueryRequest` via `Mediator.send(...)`, resolving explicit paths with `resolve_changed_paths`, and calling `explain_from_graph`.

### Presentation (`src/pytest_astgraph/presentation/`)
Thin delivery adapters calling `ensure_handlers_registered()` and dispatching CQRS requests via `Mediator.send(...)`:

- `presentation/cli.py` defines the Typer CLI (`astgraph` / `pytest-astgraph`) with `select`, `explain`, `graph` (including `--output` artifact export), `stats`, and `mcp` subcommands.
- `presentation/plugin.py` registers pytest's `pytest11` plugin (`--astgraph*` options), lazily importing `Mediator`, `SelectAffectedTestsQueryRequest`, and `ensure_handlers_registered` inside `pytest_configure` only when enabled so disabled pytest runs incur zero startup overhead.
- `presentation/mcp_server.py` implements the zero-dependency newline-delimited JSON-RPC 2.0 stdio server dispatching `SelectAffectedTestsQueryRequest` and `ExplainTestImpactQueryRequest` through `Mediator`.

---

## Module Map
| Module                                                                    | Layer        | Responsibilities                                                                        |
|---------------------------------------------------------------------------|--------------|-----------------------------------------------------------------------------------------|
| `src/pytest_astgraph/__init__.py`                                         | Facade       | Flat lazy public re-exports and Mediator-backed helper functions                        |
| `src/pytest_astgraph/__main__.py`                                         | Entry Point  | Delegates `python -m pytest_astgraph` to `presentation.cli.main`                        |
| `src/pytest_astgraph/domain/enums.py`                                     | Domain       | `NodeKind` and `EdgeKind` enumerations                                                  |
| `src/pytest_astgraph/domain/exceptions.py`                                | Domain       | `GitDiffError` and `TargetNotFoundError` domain exceptions                              |
| `src/pytest_astgraph/domain/module.py`                                    | Domain       | AST module, import, fixture, test item, edge, and `ProjectIndex` value objects          |
| `src/pytest_astgraph/domain/selection.py`                                 | Domain       | `FailOpenConfig`, `SelectionResult`, and `ImpactExplanation` value objects              |
| `src/pytest_astgraph/domain/ast_parser.py`                                | Domain       | Pure stdlib AST and TOML parsing with zero filesystem I/O                               |
| `src/pytest_astgraph/domain/graph_serializer.py`                          | Domain       | Pure JSON and Graphviz DOT graph serialization                                          |
| `src/pytest_astgraph/domain/dependency_graph_domain_service.py`           | Domain       | `DependencyGraph`, `build_graph`, BFS impact traversal, and pure fail-open policy       |
| `src/pytest_astgraph/application/mediator.py`                             | Application  | `Mediator` registry, handler bootstrap (`ensure_handlers_registered`), and dispatch     |
| `src/pytest_astgraph/application/commands/base.py`                        | Application  | `CommandHandler` and `AsyncCommandHandler` abstract base classes                        |
| `src/pytest_astgraph/application/commands/export_graph_command.py`        | Application  | `ExportGraphCommandRequest` and `ExportGraphCommand` for JSON/DOT rendering and saving  |
| `src/pytest_astgraph/application/queries/base.py`                         | Application  | `QueryHandler` and `AsyncQueryHandler` abstract base classes                            |
| `src/pytest_astgraph/application/queries/scan_project_query.py`           | Application  | `ScanProjectQuery` stdlib filesystem scanning, `pyproject.toml` reading, root detection |
| `src/pytest_astgraph/application/queries/get_git_changed_files_query.py`  | Application  | `GetGitChangedFilesQuery` stdlib `subprocess` git diff reader for changed file paths    |
| `src/pytest_astgraph/application/queries/build_dependency_graph_query.py` | Application  | `BuildDependencyGraphQueryRequest` and `BuildDependencyGraphQuery`                      |
| `src/pytest_astgraph/application/queries/select_affected_tests_query.py`  | Application  | `SelectAffectedTestsQueryRequest` and `SelectAffectedTestsQuery`                        |
| `src/pytest_astgraph/application/queries/explain_test_impact_query.py`    | Application  | `ExplainTestImpactQueryRequest` and `ExplainTestImpactQuery`                            |
| `src/pytest_astgraph/presentation/cli.py`                                 | Presentation | Typer CLI dispatching commands and queries through `Mediator`                           |
| `src/pytest_astgraph/presentation/plugin.py`                              | Presentation | Pytest `pytest11` plugin dispatching `SelectAffectedTestsQueryRequest` via `Mediator`   |
| `src/pytest_astgraph/presentation/mcp_server.py`                          | Presentation | Stdio JSON-RPC 2.0 MCP server dispatching queries through `Mediator`                    |

---

## Read More
- [The Clean Architecture](https://blog.cleancoder.com/uncle-bob/2012/08/13/the-clean-architecture.html) — foundational overview of concentric layers and the dependency rule.
- [Testing Guide](testing.md) — TDD workflow, 100% line and branch coverage, per-test time budgets, and mirrored test suites.
- [CONTRIBUTING.md](../CONTRIBUTING.md) — Python style, typing, docstring, git, and pre-commit conventions.
