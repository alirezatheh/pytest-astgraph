# `pytest-astgraph`

![pytest-astgraph — Static Import + Fixture Graph Test Selection for pytest](https://raw.githubusercontent.com/alirezatheh/pytest-astgraph/main/docs/assets/social-preview.png)

[![CI](https://github.com/alirezatheh/pytest-astgraph/actions/workflows/ci.yml/badge.svg)](https://github.com/alirezatheh/pytest-astgraph/actions/workflows/ci.yml)
[![codecov](https://codecov.io/gh/alirezatheh/pytest-astgraph/branch/main/graph/badge.svg)](https://codecov.io/gh/alirezatheh/pytest-astgraph)
[![PyPI Version](https://img.shields.io/pypi/v/pytest-astgraph)](https://pypi.org/project/pytest-astgraph/)
[![Python Versions](https://img.shields.io/pypi/pyversions/pytest-astgraph)](https://pypi.org/project/pytest-astgraph/)

**Run only the pytest tests your change can affect. No coverage database or recorded run, works on a cold CI runner, explains why each test was picked, and ships an MCP server so coding agents stop running the whole suite.**

![pytest-astgraph unified Python import and pytest fixture dependency graph demo](https://raw.githubusercontent.com/alirezatheh/pytest-astgraph/main/docs/assets/hero-demo.png)

---

## Why `pytest-astgraph`?
Test-impact tools for Python fall into two families. Coverage-based tools record which code each test runs and need that recording to exist and stay fresh. Static tools read the source and need nothing, but usually stop at "this test file imports that module". `pytest-astgraph` is static, and goes one level deeper: it follows pytest fixtures and `conftest.py` scoping down to individual test functions.

| Tool                                                               | How it decides                       | Needs a recorded run | Selects                       | Explains why           | MCP server |
|--------------------------------------------------------------------|--------------------------------------|:--------------------:|-------------------------------|:----------------------:|:----------:|
| [`pytest-testmon`](https://github.com/tarpas/pytest-testmon)       | Runtime coverage                     | Yes (`.testmondata`) | Tests                         | No                     | No         |
| [`pytest-tia`](https://github.com/breadMSA/pytest-tia)             | Runtime coverage, per-test map       | Yes (coverage map)   | Tests (method-level)          | Yes                    | No         |
| [`pytest-impacted`](https://github.com/promptromp/pytest-impacted) | Static import graph + conftest rules | No                   | Test files                    | No                     | No         |
| [`snob`](https://github.com/alexpasmantier/snob)                   | Static import graph (Rust)           | No                   | Test files                    | No                     | No         |
| **`pytest-astgraph`**                                              | **Static imports + fixture graph**   | **No**               | **Test functions** (or files) | **Yes, shortest path** | **Yes**    |

- **No coverage DB to maintain or corrupt**: Works identically on cold GitHub Actions runners, fresh containers, and ephemeral git worktrees.
- **Unified Python + Pytest graph**: Understands both `from billing import compute_tax` re-exports through barrel `__init__.py` files *and* `conftest.py` directory-scoped fixtures, `autouse=True`, multi-hop fixture dependency chains, `@pytest.mark.usefixtures`, `@pytest.mark.parametrize` (including `indirect=True` / partial indirect), and `pytest_plugins`.
- **Safe fail-open defaults**: Automatically falls back to the full test suite with an explicit reason when sentinel config files (`pyproject.toml`, `pytest.ini`, `setup.cfg`, lockfiles), root `conftest.py` files containing `autouse` fixtures or pytest hooks (`pytest_configure`, `pytest_collection_modifyitems`, etc.), or non-Python files inside a package (templates, JSON, data files) change.
- **Minimal runtime footprint**: Requires only `pytest>=8.0`, `typer>=0.12`, and the Python standard library; the core analyzer and built-in JSON-RPC 2.0 MCP stdio server use zero third-party dependencies.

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

- `select_affected_tests(repo_path, diff_ref, include_working_tree, explain, changed_files, granularity, fail_open, verbose)`
- `explain_test_impact(repo_path, changed_files, target, granularity)`

Both tools are annotated as read-only, non-destructive, idempotent, and closed-world (`readOnlyHint`, `destructiveHint`, `idempotentHint`, `openWorldHint`), so MCP clients can call them without a confirmation prompt.

`select_affected_tests` returns a compact answer by default: an `action`, `run_full_suite`, and `pytest_args` (fully selected files collapse to their path, partially selected files expand to node IDs), plus counts and warnings. On `rich`, one changed file costs about 1.5k tokens instead of 9k for the full lists. Pass `verbose: true` for every selected and skipped item.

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
fail_open_on_package_data = true
extra_sentinel_patterns = ["migrations/*.sql", "fixtures/schema.json"]
```

---

## Benchmarks
![Share of test time skipped per change by pytest-astgraph, at test-function and test-file level, on five open-source repositories](https://raw.githubusercontent.com/alirezatheh/pytest-astgraph/main/docs/assets/benchmark-time-skipped.png)

A test selector is only useful if it never drops a test that would have failed. Instead of trusting commit history, `benchmarks/mutation_benchmark.py` creates ground truth:

1. Pick a random function in the library (not in tests) and insert `raise RuntimeError` as its first statement.
2. Run the **full** suite. Every test that newly fails is a test that must be selected. Failures that do not reproduce when the test runs alone (state leaked from an earlier test) are excluded.
3. Ask `pytest-astgraph` which tests to run for that one changed file, and check every failing test is among them.

Each repository got 40 mutants that its own suite catches (seed 0, default `pytest` options, no doctests). Measured on an Apple M4 Pro, Python 3.13.

| Repository                                                | Tests | Graph build | Mutants detected | Mutants with every failing test selected | Failing tests missed | Median tests skipped | Mean time skipped | Mean time skipped, file-level |
|-----------------------------------------------------------|------:|------------:|:----------------:|:----------------------------------------:|---------------------:|---------------------:|------------------:|------------------------------:|
| [`mahmoud/boltons`](https://github.com/mahmoud/boltons)   | 621   | 153 ms      | 40/40            | 40/40                                    | 0 of 235             | **97.5%**            | **93.9%**         | 93.8%                         |
| [`pallets/werkzeug`](https://github.com/pallets/werkzeug) | 1,016 | 238 ms      | 40/40            | 36/40                                    | 6 of 429             | 6.8%                 | **71.3%**         | 21.0%                         |
| [`Textualize/rich`](https://github.com/Textualize/rich)   | 981   | 324 ms      | 40/40            | 40/40                                    | 0 of 481             | 12.0%                | 28.3%             | 28.1%                         |
| [`pallets/click`](https://github.com/pallets/click)       | 2,707 | 204 ms      | 40/40            | 39/40                                    | 1 of 6,995           | 11.1%                | 17.3%             | 1.4%                          |
| [`encode/starlette`](https://github.com/encode/starlette) | 1,425 | 187 ms      | 40/40            | 40/40                                    | 0 of 2,720           | 0.0%                 | 11.4%             | 10.2%                         |

"Mutants detected" means at least one failing test was selected, so CI would still go red. "File-level" is the same selection rounded up to whole test files, which is what import-graph tools such as `pytest-impacted` and `snob` select. On `werkzeug` (71% vs 21%) and `click` (17% vs 1%), selecting individual test functions skips several times more test time than selecting whole files.

**What it misses, and why.** All 7 missed tests fall into two cases that static analysis cannot see:

- **Code run in a subprocess.** `werkzeug`'s reloader and live-server tests and `click`'s `python -bb` test start a new interpreter, so the code they exercise is not reachable through imports (6 of the 7).
- **Import-time failures through a package `__init__`.** When a module breaks at import time, every test that imports the package fails, including tests that never use that module. `pytest-astgraph` does not link every package import to every submodule, because that would select the whole suite for most changes; the broken import is still caught by the tests that use the module (1 of the 7: `werkzeug`'s `tests/test_security.py` failed to collect).

**Where it saves little.** The reduction depends on how coupled the library is. `starlette`'s tests all go through `TestClient`, which imports most of the framework. When static analysis cannot prove a test is unaffected, it runs it.

The write-up [Running only affected pytest tests: a mutation benchmark on 5 repos](https://alirezatheh.github.io/blog/mutation-testing-a-test-selector/) walks through the method, the misses, and a bug in `pytest-astgraph` that this benchmark found.

### Reproduce
```bash
git clone https://github.com/pallets/click.git && cd click
python -m venv .venv && .venv/bin/pip install -e . pytest -e /path/to/pytest-astgraph
.venv/bin/python /path/to/pytest-astgraph/benchmarks/mutation_benchmark.py \
    --repo . --package src/click --mutants 40 --seed 0 --output click.json
```

`benchmarks/run_benchmark.py` is also available to replay historical commits (`--mode git --clone <url>`) and to time a synthetic monorepo (`--mode synthetic`).

---

## How It Works
Everything is computed from the source on each run: no database, no cache, and no imports of your code. Contributors can find the layer map in [docs/architecture.md](docs/architecture.md).

1. **Pure AST Parsing & Project Scanning (`domain/ast_parser.py` & `application/queries/scan_project_query.py`)**: Auto-detects `src/`, flat, and nested monorepo source roots; parses absolute/relative imports, `TYPE_CHECKING` guards, `__init__.py` re-export bindings, `mock.patch` / `monkeypatch.setattr` string targets, dynamic import calls, `conftest.py` fixtures (including `autouse`, custom `name=`, scope, hooks), `pytest_plugins`, `@pytest.mark.usefixtures`, `request.getfixturevalue`, and `@pytest.mark.parametrize` (handling `indirect`).
2. **Unified Graph, Serializers, & Fail-Open Domain Service (`domain/dependency_graph_domain_service.py` & `domain/graph_serializer.py`)**: Pure, zero-I/O dependency graph connecting source modules, symbol-aware `__init__.py` re-exports (avoiding barrel-file hub fan-out while still propagating direct `__init__.py` edits and wildcard/bare imports), directory-scoped `conftest.py` fixture hierarchies (including child shadowing & `super` overrides), fixture-to-fixture chains, fail-open policy evaluation, JSON/DOT serialization, and test items.
3. **Pure CQRS & Stateless Selection (`application/queries/`, `application/commands/`, & `application/mediator.py`)**: Reads changed files via `GetGitChangedFilesQuery` (`git diff --name-status`, tracking renames, deletions, staged/unstaged, and untracked files), dispatches commands and queries through `Mediator`, runs single-pass BFS reachability, and reconstructs shortest-path explanations.

---

## Development
See [CONTRIBUTING.md](CONTRIBUTING.md), [docs/architecture.md](docs/architecture.md), [docs/testing.md](docs/testing.md), [CHANGELOG.md](CHANGELOG.md), and [SECURITY.md](SECURITY.md) for architecture, coding, testing, release, and security policies.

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
