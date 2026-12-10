"""Abstract interface for parsing Python source modules and `pyproject.toml`."""

from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any

from pytest_astgraph.domain.module import ModuleInfo


class ISourceParser(ABC):
    """Port for parsing Python AST modules and `pyproject.toml` settings."""

    @abstractmethod
    def load_pyproject(self, root: Path) -> dict[str, Any]:
        """Load and parse `pyproject.toml` from `root` if present.

        Args:
            root: Repository root directory containing `pyproject.toml`.

        Returns:
            Parsed TOML dictionary, or an empty dictionary when missing or
            unreadable.
        """
        raise NotImplementedError

    @abstractmethod
    def get_test_file_patterns(self, pyproject: dict[str, Any]) -> tuple[str, ...]:
        """Resolve pytest test filename glob patterns from `pyproject`.

        Args:
            pyproject: Parsed `pyproject.toml` dictionary.

        Returns:
            Tuple of filename glob patterns identifying pytest test files.
        """
        raise NotImplementedError

    @abstractmethod
    def parse_module(
        self,
        file_path: Path,
        rel_path: str,
        module_names: tuple[str, ...],
        test_patterns: tuple[str, ...],
    ) -> ModuleInfo:
        """Parse a single Python source file into a `ModuleInfo` record.

        Args:
            file_path: Absolute path to the Python file on disk.
            rel_path: Repository-relative POSIX path to the file.
            module_names: Candidate dotted module names across source roots.
            test_patterns: Filename glob patterns identifying test files.

        Returns:
            Populated `ModuleInfo` describing imports, fixtures, and tests.
        """
        raise NotImplementedError
