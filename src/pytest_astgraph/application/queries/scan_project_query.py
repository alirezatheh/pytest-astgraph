"""Query for scanning repository Python files into a `ProjectIndex`."""

import os
import time
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pytest_astgraph.application.mediator import Mediator
from pytest_astgraph.application.queries.base import QueryHandler
from pytest_astgraph.domain.ast_parser import (
    get_test_file_patterns,
    is_test_filename,
    parse_pyproject_toml,
    parse_python_source,
)
from pytest_astgraph.domain.module import (
    DEFAULT_EXCLUDE_DIRS,
    ModuleInfo,
    ProjectIndex,
)


def _to_posix(path: Path) -> str:
    return path.as_posix()


def _nested_dict(mapping: dict[str, Any], *keys: str) -> dict[str, Any]:
    current: Any = mapping
    for key in keys:
        if not isinstance(current, dict):
            return {}
        current = current.get(key)
    return current if isinstance(current, dict) else {}


def _string_list(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, list):
        return [entry for entry in value if isinstance(entry, str)]
    return []


def _is_excluded_dir(name: str, exclude_dirs: frozenset[str]) -> bool:
    if name in exclude_dirs:
        return True
    return name.endswith(".egg-info")


def load_pyproject(root: Path) -> dict[str, Any]:
    """Read `pyproject.toml` under `root` and delegate TOML parsing to domain.

    Args:
        root: Repository root directory.

    Returns:
        Parsed dictionary, or an empty dictionary when missing or invalid.
    """
    pyproject_path = root / "pyproject.toml"
    if not pyproject_path.is_file():
        return {}
    try:
        raw_text = pyproject_path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return {}
    return parse_pyproject_toml(raw_text)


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

    # 1. Explicit pyproject.toml declarations first (highest priority).
    ini_opts = _nested_dict(pyproject, "tool", "pytest", "ini_options")
    for entry in _string_list(ini_opts.get("pythonpath")):
        _add(root / entry)

    find_cfg = _nested_dict(pyproject, "tool", "setuptools", "packages", "find")
    for entry in _string_list(find_cfg.get("where")):
        _add(root / entry)

    astgraph_cfg = _nested_dict(pyproject, "tool", "astgraph")
    for entry in _string_list(astgraph_cfg.get("source_roots")):
        _add(root / entry)

    # 2. Standard src/ layout.
    src_dir = root / "src"
    if src_dir.is_dir():
        _add(src_dir)

    # 3. Monorepo nested subprojects (up to depth 3).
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

    # 4. Repo root itself (flat layout & tests/).
    _add(root_resolved)

    # Sort deeper roots first so src/ and subproject/src take precedence.
    candidates.sort(key=lambda p: (p == root_resolved, -len(p.parts), p.as_posix()))
    return tuple(candidates)


def resolve_changed_paths(paths: Iterable[str]) -> list[str]:
    """Resolve absolute filesystem paths before pure domain normalization.

    Args:
        paths: Raw relative or absolute changed path strings.

    Returns:
        Path strings with absolute paths symlink-resolved.
    """
    resolved: list[str] = []
    for raw in paths:
        stripped = raw.strip()
        if not stripped:
            continue
        candidate = Path(stripped)
        if candidate.is_absolute():
            resolved.append(str(candidate.resolve()))
        else:
            resolved.append(stripped)
    return resolved


def _compute_module_names(
    file_path: Path, source_roots: tuple[Path, ...]
) -> tuple[str, ...]:
    """Compute dotted module names for `file_path` across `source_roots`."""
    names: list[str] = []
    for sroot in source_roots:
        try:
            rel = file_path.relative_to(sroot)
        except ValueError:
            continue
        parts = list(rel.parts)
        if parts[-1] == "__init__.py":
            mod_parts = parts[:-1]
        else:
            mod_parts = [*parts[:-1], Path(parts[-1]).stem]
        if not mod_parts:
            continue
        if not all(part.isidentifier() for part in mod_parts):
            continue
        names.append(".".join(mod_parts))
    return tuple(dict.fromkeys(names))


def _scan_module_file(
    file_path: Path,
    rel_path: str,
    module_names: tuple[str, ...],
    test_patterns: tuple[str, ...],
) -> ModuleInfo:
    """Read UTF-8 text from `file_path` and parse it via `ast_parser`."""
    filename = file_path.name
    is_package_init = filename == "__init__.py"
    is_conftest = filename == "conftest.py"
    is_test_file = (not is_conftest) and is_test_filename(filename, test_patterns)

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

    return parse_python_source(
        source,
        rel_path=rel_path,
        module_names=module_names,
        test_patterns=test_patterns,
    )


@dataclass(frozen=True)
class ScanProjectQueryRequest:
    """Validated query request for scanning a repo into a `ProjectIndex`."""

    repo_root: str | Path
    exclude_dirs: frozenset[str] = DEFAULT_EXCLUDE_DIRS

    def __post_init__(self) -> None:
        if not str(self.repo_root).strip():
            raise ValueError("`repo_root` must not be empty.")


@dataclass(frozen=True)
class ScanProjectQueryResponse:
    """Query response containing the scanned repository `ProjectIndex`."""

    index: ProjectIndex


@Mediator.register
class ScanProjectQuery(QueryHandler[ScanProjectQueryRequest, ScanProjectQueryResponse]):
    """Walk and AST-parse repository Python files into a `ProjectIndex`."""

    def handle(self, request: ScanProjectQueryRequest) -> ScanProjectQueryResponse:
        """Scan `request.repo_root` and return its `ProjectIndex` response.

        Args:
            request: Validated project scan query parameters.

        Returns:
            `ScanProjectQueryResponse` holding the populated `ProjectIndex`.
        """
        start = time.perf_counter()
        root_path = Path(request.repo_root).resolve()
        pyproject = load_pyproject(root_path)
        source_roots = detect_source_roots(
            root_path,
            pyproject,
            exclude_dirs=request.exclude_dirs,
        )
        test_patterns = get_test_file_patterns(pyproject)

        modules: dict[str, ModuleInfo] = {}
        module_to_file: dict[str, str] = {}
        package_dirs: dict[str, str] = {}
        test_files: list[str] = []
        conftest_files: list[str] = []

        py_files: list[Path] = []
        for dirpath, dirnames, filenames in os.walk(root_path):
            dirnames[:] = sorted(
                d for d in dirnames if not _is_excluded_dir(d, request.exclude_dirs)
            )
            cur = Path(dirpath)
            for fname in sorted(filenames):
                if fname.endswith(".py"):
                    py_files.append(cur / fname)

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
            info = _scan_module_file(py_file, rel_path, mod_names, test_patterns)
            modules[rel_path] = info
            if info.is_test_file:
                test_files.append(rel_path)
            if info.is_conftest:
                conftest_files.append(rel_path)

            for idx, mname in enumerate(mod_names):
                if mname not in module_to_file:
                    module_to_file[mname] = rel_path
                elif idx == 0:
                    existing = module_to_file[mname]
                    if not existing.endswith("__init__.py") and rel_path.endswith(
                        "__init__.py"
                    ):
                        module_to_file[mname] = rel_path

        elapsed_ms = (time.perf_counter() - start) * 1000.0
        index = ProjectIndex(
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
        return ScanProjectQueryResponse(index=index)
