"""Infrastructure service reading changed repository paths via git."""

# Subprocess runs fixed git subcommands with argument lists and shell=False.
import subprocess  # nosec B404
from collections.abc import Iterable
from pathlib import Path

from pytest_astgraph.application.interfaces.git_diff_reader import IGitDiffReader
from pytest_astgraph.domain.exceptions import GitDiffError


def _run_git(repo_root: Path, args: list[str]) -> str:
    # Controlled git subcommand invocation without shell interpolation.
    try:
        proc = subprocess.run(  # nosec B603 B607
            ["git", *args],
            cwd=repo_root,
            capture_output=True,
            text=True,
            check=False,
        )
    except FileNotFoundError as exc:
        raise GitDiffError("git executable not found") from exc
    if proc.returncode != 0:
        stderr = (
            proc.stderr.strip() or proc.stdout.strip() or f"exit code {proc.returncode}"
        )
        raise GitDiffError(f"git {' '.join(args)} failed: {stderr}")
    return proc.stdout


def _parse_name_status(output: str, git_prefix: str) -> list[str]:
    paths: list[str] = []
    for raw_line in output.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        parts = line.split("\t")
        if len(parts) < 2:
            continue
        status = parts[0]
        raw_paths = (
            parts[1:3]
            if (status.startswith(("R", "C")) and len(parts) >= 3)
            else [parts[1]]
        )
        for path_str in raw_paths:
            norm = path_str.replace("\\", "/")
            if git_prefix:
                if not norm.startswith(git_prefix):
                    continue
                norm = norm[len(git_prefix) :]
            if norm:
                paths.append(norm)
    return paths


class GitDiffReader(IGitDiffReader):
    """Git CLI implementation of `IGitDiffReader`."""

    def get_changed_files(
        self,
        repo_root: str | Path,
        *,
        diff_ref: str | None = None,
        include_working_tree: bool = True,
    ) -> list[str]:
        """Implementation of abstract method."""
        root_path = Path(repo_root).resolve()
        raw_prefix = (
            _run_git(root_path, ["rev-parse", "--show-prefix"])
            .strip()
            .replace("\\", "/")
        )
        git_prefix = f"{raw_prefix.rstrip('/')}/" if raw_prefix else ""

        changed: list[str] = []
        seen: set[str] = set()

        def _add_many(items: Iterable[str]) -> None:
            for item in items:
                if item not in seen:
                    seen.add(item)
                    changed.append(item)

        if diff_ref:
            if ".." in diff_ref or include_working_tree:
                out = _run_git(root_path, ["diff", "--name-status", diff_ref])
            else:
                out = _run_git(root_path, ["diff", "--name-status", diff_ref, "HEAD"])
            _add_many(_parse_name_status(out, git_prefix))
        elif include_working_tree:
            staged = _run_git(root_path, ["diff", "--cached", "--name-status"])
            _add_many(_parse_name_status(staged, git_prefix))
            unstaged = _run_git(root_path, ["diff", "--name-status"])
            _add_many(_parse_name_status(unstaged, git_prefix))

        if include_working_tree and (not diff_ref or ".." not in diff_ref):
            untracked = _run_git(
                root_path, ["ls-files", "--others", "--exclude-standard"]
            )
            _add_many(
                line.strip().replace("\\", "/")
                for line in untracked.splitlines()
                if line.strip()
            )

        return sorted(changed)


def get_changed_files(
    repo_root: str | Path,
    *,
    diff_ref: str | None = None,
    include_working_tree: bool = True,
) -> list[str]:
    """Collect changed file paths relative to `repo_root` via git.

    Args:
        repo_root: Path to the git repository or subdirectory root.
        diff_ref: Optional git diff ref or commit range.
        include_working_tree: Include staged, unstaged, and untracked files.

    Returns:
        Sorted list of POSIX paths relative to `repo_root`.
    """
    return GitDiffReader().get_changed_files(
        repo_root,
        diff_ref=diff_ref,
        include_working_tree=include_working_tree,
    )
