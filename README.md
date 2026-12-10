# `pytest-astgraph`

**Zero-DB, stateless AST dependency graph combining Python imports, package re-exports, and pytest `conftest.py`/fixture scoping for fast, explainable test selection.**

[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)](https://www.python.org/downloads/)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)

---

## Why `pytest-astgraph`?
Existing Python test-impact selectors leave critical gaps on modern ephemeral CI runners and local git worktrees:

| Tool                  | Cold-Start (Zero DB)     | Source Imports & Re-Exports                             | `conftest.py` / `autouse` / Fixture Chains                                | Safe Fail-Open Sentinels | Shortest-Path Explain | Built-In MCP Server       |
|-----------------------|:------------------------:|:-------------------------------------------------------:|:-------------------------------------------------------------------------:|:------------------------:|:---------------------:|:-------------------------:|
| `pytest-testmon`      | No (SQLite coverage DB)  | Runtime coverage                                        | Runtime coverage                                                          | Partial                  | No                    | No                        |
| `pytest-impact`       | Yes                      | No                                                      | Fixtures only                                                             | No                       | Limited               | No                        |
| `snob`                | Yes                      | Imports only                                            | No                                                                        | No                       | No                    | No                        |
| **`pytest-astgraph`** | **Yes (100% stateless)** | **Yes (incl. `__init__.py` re-exports & `mock.patch`)** | **Yes (dir scoping, `autouse`, chains, `usefixtures`, `pytest_plugins`)** | **Yes**                  | **Yes**               | **Yes (zero extra deps)** |

- **No coverage DB to maintain or corrupt**: Works identically on cold GitHub Actions runners, fresh containers, and ephemeral git worktrees.
- **Unified Python + Pytest graph**: Understands both `from billing import compute_tax` re-exports through barrel `__init__.py` files *and* `conftest.py` directory-scoped fixtures, `autouse=True`, multi-hop fixture dependency chains, `@pytest.mark.usefixtures`, `@pytest.mark.parametrize` (including `indirect=True` / partial indirect), and `pytest_plugins`.
- **Safe fail-open defaults**: Automatically falls back to the full test suite with an explicit reason when sentinel config files (`pyproject.toml`, `pytest.ini`, `setup.cfg`, lockfiles) or root `conftest.py` files containing `autouse` fixtures or pytest hooks (`pytest_configure`, `pytest_collection_modifyitems`, etc.) change.
- **Minimal runtime footprint**: Requires only `pytest>=7.0`, `typer>=0.12`, and the Python standard library; the core analyzer and built-in JSON-RPC 2.0 MCP stdio server use zero third-party dependencies.

---

## Installation
```bash
pip install pytest-astgraph
```

---

## Quickstart

### 1. Pytest Plugin
Select and run only the tests impacted by changes since `origin/main` (plus working tree edits):

```bash
pytest --astgraph --astgraph-diff origin/main --astgraph-explain
```

Or pass explicit changed files (no git required):

```bash
pytest --astgraph --astgraph-changed src/billing/tax.py,src/billing/checkout.py --astgraph-explain
```

Example output:

```text
astgraph: 1/42 static test items impacted across 1/12 files in 14.2ms [diff: origin/main, 1 changed file(s)]
...
------------------------------- astgraph summary -------------------------------
Selected 1/42 collected tests (41 skipped, 97.6% reduction) [parse: 13.8ms, select: 0.4ms]
Impact explanations:
  * tests/test_orders.py::test_checkout: src/billing/tax.py --(imports: calc_tax)--> src/billing/checkout.py --(fixture_imports: Cart)--> tests/conftest.py::base_cart --(fixture_param: base_cart)--> tests/conftest.py::cart_service --(fixture: cart_service in tests/conftest.py)--> tests/test_orders.py::test_checkout
```

Plugin flags:

- `--astgraph` — Enable AST impact selection (also implied by `--astgraph-diff` or `--astgraph-changed`).
- `--astgraph-diff=<ref>` — Git diff ref or range (e.g. `origin/main`, `HEAD~1`, `main..HEAD`).
- `--astgraph-changed=<csv>` — Comma-separated repo-relative changed file paths.
- `--astgraph-no-working-tree` — Ignore unstaged/untracked working tree files when using `--astgraph-diff`.
- `--astgraph-granularity={item,file}` — Select individual test items (default) or whole test files.
- `--astgraph-explain` — Show shortest impact path for every selected test.
- `--astgraph-fail-open` / `--no-astgraph-fail-open` — Toggle fail-open safety rules (enabled by default).
- `--astgraph-strict-dynamic` — Trigger fail-open when unresolved `importlib.import_module` / `__import__` calls exist.

### 2. Fast CLI (`astgraph`)
```bash
# JSON output with impact explanations for CI or scripts
astgraph select --diff HEAD~1 --explain --json

# Pipe selected pytest node IDs directly into pytest
pytest $(astgraph select --diff origin/main --paths-only)

# Explain why a specific test is impacted (or inspect all its upstream dependencies)
astgraph explain tests/test_orders.py::test_checkout --changed src/billing/tax.py
astgraph explain tests/test_orders.py::test_checkout

# Inspect graph statistics or export Graphviz DOT
astgraph stats --json
astgraph graph --format dot > deps.dot
```

### 3. Built-in MCP Server (`astgraph mcp`)
`pytest-astgraph` ships with a zero-dependency Model Context Protocol (MCP) stdio JSON-RPC 2.0 server exposing two tools:

- `select_affected_tests(repo_path, diff_ref, include_working_tree, explain, changed_files, granularity, fail_open)`
- `explain_test_impact(repo_path, changed_files, target, granularity)`

Add to your MCP client configuration (`.mcp.json` or `mcp.json`):

```json
{
  "mcpServers": {
    "pytest-astgraph": {
      "command": "astgraph",
      "args": ["mcp"]
    }
  }
}
```

---

## Configuration (`pyproject.toml`)
Optional configuration under `[tool.astgraph]`:

```toml
[tool.astgraph]
source_roots = ["src", "services/billing/src"]
fail_open = true
fail_open_on_root_conftest = true
fail_open_on_dynamic_imports = false
extra_sentinel_patterns = ["migrations/*.sql", "fixtures/schema.json"]
```

---

## Benchmarks
All numbers below were measured on Python 3.11 (Apple Silicon, cold runs with zero cache/DB) using `benchmarks/run_benchmark.py`.

For historical OSS git replays, each of the 20 most recent commits modifying both Python source/conftest files and test files is checked out; `pytest-astgraph` is given **only the non-test files** from the commit diff, and recall verifies whether every modified test file in that commit was selected.

| Repository                                                    | `.py` Files | Commits / Scenarios           | Median Cold Parse + Graph | Median Test Items Skipped | Peak Skipped | Ground-Truth Test File Recall |
|---------------------------------------------------------------|------------:|------------------------------:|--------------------------:|--------------------------:|-------------:|------------------------------:|
| `synthetic_monorepo` (6 packages, 7 `conftest.py`, 192 tests) | 124         | 20 scenarios                  | **13.5 ms**               | **98.4%** (95.8% files)   | 100.0%       | **100.0%**                    |
| [`encode/starlette`](https://github.com/encode/starlette)     | 84          | 20 real commits               | **153.1 ms**              | **24.1%** (14.5% files)   | 99.4%        | **100.0%** (22/22)            |
| [`pallets/werkzeug`](https://github.com/pallets/werkzeug)     | 142         | 20 real commits (3 fail-open) | **194.0 ms**              | **45.5%** (3.7% files)    | 98.9%        | **100.0%** (31/31)            |

Notice on `pallets/werkzeug`: file-level selection skips only 3.7% of files across core commits, whereas `pytest-astgraph`'s item-level symbol and fixture tracing skips **45.5% of test items** while preserving **100.0% recall** (31/31).

### Reproduce Benchmarks Locally
```bash
# Offline multi-package monorepo fixture benchmark (auto-cleans scratch dir)
python benchmarks/run_benchmark.py --mode synthetic

# Replay 20 real historical commits on any open-source repository
python benchmarks/run_benchmark.py --mode git --clone https://github.com/encode/starlette.git --commits 20
python benchmarks/run_benchmark.py --mode git --clone https://github.com/pallets/werkzeug.git --commits 20
```

---

## How It Works
`pytest-astgraph` follows three-layer Clean Architecture (`domain/`, `application/`, `presentation/`) with CQRS and an in-process `Mediator` — intentionally omitting `infrastructure/` and `repositories/` because the package has no database and uses only Python's standard library outside presentation frameworks (`pytest` and `typer`); see [docs/architecture.md](docs/architecture.md) for the layer map and dependency rule.

1. **Pure AST Parsing & Project Scanning (`domain/ast_parser.py` & `application/services/project_scanner.py`)**: Auto-detects `src/`, flat, and nested monorepo source roots; parses absolute/relative imports, `TYPE_CHECKING` guards, `__init__.py` re-export bindings, `mock.patch` / `monkeypatch.setattr` string targets, dynamic import calls, `conftest.py` fixtures (including `autouse`, custom `name=`, scope, hooks), `pytest_plugins`, `@pytest.mark.usefixtures`, `request.getfixturevalue`, and `@pytest.mark.parametrize` (handling `indirect`).
2. **Unified Graph, Serializers, & Fail-Open Domain Service (`domain/dependency_graph_domain_service.py` & `domain/graph_serializer.py`)**: Pure, zero-I/O dependency graph connecting source modules, symbol-aware `__init__.py` re-exports (avoiding barrel-file hub fan-out while still propagating direct `__init__.py` edits and wildcard/bare imports), directory-scoped `conftest.py` fixture hierarchies (including child shadowing & `super` overrides), fixture-to-fixture chains, fail-open policy evaluation, JSON/DOT serialization, and test items.
3. **CQRS & Stateless Selection (`application/queries/`, `application/commands/`, `application/mediator.py`, & `application/services/git_diff.py`)**: Reads changed files from `git diff --name-status` (tracking renames, deletions, staged/unstaged, and untracked files), dispatches commands and queries through `Mediator`, runs single-pass BFS reachability, and reconstructs shortest-path explanations.

---

## Development
See [CONTRIBUTING.md](CONTRIBUTING.md), [docs/architecture.md](docs/architecture.md), and [docs/testing.md](docs/testing.md) for architecture, coding, testing, commit, and documentation guidelines.

```bash
python -m venv .venv
.venv/bin/pip install -e ".[dev]"
.venv/bin/pre-commit install --hook-type pre-commit --hook-type commit-msg
.venv/bin/pytest --cov --cov-report=term-missing --cov-fail-under=100 --enforce-test-budget
.venv/bin/mypy src/pytest_astgraph
.venv/bin/pre-commit run --all-files
```

---

## License
MIT — Copyright (c) 2026 Alireza Hosseini.
