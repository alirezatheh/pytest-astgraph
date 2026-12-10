# Testing

This guide defines how tests are structured, written, measured, and reviewed in `pytest-astgraph`.

---

## Workflow: Test-Driven Development
Every behavioral change follows the Red-Green-Refactor cycle:

1. **Red**: Write a focused test describing the desired behavior or reproducing the bug and verify that it fails for the expected reason before changing production code.
2. **Green**: Implement the cleanest change in production code that makes the test pass without breaking existing suites.
3. **Refactor**: Simplify both production and test code, removing duplication or unreachable branches while keeping the full suite green.

---

## Coverage: 100% Line and Branch
`pytest-astgraph` measures both statement and branch coverage (`branch = true` in `pyproject.toml`) and holds the package to **100% line and branch coverage**.

- **CI gate**: CI runs `.venv/bin/pytest --cov --cov-report=term-missing --cov-fail-under=100 --enforce-test-budget`.
- **No `fail_under` in `pyproject.toml`**: `[tool.coverage.report]` intentionally omits `fail_under` so running a single file or subset locally (`pytest tests/units/domain/test_dependency_graph_domain_service.py --cov`) is never blocked by a whole-package threshold.
- **Branch diff gate**: Run `local/devtools/diff_coverage.py` after a targeted or full `--cov` run to verify that every line and branch touched on the current branch is fully covered:
  ```bash
  .venv/bin/pytest --cov
  .venv/bin/python local/devtools/diff_coverage.py --base origin/main
  ```
- **Delete dead code instead of hiding it**: Do not paper over missing lines or half-taken branches with `# pragma: no cover`. If a test cannot reach a branch, question the branch and simplify or delete unreachable code. Only `if TYPE_CHECKING:` blocks are excluded in `pyproject.toml`.

---

## Per-Test Time Budget
Slow tests silently erode developer feedback loops. `tests/conftest.py` measures every test's wall-clock duration and holds each test to a default budget of **4 seconds** (configurable via `TEST_BUDGET_SECONDS`).

- **Always measured, optionally enforced**: Every pytest run reports any test exceeding `TEST_BUDGET_SECONDS`. Passing `--enforce-test-budget` turns any budget overrun into a test-suite failure; CI always passes `--enforce-test-budget`.
- **Shared setup is not charged to individual tests**: Session- and package-scoped fixture setup is timed separately and subtracted from whichever test happened to trigger it first, while function- and module-scoped setup counts against the test that owns it.
- **Excusing an unavoidably slow test**: Mark it with `@pytest.mark.slow("concrete reason explaining why it cannot run faster")` so the cost is explicit and reviewable. Never silence a slow test without stating why.

```bash
.venv/bin/pytest --enforce-test-budget
TEST_BUDGET_SECONDS=2 .venv/bin/pytest --enforce-test-budget
```

---

## Automatic Integration Marking
Tests under `tests/integration/` are automatically marked with `@pytest.mark.integration` during pytest collection by `tests/conftest.py`.

- **Never add `@pytest.mark.integration` by hand**: Deriving the marker from directory placement prevents marks from drifting out of sync with the filesystem.
- **Fast unit lane**: Run `.venv/bin/pytest -m "not integration"` (or `.venv/bin/pytest tests/units/`) to execute only isolated unit tests.
- **Integration lane**: Run `.venv/bin/pytest -m integration` (or `.venv/bin/pytest tests/integration/`) to execute subprocess `git`, CLI, pytest `pytester`, and MCP stdio workflows.

---

## Mirrored Test Layout
`tests/units/` and `tests/integration/` mirror `src/pytest_astgraph/` down the directory tree:

```text
src/pytest_astgraph/                        tests/units/                                tests/integration/
├── __init__.py                             ├── test_package.py                         │
├── __main__.py                             ├── test_di.py                              │
├── di.py                                   │                                           │
├── domain/                                 ├── domain/                                 │
│   ├── enums.py                            │   ├── test_architecture_boundaries.py     │
│   ├── exceptions.py                       │   ├── test_dependency_graph_domain_service.py
│   ├── module.py                           │   └── test_selection.py                   │
│   ├── selection.py                        │                                           │
│   └── dependency_graph_domain_service.py  │                                           │
├── application/                            ├── application/                            ├── application/
│   ├── mediator.py                         │   ├── test_mediator.py                    │   └── queries/
│   ├── commands/                           │   ├── commands/                           │       └── test_select_affected_tests_query.py
│   ├── queries/                            │   ├── queries/                            │
│   ├── interfaces/                         │   ├── interfaces/                         │
│   └── repositories/                       │   └── repositories/                       │
├── infrastructure/                         ├── infrastructure/                         ├── infrastructure/
│   ├── services/                           │   ├── services/                           │   └── services/
│   └── repositories/                       │   └── repositories/                       │       └── test_git_diff_reader.py
└── presentation/                           └── presentation/                           └── presentation/
    ├── cli.py                                  ├── test_cli.py                             ├── test_cli.py
    ├── plugin.py                               └── test_mcp_server.py                      ├── test_mcp_server.py
    └── mcp_server.py                                                                       └── test_plugin.py
```

Placement is enforced by `.venv/bin/python local/precommit/check_test_layout.py` and the `test-layout` pre-commit hook.

---

## Style and Design Rules

### Plain Module-Level Functions and AAA Structure
- Write plain `def test_...(...) -> None:` functions with PEP 484 type hints and Google-style docstrings.
- Never wrap tests in `class Test...` containers; group related tests by name prefix or split them across modules, and share setup via fixtures in `conftest.py`.
- Follow Arrange, Act, Assert (AAA) with descriptive names stating both scenario and expected outcome (for example, `test_select_triggers_fail_open_on_root_conftest_hooks`).

### No Hand-Written Test Doubles
- Never build bespoke `_Fake*`, `_Stub*`, or `Mock*` classes in tests.
- Construct real domain and infrastructure objects (`AstSourceParser`, `GitDiffReader`, `DependencyGraph`, `build_graph`, `select_affected_tests`, `explain_test_impact`, `handle_request`), real temporary directories via `tmp_path`, real `git` repositories, and real pytest sessions via `pytester`.
- When testing an external error condition that real fixtures cannot reliably trigger (such as a missing `git` binary or unreadable file), patch only that narrow external boundary with `monkeypatch` and add a standalone comment above explaining why.

---

## Complexity and Mutation Testing

### Cyclomatic Complexity Report
`local/devtools/complexity_report.py` runs Radon cyclomatic complexity analysis across `src/` (excluding `tests/`) and writes both `complexity.json` and a human-readable `complexity-top20.md` summary:

```bash
.venv/bin/python local/devtools/complexity_report.py --output .complexity-report
```

CI executes this script to ensure the report stays healthy. Use the top-20 table as an advisory signal to spot functions that should be decomposed before they accumulate fragile branches.

### Advisory Mutation Testing
100% coverage confirms that every line and branch executed, not that assertions would catch subtle logic mutations (flipped comparisons, off-by-one slices, swapped defaults). For high-impact changes in `domain/dependency_graph_domain_service.py`, `infrastructure/services/ast_source_parser.py`, or `application/queries/select_affected_tests_query.py`, run mutation testing (for example with `mutmut`) locally as an advisory check and strengthen any assertion that allows a realistic mutant to survive.

---

## Review Checklist
- [ ] Every behavior change has focused tests that fail without the change
- [ ] Tests mirror `src/pytest_astgraph/` under `tests/units/` or `tests/integration/` (`check_test_layout.py` passes)
- [ ] No hand-written `@pytest.mark.integration` decorators anywhere in `tests/`
- [ ] Plain module-level functions with PEP 484 annotations, Google-style docstrings, and AAA structure (no `class Test...` containers)
- [ ] Zero hand-written test doubles (`_Fake*`, `_Stub*`, `Mock*`)
- [ ] `.venv/bin/pytest --cov --cov-report=term-missing --cov-fail-under=100 --enforce-test-budget` exits `0`
- [ ] `.venv/bin/python local/devtools/diff_coverage.py --base origin/main` reports zero uncovered additions
- [ ] `.venv/bin/mypy src/pytest_astgraph` and `.venv/bin/pre-commit run --all-files` exit `0`
