---
name: write-tests
description: Add or update tests for pytest-astgraph following CONTRIBUTING.md — choosing units vs. integration, mirroring src/, writing plain-function AAA tests against real objects, and closing line and branch coverage gaps.
---

# Adding Tests for a Change

[CONTRIBUTING.md](CONTRIBUTING.md) sets the repository's testing rules. This skill lays out the practical order of steps for adding or updating tests in `pytest-astgraph`.

Prefer writing the test first when reproducing a bug or defining a new edge case so the API ergonomics are exercised immediately.

---

## Step 1 — Choose the Right Suite
| What the test exercises                                                                                            | Suite                |
|--------------------------------------------------------------------------------------------------------------------|----------------------|
| Pure parsing, graph traversal, path matching, config loading, or helper logic                                      | `tests/units/`       |
| Real git repositories (`git diff`), Typer CLI invocations, pytest `pytester` runs, or MCP JSON-RPC stdio workflows | `tests/integration/` |

---

## Step 2 — Place the File Where Its Subject Lives
`tests/units/` and `tests/integration/` mirror `src/pytest_astgraph/` down the directory tree:
- Tests for `src/pytest_astgraph/parser.py` go in `tests/units/test_parser.py` (or another `tests/units/test_*.py` file).
- Integration tests for `src/pytest_astgraph/cli.py` go in `tests/integration/test_cli.py`.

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

### Prefer Real Objects over Hand-Written Doubles
- Use real `parse_project`, `build_graph`, `DependencyGraph`, `select_affected_tests`, `FailOpenConfig`, `handle_request`, `tmp_path` directories, real `git init` / `git commit` repos, and pytest's `pytester` fixture instead of fake classes.
- Only patch a narrow external boundary (such as simulating a missing `git` executable) on a real call with `monkeypatch`, and add a standalone comment above explaining why.
- Never patch the unit under test to fake its own behavior.

---

## Step 4 — Verify Coverage and Linters
Run pytest with branch coverage enabled:

```bash
.venv/bin/pytest --cov --cov-report=term-missing
```

`pyproject.toml` sets `branch = true` and `skip_covered = true`, so any file omitted from the report is already at 100% line and branch coverage. Treat remaining missing lines and partial branches as a checklist: either cover real edge cases or simplify unreachable dead branches instead of hiding them with unjustified exclusions.

Also run type checks and pre-commit hooks before finishing:

```bash
.venv/bin/mypy src/pytest_astgraph
.venv/bin/pre-commit run --all-files
```

---

## Review Checklist
- [ ] Every new or changed behavior has a test that fails without the change
- [ ] Plain module-level functions with PEP 484 type hints and Google-style docstrings
- [ ] AAA structure and behavior-oriented test names
- [ ] Real objects and fixtures used instead of hand-written doubles
- [ ] Test files sit in `tests/units/` or `tests/integration/` mirroring `src/pytest_astgraph/`
- [ ] `.venv/bin/pytest --cov --cov-report=term-missing` passes with missing lines and branches closed
- [ ] `.venv/bin/pre-commit run --all-files` exits 0
