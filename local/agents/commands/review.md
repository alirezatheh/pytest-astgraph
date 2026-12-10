---
description: Review a pull request or branch for logical, architectural, code quality, testing, and documentation issues against CONTRIBUTING.md
argument-hint: [PR number or URL, and/or what to focus on]
---

Review a pull request or branch end to end. Check logic (both high-level design and edge cases), Clean Architecture boundaries, code quality, tests, and documentation against [CONTRIBUTING.md](CONTRIBUTING.md), [docs/architecture.md](docs/architecture.md), [docs/testing.md](docs/testing.md), and [README.md](README.md).

This is a read-only review of the code. Do not edit source files or commit fixes.

$ARGUMENTS

---

## 1. Establish What Is Under Review
Work out the diff first:
- If given a PR number or URL, run `gh pr view <pr> --json title,body,headRefName,baseRefName` and `gh pr diff <pr>`.
- Otherwise check for a PR on the current branch with `gh pr view --json ...`; if none exists, review the branch with `git log --oneline origin/main..HEAD` and `git diff origin/main...HEAD`.
- Always use three-dot diff (`origin/main...HEAD`) so unrelated changes on `main` are excluded.

Read the full diff and open the surrounding code of modified files to confirm callers, invariants, and contracts.

---

## 2. Big-Picture Logic
- Does the change solve the stated problem cleanly, without over-complicating or special-casing where a general fix fits?
- Verify Clean Architecture boundaries ([docs/architecture.md](docs/architecture.md)): `domain/` imports only pure stdlib with zero filesystem or subprocess I/O, `application/` uses pure CQRS (`commands/`, `queries/`, `Mediator` with no `application/services/`) and never imports `presentation/`, `presentation/` dispatches through `Mediator`, and no fake `infrastructure/`, `repositories/`, or `di.py` layer exists for stdlib code.
- Trace callers and downstream consumers across `domain`, `application`, `presentation`, and the top-level package facade (`__init__.py`).
- Check backward compatibility for flat public imports, CLI flags, pytest options, `pyproject.toml` config keys, JSON/DOT output shapes, and MCP JSON-RPC schemas.
- Verify fail-open safety: any failure to parse or resolve a changed file must never silently skip impacted tests.

---

## 3. Small-Picture Logic
- Off-by-one errors, inverted conditions, line-range overlaps, and stale cache assumptions.
- Boundary and empty cases: empty repos, deleted files, syntax errors, circular imports, star imports, unmapped symbols, missing git binaries, and empty diffs.
- Error handling: over-broad `except`, swallowed errors, or unsafe subprocess arguments.
- Clean stdio handling: `astgraph mcp` must emit only valid JSON-RPC lines to `stdout`.

---

## 4. Code Quality
Check both what pre-commit catches and what only human review spots (cohesion, naming, dead code, misleading comments):
- Maximum line length `88` for code and `79` for comments and docstrings.
- PEP 484 type hints everywhere (`mypy --strict`) and Google-style docstrings on all public symbols.
- No inline comments (`# noqa`, `# nosec`, `# type: ignore`, `# pragma` excepted).
- `pathlib` over `os.path`, `os.getenv` over `os.environ`, built-in generic types, Typer for CLIs, absolute imports in `src/`, and lazy `%s` logging.
- No shebangs and no empty `__init__.py` files.
- Security: verify `bandit` findings and scrutinize any `# nosec` comment for genuine justification.

---

## 5. Tests and Documentation
- Every behavior change has focused tests that fail without the change, following [docs/testing.md](docs/testing.md).
- Tests sit under `tests/units/` or `tests/integration/` mirroring `src/pytest_astgraph/`, checked by `local/precommit/check_test_layout.py`, with no hand-written `@pytest.mark.integration` marks.
- Plain module-level functions with AAA structure and descriptive names — no `class Test...` containers and no hand-written test doubles (`_Fake*`, `_Stub*`, `Mock*`).
- 100% line and branch coverage passes (`--cov-fail-under=100 --enforce-test-budget`) and `diff_coverage.py` reports zero uncovered additions; check `complexity_report.py` for sudden complexity jumps.
- `README.md`, `CONTRIBUTING.md`, `docs/architecture.md`, and `docs/testing.md` reflect any changed options, layers, or rules, and pass `markdown-guidelines`.
- Generated agent files and `.vscode/settings.json` were not hand-edited or tracked.
- Commit messages and PR descriptions use imperative present tense with no automated attribution trailers.

---

## 6. Verify by Running
Call virtual environment binaries directly by path (never `source .venv/bin/activate`):
- `.venv/bin/pre-commit run --from-ref origin/main --to-ref HEAD`
- `.venv/bin/mypy src/pytest_astgraph`
- `.venv/bin/pytest --cov --cov-report=term-missing --cov-fail-under=100 --enforce-test-budget`
- `.venv/bin/python local/devtools/diff_coverage.py --base origin/main`
- `.venv/bin/python local/devtools/complexity_report.py --output .complexity-report`

Exercise modified CLI subcommands, plugin hooks, or MCP tools directly on small fixtures to confirm real end-to-end behavior.

---

## 7. Report Findings
Group findings by severity — **Blocking** (correctness, fail-open bugs, security, broken contracts), **Should fix** (maintainability, missing edge-case coverage, guideline violations), and **Nitpick (optional)** — citing exact file paths and line numbers with concrete replacements. Note anything you could not verify.
