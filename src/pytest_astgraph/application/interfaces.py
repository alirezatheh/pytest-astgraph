"""Application layer interfaces (ports) implemented by infrastructure."""

from abc import ABC, abstractmethod
from pathlib import Path

from pytest_astgraph.domain.models import DEFAULT_EXCLUDE_DIRS, ProjectIndex


class ISourceParser(ABC):
    """Port for indexing Python source, conftest, and test files."""

    @abstractmethod
    def parse_project(
        self,
        root: str | Path,
        *,
        exclude_dirs: frozenset[str] = DEFAULT_EXCLUDE_DIRS,
    ) -> ProjectIndex:
        """Walk a repository and parse all Python modules into an AST index.

        Args:
            root: Repository root directory.
            exclude_dirs: Directory names skipped during traversal.

        Returns:
            A `ProjectIndex` containing parsed modules, lookup maps, and
            configuration metadata.
        """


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
