# Working Notes for Coding Agents

`pytest-astgraph` is a static AST dependency graph and change-impact test selector for Python projects structured under three-layer Clean Architecture (`domain/`, `application/`, `presentation/`). It has no `infrastructure/` or `repositories/` layer because there is no database and no third-party runtime library outside presentation (`pytest` and `typer`). It ships a pytest plugin (`pytest_astgraph.presentation.plugin`), a Typer CLI (`pytest_astgraph.presentation.cli`), an MCP stdio server (`pytest_astgraph.presentation.mcp_server`), and a benchmark harness (`benchmarks/run_benchmark.py`). Read [README.md](README.md), [docs/architecture.md](docs/architecture.md), [docs/testing.md](docs/testing.md), and [CONTRIBUTING.md](CONTRIBUTING.md) before making changes.

---

## Commands Cheat Sheet
| Task                       | Command                                                                                       |
|----------------------------|-----------------------------------------------------------------------------------------------|
| Run all tests              | `.venv/bin/pytest`                                                                            |
| Run unit tests only        | `.venv/bin/pytest -m "not integration"`                                                       |
| Run integration tests only | `.venv/bin/pytest -m integration`                                                             |
| Run CI coverage & budget   | `.venv/bin/pytest --cov --cov-report=term-missing --cov-fail-under=100 --enforce-test-budget` |
| Check diff branch coverage | `.venv/bin/python local/devtools/diff_coverage.py --base origin/main`                         |
| Check complexity report    | `.venv/bin/python local/devtools/complexity_report.py --output .complexity-report`            |
| Type check package         | `.venv/bin/mypy src/pytest_astgraph`                                                          |
| Run all linters and hooks  | `.venv/bin/pre-commit run --all-files`                                                        |
| Check test layout          | `.venv/bin/python local/precommit/check_test_layout.py`                                       |
| Regenerate agent files     | `.venv/bin/python local/precommit/generate_agent_files.py --quiet`                            |
| Regenerate editor settings | `.venv/bin/python local/precommit/generate_vscode_settings.py --quiet`                        |
| Run CLI directly           | `.venv/bin/astgraph --help`                                                                   |
| Commit                     | use the **`/commit`** custom command                                                          |
| Open a PR                  | use the **`/create_pr`** custom command (current branch to `main`)                            |

---

## Hard Rules
- **Plain, human commit messages and PR descriptions.** Use an imperative, present-tense summary line with no conventional-commit prefixes (`feat:`, `fix:`, etc.) and no automated attribution trailers. The `git-commit-message-guidelines` pre-commit hook rejects past-tense or third-person openers (`Added...`, `Fixes...`).
- **Respect Clean Architecture boundaries.** Follow [docs/architecture.md](docs/architecture.md): `domain/` imports only pure stdlib with zero filesystem or subprocess I/O, `application/` imports only `domain/` and stdlib using pure CQRS (`commands/`, `queries/`, and `Mediator` — no `application/services/`), and `presentation/` dispatches via `Mediator`. Never add fake `infrastructure/`, `repositories/`, `application/services/`, or `di.py` layers for stdlib code. Verified by `tests/units/domain/test_architecture_boundaries.py`.
- **No inline comments.** Comments go on their own line above the code, never trailing on the same line (exceptions: `# noqa`, `# nosec`, `# type: ignore`, `# pragma`). Enforced by `no-inline-comments`.
- **Python file guidelines.** The `python-file-guidelines` hook rejects shebangs, empty `__init__.py` files (use `"""NOTE: Do not remove this file."""` when an empty marker must stay), `from __future__ import annotations`, `argparse`/`click` outside `local/precommit/` and `local/devtools/` (use Typer instead), `os.path` (use `pathlib`), `os.environ` reads (use `os.getenv`), relative imports outside `tests/`, deprecated `typing` generics (`List`/`Dict`/`Set`/`Tuple`/`FrozenSet`/`Type` — use built-ins), and eager formatting in `logging` calls (use lazy `%s`).
- **No max line length in Markdown.** The `88`/`79` line-length limits apply to Python code, comments, and docstrings only. Never hard-wrap prose lines in Markdown files; keep each paragraph, list item, or blockquote paragraph on a single line. Enforced by `markdown-guidelines`.
- **Tests mirror `src/` and reach 100% line and branch coverage.** `tests/units/` and `tests/integration/` mirror `src/pytest_astgraph/` down the directory tree (enforced by `test-layout`), `@pytest.mark.integration` is applied automatically by `tests/conftest.py` (never write it by hand), and every test respects the per-test time budget (`--enforce-test-budget`). See [docs/testing.md](docs/testing.md).
- **Plain test functions, never `class Test...` containers.** Group related tests by name prefix or split across files, and put shared setup in `conftest.py` fixtures.
- **No hand-written test doubles.** Construct real `parse_python_source`, `scan_project`, `get_changed_files`, `DependencyGraph`, `select_affected_tests`, and `explain_test_impact` calls, build temporary git repositories via `tmp_path`, and run real pytest `pytester` suites rather than bespoke `_Fake*`/`_Stub*`/`Mock*` classes. Only patch a single narrow external boundary when needed, and explain why in a standalone comment.
- **Google-style docstrings and PEP 484 type hints.** Enforced by `flake8` with `flake8-docstrings` (`--max-doc-length=79`) and `flake8-annotations`, plus `mypy --strict` on `src/pytest_astgraph`.
- **Keep MCP stdout strictly clean.** `pytest_astgraph.presentation.mcp_server` communicates over newline-delimited JSON-RPC on `stdout`; never print logs or diagnostics to `stdout` on the `mcp` path.
- **Pre-commit auto-fixers vs. hard failures.** `black`, `isort`, `end-of-file-fixer`, `trailing-whitespace`, `pretty-format-json`, and `markdown-guidelines` rewrite files and report non-zero on the pass that modified files — rerun until clean. `flake8`, `bandit`, `detect-secrets`, `no-inline-comments`, `python-file-guidelines`, `test-layout`, and `git-branch-name-guidelines` report real source issues to fix.
- **Never commit directly to `main`.** Work on a lowercase hyphen-separated branch (e.g., `improve-selector`) and open a PR into `main`. `no-commit-to-branch` enforces this.
- **Never use `source`/`.` in Bash commands.** Call virtual environment binaries directly by path (e.g., `.venv/bin/pytest`, `.venv/bin/pre-commit`).
- **Edit canonical sources in `local/agents/`, never generated copies.** `AGENTS.md`, `CLAUDE.md`, `.github/copilot-instructions.md`, `.github/prompts/`, `.github/skills/`, `.github/agents/`, `.claude/`, and `.cursor/` are gitignored output of `local/precommit/generate_agent_files.py`.
- **`.vscode/settings.json` is generated.** Edit `.pre-commit-config.yaml`, `local/agents/permissions.yaml`, or `local/precommit/generate_vscode_settings.py`, then regenerate.

---

## Repo Layout
```
src/pytest_astgraph/
  domain/              pure value objects, enums, exceptions, AST/TOML parser, graph serializer, and dependency graph domain service (zero I/O)
  application/         Mediator and pure CQRS commands/queries (project scan, git diff, graph, selection, impact explanation, export)
  presentation/        Typer CLI, pytest plugin, and MCP JSON-RPC stdio server
tests/units/           fast isolated unit tests mirroring src/pytest_astgraph/
tests/integration/     end-to-end tests auto-marked with @pytest.mark.integration
docs/                  architecture.md and testing.md guides
benchmarks/            benchmark harness comparing full suites against astgraph selection
local/devtools/        diff_coverage.py and complexity_report.py quality tools
local/precommit/       custom pre-commit checks plus agent-file and VS Code generators
local/agents/          canonical instructions, commands, roles, skills, and permissions
```
