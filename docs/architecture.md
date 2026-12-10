# Architecture

`pytest-astgraph` follows Clean Architecture combined with CQRS, an in-process `Mediator`, and a `di.py` Composition Root powered by `inject`. Static dependency-graph algorithms and fail-open selection policies live in a pure `domain/` core completely independent of filesystem walking, `git` subprocess calls, CLI argument parsing, pytest hooks, and MCP JSON-RPC transport.

---

## Core Principle: the Dependency Rule
Source code dependencies point strictly inward toward the domain:

```text
+-------------------------------------------------------------------------+
|  Composition Root (di.py) & Public Facade (__init__.py)                 |
|  Presentation (cli.py, plugin.py, mcp_server.py)                        |
|  Infrastructure (services/, repositories/)                              |
|  +-------------------------------------------------------------------+  |
|  |  Application (mediator.py, commands/, queries/,                   |  |
|  |               interfaces/, repositories/)                         |  |
|  |  +-------------------------------------------------------------+  |  |
|  |  |  Domain (enums.py, exceptions.py, module.py,                |  |  |
|  |  |          selection.py, dependency_graph_domain_service.py)  |  |  |
|  |  +-------------------------------------------------------------+  |  |
|  +-------------------------------------------------------------------+  |
+-------------------------------------------------------------------------+
```

- **Domain** imports only Python standard library modules (`collections`, `dataclasses`, `enum`, `fnmatch`, `pathlib`, `time`, `typing`). It never imports `application`, `infrastructure`, `presentation`, `di`, `inject`, `os`, `subprocess`, `pytest`, or `typer`.
- **Application** imports only `domain`, Python standard library utilities, and `inject` (for `@inject.autoparams()` constructor injection on CQRS handlers). It never imports `infrastructure`, `presentation`, `di`, `subprocess`, `pytest`, or `typer`.
- **Infrastructure** implements the abstract ports declared in `application/interfaces/` and `application/repositories/`, translating filesystem ASTs, artifact writes, and `git` CLI output into `domain` types. It never imports `presentation`, `pytest`, or `typer`.
- **Composition Root (`di.py`)** is the single place that wires concrete `infrastructure` services and repositories onto `application` interfaces and registers all CQRS commands and queries in `Mediator`.
- **Presentation** adapts external entry points (Typer CLI, pytest `pytest11` hooks, and MCP stdio JSON-RPC) by calling `ensure_configured()` and dispatching request objects through `Mediator.send(...)`. It never imports `infrastructure`.
- **Top-level package facade (`__init__.py`)** preserves a flat, backwards-compatible public Python API, lazily re-exporting public types and delegating helper functions (`parse_project`, `build_dependency_graph`, `select_affected_tests`, `explain_test_impact`) through `di.py` and `Mediator`.

All boundary, implementation, and handler-registration invariants are enforced automatically by AST and reflection tests in `tests/units/domain/test_architecture_boundaries.py`.

---

## Layers and Responsibilities

### Domain (`src/pytest_astgraph/domain/`)
Pure entities, value objects, enums, domain exceptions, and the dependency-graph domain service with zero side effects or framework imports.

- `domain/enums.py` defines `NodeKind` and `EdgeKind`.
- `domain/exceptions.py` defines domain errors `GitDiffError` and `TargetNotFoundError`.
- `domain/module.py` defines immutable AST and project indexing value objects and constants (`DEFAULT_EXCLUDE_DIRS`, `DEFAULT_TEST_PATTERNS`, `BUILTIN_PYTEST_FIXTURES`, `ROOT_CONFTEST_PATHS`, `Edge`, `ImportRef`, `DynamicImportRef` / `DynamicImport`, `PatchRef`, `FixtureDef`, `TestItemDef`, `ModuleInfo`, `ProjectIndex`).
- `domain/selection.py` defines fail-open policy configuration and selection result value objects (`DEFAULT_SENTINEL_PATTERNS`, `FailOpenConfig`, `ImpactExplanation`, `SelectionResult`).
- `domain/dependency_graph_domain_service.py` provides the `DependencyGraph` aggregate, `build_graph`, multi-source BFS reachability, path reconstruction, DOT/JSON serialization, and pure fail-open/selection/explanation domain operations (`normalize_changed_paths`, `check_fail_open`, `find_deleted_module_dependents`, `select_from_graph`, `explain_from_graph`).

### Application (`src/pytest_astgraph/application/`)
CQRS commands, queries, in-process `Mediator`, and abstract service/repository ports (one port per file, each defined as an `ABC` with `@abstractmethod`, `raise NotImplementedError`, and full Google-style docstrings).

- `application/mediator.py` implements `Mediator` (`@Mediator.register`, `Mediator.send`, `Mediator.send_async`, `Mediator.registered_handlers`) and its exception hierarchy (`InvalidHandlerError`, `HandlerNotFoundError`, `InvalidRequestError`).
- `application/commands/base.py` declares `CommandHandler[IRequest, IResponse]` and `AsyncCommandHandler[IRequest, IResponse]`.
- `application/commands/export_graph_command.py` defines validated `ExportGraphCommandRequest` and `@Mediator.register` `ExportGraphCommand` injecting `IProjectIndexRepository` and `IGraphArtifactRepository` via `@inject.autoparams()`.
- `application/queries/base.py` declares `QueryHandler[IRequest, IResponse]` and `AsyncQueryHandler[IRequest, IResponse]`.
- `application/queries/build_dependency_graph_query.py` defines `BuildDependencyGraphQueryRequest` and `BuildDependencyGraphQuery` injecting `IProjectIndexRepository`.
- `application/queries/select_affected_tests_query.py` defines `SelectAffectedTestsQueryRequest` and `SelectAffectedTestsQuery` injecting `IProjectIndexRepository` and `IGitDiffReader`.
- `application/queries/explain_test_impact_query.py` defines `ExplainTestImpactQueryRequest` and `ExplainTestImpactQuery` injecting `IProjectIndexRepository` and `IGitDiffReader`.
- `application/interfaces/source_parser.py` defines `ISourceParser` (`load_pyproject`, `get_test_file_patterns`, `parse_module`).
- `application/interfaces/git_diff_reader.py` defines `IGitDiffReader` (`get_changed_files`).
- `application/repositories/project_index_repository.py` defines `IProjectIndexRepository` (`load_index`).
- `application/repositories/graph_artifact_repository.py` defines `IGraphArtifactRepository` (`save_text`).

### Infrastructure (`src/pytest_astgraph/infrastructure/`)
Concrete service and repository adapters implementing Application layer ports; every abstract override carries `"""Implementation of abstract method."""` per [CONTRIBUTING.md](../CONTRIBUTING.md).

- `infrastructure/services/ast_source_parser.py` implements `AstSourceParser(ISourceParser)` for TOML configuration loading and Python `ast` module parsing.
- `infrastructure/services/git_diff_reader.py` implements `GitDiffReader(IGitDiffReader)` and `get_changed_files`, running fixed `git` subcommands with `shell=False` and translating errors into `GitDiffError`.
- `infrastructure/repositories/filesystem_project_index_repository.py` implements `FilesystemProjectIndexRepository(IProjectIndexRepository)`, taking `ISourceParser` via constructor injection, discovering `src/`/flat/monorepo source roots, walking directories, and assembling `ProjectIndex`.
- `infrastructure/repositories/file_graph_artifact_repository.py` implements `FileGraphArtifactRepository(IGraphArtifactRepository)` for creating parent directories and persisting serialized graph artifacts.

### Composition Root (`src/pytest_astgraph/di.py`)
Central dependency-injection setup using `inject`:

- `get_bindings()` builds the default mapping from `ISourceParser`, `IGitDiffReader`, `IProjectIndexRepository`, and `IGraphArtifactRepository` to their concrete infrastructure implementations.
- `DIContainer` encapsulates bindings, supports immutable `.override(...)` derivation, and applies bindings to `inject.Binder`.
- `register_handlers()` imports all CQRS command and query modules so `@Mediator.register` populates `Mediator`.
- `ensure_configured(container=None)` registers handlers and idempotently configures `inject` with default or explicit bindings.
- `override_dependencies(container)` is a context manager that swaps `inject` bindings temporarily and restores the prior container (or clears cleanly) on exit.

### Presentation (`src/pytest_astgraph/presentation/`)
Thin delivery adapters calling `ensure_configured()` and dispatching CQRS requests via `Mediator.send(...)`:

- `presentation/cli.py` defines the Typer CLI (`astgraph` / `pytest-astgraph`) with `select`, `explain`, `graph` (including `--output` artifact export), `stats`, and `mcp` subcommands.
- `presentation/plugin.py` registers pytest's `pytest11` plugin (`--astgraph*` options), lazily importing `Mediator`, `SelectAffectedTestsQueryRequest`, and `ensure_configured` inside `pytest_configure` only when enabled so disabled pytest runs incur zero startup overhead.
- `presentation/mcp_server.py` implements the zero-dependency newline-delimited JSON-RPC 2.0 stdio server dispatching `SelectAffectedTestsQueryRequest` and `ExplainTestImpactQueryRequest` through `Mediator`.

---

## Module Map
| Module                                                                                   | Layer            | Responsibilities                                                                        |
|------------------------------------------------------------------------------------------|------------------|-----------------------------------------------------------------------------------------|
| `src/pytest_astgraph/__init__.py`                                                        | Facade           | Backwards-compatible lazy public re-exports and Mediator-backed helper functions        |
| `src/pytest_astgraph/__main__.py`                                                        | Entry Point      | Delegates `python -m pytest_astgraph` to `presentation.cli.main`                        |
| `src/pytest_astgraph/di.py`                                                              | Composition Root | `DIContainer`, `get_bindings`, `register_handlers`, `ensure_configured`, override scope |
| `src/pytest_astgraph/domain/enums.py`                                                    | Domain           | `NodeKind` and `EdgeKind` enumerations                                                  |
| `src/pytest_astgraph/domain/exceptions.py`                                               | Domain           | `GitDiffError` and `TargetNotFoundError` domain exceptions                              |
| `src/pytest_astgraph/domain/module.py`                                                   | Domain           | AST module, import, fixture, test item, edge, and `ProjectIndex` value objects          |
| `src/pytest_astgraph/domain/selection.py`                                                | Domain           | `FailOpenConfig`, `SelectionResult`, and `ImpactExplanation` value objects              |
| `src/pytest_astgraph/domain/dependency_graph_domain_service.py`                          | Domain           | `DependencyGraph`, `build_graph`, BFS impact traversal, fail-open policy, and DOT/JSON  |
| `src/pytest_astgraph/application/mediator.py`                                            | Application      | `Mediator` registry and sync/async request dispatch                                     |
| `src/pytest_astgraph/application/commands/base.py`                                       | Application      | `CommandHandler` and `AsyncCommandHandler` abstract base classes                        |
| `src/pytest_astgraph/application/commands/export_graph_command.py`                       | Application      | `ExportGraphCommandRequest` and `ExportGraphCommand` for JSON/DOT rendering and saving  |
| `src/pytest_astgraph/application/queries/base.py`                                        | Application      | `QueryHandler` and `AsyncQueryHandler` abstract base classes                            |
| `src/pytest_astgraph/application/queries/build_dependency_graph_query.py`                | Application      | `BuildDependencyGraphQueryRequest` and `BuildDependencyGraphQuery`                      |
| `src/pytest_astgraph/application/queries/select_affected_tests_query.py`                 | Application      | `SelectAffectedTestsQueryRequest` and `SelectAffectedTestsQuery`                        |
| `src/pytest_astgraph/application/queries/explain_test_impact_query.py`                   | Application      | `ExplainTestImpactQueryRequest` and `ExplainTestImpactQuery`                            |
| `src/pytest_astgraph/application/interfaces/source_parser.py`                            | Application      | `ISourceParser` abstract port for AST and `pyproject.toml` parsing                      |
| `src/pytest_astgraph/application/interfaces/git_diff_reader.py`                          | Application      | `IGitDiffReader` abstract port for git diff discovery                                   |
| `src/pytest_astgraph/application/repositories/project_index_repository.py`               | Application      | `IProjectIndexRepository` abstract repository port for loading `ProjectIndex`           |
| `src/pytest_astgraph/application/repositories/graph_artifact_repository.py`              | Application      | `IGraphArtifactRepository` abstract repository port for persisting graph files          |
| `src/pytest_astgraph/infrastructure/services/ast_source_parser.py`                       | Infrastructure   | `AstSourceParser` implementation of `ISourceParser`                                     |
| `src/pytest_astgraph/infrastructure/services/git_diff_reader.py`                         | Infrastructure   | `GitDiffReader` implementation of `IGitDiffReader`                                      |
| `src/pytest_astgraph/infrastructure/repositories/filesystem_project_index_repository.py` | Infrastructure   | `FilesystemProjectIndexRepository` implementation of `IProjectIndexRepository`          |
| `src/pytest_astgraph/infrastructure/repositories/file_graph_artifact_repository.py`      | Infrastructure   | `FileGraphArtifactRepository` implementation of `IGraphArtifactRepository`              |
| `src/pytest_astgraph/presentation/cli.py`                                                | Presentation     | Typer CLI dispatching commands and queries through `Mediator`                           |
| `src/pytest_astgraph/presentation/plugin.py`                                             | Presentation     | Pytest `pytest11` plugin dispatching `SelectAffectedTestsQueryRequest` via `Mediator`   |
| `src/pytest_astgraph/presentation/mcp_server.py`                                         | Presentation     | Stdio JSON-RPC 2.0 MCP server dispatching queries through `Mediator`                    |

---

## Read More
- [The Clean Architecture](https://blog.cleancoder.com/uncle-bob/2012/08/13/the-clean-architecture.html) — foundational overview of concentric layers and the dependency rule.
- [Testing Guide](testing.md) — TDD workflow, 100% line and branch coverage, per-test time budgets, and mirrored test suites.
- [CONTRIBUTING.md](../CONTRIBUTING.md) — Python style, typing, docstring, git, and pre-commit conventions.
