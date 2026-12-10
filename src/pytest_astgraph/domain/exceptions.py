"""Domain exception types for `pytest_astgraph`."""


class GitDiffError(RuntimeError):
    """Raised when git diff invocation fails."""


class TargetNotFoundError(LookupError):
    """Raised when a requested test target is absent from the graph."""
