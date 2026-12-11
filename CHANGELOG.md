# Changelog

All notable changes to `pytest-astgraph` are documented in this file. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

---

## [0.1.0] - Initial Public Release

### Added
- Pure 3-layer Clean Architecture (`domain`, `application`, `presentation`) with pure CQRS (`commands`, `queries`, `Mediator`).
- Unified Python AST + pytest fixture dependency graph supporting barrel `__init__.py` re-exports, `mock.patch` targets, `conftest.py` directory scoping, `autouse=True`, fixture chains, `@pytest.mark.usefixtures`, indirect `@pytest.mark.parametrize`, and `pytest_plugins`.
- Safe fail-open sentinel detection for config files, lockfiles, and root `conftest.py` hooks/autouse fixtures.
- Pytest plugin (`--astgraph`, `--astgraph-diff`, `--astgraph-changed`, `--astgraph-explain`, `--astgraph-granularity`), fast `astgraph` CLI, Graphviz DOT/JSON export, and built-in zero-dependency JSON-RPC 2.0 MCP stdio server (`astgraph mcp`).
