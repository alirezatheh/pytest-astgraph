"""Unit tests for `GetGitChangedFilesQuery`, validation, and error cases."""

from pathlib import Path

import pytest

import pytest_astgraph.application.queries.get_git_changed_files_query as git_query_module
from pytest_astgraph.application.mediator import Mediator, ensure_handlers_registered
from pytest_astgraph.application.queries.get_git_changed_files_query import (
    GetGitChangedFilesQueryRequest,
    _parse_name_status,
)
from pytest_astgraph.domain.exceptions import GitDiffError


def test_get_git_changed_files_query_request_validation() -> None:
    """`GetGitChangedFilesQueryRequest` rejects empty or blank `repo_root`."""
    with pytest.raises(ValueError, match="repo_root"):
        GetGitChangedFilesQueryRequest(repo_root="  ")


def test_parse_name_status_handles_renames_copies_and_prefixes() -> None:
    """Git name-status parser strips prefixes and tracks renames and copies."""
    output = "\n".join(
        [
            "",
            "malformed-line",
            "M\tsub/",
            "M\tsub/a.py",
            "M\tother/outside.py",
            "R100\tsub/old.py\tsub/new.py",
            "C100\tsub/src.py\tsub/dst.py",
        ]
    )

    parsed = _parse_name_status(output, "sub/")
    assert parsed == ["a.py", "old.py", "new.py", "src.py", "dst.py"]


def _raise_git_not_found(*_args: object, **_kwargs: object) -> object:
    raise FileNotFoundError("git")


def test_missing_git_binary_raises_git_diff_error(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Missing `git` executable raises `GitDiffError`."""
    ensure_handlers_registered()
    # Simulate an environment where the `git` binary is unavailable.
    monkeypatch.setattr(git_query_module.subprocess, "run", _raise_git_not_found)
    with pytest.raises(GitDiffError, match="git executable not found"):
        Mediator.send(GetGitChangedFilesQueryRequest(repo_root=tmp_path))


def test_non_git_directory_raises_git_diff_error(tmp_path: Path) -> None:
    """Running `GetGitChangedFilesQuery` outside git raises `GitDiffError`."""
    ensure_handlers_registered()
    with pytest.raises(GitDiffError, match="not a git repository"):
        Mediator.send(
            GetGitChangedFilesQueryRequest(repo_root=tmp_path, diff_ref="HEAD~1")
        )
