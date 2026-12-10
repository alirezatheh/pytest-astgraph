"""Abstract interface for discovering changed repository files from git."""

from abc import ABC, abstractmethod
from pathlib import Path


class IGitDiffReader(ABC):
    """Port for discovering changed repository files from version control."""

    @abstractmethod
    def get_changed_files(
        self,
        repo_root: str | Path,
        *,
        diff_ref: str | None = None,
        include_working_tree: bool = True,
    ) -> list[str]:
        """Collect changed file paths relative to `repo_root`.

        Args:
            repo_root: Path to the git repository or subdirectory root.
            diff_ref: Optional git diff ref or commit range.
            include_working_tree: Include staged, unstaged, and untracked
                working tree files.

        Returns:
            Sorted list of POSIX paths relative to `repo_root`.

        Raises:
            GitDiffError: If invoking git fails or `repo_root` is not a git
                repository.
        """
        raise NotImplementedError
