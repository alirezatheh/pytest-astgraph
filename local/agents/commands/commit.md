---
description: Lint the whole repo to a clean pass, then commit changed files with a plain imperative commit message
argument-hint: [optional context about the change]
---

Run the full commit workflow for this repository. Do not skip steps, do not use `git commit --no-verify` or `--no-gpg-sign`, and do not amend an existing commit.

---

## 1. Lint the Whole Codebase to a Clean Pass
Call `.venv/bin/pre-commit` directly by path — never use `source .venv/bin/activate`:

```sh
.venv/bin/pre-commit run --all-files
```

Several hooks auto-fix files in place and exit non-zero on the pass where they made changes:
- `end-of-file-fixer`, `trailing-whitespace` — whitespace and EOF cleanup
- `pretty-format-json` — reformats JSON (`--autofix`, `--no-sort-keys`)
- `black` — Python formatting (`--preview --enable-unstable-feature=string_processing`)
- `isort` — import sorting (`--profile=black`)
- `markdown-guidelines` (`local/precommit/check_markdown_guidelines.py --fix`) — enforces Markdown conventions from `CONTRIBUTING.md`

Re-run `.venv/bin/pre-commit run --all-files` after any auto-fix until it exits clean.

Other hooks report issues that must be fixed in source code:
- `check-yaml`, `check-toml`, `check-json` — malformed config files
- `flake8` (`flake8-docstrings`, `flake8-annotations`) — missing PEP 484 type hints, Google-style docstring violations, or style issues
- `bandit` — Python security issues (`--severity-level=all --confidence-level=all`)
- `detect-secrets` — likely committed secret; stop and report it rather than excluding the file
- `no-inline-comments` — move inline comments onto their own line above the code
- `python-file-guidelines` — remove shebangs, empty `__init__.py` files, `from __future__ import annotations`, `argparse`/`click`, `os.path`, `os.environ`, relative imports in `src/`, deprecated `typing` generics, or eager log formatting
- `test-layout` — move misplaced test files to match `src/` under `tests/units/` or `tests/integration/`
- `git-branch-name-guidelines` — ensure the branch name is lowercase with `-` separators (e.g., `fix-parser`)

Fix every reported issue in the source and repeat until one full `.venv/bin/pre-commit run --all-files` exits 0 cleanly.

The `git-commit-message-guidelines` hook runs at the `commit-msg` stage and rejects past-tense or third-person openers (`Added`, `Fixes`) in favor of imperative present tense.

---

## 2. Review What Changed
Once lint is clean, run `git status` and `git diff` to inspect every changed file, including auto-formatted files. Verify no secrets, temporary files, or unintended edits are staged.

---

## 3. Stage and Commit
Stage the intended files explicitly (or `git add -A` after reviewing `git status`).

Write the commit message from the staged diff, matching `git log` and [CONTRIBUTING.md](CONTRIBUTING.md):
- First line: concise, imperative, **present-tense** summary (e.g., `Improve symbol resolution for starred imports`), with no conventional-commit prefixes (`feat:`, `fix:`, etc.).
- Add a blank line and a `-` bulleted list only when the change spans multiple distinct items, explaining *why* where helpful.
- Do not add automated attribution or trailer lines of any kind.

$ARGUMENTS

Do not push. Stop after creating the commit and display `git log -1` and `git status`.
