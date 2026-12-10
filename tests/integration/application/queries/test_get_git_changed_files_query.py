"""Integration tests for `GetGitChangedFilesQuery` against real git repos."""

import subprocess
from pathlib import Path

import pytest_astgraph
from pytest_astgraph.application.mediator import Mediator, ensure_handlers_registered
from pytest_astgraph.application.queries.get_git_changed_files_query import (
    GetGitChangedFilesQueryRequest,
    GetGitChangedFilesQueryResponse,
)


def _write(root: Path, rel: str, content: str) -> Path:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


def _git(root: Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", *args],
        cwd=root,
        capture_output=True,
        text=True,
        check=True,
    )
    return proc.stdout.strip()


def _init_repo(root: Path) -> None:
    _git(root, "init", "-b", "main")
    _git(root, "config", "user.email", "dev@example.com")
    _git(root, "config", "user.name", "Dev")
    _write(root, "src/a.py", "A = 1\n")
    _write(root, "src/b.py", "B = 2\n")
    _git(root, "add", "-A")
    _git(root, "commit", "-m", "initial")


def test_get_git_changed_files_query_tracks_working_tree_renames_and_subdirs(
    tmp_path: Path,
) -> None:
    """`GetGitChangedFilesQuery` tracks working tree, renames, and subdirs."""
    _init_repo(tmp_path)
    ensure_handlers_registered()

    empty_resp = Mediator.send(
        GetGitChangedFilesQueryRequest(repo_root=tmp_path, include_working_tree=False)
    )
    assert isinstance(empty_resp, GetGitChangedFilesQueryResponse)
    assert empty_resp.changed_files == ()

    # Working tree edits (both staged and unstaged on same file) and untracked.
    _write(tmp_path, "src/a.py", "A = 10\n")
    _git(tmp_path, "add", "src/a.py")
    _write(tmp_path, "src/a.py", "A = 20\n")
    _write(tmp_path, "src/untracked.py", "U = 1\n")
    wt_resp = Mediator.send(
        GetGitChangedFilesQueryRequest(repo_root=tmp_path, include_working_tree=True)
    )
    assert wt_resp.changed_files == ("src/a.py", "src/untracked.py")
    assert pytest_astgraph.get_changed_files(tmp_path, include_working_tree=True) == [
        "src/a.py",
        "src/untracked.py",
    ]
    (tmp_path / "src/untracked.py").unlink()
    _git(tmp_path, "reset", "HEAD", "src/a.py")
    _git(tmp_path, "checkout", "--", "src/a.py")

    # Rename detection includes both old and new paths.
    _git(tmp_path, "mv", "src/b.py", "src/b_renamed.py")
    _git(tmp_path, "commit", "-m", "rename b")
    rename_resp = Mediator.send(
        GetGitChangedFilesQueryRequest(
            repo_root=tmp_path,
            diff_ref="HEAD~1",
            include_working_tree=False,
        )
    )
    assert rename_resp.changed_files == ("src/b.py", "src/b_renamed.py")

    # Subdirectory root strips the repo prefix for tracked and untracked.
    sub_pkg = tmp_path / "packages" / "sub"
    _write(sub_pkg, "mod.py", "V = 1\n")
    _git(tmp_path, "add", "-A")
    _git(tmp_path, "commit", "-m", "add sub")
    _write(sub_pkg, "mod.py", "V = 2\n")
    _write(sub_pkg, "new_file.py", "U = 3\n")

    sub_resp = Mediator.send(
        GetGitChangedFilesQueryRequest(repo_root=sub_pkg, include_working_tree=True)
    )
    assert sub_resp.changed_files == ("mod.py", "new_file.py")
