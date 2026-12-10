"""Abstract repository interface for loading a parsed `ProjectIndex`."""

from abc import ABC, abstractmethod
from pathlib import Path

from pytest_astgraph.domain.module import DEFAULT_EXCLUDE_DIRS, ProjectIndex


class IProjectIndexRepository(ABC):
    """Repository port for loading a repository's parsed `ProjectIndex`."""

    @abstractmethod
    def load_index(
        self,
        root: str | Path,
        *,
        exclude_dirs: frozenset[str] = DEFAULT_EXCLUDE_DIRS,
    ) -> ProjectIndex:
        """Walk a repository and return its parsed `ProjectIndex`.

        Args:
            root: Repository root directory.
            exclude_dirs: Directory names skipped during traversal.

        Returns:
            A `ProjectIndex` containing parsed modules, lookup maps, and
            configuration metadata.
        """
        raise NotImplementedError
