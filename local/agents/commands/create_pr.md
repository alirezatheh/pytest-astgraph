---
description: Push the current branch and open a pull request into main
argument-hint: [optional context about the change]
---

Open a pull request from the current branch into `main`. Do not force-push, do not push directly to `main`, and do not merge the PR yourself.

---

## 1. Preconditions
- Check the current branch with `git branch --show-current`. If it is `main`, stop and ask the user to move the work onto a feature branch first.
- Run `git status`. If there are uncommitted changes, stop and ask the user to commit first (suggest `/commit`).
- Run `gh pr list --head <current-branch> --base main` to check whether a PR already exists. If one does, report its URL instead of creating a duplicate.

---

## 2. Push
```sh
git push -u origin <current-branch>
```

If the push is rejected as non-fast-forward, stop and ask the user to pull or rebase — do not force-push.

---

## 3. Open the PR
Inspect the outgoing commits with `git log --oneline origin/main..HEAD` and `git diff origin/main...HEAD`. Write the PR title and body in plain engineering prose matching [CONTRIBUTING.md](CONTRIBUTING.md):
- Title: short, imperative, present-tense summary with no conventional-commit prefix (`feat:`, `fix:`, etc.).
- Body: a `-` bulleted list of meaningful changes (or a single concise summary for small changes), explaining *why* where it is not obvious from the diff.
- If the PR closes an issue, include `Fix #<issue-number>`.
- Do not add automated attribution or trailer lines of any kind.

$ARGUMENTS

```sh
gh pr create --base main --head <current-branch> --title "..." --body "..."
```

---

## 4. Report
Show the PR URL returned by `gh pr create` and note that CI checks (lint, type checking, and pytest with coverage) will run on the PR. Do not merge or request reviewers unless asked.
