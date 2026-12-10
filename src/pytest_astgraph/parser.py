"""AST analyzer for Python imports, re-exports, and pytest fixtures."""

import ast
import fnmatch
import os
import re
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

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


def _to_posix(path: Path) -> str:
    return path.as_posix()


def _parse_toml_fallback(text: str) -> dict[str, Any]:
    """Parse flat sections, lists, strings, and booleans from TOML text."""
    result: dict[str, Any] = {}
    current_section: dict[str, Any] = result
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        sec_match = re.match(r"^\[([A-Za-z0-9_.-]+)\]$", stripped)
        if sec_match:
            parts = sec_match.group(1).split(".")
            target = result
            for part in parts:
                nxt = target.setdefault(part, {})
                if isinstance(nxt, dict):
                    target = nxt
            current_section = target
            continue
        kv_match = re.match(r"^([A-Za-z0-9_-]+)\s*=\s*(.+)$", stripped)
        if kv_match:
            key = kv_match.group(1)
            val_str = kv_match.group(2).strip()
            if val_str.startswith("[") and val_str.endswith("]"):
                items = re.findall(r'"([^"]*)"|\'([^\']*)\'', val_str)
                current_section[key] = [a or b for a, b in items]
            elif (val_str.startswith('"') and val_str.endswith('"')) or (
                val_str.startswith("'") and val_str.endswith("'")
            ):
                current_section[key] = val_str[1:-1]
            elif val_str in ("true", "false"):
                current_section[key] = val_str == "true"
    return result


def _load_pyproject(root: Path) -> dict[str, Any]:
    """Load `pyproject.toml` via `tomllib` (3.11+) or fallback parser."""
    pyproject_path = root / "pyproject.toml"
    if not pyproject_path.is_file():
        return {}
    try:
        raw_bytes = pyproject_path.read_bytes()
    except OSError:
        return {}

    if sys.version_info >= (3, 11):
        import tomllib

        try:
            data = tomllib.loads(raw_bytes.decode("utf-8"))
        except (UnicodeDecodeError, tomllib.TOMLDecodeError):
            return {}
        return data if isinstance(data, dict) else {}

    try:
        import tomli  # type: ignore[import-not-found]

        data = tomli.loads(raw_bytes.decode("utf-8"))
        return data if isinstance(data, dict) else {}
    except (ImportError, UnicodeDecodeError, ValueError):
        return _parse_toml_fallback(raw_bytes.decode("utf-8", errors="replace"))


def _is_excluded_dir(name: str, exclude_dirs: frozenset[str]) -> bool:
    if name in exclude_dirs:
        return True
    return name.endswith(".egg-info")


def detect_source_roots(
    root: Path,
    pyproject: dict[str, Any],
    exclude_dirs: frozenset[str] = DEFAULT_EXCLUDE_DIRS,
) -> tuple[Path, ...]:
    """Detect Python package source roots for src/, flat, and monorepo layouts.

    Args:
        root: Repository root directory.
        pyproject: Parsed `pyproject.toml` dictionary.
        exclude_dirs: Directory names skipped during nested discovery.

    Returns:
        Ordered tuple of resolved source root paths, deepest first.
    """
    candidates: list[Path] = []
    seen: set[Path] = set()

    def _add(p: Path) -> None:
        resolved = p.resolve()
        if resolved.is_dir() and resolved not in seen:
            seen.add(resolved)
            candidates.append(resolved)

    # 1. Explicit pyproject.toml declarations first (highest priority)
    tool = pyproject.get("tool", {})
    if isinstance(tool, dict):
        # [tool.pytest.ini_options].pythonpath
        pytest_cfg = tool.get("pytest", {})
        if isinstance(pytest_cfg, dict):
            ini_opts = pytest_cfg.get("ini_options", {})
            if isinstance(ini_opts, dict):
                pypath = ini_opts.get("pythonpath", [])
                if isinstance(pypath, str):
                    pypath = [pypath]
                if isinstance(pypath, list):
                    for entry in pypath:
                        if isinstance(entry, str):
                            _add(root / entry)

        # [tool.setuptools.packages.find].where
        setuptools_cfg = tool.get("setuptools", {})
        if isinstance(setuptools_cfg, dict):
            pkgs_cfg = setuptools_cfg.get("packages", {})
            if isinstance(pkgs_cfg, dict):
                find_cfg = pkgs_cfg.get("find", {})
                if isinstance(find_cfg, dict):
                    where = find_cfg.get("where", [])
                    if isinstance(where, str):
                        where = [where]
                    if isinstance(where, list):
                        for entry in where:
                            if isinstance(entry, str):
                                _add(root / entry)

        # [tool.astgraph].source_roots
        astgraph_cfg = tool.get("astgraph", {})
        if isinstance(astgraph_cfg, dict):
            extra_roots = astgraph_cfg.get("source_roots", [])
            if isinstance(extra_roots, list):
                for entry in extra_roots:
                    if isinstance(entry, str):
                        _add(root / entry)

    # 2. Standard src/ layout
    src_dir = root / "src"
    if src_dir.is_dir():
        _add(src_dir)

    # 3. Monorepo nested subprojects (up to depth 3)
    markers = ("pyproject.toml", "setup.py", "setup.cfg")
    root_resolved = root.resolve()
    for dirpath, dirnames, filenames in os.walk(root_resolved):
        cur = Path(dirpath)
        rel_parts = cur.relative_to(root_resolved).parts
        dirnames[:] = sorted(
            d for d in dirnames if not _is_excluded_dir(d, exclude_dirs)
        )
        if len(rel_parts) >= 3:
            dirnames[:] = []
        if cur == root_resolved:
            continue
        if any(m in filenames for m in markers):
            sub_src = cur / "src"
            if sub_src.is_dir():
                _add(sub_src)
            _add(cur)

    # 4. Repo root itself (flat layout & tests/)
    _add(root_resolved)

    # Sort deeper roots first so src/ and subproject/src take precedence.
    candidates.sort(key=lambda p: (p == root_resolved, -len(p.parts), p.as_posix()))
    return tuple(candidates)


def _get_test_file_patterns(pyproject: dict[str, Any]) -> tuple[str, ...]:
    tool = pyproject.get("tool", {})
    if isinstance(tool, dict):
        pytest_cfg = tool.get("pytest", {})
        if isinstance(pytest_cfg, dict):
            ini_opts = pytest_cfg.get("ini_options", {})
            if isinstance(ini_opts, dict):
                pf = ini_opts.get("python_files")
                if isinstance(pf, str):
                    patterns = tuple(p.strip() for p in pf.split() if p.strip())
                    if patterns:
                        return patterns
                elif isinstance(pf, list):
                    patterns = tuple(str(p).strip() for p in pf if str(p).strip())
                    if patterns:
                        return patterns
    return DEFAULT_TEST_PATTERNS


def _is_test_filename(filename: str, patterns: tuple[str, ...]) -> bool:
    return any(fnmatch.fnmatch(filename, pat) for pat in patterns)


def _compute_module_names(
    file_path: Path, source_roots: tuple[Path, ...]
) -> tuple[str, ...]:
    """Compute dotted module names for `file_path` across `source_roots`."""
    names: list[str] = []
    seen: set[str] = set()
    for sroot in source_roots:
        try:
            rel = file_path.relative_to(sroot)
        except ValueError:
            continue
        parts = list(rel.parts)
        if not parts:
            continue
        if parts[-1] == "__init__.py":
            mod_parts = parts[:-1]
        else:
            mod_parts = [*parts[:-1], Path(parts[-1]).stem]
        if not mod_parts:
            continue
        if not all(part.isidentifier() for part in mod_parts):
            continue
        dotted = ".".join(mod_parts)
        if dotted not in seen:
            seen.add(dotted)
            names.append(dotted)
    return tuple(names)


def _is_type_checking_test(test: ast.expr) -> bool:
    """Return True if an `if` condition guards a `TYPE_CHECKING` block."""
    if isinstance(test, ast.Name) and test.id == "TYPE_CHECKING":
        return True
    if isinstance(test, ast.Attribute) and test.attr == "TYPE_CHECKING":
        return True
    if isinstance(test, ast.BoolOp) and isinstance(test.op, ast.And):
        return any(_is_type_checking_test(v) for v in test.values)
    return False


def _extract_string_literals(node: ast.expr) -> list[str]:
    """Extract string literals from a string, list, tuple, or set node."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return [node.value]
    if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
        out: list[str] = []
        for elt in node.elts:
            if isinstance(elt, ast.Constant) and isinstance(elt.value, str):
                out.append(elt.value)
        return out
    return []


def _parse_parametrize_args(call: ast.Call) -> tuple[set[str], set[str]]:
    """Parse `@pytest.mark.parametrize` into non-indirect and indirect sets."""
    argnames_node: ast.expr | None = None
    if call.args:
        argnames_node = call.args[0]
    else:
        for kw in call.keywords:
            if kw.arg == "argnames":
                argnames_node = kw.value
                break
    if argnames_node is None:
        return set(), set()

    names: list[str] = []
    if isinstance(argnames_node, ast.Constant) and isinstance(argnames_node.value, str):
        names = [
            part.strip() for part in argnames_node.value.split(",") if part.strip()
        ]
    elif isinstance(argnames_node, (ast.List, ast.Tuple)):
        for elt in argnames_node.elts:
            if isinstance(elt, ast.Constant) and isinstance(elt.value, str):
                stripped = elt.value.strip()
                if stripped:
                    names.append(stripped)

    indirect_node: ast.expr | None = None
    for kw in call.keywords:
        if kw.arg == "indirect":
            indirect_node = kw.value
            break

    if indirect_node is None:
        return set(names), set()

    if isinstance(indirect_node, ast.Constant) and indirect_node.value is True:
        return set(), set(names)
    if isinstance(indirect_node, ast.Constant) and indirect_node.value is False:
        return set(names), set()
    if isinstance(indirect_node, (ast.List, ast.Tuple, ast.Set)):
        ind_set = set(_extract_string_literals(indirect_node))
        return set(names) - ind_set, set(names) & ind_set

    # Dynamic indirect expression: conservatively treat as indirect fixture.
    return set(), set(names)


def _is_mark_call(
    node: ast.expr,
    mark_name: str,
    pytest_aliases: set[str],
    mark_aliases: set[str],
) -> ast.Call | None:
    """Return `node` if it calls `pytest.mark.<mark_name>` or alias."""
    if not isinstance(node, ast.Call):
        return None
    func = node.func
    if not isinstance(func, ast.Attribute) or func.attr != mark_name:
        return None
    val = func.value
    # mark.<mark_name>(...)
    if isinstance(val, ast.Name) and val.id in mark_aliases:
        return node
    # pytest.mark.<mark_name>(...)
    if (
        isinstance(val, ast.Attribute)
        and val.attr == "mark"
        and isinstance(val.value, ast.Name)
        and val.value.id in pytest_aliases
    ):
        return node
    return None


def _parse_fixture_decorator(
    dec: ast.expr,
    pytest_aliases: set[str],
    fixture_aliases: set[str],
) -> tuple[bool, str | None, bool, str]:
    """Check if decorator is a pytest fixture decorator.

    Returns (is_fixture, custom_name, autouse, scope).
    """
    call: ast.Call | None = None
    target: ast.expr = dec
    if isinstance(dec, ast.Call):
        call = dec
        target = dec.func

    is_fx = (isinstance(target, ast.Name) and target.id in fixture_aliases) or (
        isinstance(target, ast.Attribute)
        and target.attr in ("fixture", "yield_fixture")
        and isinstance(target.value, ast.Name)
        and target.value.id in pytest_aliases
    )

    if not is_fx:
        return False, None, False, "function"

    custom_name: str | None = None
    autouse = False
    scope = "function"
    if call is not None:
        if (
            call.args
            and isinstance(call.args[0], ast.Constant)
            and isinstance(call.args[0].value, str)
        ):
            scope = call.args[0].value
        for kw in call.keywords:
            if (
                kw.arg == "name"
                and isinstance(kw.value, ast.Constant)
                and isinstance(kw.value.value, str)
            ):
                custom_name = kw.value.value
            elif (
                kw.arg == "autouse"
                and isinstance(kw.value, ast.Constant)
                and isinstance(kw.value.value, bool)
            ):
                autouse = kw.value.value
            elif (
                kw.arg == "scope"
                and isinstance(kw.value, ast.Constant)
                and isinstance(kw.value.value, str)
            ):
                scope = kw.value.value
    return True, custom_name, autouse, scope


class _UsageCollector(ast.NodeVisitor):
    """Collect name uses, attributes, dynamic imports, and patch targets."""

    def __init__(
        self,
        rel_path: str,
        scope: str,
        importlib_aliases: set[str],
        import_module_aliases: set[str],
        pkgutil_aliases: set[str],
    ) -> None:
        self.rel_path = rel_path
        self.scope = scope
        self.importlib_aliases = importlib_aliases
        self.import_module_aliases = import_module_aliases
        self.pkgutil_aliases = pkgutil_aliases

        self.used_names: set[str] = set()
        self.used_attrs: dict[str, set[str]] = {}
        self.bare_name_uses: set[str] = set()
        self.dynamic_imports: list[DynamicImportRef] = []
        self.patch_targets: list[PatchRef] = []
        self.getfixturevalue_names: list[str] = []
        self.has_dynamic_getfixturevalue: bool = False
        self.local_imports: list[ImportRef] = []
        self._in_type_checking: bool = False
        self._skip_attr_base_ids: set[int] = set()

    def visit_If(self, node: ast.If) -> None:
        """Track `TYPE_CHECKING` blocks while visiting `if` statements."""
        self.visit(node.test)
        if _is_type_checking_test(node.test):
            prev = self._in_type_checking
            self._in_type_checking = True
            for stmt in node.body:
                self.visit(stmt)
            self._in_type_checking = prev
            for stmt in node.orelse:
                self.visit(stmt)
        else:
            for stmt in node.body:
                self.visit(stmt)
            for stmt in node.orelse:
                self.visit(stmt)

    def visit_Import(self, node: ast.Import) -> None:
        """Record local `import` statements inside functions or classes."""
        if self.scope != "module":
            for alias in node.names:
                local_name = (
                    alias.asname if alias.asname else alias.name.split(".", 1)[0]
                )
                self.local_imports.append(
                    ImportRef(
                        module=alias.name,
                        names=(),
                        aliases=((alias.name, local_name),),
                        level=0,
                        lineno=node.lineno,
                        in_type_checking=self._in_type_checking,
                        is_from=False,
                        scope=self.scope,
                    )
                )

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        """Record local `from ... import ...` statements."""
        if self.scope != "module":
            names = tuple(a.name for a in node.names)
            aliases = tuple(
                (a.name, a.asname if a.asname else a.name) for a in node.names
            )
            self.local_imports.append(
                ImportRef(
                    module=node.module,
                    names=names,
                    aliases=aliases,
                    level=node.level,
                    lineno=node.lineno,
                    in_type_checking=self._in_type_checking,
                    is_from=True,
                    scope=self.scope,
                )
            )

    def visit_Attribute(self, node: ast.Attribute) -> None:
        """Record `root.attr` attribute accesses."""
        if isinstance(node.value, ast.Name) and isinstance(node.value.ctx, ast.Load):
            root_name = node.value.id
            self.used_names.add(root_name)
            self.used_attrs.setdefault(root_name, set()).add(node.attr)
            self._skip_attr_base_ids.add(id(node.value))
            return
        self.generic_visit(node)

    def visit_Name(self, node: ast.Name) -> None:
        """Record loaded identifier names and bare symbol references."""
        if isinstance(node.ctx, ast.Load):
            self.used_names.add(node.id)
            if id(node) not in self._skip_attr_base_ids:
                self.bare_name_uses.add(node.id)

    def visit_Call(self, node: ast.Call) -> None:
        """Inspect calls for fixture lookups, dynamic imports, and patches."""
        self._inspect_call(node)
        self.generic_visit(node)

    def _inspect_call(self, node: ast.Call) -> None:
        func = node.func

        # 1. request.getfixturevalue("...")
        if isinstance(func, ast.Attribute) and func.attr == "getfixturevalue":
            if (
                node.args
                and isinstance(node.args[0], ast.Constant)
                and isinstance(node.args[0].value, str)
            ):
                self.getfixturevalue_names.append(node.args[0].value)
            else:
                self.has_dynamic_getfixturevalue = True

        # 2. importlib.import_module(...) or import_module(...)
        is_import_module = (
            isinstance(func, ast.Name) and func.id in self.import_module_aliases
        ) or (
            isinstance(func, ast.Attribute)
            and func.attr == "import_module"
            and isinstance(func.value, ast.Name)
            and func.value.id in self.importlib_aliases
        )

        if is_import_module:
            literal: str | None = None
            if (
                node.args
                and isinstance(node.args[0], ast.Constant)
                and isinstance(node.args[0].value, str)
            ):
                # Only treat as absolute literal if non-relative.
                if not node.args[0].value.startswith("."):
                    literal = node.args[0].value
            elif not node.args:
                for kw in node.keywords:
                    if (
                        kw.arg == "name"
                        and isinstance(kw.value, ast.Constant)
                        and isinstance(kw.value.value, str)
                        and not kw.value.value.startswith(".")
                    ):
                        literal = kw.value.value
            self.dynamic_imports.append(
                DynamicImportRef(
                    file=self.rel_path,
                    lineno=node.lineno,
                    kind="importlib.import_module",
                    literal_target=literal,
                    snippet=ast.unparse(node),
                )
            )
            return

        # 3. __import__(...)
        if isinstance(func, ast.Name) and func.id == "__import__":
            literal = None
            if (
                node.args
                and isinstance(node.args[0], ast.Constant)
                and isinstance(node.args[0].value, str)
            ):
                literal = node.args[0].value
            self.dynamic_imports.append(
                DynamicImportRef(
                    file=self.rel_path,
                    lineno=node.lineno,
                    kind="__import__",
                    literal_target=literal,
                    snippet=ast.unparse(node),
                )
            )
            return

        # 4. importlib.util.spec_from_file_location(...)
        if isinstance(func, ast.Attribute) and func.attr == "spec_from_file_location":
            self.dynamic_imports.append(
                DynamicImportRef(
                    file=self.rel_path,
                    lineno=node.lineno,
                    kind="spec_from_file_location",
                    literal_target=None,
                    snippet=ast.unparse(node),
                )
            )
            return

        # 5. pkgutil.iter_modules / pkgutil.walk_packages
        if (
            isinstance(func, ast.Attribute)
            and func.attr in ("iter_modules", "walk_packages")
            and isinstance(func.value, ast.Name)
            and func.value.id in self.pkgutil_aliases
        ):
            self.dynamic_imports.append(
                DynamicImportRef(
                    file=self.rel_path,
                    lineno=node.lineno,
                    kind=f"pkgutil.{func.attr}",
                    literal_target=None,
                    snippet=ast.unparse(node),
                )
            )
            return

        # 6. mock.patch / mocker.patch / monkeypatch.setattr string targets.
        if (isinstance(func, ast.Name) and func.id == "patch") or (
            isinstance(func, ast.Attribute) and func.attr in ("patch", "setattr")
        ):
            target_node: ast.expr | None = None
            if node.args:
                target_node = node.args[0]
            else:
                for kw in node.keywords:
                    if kw.arg == "target":
                        target_node = kw.value
                        break
            if isinstance(target_node, ast.Constant) and isinstance(
                target_node.value, str
            ):
                target_str = target_node.value
                # Only dotted module-like paths (not single attribute names)
                if "." in target_str and all(
                    p.isidentifier() for p in target_str.split(".")
                ):
                    self.patch_targets.append(
                        PatchRef(
                            target=target_str, lineno=node.lineno, scope=self.scope
                        )
                    )


def _extract_param_names(args: ast.arguments, drop_first: bool = False) -> list[str]:
    """Extract positional and keyword-only parameter names from `args`."""
    positional = [a.arg for a in args.posonlyargs] + [a.arg for a in args.args]
    if drop_first and positional:
        positional = positional[1:]
    kwonly = [a.arg for a in args.kwonlyargs]
    return positional + kwonly


def _collect_top_level_imports(
    stmts: list[ast.stmt],
    in_type_checking: bool = False,
) -> list[ImportRef]:
    """Collect module-level imports (including top-level if/try/with)."""
    found: list[ImportRef] = []
    for stmt in stmts:
        if isinstance(stmt, ast.Import):
            for alias in stmt.names:
                local_name = (
                    alias.asname if alias.asname else alias.name.split(".", 1)[0]
                )
                found.append(
                    ImportRef(
                        module=alias.name,
                        names=(),
                        aliases=((alias.name, local_name),),
                        level=0,
                        lineno=stmt.lineno,
                        in_type_checking=in_type_checking,
                        is_from=False,
                        scope="module",
                    )
                )
        elif isinstance(stmt, ast.ImportFrom):
            names = tuple(a.name for a in stmt.names)
            aliases = tuple(
                (a.name, a.asname if a.asname else a.name) for a in stmt.names
            )
            found.append(
                ImportRef(
                    module=stmt.module,
                    names=names,
                    aliases=aliases,
                    level=stmt.level,
                    lineno=stmt.lineno,
                    in_type_checking=in_type_checking,
                    is_from=True,
                    scope="module",
                )
            )
        elif isinstance(stmt, ast.If):
            if _is_type_checking_test(stmt.test):
                found.extend(
                    _collect_top_level_imports(stmt.body, in_type_checking=True)
                )
                found.extend(
                    _collect_top_level_imports(
                        stmt.orelse, in_type_checking=in_type_checking
                    )
                )
            else:
                found.extend(
                    _collect_top_level_imports(
                        stmt.body, in_type_checking=in_type_checking
                    )
                )
                found.extend(
                    _collect_top_level_imports(
                        stmt.orelse, in_type_checking=in_type_checking
                    )
                )
        elif isinstance(stmt, ast.Try):
            found.extend(
                _collect_top_level_imports(stmt.body, in_type_checking=in_type_checking)
            )
            for handler in stmt.handlers:
                found.extend(
                    _collect_top_level_imports(
                        handler.body, in_type_checking=in_type_checking
                    )
                )
            found.extend(
                _collect_top_level_imports(
                    stmt.orelse, in_type_checking=in_type_checking
                )
            )
            found.extend(
                _collect_top_level_imports(
                    stmt.finalbody, in_type_checking=in_type_checking
                )
            )
        elif isinstance(stmt, (ast.With, ast.AsyncWith, ast.For, ast.AsyncFor)):
            found.extend(
                _collect_top_level_imports(stmt.body, in_type_checking=in_type_checking)
            )
            if isinstance(stmt, (ast.For, ast.AsyncFor)):
                found.extend(
                    _collect_top_level_imports(
                        stmt.orelse, in_type_checking=in_type_checking
                    )
                )
    return found


def _parse_single_module(
    file_path: Path,
    rel_path: str,
    module_names: tuple[str, ...],
    test_patterns: tuple[str, ...],
) -> ModuleInfo:
    """Parse a single Python file into a ModuleInfo instance."""
    filename = file_path.name
    is_package_init = filename == "__init__.py"
    is_conftest = filename == "conftest.py"
    is_test_file = (not is_conftest) and _is_test_filename(filename, test_patterns)

    try:
        source = file_path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return ModuleInfo(
            rel_path=rel_path,
            module_names=module_names,
            is_package_init=is_package_init,
            is_conftest=is_conftest,
            is_test_file=is_test_file,
            parse_error=str(exc),
        )

    try:
        tree = ast.parse(source, filename=rel_path)
    except SyntaxError as exc:
        return ModuleInfo(
            rel_path=rel_path,
            module_names=module_names,
            is_package_init=is_package_init,
            is_conftest=is_conftest,
            is_test_file=is_test_file,
            parse_error=f"SyntaxError: {exc}",
        )

    top_imports = _collect_top_level_imports(tree.body)

    # Identify aliases for pytest, fixture, mark, importlib, pkgutil
    pytest_aliases: set[str] = {"pytest", "pytest_asyncio"}
    fixture_aliases: set[str] = set()
    mark_aliases: set[str] = set()
    importlib_aliases: set[str] = {"importlib"}
    import_module_aliases: set[str] = set()
    pkgutil_aliases: set[str] = {"pkgutil"}

    reexport_bindings: dict[str, ImportRef] = {}
    for imp in top_imports:
        if imp.in_type_checking:
            continue
        if not imp.is_from and imp.module:
            for orig, local in imp.aliases:
                if orig in ("pytest", "pytest_asyncio"):
                    pytest_aliases.add(local)
                elif orig == "importlib":
                    importlib_aliases.add(local)
                elif orig == "pkgutil":
                    pkgutil_aliases.add(local)
                reexport_bindings[local] = imp
        elif imp.is_from:
            mod = imp.module or ""
            for orig, local in imp.aliases:
                if mod in ("pytest", "_pytest.fixtures", "pytest_asyncio"):
                    if orig in ("fixture", "yield_fixture"):
                        fixture_aliases.add(local)
                    elif orig == "mark":
                        mark_aliases.add(local)
                elif mod == "importlib" and orig == "import_module":
                    import_module_aliases.add(local)
                if orig != "*":
                    reexport_bindings[local] = ImportRef(
                        module=imp.module,
                        names=(orig,),
                        aliases=((orig, local),),
                        level=imp.level,
                        lineno=imp.lineno,
                        in_type_checking=imp.in_type_checking,
                        is_from=True,
                        scope=imp.scope,
                    )

    defined_names: set[str] = set()
    all_exports: tuple[str, ...] | None = None
    pytest_plugins: list[str] = []
    pytest_hooks: list[str] = []
    module_usefixtures: list[str] = []
    module_param_non_ind: set[str] = set()
    module_param_ind: set[str] = set()

    # Pass 1: definitions, __all__, pytest_plugins, pytestmark, and hooks.
    for stmt in tree.body:
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
            defined_names.add(stmt.name)
            reexport_bindings.pop(stmt.name, None)
            if stmt.name.startswith("pytest_"):
                pytest_hooks.append(stmt.name)
        elif isinstance(stmt, ast.ClassDef):
            defined_names.add(stmt.name)
            reexport_bindings.pop(stmt.name, None)
        elif isinstance(stmt, ast.Assign):
            for target in stmt.targets:
                if isinstance(target, ast.Name):
                    name = target.id
                    defined_names.add(name)
                    # Alias assignments (`X = Y`) override raw re-exports.
                    if name in reexport_bindings:
                        reexport_bindings.pop(name, None)
                    if name == "__all__":
                        lits = _extract_string_literals(stmt.value)
                        if lits or isinstance(stmt.value, (ast.List, ast.Tuple)):
                            all_exports = tuple(lits)
                    elif name == "pytest_plugins":
                        pytest_plugins.extend(_extract_string_literals(stmt.value))
                    elif name == "pytestmark":
                        _extract_pytestmark(
                            stmt.value,
                            pytest_aliases,
                            mark_aliases,
                            module_usefixtures,
                            module_param_non_ind,
                            module_param_ind,
                        )
        elif isinstance(stmt, ast.AugAssign) and isinstance(stmt.target, ast.Name):
            if stmt.target.id == "pytest_plugins":
                pytest_plugins.extend(_extract_string_literals(stmt.value))
            elif stmt.target.id == "__all__" and all_exports is not None:
                all_exports = (*all_exports, *_extract_string_literals(stmt.value))
        elif isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name):
            defined_names.add(stmt.target.id)
            reexport_bindings.pop(stmt.target.id, None)
            if stmt.target.id == "pytest_plugins" and stmt.value is not None:
                pytest_plugins.extend(_extract_string_literals(stmt.value))

    all_imports: list[ImportRef] = list(top_imports)
    all_dynamic_imports: list[DynamicImportRef] = []
    all_patch_targets: list[PatchRef] = []
    bare_name_uses: set[str] = set()
    all_used_attrs: dict[str, set[str]] = {}
    module_level_used_names: set[str] = set()
    module_level_used_attrs: dict[str, set[str]] = {}
    helper_deps: dict[str, frozenset[str]] = {}
    helper_attrs: dict[str, dict[str, frozenset[str]]] = {}
    fixtures: list[FixtureDef] = []
    test_items: list[TestItemDef] = []

    def _merge_collector(col: _UsageCollector) -> None:
        all_dynamic_imports.extend(col.dynamic_imports)
        all_patch_targets.extend(col.patch_targets)
        all_imports.extend(col.local_imports)
        bare_name_uses.update(col.bare_name_uses)
        for k, vals in col.used_attrs.items():
            all_used_attrs.setdefault(k, set()).update(vals)

    def _analyze_function(
        fn: ast.FunctionDef | ast.AsyncFunctionDef,
        class_name: str | None,
        class_usefixtures: list[str],
        class_param_non_ind: set[str],
        class_param_ind: set[str],
        class_used_names: set[str],
        class_used_attrs: dict[str, set[str]],
    ) -> None:
        scope_name = f"{class_name}.{fn.name}" if class_name else fn.name
        col = _UsageCollector(
            rel_path=rel_path,
            scope=scope_name,
            importlib_aliases=importlib_aliases,
            import_module_aliases=import_module_aliases,
            pkgutil_aliases=pkgutil_aliases,
        )
        for dec in fn.decorator_list:
            col.visit(dec)
        for default in fn.args.defaults:
            col.visit(default)
        for kw_default in fn.args.kw_defaults:
            if kw_default is not None:
                col.visit(kw_default)
        for body_stmt in fn.body:
            col.visit(body_stmt)
        _merge_collector(col)

        # Check fixture decorator
        is_fixture = False
        custom_name: str | None = None
        autouse = False
        fx_scope = "function"
        fn_usefixtures: list[str] = list(module_usefixtures) + list(class_usefixtures)
        fn_param_non_ind: set[str] = set(module_param_non_ind) | set(
            class_param_non_ind
        )
        fn_param_ind: set[str] = set(module_param_ind) | set(class_param_ind)

        for dec in fn.decorator_list:
            fx_match, cname, fx_auto, fscope = _parse_fixture_decorator(
                dec, pytest_aliases, fixture_aliases
            )
            if fx_match:
                is_fixture = True
                custom_name = cname
                autouse = fx_auto
                fx_scope = fscope

            uf_call = _is_mark_call(dec, "usefixtures", pytest_aliases, mark_aliases)
            if uf_call is not None:
                for arg in uf_call.args:
                    fn_usefixtures.extend(_extract_string_literals(arg))

            pm_call = _is_mark_call(dec, "parametrize", pytest_aliases, mark_aliases)
            if pm_call is not None:
                non_ind, ind = _parse_parametrize_args(pm_call)
                fn_param_non_ind.update(non_ind)
                fn_param_ind.update(ind)

        # Indirect wins if explicitly marked indirect
        fn_param_non_ind -= fn_param_ind

        drop_first = class_name is not None and not _is_staticmethod(fn)
        params = _extract_param_names(fn.args, drop_first=drop_first)

        if is_fixture:
            fx_name = custom_name if custom_name else fn.name
            fx_params = list(dict.fromkeys([*params, *col.getfixturevalue_names]))
            fixtures.append(
                FixtureDef(
                    file=rel_path,
                    name=fx_name,
                    func_name=fn.name,
                    class_name=class_name,
                    lineno=fn.lineno,
                    scope=fx_scope,
                    autouse=autouse,
                    params=tuple(fx_params),
                    used_names=frozenset(col.used_names | class_used_names),
                    used_attrs=_freeze_attr_map(col.used_attrs, class_used_attrs),
                    local_imports=tuple(col.local_imports),
                    patch_targets=tuple(col.patch_targets),
                    has_dynamic_getfixturevalue=col.has_dynamic_getfixturevalue,
                )
            )
            return

        if is_test_file and fn.name.startswith("test_"):
            nodeid = (
                f"{rel_path}::{class_name}::{fn.name}"
                if class_name
                else f"{rel_path}::{fn.name}"
            )
            param_fixtures = [p for p in params if p not in fn_param_non_ind]
            requested = list(
                dict.fromkeys(
                    [*param_fixtures, *fn_usefixtures, *col.getfixturevalue_names]
                )
            )
            test_items.append(
                TestItemDef(
                    file=rel_path,
                    nodeid=nodeid,
                    name=fn.name,
                    class_name=class_name,
                    lineno=fn.lineno,
                    requested_fixtures=tuple(requested),
                    usefixtures=tuple(dict.fromkeys(fn_usefixtures)),
                    parametrized_args=frozenset(fn_param_non_ind),
                    used_names=frozenset(col.used_names | class_used_names),
                    used_attrs=_freeze_attr_map(col.used_attrs, class_used_attrs),
                    local_imports=tuple(col.local_imports),
                    patch_targets=tuple(col.patch_targets),
                    has_dynamic_getfixturevalue=col.has_dynamic_getfixturevalue,
                )
            )
            return

        # Regular helper function or pytest hook
        if class_name is None:
            helper_deps[fn.name] = frozenset(col.used_names)
            helper_attrs[fn.name] = _freeze_attr_map(col.used_attrs)

    def _analyze_class(cls: ast.ClassDef, outer_name: str | None = None) -> None:
        full_cls_name = f"{outer_name}::{cls.name}" if outer_name else cls.name
        is_test_class = (
            is_test_file and cls.name.startswith("Test") and not _has_init_method(cls)
        )

        cls_usefixtures: list[str] = []
        cls_param_non_ind: set[str] = set()
        cls_param_ind: set[str] = set()

        for dec in cls.decorator_list:
            uf_call = _is_mark_call(dec, "usefixtures", pytest_aliases, mark_aliases)
            if uf_call is not None:
                for arg in uf_call.args:
                    cls_usefixtures.extend(_extract_string_literals(arg))
            pm_call = _is_mark_call(dec, "parametrize", pytest_aliases, mark_aliases)
            if pm_call is not None:
                non_ind, ind = _parse_parametrize_args(pm_call)
                cls_param_non_ind.update(non_ind)
                cls_param_ind.update(ind)

        # Collect class header (bases, decorators) & non-method body statements
        cls_col = _UsageCollector(
            rel_path=rel_path,
            scope=full_cls_name,
            importlib_aliases=importlib_aliases,
            import_module_aliases=import_module_aliases,
            pkgutil_aliases=pkgutil_aliases,
        )
        for base in cls.bases:
            cls_col.visit(base)
        for dec in cls.decorator_list:
            cls_col.visit(dec)
        for stmt in cls.body:
            if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                continue
            cls_col.visit(stmt)
        _merge_collector(cls_col)

        # Collect helper method names so test methods inherit class deps.
        all_cls_names: set[str] = set(cls_col.used_names)
        all_cls_attrs: dict[str, set[str]] = {
            k: set(v) for k, v in cls_col.used_attrs.items()
        }

        method_nodes: list[ast.FunctionDef | ast.AsyncFunctionDef] = []
        nested_classes: list[ast.ClassDef] = []
        for stmt in cls.body:
            if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
                method_nodes.append(stmt)
                if not stmt.name.startswith("test_"):
                    m_col = _UsageCollector(
                        rel_path=rel_path,
                        scope=f"{full_cls_name}.{stmt.name}",
                        importlib_aliases=importlib_aliases,
                        import_module_aliases=import_module_aliases,
                        pkgutil_aliases=pkgutil_aliases,
                    )
                    m_col.visit(stmt)
                    all_cls_names.update(m_col.used_names)
                    for k, vals in m_col.used_attrs.items():
                        all_cls_attrs.setdefault(k, set()).update(vals)
            elif isinstance(stmt, ast.ClassDef):
                nested_classes.append(stmt)

        if is_test_class:
            for fn in method_nodes:
                _analyze_function(
                    fn,
                    class_name=full_cls_name,
                    class_usefixtures=cls_usefixtures,
                    class_param_non_ind=cls_param_non_ind,
                    class_param_ind=cls_param_ind,
                    class_used_names=all_cls_names,
                    class_used_attrs=all_cls_attrs,
                )
            for nested in nested_classes:
                _analyze_class(nested, outer_name=full_cls_name)
        else:
            # Non-test class (helper, mixin, source): record in helper_deps.
            full_col = _UsageCollector(
                rel_path=rel_path,
                scope=full_cls_name,
                importlib_aliases=importlib_aliases,
                import_module_aliases=import_module_aliases,
                pkgutil_aliases=pkgutil_aliases,
            )
            for fn in method_nodes:
                full_col.visit(fn)
            for nested in nested_classes:
                full_col.visit(nested)
            _merge_collector(full_col)
            all_cls_names.update(full_col.used_names)
            for k, vals in full_col.used_attrs.items():
                all_cls_attrs.setdefault(k, set()).update(vals)
            if outer_name is None:
                helper_deps[cls.name] = frozenset(all_cls_names)
                helper_attrs[cls.name] = _freeze_attr_map(all_cls_attrs)

    # Pass 2: analyze every top-level statement
    for stmt in tree.body:
        if isinstance(stmt, (ast.Import, ast.ImportFrom)):
            continue
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
            _analyze_function(
                stmt,
                class_name=None,
                class_usefixtures=[],
                class_param_non_ind=set(),
                class_param_ind=set(),
                class_used_names=set(),
                class_used_attrs={},
            )
        elif isinstance(stmt, ast.ClassDef):
            _analyze_class(stmt)
        elif (
            isinstance(stmt, ast.Assign)
            and len(stmt.targets) == 1
            and isinstance(stmt.targets[0], ast.Name)
        ):
            # Track constant assignments in helper_deps (e.g. DATA = make()).
            target_name = stmt.targets[0].id
            col = _UsageCollector(
                rel_path=rel_path,
                scope="module",
                importlib_aliases=importlib_aliases,
                import_module_aliases=import_module_aliases,
                pkgutil_aliases=pkgutil_aliases,
            )
            col.visit(stmt.value)
            _merge_collector(col)
            helper_deps[target_name] = frozenset(col.used_names)
            helper_attrs[target_name] = _freeze_attr_map(col.used_attrs)
            # Top-level pytestmark and calls also impact module level.
            if target_name == "pytestmark" or _contains_call_or_side_effect(stmt.value):
                module_level_used_names.update(col.used_names)
                for k, vals in col.used_attrs.items():
                    module_level_used_attrs.setdefault(k, set()).update(vals)
        else:
            # Top-level expressions, if-blocks, try-blocks, etc.
            if isinstance(stmt, ast.If) and _is_type_checking_test(stmt.test):
                # Skip TYPE_CHECKING block for runtime module-level usage.
                continue
            col = _UsageCollector(
                rel_path=rel_path,
                scope="module",
                importlib_aliases=importlib_aliases,
                import_module_aliases=import_module_aliases,
                pkgutil_aliases=pkgutil_aliases,
            )
            col.visit(stmt)
            _merge_collector(col)
            module_level_used_names.update(col.used_names)
            for k, vals in col.used_attrs.items():
                module_level_used_attrs.setdefault(k, set()).update(vals)

    return ModuleInfo(
        rel_path=rel_path,
        module_names=module_names,
        is_package_init=is_package_init,
        is_conftest=is_conftest,
        is_test_file=is_test_file,
        imports=tuple(all_imports),
        dynamic_imports=tuple(all_dynamic_imports),
        patch_targets=tuple(all_patch_targets),
        defined_names=frozenset(defined_names),
        all_exports=all_exports,
        reexport_bindings=reexport_bindings,
        module_level_used_names=frozenset(module_level_used_names),
        module_level_used_attrs=_freeze_attr_map(module_level_used_attrs),
        bare_name_uses=frozenset(bare_name_uses),
        all_used_attrs=_freeze_attr_map(all_used_attrs),
        helper_deps=helper_deps,
        helper_attrs=helper_attrs,
        fixtures=tuple(fixtures),
        test_items=tuple(test_items),
        pytest_plugins=tuple(dict.fromkeys(pytest_plugins)),
        pytest_hooks=tuple(pytest_hooks),
        module_usefixtures=tuple(dict.fromkeys(module_usefixtures)),
        module_parametrize_non_indirect=frozenset(
            module_param_non_ind - module_param_ind
        ),
        module_parametrize_indirect=frozenset(module_param_ind),
    )


def _extract_pytestmark(
    value: ast.expr,
    pytest_aliases: set[str],
    mark_aliases: set[str],
    usefixtures_out: list[str],
    param_non_ind_out: set[str],
    param_ind_out: set[str],
) -> None:
    nodes = list(value.elts) if isinstance(value, (ast.List, ast.Tuple)) else [value]
    for node in nodes:
        uf = _is_mark_call(node, "usefixtures", pytest_aliases, mark_aliases)
        if uf is not None:
            for arg in uf.args:
                usefixtures_out.extend(_extract_string_literals(arg))
        pm = _is_mark_call(node, "parametrize", pytest_aliases, mark_aliases)
        if pm is not None:
            non_ind, ind = _parse_parametrize_args(pm)
            param_non_ind_out.update(non_ind)
            param_ind_out.update(ind)


def _is_staticmethod(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    return any(
        isinstance(dec, ast.Name) and dec.id == "staticmethod"
        for dec in fn.decorator_list
    )


def _has_init_method(cls: ast.ClassDef) -> bool:
    return any(
        isinstance(stmt, ast.FunctionDef) and stmt.name == "__init__"
        for stmt in cls.body
    )


def _contains_call_or_side_effect(expr: ast.expr) -> bool:
    return any(isinstance(node, ast.Call) for node in ast.walk(expr))


def _freeze_attr_map(
    *maps: dict[str, set[str]],
) -> dict[str, frozenset[str]]:
    merged: dict[str, set[str]] = {}
    for mp in maps:
        for k, vals in mp.items():
            merged.setdefault(k, set()).update(vals)
    return {k: frozenset(v) for k, v in merged.items()}


def parse_project(
    root: str | Path,
    *,
    exclude_dirs: frozenset[str] = DEFAULT_EXCLUDE_DIRS,
) -> ProjectIndex:
    """Walk and AST-parse all Python files in a repository.

    Args:
        root: Path to the repository root directory.
        exclude_dirs: Directory names excluded from traversal.

    Returns:
        A populated `ProjectIndex` for the repository.
    """
    start = time.perf_counter()
    root_path = Path(root).resolve()
    pyproject = _load_pyproject(root_path)
    source_roots = detect_source_roots(root_path, pyproject, exclude_dirs=exclude_dirs)
    test_patterns = _get_test_file_patterns(pyproject)

    modules: dict[str, ModuleInfo] = {}
    module_to_file: dict[str, str] = {}
    package_dirs: dict[str, str] = {}
    test_files: list[str] = []
    conftest_files: list[str] = []

    py_files: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(root_path):
        dirnames[:] = sorted(
            d for d in dirnames if not _is_excluded_dir(d, exclude_dirs)
        )
        cur = Path(dirpath)
        for fname in sorted(filenames):
            if fname.endswith(".py"):
                py_files.append(cur / fname)

        # Register namespace package directories relative to source roots
        if cur != root_path:
            for sroot in source_roots:
                try:
                    rel_dir = cur.relative_to(sroot)
                except ValueError:
                    continue
                if rel_dir.parts and all(p.isidentifier() for p in rel_dir.parts):
                    pkg_dotted = ".".join(rel_dir.parts)
                    package_dirs.setdefault(
                        pkg_dotted, _to_posix(cur.relative_to(root_path))
                    )

    for py_file in py_files:
        rel_path = _to_posix(py_file.relative_to(root_path))
        mod_names = _compute_module_names(py_file, source_roots)
        info = _parse_single_module(py_file, rel_path, mod_names, test_patterns)
        modules[rel_path] = info
        if info.is_test_file:
            test_files.append(rel_path)
        if info.is_conftest:
            conftest_files.append(rel_path)

        # Map dotted module names -> rel_path; deeper source root wins,
        # and explicit __init__.py wins over bare namespace directories.
        for idx, mname in enumerate(mod_names):
            if mname not in module_to_file:
                module_to_file[mname] = rel_path
            elif idx == 0:
                # Primary module from deeper root overrides flat root.
                existing = module_to_file[mname]
                if not existing.endswith("__init__.py") and rel_path.endswith(
                    "__init__.py"
                ):
                    module_to_file[mname] = rel_path

    elapsed_ms = (time.perf_counter() - start) * 1000.0
    return ProjectIndex(
        root=root_path,
        source_roots=source_roots,
        modules=modules,
        module_to_file=module_to_file,
        package_dirs=package_dirs,
        test_files=tuple(sorted(test_files)),
        conftest_files=tuple(sorted(conftest_files)),
        parse_time_ms=elapsed_ms,
        pyproject_config=pyproject,
    )
