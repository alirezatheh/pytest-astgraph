"""Application use cases for graph construction, selection, and explanation."""

import fnmatch
import time
from collections.abc import Iterable
from pathlib import Path
from typing import Literal

from pytest_astgraph.application.interfaces import IGitDiffReader, ISourceParser
from pytest_astgraph.domain.graph import DependencyGraph, build_graph
from pytest_astgraph.domain.models import (
    ROOT_CONFTEST_PATHS,
    Edge,
    FailOpenConfig,
    GitDiffError,
    ImpactExplanation,
    ModuleInfo,
    NodeKind,
    SelectionResult,
    TargetNotFoundError,
)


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
            if not imp.module:
                continue
            if imp.module in deleted_mod_names or any(
                f"{imp.module}.{orig}" in deleted_mod_names for orig in imp.names
            ):
                seeds.append(rel_path)
                break
    return seeds


def build_dependency_graph(
    repo_root: str | Path,
    *,
    source_parser: ISourceParser,
    include_type_checking: bool = False,
) -> DependencyGraph:
    """Parse a repository via `source_parser` and build its dependency graph.

    Args:
        repo_root: Path to the Python repository root.
        source_parser: Source parser adapter implementing `ISourceParser`.
        include_type_checking: Include imports inside `if TYPE_CHECKING:`.

    Returns:
        Populated `DependencyGraph` for `repo_root`.
    """
    root_path = Path(repo_root).resolve()
    index = source_parser.parse_project(root_path)
    return build_graph(index, include_type_checking=include_type_checking)


def select_affected_tests(
    repo_root: str | Path,
    *,
    source_parser: ISourceParser,
    git_diff_reader: IGitDiffReader,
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
        source_parser: Source parser adapter implementing `ISourceParser`.
        git_diff_reader: Git diff reader adapter implementing `IGitDiffReader`.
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
        graph = build_dependency_graph(
            root_path,
            source_parser=source_parser,
            include_type_checking=include_type_checking,
        )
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

    git_error: str | None = None
    if changed_files is not None:
        resolved_changed = _normalize_changed_paths(root_path, changed_files)
    else:
        try:
            resolved_changed = git_diff_reader.get_changed_files(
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
                path = _first_item_path(graph, target, parent_map)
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


def _first_item_path(
    graph: DependencyGraph,
    test_file: str,
    parent_map: dict[str, Edge],
) -> list[Edge]:
    for item_id in graph.test_file_to_items.get(test_file, ()):
        if item_id in parent_map:
            return graph.reconstruct_path(item_id, parent_map)
    return []


def explain_test_impact(
    repo_root: str | Path,
    target: str,
    *,
    source_parser: ISourceParser,
    git_diff_reader: IGitDiffReader,
    changed_files: Iterable[str] | None = None,
    diff_ref: str | None = None,
    include_working_tree: bool = True,
    include_type_checking: bool = False,
    graph: DependencyGraph | None = None,
) -> ImpactExplanation:
    """Explain why `target` is or is not impacted by a set of changed files.

    Args:
        repo_root: Path to the Python repository root.
        target: Test file path or pytest node ID to explain.
        source_parser: Source parser adapter implementing `ISourceParser`.
        git_diff_reader: Git diff reader adapter implementing `IGitDiffReader`.
        changed_files: Optional explicit changed paths bypassing git.
        diff_ref: Optional git diff ref or commit range.
        include_working_tree: Include staged, unstaged, and untracked files.
        include_type_checking: Include imports inside `if TYPE_CHECKING:`.
        graph: Optional pre-built `DependencyGraph` to reuse.

    Returns:
        `ImpactExplanation` detailing whether and why `target` is impacted.

    Raises:
        TargetNotFoundError: If `target` is not present in the dependency graph.
        GitDiffError: If `changed_files` is omitted and git diff fails.
    """
    root_path = Path(repo_root).resolve()
    if graph is None:
        graph = build_dependency_graph(
            root_path,
            source_parser=source_parser,
            include_type_checking=include_type_checking,
        )

    if target not in graph.node_kinds:
        raise TargetNotFoundError(
            f"Target '{target}' was not found in AST dependency graph."
        )

    if changed_files is None and diff_ref is None:
        upstream = {
            src: (graph.format_path(edges, target=target), tuple(edges))
            for src, edges in graph.upstream_dependencies(target).items()
        }
        return ImpactExplanation(
            repo_root=str(graph.index.root),
            target=target,
            upstream=upstream,
        )

    if changed_files is not None:
        resolved_changed = _normalize_changed_paths(root_path, changed_files)
    else:
        resolved_changed = git_diff_reader.get_changed_files(
            root_path,
            diff_ref=diff_ref,
            include_working_tree=include_working_tree,
        )

    directly_changed = target in resolved_changed
    path = graph.explain(target, resolved_changed)
    impacted = directly_changed or bool(path)
    summary = (
        graph.format_path(path, target=target)
        if impacted
        else f"{target} is not impacted by the changed files"
    )
    return ImpactExplanation(
        repo_root=str(graph.index.root),
        target=target,
        changed_files=tuple(resolved_changed),
        impacted=impacted,
        summary=summary,
        path=tuple(path),
    )
