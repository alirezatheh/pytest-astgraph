"""Domain value objects for fail-open policy, selection, and explanations."""

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Literal

from pytest_astgraph.domain.module import Edge

if TYPE_CHECKING:
    from pytest_astgraph.domain.dependency_graph_domain_service import DependencyGraph

DEFAULT_SENTINEL_PATTERNS: tuple[str, ...] = (
    "pyproject.toml",
    "pytest.ini",
    "setup.cfg",
    "setup.py",
    "tox.ini",
    "requirements*.txt",
    "poetry.lock",
    "uv.lock",
    "pdm.lock",
    "Pipfile.lock",
)


@dataclass(frozen=True)
class FailOpenConfig:
    """Configuration for safe fail-open fallback behavior."""

    enabled: bool = True
    sentinel_patterns: tuple[str, ...] = DEFAULT_SENTINEL_PATTERNS
    fail_open_on_root_conftest: bool = True
    fail_open_on_dynamic_imports: bool = False

    @classmethod
    def from_pyproject(
        cls,
        pyproject: dict[str, Any],
        *,
        enabled: bool | None = None,
        fail_open_on_dynamic_imports: bool | None = None,
    ) -> "FailOpenConfig":
        """Build a `FailOpenConfig` from parsed `[tool.astgraph]` settings.

        Args:
            pyproject: Parsed `pyproject.toml` dictionary.
            enabled: Optional override for enabling fail-open checks.
            fail_open_on_dynamic_imports: Optional override for dynamic import
                fail-open behavior.

        Returns:
            Resolved `FailOpenConfig` instance.
        """
        tool = pyproject.get("tool", {})
        raw_cfg = tool.get("astgraph", {}) if isinstance(tool, dict) else {}
        cfg = raw_cfg if isinstance(raw_cfg, dict) else {}

        base_enabled = bool(cfg.get("fail_open", True)) if enabled is None else enabled
        raw_sentinels = cfg.get("sentinel_patterns")
        if isinstance(raw_sentinels, list) and all(
            isinstance(s, str) for s in raw_sentinels
        ):
            sentinels = tuple(raw_sentinels)
        else:
            extra = cfg.get("extra_sentinel_patterns", [])
            extra_tuple = (
                tuple(s for s in extra if isinstance(s, str))
                if isinstance(extra, list)
                else ()
            )
            sentinels = (*DEFAULT_SENTINEL_PATTERNS, *extra_tuple)

        root_cf = bool(cfg.get("fail_open_on_root_conftest", True))
        dyn_fail = (
            bool(cfg.get("fail_open_on_dynamic_imports", False))
            if fail_open_on_dynamic_imports is None
            else fail_open_on_dynamic_imports
        )
        return cls(
            enabled=base_enabled,
            sentinel_patterns=sentinels,
            fail_open_on_root_conftest=root_cf,
            fail_open_on_dynamic_imports=dyn_fail,
        )


@dataclass(frozen=True)
class ImpactExplanation:
    """Explanation of whether and why a target is impacted or its upstream."""

    repo_root: str
    target: str
    changed_files: tuple[str, ...] = ()
    impacted: bool = False
    summary: str = ""
    path: tuple[Edge, ...] = ()
    upstream: dict[str, tuple[str, tuple[Edge, ...]]] | None = None

    def to_dict(self) -> dict[str, Any]:
        """Serialize this impact explanation to a JSON-compatible dictionary.

        Returns:
            Dictionary representation of this impact explanation.
        """
        if self.upstream is not None:
            return {
                "target": self.target,
                "upstream_count": len(self.upstream),
                "upstream": {
                    src: {
                        "summary": summary,
                        "path": [edge.to_dict() for edge in edges],
                    }
                    for src, (summary, edges) in self.upstream.items()
                },
            }
        return {
            "repo_root": self.repo_root,
            "target": self.target,
            "changed_files": list(self.changed_files),
            "impacted": self.impacted,
            "summary": self.summary,
            "path": [edge.to_dict() for edge in self.path],
        }


@dataclass
class SelectionResult:
    """Result of impact-based test selection."""

    repo_root: str
    changed_files: list[str]
    selected_files: list[str]
    selected_items: list[str]
    skipped_files: list[str]
    skipped_items: list[str]
    total_test_files: int
    total_test_items: int
    granularity: Literal["item", "file"] = "item"
    fallback_triggered: bool = False
    fallback_reason: str | None = None
    explanations: dict[str, list[Edge]] = field(default_factory=dict)
    formatted_explanations: dict[str, str] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    parse_time_ms: float = 0.0
    select_time_ms: float = 0.0
    graph: "DependencyGraph | None" = field(default=None, repr=False)

    @property
    def skipped_item_ratio(self) -> float:
        """Return fraction of total test items skipped."""
        if self.total_test_items == 0:
            return 0.0
        return len(self.skipped_items) / self.total_test_items

    @property
    def skipped_file_ratio(self) -> float:
        """Return fraction of total test files skipped."""
        if self.total_test_files == 0:
            return 0.0
        return len(self.skipped_files) / self.total_test_files

    def to_dict(self, *, include_explanations: bool = True) -> dict[str, Any]:
        """Serialize this selection result to a JSON-compatible dictionary.

        Args:
            include_explanations: Whether to include dependency path entries.

        Returns:
            Dictionary representation of this selection result.
        """
        payload: dict[str, Any] = {
            "repo_root": self.repo_root,
            "changed_files": self.changed_files,
            "granularity": self.granularity,
            "selected_files": self.selected_files,
            "selected_items": self.selected_items,
            "skipped_files": self.skipped_files,
            "skipped_items": self.skipped_items,
            "total_test_files": self.total_test_files,
            "total_test_items": self.total_test_items,
            "skipped_item_pct": round(self.skipped_item_ratio * 100.0, 1),
            "skipped_file_pct": round(self.skipped_file_ratio * 100.0, 1),
            "fallback_triggered": self.fallback_triggered,
            "fallback_reason": self.fallback_reason,
            "warnings": self.warnings,
            "parse_time_ms": round(self.parse_time_ms, 2),
            "select_time_ms": round(self.select_time_ms, 2),
        }
        if include_explanations:
            payload["explanations"] = {
                target: {
                    "summary": self.formatted_explanations.get(target, ""),
                    "path": [edge.to_dict() for edge in edges],
                }
                for target, edges in self.explanations.items()
            }
        return payload
