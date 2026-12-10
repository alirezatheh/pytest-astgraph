"""Abstract repository interface for persisting serialized graph artifacts."""

from abc import ABC, abstractmethod
from pathlib import Path


class IGraphArtifactRepository(ABC):
    """Repository port for writing serialized dependency graph artifacts."""

    @abstractmethod
    def save_text(self, path: str | Path, content: str) -> Path:
        """Persist UTF-8 text `content` to `path` and return the saved path.

        Args:
            path: Destination file path.
            content: Serialized graph representation (such as JSON or DOT).

        Returns:
            Resolved `Path` of the written artifact.
        """
        raise NotImplementedError
