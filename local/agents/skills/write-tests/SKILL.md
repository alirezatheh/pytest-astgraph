---
name: write-tests
description: Add or update tests for pytest-astgraph following CONTRIBUTING.md — choosing units vs. integration, mirroring src/, writing plain-function AAA tests against real objects, and closing line and branch coverage gaps.
---

# Adding Tests for a Change

[docs/testing.md](docs/testing.md) and [CONTRIBUTING.md](CONTRIBUTING.md) set the repository's testing rules. This skill lays out the practical order of steps for adding or updating tests in `pytest-astgraph`.

Prefer writing the test first (Red-Green-Refactor) when reproducing a bug or defining a new edge case so the API ergonomics are exercised immediately.

---

## Step 1 — Choose the Right Suite
| What the test exercises                                                                                            | Suite                |
|--------------------------------------------------------------------------------------------------------------------|----------------------|
| Pure domain graph, models, architecture boundaries, application orchestration, parser, or presentation helpers     | `tests/units/`       |
| Real git repositories (`git diff`), Typer CLI invocations, pytest `pytester` runs, or MCP JSON-RPC stdio workflows | `tests/integration/` |

Tests under `tests/integration/` receive `@pytest.mark.integration` automatically from `tests/conftest.py` — never add it by hand.

---

## Step 2 — Place the File Where Its Subject Lives
`tests/units/` and `tests/integration/` mirror `src/pytest_astgraph/` down the directory tree:
- Tests for `src/pytest_astgraph/domain/dependency_graph_domain_service.py` go in `tests/units/domain/test_dependency_graph_domain_service.py`.
- Tests for `src/pytest_astgraph/domain/ast_parser.py` go in `tests/units/domain/test_ast_parser.py`.
- Tests for `src/pytest_astgraph/application/queries/scan_project_query.py` go in `tests/units/application/queries/test_scan_project_query.py`.
- Integration tests for `src/pytest_astgraph/presentation/cli.py` go in `tests/integration/presentation/test_cli.py`.

Run the layout check to confirm placement:

```bash
.venv/bin/python local/precommit/check_test_layout.py
```

---

## Step 3 — Write Plain-Function AAA Tests

### Plain Functions, AAA, Descriptive Names
- Write module-level `def test_...(...) -> None:` functions only. Never use `class Test...` containers.
- Structure each test as Arrange, Act, Assert with blank lines separating the phases where helpful.
- Name tests after the scenario and expected behavior (for example, `test_select_triggers_fail_open_when_conftest_changes`), not `test_select_2`.
- Put shared setup in `conftest.py` fixtures rather than class attributes or helper methods.

### No Hand-Written Test Doubles
- Use real `parse_python_source`, `scan_project`, `get_changed_files`, `DependencyGraph`, `build_graph`, `select_affected_tests`, `explain_test_impact`, `FailOpenConfig`, `handle_request`, `tmp_path` directories, real `git init` / `git commit` repos, and pytest's `pytester` fixture instead of `_Fake*`/`_Stub*`/`Mock*` classes.
- Only patch a narrow external boundary (such as simulating a missing `git` executable) on a real call with `monkeypatch`, and add a standalone comment above explaining why.
- Never patch the unit under test to fake its own behavior.

---

## Step 4 — Verify 100% Coverage, Budget, and Linters
Run pytest with 100% branch coverage and the per-test time budget enabled:

```bash
.venv/bin/pytest --cov --cov-report=term-missing --cov-fail-under=100 --enforce-test-budget
.venv/bin/python local/devtools/diff_coverage.py --base origin/main
```

`pyproject.toml` sets `branch = true` and `skip_covered = true` (without a global `fail_under`, so targeted runs stay convenient). Treat remaining missing lines and partial branches as a checklist: cover real edge cases or delete genuinely unreachable dead code instead of hiding behind `# pragma: no cover`.

Also run type checks and pre-commit hooks before finishing:

```bash
.venv/bin/mypy src/pytest_astgraph
.venv/bin/pre-commit run --all-files
```

---

## Review Checklist
- [ ] Every new or changed behavior has a test that fails without the change
- [ ] Plain module-level functions with PEP 484 type hints and Google-style docstrings (no `class Test...`)
- [ ] AAA structure and behavior-oriented test names
- [ ] No hand-written test doubles and no hand-written `@pytest.mark.integration` marks
- [ ] Test files sit in `tests/units/` or `tests/integration/` mirroring `src/pytest_astgraph/`
- [ ] `.venv/bin/pytest --cov --cov-report=term-missing --cov-fail-under=100 --enforce-test-budget` passes
- [ ] `.venv/bin/python local/devtools/diff_coverage.py --base origin/main` passes
- [ ] `.venv/bin/pre-commit run --all-files` exits 0
