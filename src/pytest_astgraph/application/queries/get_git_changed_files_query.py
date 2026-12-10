"""Query for reading changed repository file paths via stdlib `git`."""

# Subprocess runs fixed git subcommands with argument lists and shell=False.
import subprocess  # nosec B404
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from pytest_astgraph.application.mediator import Mediator
from pytest_astgraph.application.queries.base import QueryHandler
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


@dataclass(frozen=True)
class GetGitChangedFilesQueryRequest:
    """Validated query request for reading changed repository files via git."""

    repo_root: str | Path
    diff_ref: str | None = None
    include_working_tree: bool = True

    def __post_init__(self) -> None:
        if not str(self.repo_root).strip():
            raise ValueError("`repo_root` must not be empty.")


@dataclass(frozen=True)
class GetGitChangedFilesQueryResponse:
    """Query response holding sorted repo-relative changed POSIX file paths."""

    changed_files: tuple[str, ...]


@Mediator.register
class GetGitChangedFilesQuery(
    QueryHandler[GetGitChangedFilesQueryRequest, GetGitChangedFilesQueryResponse]
):
    """Collect changed file paths relative to a repository root via git."""

    def handle(
        self,
        request: GetGitChangedFilesQueryRequest,
    ) -> GetGitChangedFilesQueryResponse:
        """Collect changed file paths relative to `request.repo_root`.

        Args:
            request: Validated git diff query parameters.

        Returns:
            `GetGitChangedFilesQueryResponse` with sorted POSIX paths.

        Raises:
            GitDiffError: If `git` is missing or returns non-zero status.
        """
        root_path = Path(request.repo_root).resolve()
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

        if request.diff_ref:
            if ".." in request.diff_ref or request.include_working_tree:
                out = _run_git(root_path, ["diff", "--name-status", request.diff_ref])
            else:
                out = _run_git(
                    root_path, ["diff", "--name-status", request.diff_ref, "HEAD"]
                )
            _add_many(_parse_name_status(out, git_prefix))
        elif request.include_working_tree:
            staged = _run_git(root_path, ["diff", "--cached", "--name-status"])
            _add_many(_parse_name_status(staged, git_prefix))
            unstaged = _run_git(root_path, ["diff", "--name-status"])
            _add_many(_parse_name_status(unstaged, git_prefix))

        if request.include_working_tree and (
            not request.diff_ref or ".." not in request.diff_ref
        ):
            untracked = _run_git(
                root_path, ["ls-files", "--others", "--exclude-standard"]
            )
            _add_many(
                line.strip().replace("\\", "/")
                for line in untracked.splitlines()
                if line.strip()
            )

        return GetGitChangedFilesQueryResponse(changed_files=tuple(sorted(changed)))
