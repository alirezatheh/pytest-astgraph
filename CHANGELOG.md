# Changelog

All notable changes to `pytest-astgraph` are documented in this file. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

---

## [Unreleased]

### Added
- MCP tool annotations (`readOnlyHint`, `destructiveHint`, `idempotentHint`, `openWorldHint`) on `select_affected_tests` and `explain_test_impact`, marking both as read-only.

---

## [0.1.1] - 2026-12-14

### Changed
- Clearer PyPI summary, shown in the official pytest plugin list.

### Fixed
- Modules loaded by name from a string (such as Sphinx's built-in extension list) are now dependencies, so changing them selects their tests.

---

## [0.1.0] - 2026-12-14

### Added
- Pure 3-layer Clean Architecture (`domain`, `application`, `presentation`) with pure CQRS (`commands`, `queries`, `Mediator`).
- Unified Python AST + pytest fixture dependency graph supporting barrel `__init__.py` re-exports, `mock.patch` targets, `conftest.py` directory scoping, `autouse=True`, fixture chains, `@pytest.mark.usefixtures`, indirect `@pytest.mark.parametrize`, and `pytest_plugins`.
- Safe fail-open sentinel detection for config files, lockfiles, and root `conftest.py` hooks/autouse fixtures.
- Pytest plugin (`--astgraph`, `--astgraph-diff`, `--astgraph-changed`, `--astgraph-explain`, `--astgraph-granularity`), fast `astgraph` CLI, Graphviz DOT/JSON export, and built-in zero-dependency JSON-RPC 2.0 MCP stdio server (`astgraph mcp`).
- Fail open when a non-Python file inside a package changes (templates, JSON, data files), configurable via `fail_open_on_package_data`.
- Compact MCP `select_affected_tests` output with ready-to-run `pytest_args` by default; `verbose: true` returns the full lists.
- Mutation-based benchmark (`benchmarks/mutation_benchmark.py`) using real test failures as ground truth.

### Fixed
- Deleting a module imported through relative (`from ._x import y`, `from . import _x`) or function-local imports now selects its dependents instead of no tests.
- With `--doctest-modules`, doctests in source modules were always deselected. They now run when their module is impacted by the change, and items collected from non-Python files (for example `.rst` doctests) are always kept.
- Attribute uses through an imported subpackage (`from pkg import sub as s; s.Thing`) and through the top-level name bound by a dotted import (`import pkg.sub; pkg.func()`) now reach the leaf modules that define them. The mutation benchmark found both: changes behind them selected no tests.
