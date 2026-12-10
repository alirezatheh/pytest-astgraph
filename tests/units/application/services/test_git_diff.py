"""Unit tests for stdlib git diff service, name-status parsing, and errors."""

from pathlib import Path

import pytest

import pytest_astgraph.application.services.git_diff as git_diff_module
from pytest_astgraph.application.services.git_diff import (
    _parse_name_status,
    get_changed_files,
)
from pytest_astgraph.domain.exceptions import GitDiffError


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
    # Simulate an environment where the `git` binary is unavailable.
    monkeypatch.setattr(git_diff_module.subprocess, "run", _raise_git_not_found)
    with pytest.raises(GitDiffError, match="git executable not found"):
        get_changed_files(tmp_path)


def test_non_git_directory_raises_git_diff_error(tmp_path: Path) -> None:
    """Running `get_changed_files` outside a git repo raises `GitDiffError`."""
    with pytest.raises(GitDiffError, match="not a git repository"):
        get_changed_files(tmp_path, diff_ref="HEAD~1")
