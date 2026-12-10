"""Git diff integration, safe fail-open rules, and test selection engine."""

import fnmatch

# Subprocess runs fixed git subcommands with argument lists and shell=False.
import subprocess  # nosec B404
import time
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from pytest_astgraph.graph import DependencyGraph, Edge, NodeKind, build_graph
from pytest_astgraph.parser import ModuleInfo, parse_project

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
        cfg = tool.get("astgraph", {}) if isinstance(tool, dict) else {}
        if not isinstance(cfg, dict):
            cfg = {}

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
    graph: DependencyGraph | None = field(default=None, repr=False)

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


def _run_git(repo_root: Path, args: list[str]) -> str:
    # Controlled git subcommand invocation without shell interpolation.
    try:
        proc = subprocess.run(  # nosec B603 B607
            ["git", *args],
            cwd=repo_root,
            capture_output=True,
            text=True,
            check=False,
        )
    except FileNotFoundError as exc:
        raise GitDiffError("git executable not found") from exc
    if proc.returncode != 0:
        stderr = (
            proc.stderr.strip() or proc.stdout.strip() or f"exit code {proc.returncode}"
        )
        raise GitDiffError(f"git {' '.join(args)} failed: {stderr}")
    return proc.stdout


def _parse_name_status(output: str, git_prefix: str) -> list[str]:
    paths: list[str] = []
    for raw_line in output.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        parts = line.split("\t")
        if len(parts) < 2:
            continue
        status = parts[0]
        raw_paths = (
            parts[1:3]
            if (status.startswith(("R", "C")) and len(parts) >= 3)
            else [parts[1]]
        )
        for path_str in raw_paths:
            norm = path_str.replace("\\", "/")
            if git_prefix:
                if not norm.startswith(git_prefix):
                    continue
                norm = norm[len(git_prefix) :]
            if norm:
                paths.append(norm)
    return paths


def get_changed_files(
    repo_root: str | Path,
    *,
    diff_ref: str | None = None,
    include_working_tree: bool = True,
) -> list[str]:
    """Collect changed file paths relative to `repo_root` via git.

    Args:
        repo_root: Path to the git repository or subdirectory root.
        diff_ref: Optional git diff ref or commit range.
        include_working_tree: Include staged, unstaged, and untracked files.

    Returns:
        Sorted list of POSIX paths relative to `repo_root`.
    """
    root_path = Path(repo_root).resolve()
    git_prefix = (
        _run_git(root_path, ["rev-parse", "--show-prefix"]).strip().replace("\\", "/")
    )
    if git_prefix and not git_prefix.endswith("/"):
        git_prefix += "/"

    changed: list[str] = []
    seen: set[str] = set()

    def _add_many(items: Iterable[str]) -> None:
        for item in items:
            if item not in seen:
                seen.add(item)
                changed.append(item)

    if diff_ref:
        if ".." in diff_ref or include_working_tree:
            out = _run_git(root_path, ["diff", "--name-status", diff_ref])
            _add_many(_parse_name_status(out, git_prefix))
        else:
            out = _run_git(root_path, ["diff", "--name-status", diff_ref, "HEAD"])
            _add_many(_parse_name_status(out, git_prefix))
    elif include_working_tree:
        staged = _run_git(root_path, ["diff", "--cached", "--name-status"])
        _add_many(_parse_name_status(staged, git_prefix))
        unstaged = _run_git(root_path, ["diff", "--name-status"])
        _add_many(_parse_name_status(unstaged, git_prefix))

    if include_working_tree and (not diff_ref or ".." not in diff_ref):
        untracked = _run_git(root_path, ["ls-files", "--others", "--exclude-standard"])
        for line in untracked.splitlines():
            norm = line.strip().replace("\\", "/")
            if not norm:
                continue
            if git_prefix and norm.startswith(git_prefix):
                norm = norm[len(git_prefix) :]
            if norm and norm not in seen:
                seen.add(norm)
                changed.append(norm)

    return sorted(changed)


def _normalize_changed_paths(repo_root: Path, paths: Iterable[str]) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for raw in paths:
        stripped = raw.strip()
        if not stripped:
            continue
        candidate = Path(stripped)
        if candidate.is_absolute():
            try:
                norm = candidate.resolve().relative_to(repo_root).as_posix()
            except ValueError:
                continue
        else:
            norm = candidate.as_posix().lstrip("./")
        if norm and norm not in seen:
            seen.add(norm)
            out.append(norm)
    return sorted(out)


def _matches_sentinel(rel_path: str, patterns: tuple[str, ...]) -> str | None:
    basename = Path(rel_path).name
    for pat in patterns:
        if fnmatch.fnmatch(rel_path, pat) or fnmatch.fnmatch(basename, pat):
            return pat
    return None


def _is_root_conftest(rel_path: str, mod: ModuleInfo | None) -> bool:
    if rel_path in ROOT_CONFTEST_PATHS:
        return True
    return bool(mod is not None and mod.is_conftest and "/" not in rel_path)


def _check_fail_open(
    changed_files: list[str],
    graph: DependencyGraph,
    config: FailOpenConfig,
) -> str | None:
    """Return a fallback reason if any fail-open rule triggers, else `None`."""
    if not config.enabled:
        return None

    for rel_path in changed_files:
        pat = _matches_sentinel(rel_path, config.sentinel_patterns)
        if pat is not None:
            return f"Sentinel file changed: {rel_path} (matched '{pat}')"

        if config.fail_open_on_root_conftest:
            mod = graph.index.modules.get(rel_path)
            if _is_root_conftest(rel_path, mod):
                if mod is None:
                    return f"Root conftest.py deleted or unreadable: {rel_path}"
                if mod.parse_error:
                    return (
                        f"Root conftest.py parse error: {rel_path} ({mod.parse_error})"
                    )
                has_autouse = any(fx.autouse for fx in mod.fixtures)
                if has_autouse or mod.pytest_hooks:
                    reasons: list[str] = []
                    if has_autouse:
                        reasons.append("autouse fixtures")
                    if mod.pytest_hooks:
                        hooks = ", ".join(mod.pytest_hooks[:3])
                        reasons.append(f"pytest hooks ({hooks})")
                    joined = " and ".join(reasons)
                    return f"Root conftest.py with {joined} changed: {rel_path}"

    if config.fail_open_on_dynamic_imports and graph.unresolved_dynamic_imports:
        first = graph.unresolved_dynamic_imports[0]
        total_dyn = len(graph.unresolved_dynamic_imports)
        return (
            f"Unresolved dynamic import detected ({total_dyn} total, "
            f"e.g. {first.file}:{first.lineno} {first.kind})"
        )

    return None


def _find_deleted_module_dependents(
    deleted_rel_path: str,
    graph: DependencyGraph,
) -> list[str]:
    """Find modules or test files referencing a deleted Python file."""
    seeds: list[str] = []
    if not deleted_rel_path.endswith(".py"):
        return seeds

    # If a conftest.py was deleted, impact all tests in its directory subtree.
    if Path(deleted_rel_path).name == "conftest.py":
        parent = Path(deleted_rel_path).parent.as_posix()
        prefix = "" if parent == "." else f"{parent}/"
        for tf in graph.all_test_files:
            if not prefix or tf.startswith(prefix):
                seeds.append(tf)
        return seeds

    # Compute probable dotted module names for the deleted file.
    root = graph.index.root
    full_path = root / deleted_rel_path
    deleted_mod_names: set[str] = set()
    for sroot in graph.index.source_roots:
        try:
            rel = full_path.relative_to(sroot)
        except ValueError:
            continue
        parts = list(rel.parts)
        if not parts:
            continue
        mod_parts = (
            parts[:-1]
            if parts[-1] == "__init__.py"
            else [*parts[:-1], Path(parts[-1]).stem]
        )
        if mod_parts and all(p.isidentifier() for p in mod_parts):
            deleted_mod_names.add(".".join(mod_parts))

    if not deleted_mod_names:
        return seeds

    for rel_path, mod in graph.index.modules.items():
        for imp in mod.imports:
            if imp.module and imp.module in deleted_mod_names:
                seeds.append(rel_path)
                break
            if imp.module:
                for orig in imp.names:
                    if f"{imp.module}.{orig}" in deleted_mod_names:
                        seeds.append(rel_path)
                        break
    return seeds


def select_affected_tests(
    repo_root: str | Path,
    *,
    diff_ref: str | None = None,
    changed_files: Iterable[str] | None = None,
    include_working_tree: bool = True,
    granularity: Literal["item", "file"] = "item",
    explain: bool = False,
    fail_open: bool | None = None,
    fail_open_config: FailOpenConfig | None = None,
    fail_open_on_dynamic_imports: bool | None = None,
    include_type_checking: bool = False,
    graph: DependencyGraph | None = None,
) -> SelectionResult:
    """Build or reuse the AST graph and select impacted pytest tests.

    Args:
        repo_root: Path to the Python repository root.
        diff_ref: Optional git diff ref or commit range.
        changed_files: Optional explicit changed paths bypassing git.
        include_working_tree: Include staged, unstaged, and untracked files.
        granularity: Selection granularity (`item` or `file`).
        explain: Compute shortest dependency paths for selected targets.
        fail_open: Optional override for fail-open fallback rules.
        fail_open_config: Optional explicit `FailOpenConfig` instance.
        fail_open_on_dynamic_imports: Fail open on unresolved dynamic imports.
        include_type_checking: Include imports inside `if TYPE_CHECKING:`.
        graph: Optional pre-built `DependencyGraph` to reuse.

    Returns:
        `SelectionResult` containing selected/skipped tests and diagnostics.
    """
    root_path = Path(repo_root).resolve()

    if graph is None:
        index = parse_project(root_path)
        graph = build_graph(index, include_type_checking=include_type_checking)
    else:
        index = graph.index

    select_start = time.perf_counter()

    effective_config = (
        fail_open_config
        if fail_open_config is not None
        else FailOpenConfig.from_pyproject(
            index.pyproject_config,
            enabled=fail_open,
            fail_open_on_dynamic_imports=fail_open_on_dynamic_imports,
        )
    )

    all_test_files = list(graph.all_test_files)
    all_test_items = list(graph.all_test_items)

    # Resolve changed files.
    git_error: str | None = None
    if changed_files is not None:
        resolved_changed = _normalize_changed_paths(root_path, changed_files)
    else:
        try:
            resolved_changed = get_changed_files(
                root_path,
                diff_ref=diff_ref,
                include_working_tree=include_working_tree,
            )
        except GitDiffError as exc:
            if effective_config.enabled:
                git_error = str(exc)
                resolved_changed = []
            else:
                raise

    warnings: list[str] = []
    for dyn in graph.unresolved_dynamic_imports:
        warnings.append(
            f"Dynamic import in {dyn.file}:{dyn.lineno} ({dyn.kind}: {dyn.snippet})"
        )

    # Check fail-open triggers.
    fallback_reason = git_error or _check_fail_open(
        resolved_changed, graph, effective_config
    )
    if fallback_reason is not None:
        select_ms = (time.perf_counter() - select_start) * 1000.0
        return SelectionResult(
            repo_root=str(root_path),
            changed_files=resolved_changed,
            selected_files=all_test_files,
            selected_items=all_test_items,
            skipped_files=[],
            skipped_items=[],
            total_test_files=len(all_test_files),
            total_test_items=len(all_test_items),
            granularity=granularity,
            fallback_triggered=True,
            fallback_reason=fallback_reason,
            warnings=warnings,
            parse_time_ms=index.parse_time_ms,
            select_time_ms=select_ms,
            graph=graph,
        )

    # Build BFS seeds from changed files, including deleted module dependents.
    seeds: list[str] = []
    for rel_path in resolved_changed:
        if rel_path in graph.node_kinds:
            seeds.append(rel_path)
        else:
            seeds.extend(_find_deleted_module_dependents(rel_path, graph))

    visited, parent_map = graph.impacted_from(seeds)

    selected_items_set: set[str] = set()
    selected_files_set: set[str] = set()

    for node in visited:
        kind = graph.node_kinds.get(node)
        if kind == NodeKind.TEST_ITEM:
            selected_items_set.add(node)
            test_file = node.split("::", 1)[0]
            selected_files_set.add(test_file)
        elif kind == NodeKind.TEST_FILE:
            selected_files_set.add(node)
            for item_id in graph.test_file_to_items.get(node, ()):
                selected_items_set.add(item_id)

    if granularity == "file":
        for tf in list(selected_files_set):
            for item_id in graph.test_file_to_items.get(tf, ()):
                selected_items_set.add(item_id)

    selected_files = sorted(selected_files_set)
    selected_items = sorted(selected_items_set)
    skipped_files = [tf for tf in all_test_files if tf not in selected_files_set]
    skipped_items = [ti for ti in all_test_items if ti not in selected_items_set]

    explanations: dict[str, list[Edge]] = {}
    formatted_explanations: dict[str, str] = {}
    if explain:
        targets = (
            selected_files
            if granularity == "file"
            else (
                selected_items
                + [tf for tf in selected_files if not graph.test_file_to_items.get(tf)]
            )
        )
        for target in targets:
            if target in parent_map:
                path = graph.reconstruct_path(target, parent_map)
            elif target in seeds:
                path = []
            else:
                # For file granularity with an item hit, use that item path.
                path = []
                for item_id in graph.test_file_to_items.get(target, ()):
                    if item_id in parent_map:
                        path = graph.reconstruct_path(item_id, parent_map)
                        break
            explanations[target] = path
            formatted_explanations[target] = graph.format_path(path, target=target)

    select_ms = (time.perf_counter() - select_start) * 1000.0
    return SelectionResult(
        repo_root=str(root_path),
        changed_files=resolved_changed,
        selected_files=selected_files,
        selected_items=selected_items,
        skipped_files=skipped_files,
        skipped_items=skipped_items,
        total_test_files=len(all_test_files),
        total_test_items=len(all_test_items),
        granularity=granularity,
        fallback_triggered=False,
        fallback_reason=None,
        explanations=explanations,
        formatted_explanations=formatted_explanations,
        warnings=warnings,
        parse_time_ms=index.parse_time_ms,
        select_time_ms=select_ms,
        graph=graph,
    )
