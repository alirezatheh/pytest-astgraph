"""Domain entities, value objects, and constants for indexed Python modules."""

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from pytest_astgraph.domain.enums import EdgeKind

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

ROOT_CONFTEST_PATHS: frozenset[str] = frozenset(
    {
        "conftest.py",
        "tests/conftest.py",
        "test/conftest.py",
    }
)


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
    """A dynamic import call such as `importlib.import_module`."""

    file: str
    lineno: int
    kind: str
    literal_target: str | None
    snippet: str


DynamicImport = DynamicImportRef


@dataclass(frozen=True)
class PatchRef:
    """A string-literal monkeypatch or `mock.patch` target reference."""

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
