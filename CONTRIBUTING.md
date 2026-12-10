# Contributing

---

## Guidelines
The primary goal of these guidelines is to keep the codebase readable, consistent, and maintainable. Interpret them in the spirit in which they are written rather than treating them as mechanical bureaucracy.

### General
For all code files we use a maximum line length of `88`.

### Markdown
- Text lines in Markdown files do not have a maximum line length — do not hard-wrap prose lines (let editors and viewers soft-wrap them).
- Avoid manual tables of contents; GitHub generates one automatically.
- Headings use Title Case: capitalize every word, and keep minor words (`a`, `an`, `and`, `as`, `at`, `by`, `for`, `from`, `in`, `of`, `on`, `or`, `the`, `to`, `with`) lowercase unless they are the first or last word. Inline code spans, package names (`pytest_astgraph`, `pytest-astgraph`), identifiers, acronyms, and single-letter words preserve their casing.
- Use `-` for bullet points.
- Use `*` for italic text and `**` for bold text.
- Use `>` for notes.
- Place a single horizontal rule (`---`) before every `##` heading, with one empty line before the rule.
- Place one empty line before every `##+` heading and zero empty lines immediately after it.
- Keep tables aligned with single-space cell padding:
  ```markdown
  | Name  | Description         |
  | ----- | ------------------- |
  | `foo` | Does something      |
  | `bar` | Does something else |
  ```

### Git

#### Commit Messages
- Use the present tense ("Add the feature", not "Added the feature").
- Use the imperative mood ("Move the helper to...", not "Moves the helper to...").
- Do not use conventional-commit prefixes (`feat:`, `fix:`, etc.) or automated attribution trailers.

#### Branch Names
- Use lowercase names separated by `-`, such as `improve-selector` or `fix-star-imports`.

#### Pull Requests
- Open pull requests against `main`. Never commit directly to `main`.
- Choose a descriptive branch name because it appears in the merge history.
- If a pull request closes an issue, include `Fix #<issue-number>` in the description.
- Provide clear context on why the change is needed and verify all CI checks pass.
- When reviewing a pull request, run the code and test suite locally rather than relying on reading the diff alone.

### Python
- Follow **The Zen of Python** ([PEP 20](https://peps.python.org/pep-0020/)) and prefer built-in types (`list`, `dict`, `set`, `tuple`, `frozenset`, `type`) over deprecated `typing` aliases.
- Format code with [Black](https://github.com/psf/black) (`--preview --enable-unstable-feature=string_processing`) and sort imports with `isort` (`--profile=black`).
- Annotate all functions and methods with [PEP 484](https://peps.python.org/pep-0484/) type hints. `mypy --strict` runs against `src/pytest_astgraph`.
- Do not use `from __future__ import annotations`. Write standard type annotations directly and quote forward references when needed.
- Keep comments and docstrings within a maximum line length of `79`.
- Wrap long strings in code at `88` characters and long comment or docstring lines at `79` characters.
- Do not use inline comments; place explanatory comments on their own line above the code (exceptions: `# noqa`, `# nosec`, `# type: ignore`, `# pragma`).
- Document all public modules, classes, functions, and methods using [Google-style docstrings](https://google.github.io/styleguide/pyguide.html#38-comments-and-docstrings).
- When defining an abstract interface (`ABC`), write the full docstring (summary, `Args`, `Returns`, `Raises`) on the abstract method; concrete overrides carry `"""Implementation of abstract method."""` with any implementation notes placed as standalone comments inside the body.
- Wrap parameter and entity names in single backticks (`` `name` ``) in docstrings and comments.
- Use absolute imports for local modules under `src/` (for example, `from pytest_astgraph.domain.dependency_graph_domain_service import DependencyGraph`).
- Follow the Clean Architecture layer boundaries documented in [docs/architecture.md](docs/architecture.md): `domain/` imports only pure standard library modules with zero filesystem or subprocess I/O, `application/` imports only `domain/` and stdlib (CQRS commands, queries, `Mediator`, and stdlib helpers under `application/services/`), and `presentation/` dispatches requests via `Mediator` without importing `application/services/`. There is no `infrastructure/` or `repositories/` layer because `pytest-astgraph` has no database and uses no third-party runtime libraries outside presentation.
- Use `pathlib` instead of `os.path`.
- Use `os.getenv` instead of reading from `os.environ`.
- Use [Typer](https://typer.tiangolo.com/) for CLI tools instead of `argparse` or `click` (stdlib-only hook and devtool scripts under `local/precommit/` and `local/devtools/` are exempt).
- Never start a Python file with a shebang (`#!/usr/bin/env python3`); entrypoints run via `python -m` or console scripts.
- Never keep an empty `__init__.py`. Either give it real content or include `"""NOTE: Do not remove this file."""`; otherwise omit it.
- Prefer keyword arguments when the passed variable name differs from the parameter name:
  ```python
  def foo(bar: str) -> None:
      pass

  bar = "hello"
  foo(bar)

  something = "hello"
  foo(bar=something)
  ```
- Use lazy `%s` formatting in `logging` calls rather than f-strings, `.format()`, or eager `%` interpolation:
  ```python
  logger.info("Updated %s from %s.", target, source)
  ```

### Testing
See [docs/testing.md](docs/testing.md) for the complete TDD workflow, 100% line and branch coverage gate, per-test time budget, automatic `@pytest.mark.integration` marking, complexity tracking, and review checklist.

- All behavior changes must include tests that fail without the change.
- Organize tests under `tests/units/` and `tests/integration/` mirroring `src/pytest_astgraph/` down the directory tree. Run `.venv/bin/python local/precommit/check_test_layout.py` to check placement.
- Never add `@pytest.mark.integration` by hand; `tests/conftest.py` applies it automatically to every test under `tests/integration/`.
- Write plain module-level test functions with PEP 484 annotations and Google-style docstrings. Never group tests inside `class Test...` containers; put shared setup in `conftest.py` fixtures.
- Structure tests using Arrange, Act, Assert (AAA) with descriptive names that state the scenario and expected behavior.
- Use real objects (`parse_python_source`, `scan_project`, `get_changed_files`, `DependencyGraph`, `select_affected_tests`, temporary git repos via `tmp_path`, pytest's `pytester`) instead of hand-written doubles. Only patch narrow external boundaries when unavoidable, with a standalone comment explaining why.
- Cover 100% of lines and branches cleanly within the per-test time budget:
  ```bash
  .venv/bin/pytest --cov --cov-report=term-missing --cov-fail-under=100 --enforce-test-budget
  .venv/bin/python local/devtools/diff_coverage.py --base origin/main
  ```

### Visual Studio Code
Install the official **Black Formatter**, **Flake8**, and **isort** extensions. Generate workspace settings from `.pre-commit-config.yaml` and `local/agents/permissions.yaml` with:

```bash
.venv/bin/python local/precommit/generate_vscode_settings.py
```

---

## Development

### Setting up the Environment
The default development Python version is pinned in `.python-version` (Python 3.14), while the package declares compatibility with Python 3.11+ and is tested in CI on Python 3.11 through 3.14. Create a virtual environment and install the package with development dependencies:

```bash
python3.14 -m venv .venv
.venv/bin/pip install -e ".[dev]"
```

Run tests, coverage, and type checks directly through `.venv/bin/`:

```bash
.venv/bin/pytest --cov --cov-report=term-missing --cov-fail-under=100 --enforce-test-budget
.venv/bin/mypy src/pytest_astgraph
.venv/bin/python local/devtools/diff_coverage.py --base origin/main
.venv/bin/python local/devtools/complexity_report.py --output .complexity-report
```

### Pre-Commit Hooks
Most guidelines are enforced automatically by pre-commit hooks defined in `.pre-commit-config.yaml`.

Install the git hooks (including the `commit-msg` hook):

```bash
.venv/bin/pre-commit install
.venv/bin/pre-commit install --hook-type commit-msg
```

Run all hooks across the repository:

```bash
.venv/bin/pre-commit run --all-files
```

### Agent Customization Files
Canonical coding-agent instructions, slash commands, skills, roles, and command allow-lists live under `local/agents/`. Tool-specific files rendered by `local/precommit/generate_agent_files.py` are gitignored so there is only one source of truth to maintain.

Regenerate them after cloning or editing anything under `local/agents/`:

```bash
.venv/bin/python local/precommit/generate_agent_files.py --quiet
```

The `agent-files` and `vscode-settings` pre-commit hooks keep both sets of generated files up to date automatically.
