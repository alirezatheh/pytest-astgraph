"""Domain models, constants, enums, and error types for `pytest_astgraph`."""

from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

if TYPE_CHECKING:
    from pytest_astgraph.domain.graph import DependencyGraph

DEFAULT_EXCLUDE_DIRS: frozenset[str] = frozenset(
    {
        ".git",
        ".hg",
        ".svn",
        ".venv",
        "venv",
        "env",
        ".env",
        ".tox",
        ".nox",
        ".mypy_cache",
        ".pytest_cache",
        ".ruff_cache",
        "__pycache__",
        "node_modules",
        "build",
        "dist",
        ".eggs",
        ".bench_repos",
        "site-packages",
    }
)

DEFAULT_TEST_PATTERNS: tuple[str, ...] = ("test_*.py", "*_test.py")

BUILTIN_PYTEST_FIXTURES: frozenset[str] = frozenset(
    {
        "cache",
        "capfd",
        "capfdbinary",
        "caplog",
        "capsys",
        "capsysbinary",
        "doctest_namespace",
        "monkeypatch",
        "pytestconfig",
        "pytester",
        "record_property",
        "record_testsuite_property",
        "record_xml_attribute",
        "recwarn",
        "request",
        "subtests",
        "testdir",
        "tmp_path",
        "tmp_path_factory",
        "tmpdir",
        "tmpdir_factory",
    }
)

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

ROOT_CONFTEST_PATHS: frozenset[str] = frozenset(
    {
        "conftest.py",
        "tests/conftest.py",
        "test/conftest.py",
    }
)


class GitDiffError(RuntimeError):
    """Raised when git diff invocation fails."""


class TargetNotFoundError(LookupError):
    """Raised when a requested test target is absent from the dependency graph."""


class NodeKind(str, Enum):
    """Category of a node in the unified dependency graph."""

    SOURCE = "source"
    PACKAGE_CLOSURE = "package_closure"
    CONFTEST = "conftest"
    FIXTURE = "fixture"
    TEST_FILE = "test_file"
    TEST_ITEM = "test_item"


class EdgeKind(str, Enum):
    """Relationship kind between a dependency and its dependent."""

    IMPORTS = "imports"
    REEXPORTS = "reexports"
    PACKAGE_INIT = "package_init"
    CONFTEST_PLUGIN = "pytest_plugins"
    CONFTEST_SCOPE = "conftest_scope"
    DEFINES_FIXTURE = "defines_fixture"
    FIXTURE_IMPORTS = "fixture_imports"
    FIXTURE_PARAM = "fixture_param"
    TEST_FIXTURE = "fixture"
    TEST_USEFIXTURES = "usefixtures"
    TEST_AUTOUSE_FIXTURE = "autouse_fixture"
    CONTAINS_TEST = "contains"
    PATCH_TARGET = "patch_target"


@dataclass(frozen=True)
class Edge:
    """Directed impact edge where changes to `source` impact `target`."""

    source: str
    target: str
    kind: EdgeKind
    detail: str = ""

    def to_dict(self) -> dict[str, str]:
        """Serialize this edge to a dictionary.

        Returns:
            Dictionary with `source`, `target`, `kind`, and `detail` fields.
        """
        return {
            "source": self.source,
            "target": self.target,
            "kind": self.kind.value,
            "detail": self.detail,
        }


@dataclass(frozen=True)
class ImportRef:
    """A single Python import statement or imported binding."""

    module: str | None
    names: tuple[str, ...]
    aliases: tuple[tuple[str, str], ...]
    level: int
    lineno: int
    in_type_checking: bool
    is_from: bool
    scope: str = "module"


@dataclass(frozen=True)
class DynamicImportRef:
    """A dynamic import call such as importlib.import_module or __import__."""

    file: str
    lineno: int
    kind: str
    literal_target: str | None
    snippet: str


@dataclass(frozen=True)
class PatchRef:
    """A string-literal monkeypatch/mock.patch target reference."""

    target: str
    lineno: int
    scope: str


@dataclass(frozen=True)
class FixtureDef:
    """A pytest fixture definition discovered via AST."""

    file: str
    name: str
    func_name: str
    class_name: str | None
    lineno: int
    scope: str
    autouse: bool
    params: tuple[str, ...]
    used_names: frozenset[str]
    used_attrs: dict[str, frozenset[str]]
    local_imports: tuple[ImportRef, ...]
    patch_targets: tuple[PatchRef, ...]
    has_dynamic_getfixturevalue: bool = False


@dataclass(frozen=True)
class TestItemDef:
    """A pytest test function or method discovered via AST."""

    file: str
    nodeid: str
    name: str
    class_name: str | None
    lineno: int
    requested_fixtures: tuple[str, ...]
    usefixtures: tuple[str, ...]
    parametrized_args: frozenset[str]
    used_names: frozenset[str]
    used_attrs: dict[str, frozenset[str]]
    local_imports: tuple[ImportRef, ...]
    patch_targets: tuple[PatchRef, ...]
    has_dynamic_getfixturevalue: bool = False


@dataclass
class ModuleInfo:
    """AST metadata for a single source, conftest, or test file."""

    rel_path: str
    module_names: tuple[str, ...]
    is_package_init: bool
    is_conftest: bool
    is_test_file: bool
    imports: tuple[ImportRef, ...] = ()
    dynamic_imports: tuple[DynamicImportRef, ...] = ()
    patch_targets: tuple[PatchRef, ...] = ()
    defined_names: frozenset[str] = field(default_factory=frozenset)
    all_exports: tuple[str, ...] | None = None
    reexport_bindings: dict[str, ImportRef] = field(default_factory=dict)
    module_level_used_names: frozenset[str] = field(default_factory=frozenset)
    module_level_used_attrs: dict[str, frozenset[str]] = field(default_factory=dict)
    bare_name_uses: frozenset[str] = field(default_factory=frozenset)
    all_used_attrs: dict[str, frozenset[str]] = field(default_factory=dict)
    helper_deps: dict[str, frozenset[str]] = field(default_factory=dict)
    helper_attrs: dict[str, dict[str, frozenset[str]]] = field(default_factory=dict)
    fixtures: tuple[FixtureDef, ...] = ()
    test_items: tuple[TestItemDef, ...] = ()
    pytest_plugins: tuple[str, ...] = ()
    pytest_hooks: tuple[str, ...] = ()
    module_usefixtures: tuple[str, ...] = ()
    module_parametrize_non_indirect: frozenset[str] = field(default_factory=frozenset)
    module_parametrize_indirect: frozenset[str] = field(default_factory=frozenset)
    parse_error: str | None = None

    @property
    def primary_module(self) -> str | None:
        """Return the highest-priority dotted module name, if any."""
        return self.module_names[0] if self.module_names else None


@dataclass
class ProjectIndex:
    """Parsed AST index of a Python repository."""

    root: Path
    source_roots: tuple[Path, ...]
    modules: dict[str, ModuleInfo]
    module_to_file: dict[str, str]
    package_dirs: dict[str, str]
    test_files: tuple[str, ...]
    conftest_files: tuple[str, ...]
    parse_time_ms: float
    pyproject_config: dict[str, Any] = field(default_factory=dict)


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
