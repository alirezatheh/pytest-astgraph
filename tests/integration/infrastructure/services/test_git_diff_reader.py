"""Integration tests for `GitDiffReader` against real git repositories."""

import subprocess
from pathlib import Path

from pytest_astgraph.infrastructure.services.git_diff_reader import (
    GitDiffReader,
    get_changed_files,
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


def test_git_diff_reader_tracks_working_tree_renames_and_subdirs(
    tmp_path: Path,
) -> None:
    """`GitDiffReader` handles working tree, empty mode, renames, subdirs."""
    _init_repo(tmp_path)
    reader = GitDiffReader()

    assert reader.get_changed_files(tmp_path, include_working_tree=False) == []

    # Working tree edits (both staged and unstaged on same file) and untracked.
    _write(tmp_path, "src/a.py", "A = 10\n")
    _git(tmp_path, "add", "src/a.py")
    _write(tmp_path, "src/a.py", "A = 20\n")
    _write(tmp_path, "src/untracked.py", "U = 1\n")
    assert get_changed_files(tmp_path, include_working_tree=True) == [
        "src/a.py",
        "src/untracked.py",
    ]
    (tmp_path / "src/untracked.py").unlink()
    _git(tmp_path, "reset", "HEAD", "src/a.py")
    _git(tmp_path, "checkout", "--", "src/a.py")

    # Rename detection includes both old and new paths.
    _git(tmp_path, "mv", "src/b.py", "src/b_renamed.py")
    _git(tmp_path, "commit", "-m", "rename b")
    changed = reader.get_changed_files(
        tmp_path,
        diff_ref="HEAD~1",
        include_working_tree=False,
    )
    assert changed == ["src/b.py", "src/b_renamed.py"]

    # Subdirectory root strips the repo prefix for tracked and untracked.
    sub_pkg = tmp_path / "packages" / "sub"
    _write(sub_pkg, "mod.py", "V = 1\n")
    _git(tmp_path, "add", "-A")
    _git(tmp_path, "commit", "-m", "add sub")
    _write(sub_pkg, "mod.py", "V = 2\n")
    _write(sub_pkg, "new_file.py", "U = 3\n")

    assert reader.get_changed_files(sub_pkg, include_working_tree=True) == [
        "mod.py",
        "new_file.py",
    ]
