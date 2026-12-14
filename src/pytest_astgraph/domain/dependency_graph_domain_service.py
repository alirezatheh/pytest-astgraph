"""Domain service for dependency graph construction, selection, and impact."""

import fnmatch
import time
from collections import deque
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path, PurePath, PurePosixPath
from typing import Any, Literal

from pytest_astgraph.domain.ast_parser import resolve_relative_module
from pytest_astgraph.domain.enums import EdgeKind, NodeKind
from pytest_astgraph.domain.exceptions import TargetNotFoundError
from pytest_astgraph.domain.module import (
    ROOT_CONFTEST_PATHS,
    DynamicImportRef,
    Edge,
    FixtureDef,
    ImportRef,
    ModuleInfo,
    PatchRef,
    ProjectIndex,
)
from pytest_astgraph.domain.selection import (
    FailOpenConfig,
    ImpactExplanation,
    SelectionResult,
)


@dataclass
class DependencyGraph:
    """Directed dependency graph with BFS reachability and explanations."""

    index: ProjectIndex
    node_kinds: dict[str, NodeKind] = field(default_factory=dict)
    dependents: dict[str, list[Edge]] = field(default_factory=dict)
    dependencies: dict[str, list[Edge]] = field(default_factory=dict)
    fixture_defs: dict[str, FixtureDef] = field(default_factory=dict)
    test_file_to_items: dict[str, list[str]] = field(default_factory=dict)
    unresolved_dynamic_imports: list[DynamicImportRef] = field(default_factory=list)
    _edge_keys: set[tuple[str, str, EdgeKind, str]] = field(
        default_factory=set, repr=False
    )

    def add_node(self, node_id: str, kind: NodeKind) -> None:
        """Register `node_id` with its `kind` in the graph.

        Args:
            node_id: Unique node identifier.
            kind: Category for `node_id`.
        """
        self.node_kinds[node_id] = kind
        self.dependents.setdefault(node_id, [])
        self.dependencies.setdefault(node_id, [])

    def add_edge(
        self,
        source: str,
        target: str,
        kind: EdgeKind,
        detail: str = "",
    ) -> None:
        """Add a deduplicated directed impact edge from `source` to `target`.

        Args:
            source: Upstream dependency node identifier.
            target: Downstream dependent node identifier.
            kind: Relationship category.
            detail: Optional descriptive metadata for path explanations.
        """
        if source == target:
            return
        key = (source, target, kind, detail)
        if key in self._edge_keys:
            return
        self._edge_keys.add(key)
        edge = Edge(source=source, target=target, kind=kind, detail=detail)
        self.dependents.setdefault(source, []).append(edge)
        self.dependencies.setdefault(target, []).append(edge)

    @property
    def all_test_files(self) -> tuple[str, ...]:
        """Return sorted test file paths indexed in the project."""
        return self.index.test_files

    @property
    def all_test_items(self) -> tuple[str, ...]:
        """Return sorted pytest node IDs for all indexed test items."""
        items = [
            node_id
            for node_id, kind in self.node_kinds.items()
            if kind == NodeKind.TEST_ITEM
        ]
        return tuple(sorted(items))

    def impacted_from(
        self,
        changed_nodes: Iterable[str],
    ) -> tuple[set[str], dict[str, Edge]]:
        """Run multi-source BFS forward along impact edges.

        Args:
            changed_nodes: Seed node identifiers that changed.

        Returns:
            Tuple of visited nodes and shortest-path incoming parent edges.
        """
        seeds = [n for n in changed_nodes if n in self.node_kinds]
        visited: set[str] = set(seeds)
        parent: dict[str, Edge] = {}
        queue: deque[str] = deque(seeds)

        while queue:
            cur = queue.popleft()
            for edge in self.dependents.get(cur, ()):
                nxt = edge.target
                if nxt not in visited:
                    visited.add(nxt)
                    parent[nxt] = edge
                    queue.append(nxt)

        return visited, parent

    def reconstruct_path(self, target: str, parent: dict[str, Edge]) -> list[Edge]:
        """Reconstruct shortest edge path leading to `target` from `parent`.

        Args:
            target: Destination node identifier.
            parent: Incoming edge map produced by `impacted_from`.

        Returns:
            Ordered list of edges from seed node to `target`.
        """
        path: list[Edge] = []
        cur = target
        seen: set[str] = {cur}
        while cur in parent:
            edge = parent[cur]
            path.append(edge)
            if edge.source in seen:
                break
            seen.add(edge.source)
            cur = edge.source
        path.reverse()
        return path

    def explain(
        self,
        target: str,
        changed_files: Iterable[str] | None = None,
    ) -> list[Edge]:
        """Explain why `target` is impacted by `changed_files`.

        Args:
            target: Test item or test file node identifier.
            changed_files: Changed file paths to trace forward from.

        Returns:
            Shortest impact edge path to `target`, or empty list if direct or
            unaffected.
        """
        if changed_files is None:
            return []
        seeds = [f for f in changed_files if f in self.node_kinds]
        if target in seeds:
            return []
        visited, parent = self.impacted_from(seeds)
        if target not in visited:
            return []
        return self.reconstruct_path(target, parent)

    def upstream_dependencies(self, target: str) -> dict[str, list[Edge]]:
        """Collect upstream source, conftest, and fixture nodes for `target`.

        Args:
            target: Node identifier to walk backward from.

        Returns:
            Mapping from upstream node ID to shortest forward edge path to
            `target`.
        """
        if target not in self.node_kinds:
            return {}
        visited: set[str] = {target}
        child_edge: dict[str, Edge] = {}
        queue: deque[str] = deque([target])

        while queue:
            cur = queue.popleft()
            for edge in self.dependencies.get(cur, ()):
                src = edge.source
                if src not in visited:
                    visited.add(src)
                    child_edge[src] = edge
                    queue.append(src)

        result: dict[str, list[Edge]] = {}
        for node in sorted(visited):
            if node == target:
                continue
            kind = self.node_kinds.get(node)
            if kind in (NodeKind.SOURCE, NodeKind.CONFTEST, NodeKind.FIXTURE):
                path: list[Edge] = []
                cur = node
                while cur in child_edge:
                    edge = child_edge[cur]
                    path.append(edge)
                    cur = edge.target
                result[node] = path
        return result

    def format_path(self, edges: list[Edge], target: str | None = None) -> str:
        """Render an impact path as a human-readable arrow chain.

        Args:
            edges: Sequence of edges along the impact path.
            target: Optional fallback label when `edges` is empty.

        Returns:
            Formatted dependency chain string.
        """
        if not edges:
            return f"{target} (directly modified)" if target else ""

        parts: list[str] = []
        first_src = _display_node(edges[0].source)
        parts.append(first_src)

        for edge in edges:
            # Skip internal `pkg/__init__.py -> closure:pkg/__init__.py` hop.
            if (
                edge.kind == EdgeKind.PACKAGE_INIT
                and edge.target == f"closure:{edge.source}"
            ):
                continue
            label = _format_edge_label(edge, self.fixture_defs)
            dst = _display_node(edge.target)
            parts.append(f" --({label})--> {dst}")

        return "".join(parts)

    def stats(self) -> dict[str, Any]:
        """Compute summary statistics about nodes, edges, and parse errors.

        Returns:
            Dictionary of repository statistics, node counts, and edge counts.
        """
        kind_counts: dict[str, int] = {}
        for kind in self.node_kinds.values():
            kind_counts[kind.value] = kind_counts.get(kind.value, 0) + 1

        edge_counts: dict[str, int] = {}
        total_edges = 0
        for edge_list in self.dependents.values():
            for edge in edge_list:
                total_edges += 1
                edge_counts[edge.kind.value] = edge_counts.get(edge.kind.value, 0) + 1

        parse_errors = {
            rel: mod.parse_error
            for rel, mod in self.index.modules.items()
            if mod.parse_error is not None
        }

        return {
            "repo_root": str(self.index.root),
            "source_roots": [str(p) for p in self.index.source_roots],
            "parse_time_ms": round(self.index.parse_time_ms, 2),
            "total_files": len(self.index.modules),
            "nodes": kind_counts,
            "total_edges": total_edges,
            "edges_by_kind": edge_counts,
            "unresolved_dynamic_imports": len(self.unresolved_dynamic_imports),
            "parse_errors": len(parse_errors),
        }

    def to_dict(self) -> dict[str, Any]:
        """Serialize the graph to a JSON-compatible dictionary.

        Returns:
            Dictionary containing `stats`, `nodes`, and `edges`.
        """
        edges: list[dict[str, str]] = []
        for src in sorted(self.dependents):
            for edge in self.dependents[src]:
                edges.append(edge.to_dict())
        return {
            "stats": self.stats(),
            "nodes": [
                {"id": node_id, "kind": self.node_kinds[node_id].value}
                for node_id in sorted(self.node_kinds)
            ],
            "edges": edges,
        }

    def to_dot(self) -> str:
        """Render the graph in Graphviz DOT format.

        Returns:
            Graphviz DOT source text for the dependency graph.
        """
        lines = ["digraph astgraph {", '  rankdir="LR";']
        shape_map = {
            NodeKind.SOURCE: "box",
            NodeKind.PACKAGE_CLOSURE: "octagon",
            NodeKind.CONFTEST: "component",
            NodeKind.FIXTURE: "diamond",
            NodeKind.TEST_FILE: "folder",
            NodeKind.TEST_ITEM: "ellipse",
        }
        for node_id in sorted(self.node_kinds):
            kind = self.node_kinds[node_id]
            if kind == NodeKind.PACKAGE_CLOSURE:
                continue
            shape = shape_map.get(kind, "box")
            escaped = node_id.replace('"', '\\"')
            lines.append(f'  "{escaped}" [shape={shape}];')
        for src in sorted(self.dependents):
            if self.node_kinds.get(src) == NodeKind.PACKAGE_CLOSURE:
                continue
            for edge in self.dependents[src]:
                if self.node_kinds.get(edge.target) == NodeKind.PACKAGE_CLOSURE:
                    continue
                s_esc = edge.source.replace('"', '\\"')
                t_esc = edge.target.replace('"', '\\"')
                lbl = _format_edge_label(edge, self.fixture_defs).replace('"', '\\"')
                lines.append(f'  "{s_esc}" -> "{t_esc}" [label="{lbl}"];')
        lines.append("}")
        return "\n".join(lines)


def _display_node(node_id: str) -> str:
    if node_id.startswith("closure:"):
        return node_id[len("closure:") :]
    if node_id.startswith("fixture:"):
        return node_id[len("fixture:") :]
    return node_id


def _format_edge_label(edge: Edge, fixture_defs: dict[str, FixtureDef]) -> str:
    if edge.kind in (
        EdgeKind.TEST_FIXTURE,
        EdgeKind.TEST_USEFIXTURES,
        EdgeKind.TEST_AUTOUSE_FIXTURE,
    ):
        fx = fixture_defs.get(edge.source)
        prefix = (
            "autouse fixture"
            if edge.kind == EdgeKind.TEST_AUTOUSE_FIXTURE
            else "usefixtures" if edge.kind == EdgeKind.TEST_USEFIXTURES else "fixture"
        )
        if fx is not None:
            return f"{prefix}: {fx.name} in {fx.file}"
        return f"{prefix}: {edge.detail}" if edge.detail else prefix
    if edge.detail:
        return f"{edge.kind.value}: {edge.detail}"
    return str(edge.kind.value)


def _closure_node(rel_path: str) -> str:
    return f"closure:{rel_path}"


def _fixture_node(fx: FixtureDef) -> str:
    if fx.class_name:
        return f"fixture:{fx.file}::{fx.class_name}::{fx.name}"
    return f"fixture:{fx.file}::{fx.name}"


def _module_fixtures(mod: ModuleInfo) -> list[FixtureDef]:
    return [fx for fx in mod.fixtures if fx.class_name is None]


def _parent_dir(rel_path: str) -> str:
    parent = PurePosixPath(rel_path).parent.as_posix()
    return "" if parent == "." else parent


def _ancestor_dirs(dir_path: str) -> list[str]:
    """Return ancestor directories from repo root down to `dir_path`."""
    if not dir_path:
        return [""]
    parts = dir_path.split("/")
    out = [""]
    for i in range(1, len(parts) + 1):
        out.append("/".join(parts[:i]))
    return out


class _GraphBuilder:
    """Constructs a unified DependencyGraph from a ProjectIndex."""

    def __init__(
        self, index: ProjectIndex, include_type_checking: bool = False
    ) -> None:
        self.index = index
        self.include_type_checking = include_type_checking
        self.graph = DependencyGraph(index=index)
        self._symbol_cache: dict[tuple[str, str], tuple[str, str, tuple[str, ...]]] = {}
        self._expanded_cache: dict[
            tuple[str, frozenset[str]],
            tuple[frozenset[str], dict[str, frozenset[str]]],
        ] = {}

    def build(self) -> DependencyGraph:
        """Construct and wire all nodes and edges in the dependency graph.

        Returns:
            Fully populated `DependencyGraph`.
        """
        self._register_nodes()
        self._wire_source_modules()
        conftest_by_dir, dir_fixture_scopes, wired_fixture_deps = (
            self._wire_conftest_and_plugins()
        )
        self._wire_test_files(conftest_by_dir, dir_fixture_scopes, wired_fixture_deps)
        return self.graph

    def _register_nodes(self) -> None:
        for rel_path, mod in self.index.modules.items():
            if mod.is_conftest:
                self.graph.add_node(rel_path, NodeKind.CONFTEST)
            elif mod.is_test_file:
                self.graph.add_node(rel_path, NodeKind.TEST_FILE)
            else:
                self.graph.add_node(rel_path, NodeKind.SOURCE)

            if mod.is_package_init:
                cnode = _closure_node(rel_path)
                self.graph.add_node(cnode, NodeKind.PACKAGE_CLOSURE)
                self.graph.add_edge(rel_path, cnode, EdgeKind.PACKAGE_INIT)

            for fx in mod.fixtures:
                fnode = _fixture_node(fx)
                self.graph.add_node(fnode, NodeKind.FIXTURE)
                self.graph.fixture_defs[fnode] = fx
                self.graph.add_edge(rel_path, fnode, EdgeKind.DEFINES_FIXTURE, fx.name)

            if mod.is_test_file:
                item_ids: list[str] = []
                for item in mod.test_items:
                    self.graph.add_node(item.nodeid, NodeKind.TEST_ITEM)
                    item_ids.append(item.nodeid)
                    self.graph.add_edge(rel_path, item.nodeid, EdgeKind.CONTAINS_TEST)
                self.graph.test_file_to_items[rel_path] = item_ids

            for dyn in mod.dynamic_imports:
                if dyn.literal_target is None:
                    self.graph.unresolved_dynamic_imports.append(dyn)

    def _wire_source_modules(self) -> None:
        for rel_path, mod in self.index.modules.items():
            if mod.is_test_file or mod.is_conftest:
                continue
            target_node = _closure_node(rel_path) if mod.is_package_init else rel_path
            self._wire_module_all_imports(mod, target_node)

    def _wire_conftest_and_plugins(
        self,
    ) -> tuple[
        dict[str, ModuleInfo],
        dict[str, dict[str, list[tuple[str, FixtureDef]]]],
        set[str],
    ]:
        conftest_by_dir: dict[str, ModuleInfo] = {}
        for rel_path in self.index.conftest_files:
            conftest_by_dir[_parent_dir(rel_path)] = self.index.modules[rel_path]

        plugin_files_seen: set[str] = set()
        for mod in self.index.modules.values():
            for plugin_mod in mod.pytest_plugins:
                pfile = self.index.module_to_file.get(plugin_mod)
                if pfile:
                    plugin_files_seen.add(pfile)

        for rel_path in self.index.conftest_files:
            self._wire_fixture_bearing_module(self.index.modules[rel_path])

        for pfile in plugin_files_seen:
            pmod = self.index.modules[pfile]
            if not pmod.is_conftest and not pmod.is_test_file:
                self._wire_fixture_bearing_module(pmod, already_wired_as_source=True)

        dir_fixture_scopes: dict[str, dict[str, list[tuple[str, FixtureDef]]]] = {}
        wired_fixture_deps: set[str] = set()
        for rel_path in self.index.conftest_files:
            cf = self.index.modules[rel_path]
            cdir = _parent_dir(rel_path)
            scope = self._get_dir_scope(cdir, conftest_by_dir, dir_fixture_scopes)
            for pfile in self._resolve_pytest_plugins(cf):
                pmod = self.index.modules[pfile]
                for fx in _module_fixtures(pmod):
                    self._wire_fixture_params(fx, scope, wired_fixture_deps)
            for fx in _module_fixtures(cf):
                self._wire_fixture_params(fx, scope, wired_fixture_deps)

        return conftest_by_dir, dir_fixture_scopes, wired_fixture_deps

    def _get_dir_scope(
        self,
        dir_path: str,
        conftest_by_dir: dict[str, ModuleInfo],
        dir_fixture_scopes: dict[str, dict[str, list[tuple[str, FixtureDef]]]],
    ) -> dict[str, list[tuple[str, FixtureDef]]]:
        if dir_path in dir_fixture_scopes:
            return dir_fixture_scopes[dir_path]
        scope: dict[str, list[tuple[str, FixtureDef]]] = {}
        for anc in _ancestor_dirs(dir_path):
            cf = conftest_by_dir.get(anc)
            if cf is None:
                continue
            for pfile in self._resolve_pytest_plugins(cf):
                self.graph.add_edge(pfile, cf.rel_path, EdgeKind.CONFTEST_PLUGIN, pfile)
                pmod = self.index.modules[pfile]
                for fx in _module_fixtures(pmod):
                    scope.setdefault(fx.name, []).append((_fixture_node(fx), fx))
            for fx in _module_fixtures(cf):
                scope.setdefault(fx.name, []).append((_fixture_node(fx), fx))
        dir_fixture_scopes[dir_path] = scope
        return scope

    def _wire_test_files(
        self,
        conftest_by_dir: dict[str, ModuleInfo],
        dir_fixture_scopes: dict[str, dict[str, list[tuple[str, FixtureDef]]]],
        wired_fixture_deps: set[str],
    ) -> None:
        for tf_path in self.index.test_files:
            tmod = self.index.modules[tf_path]
            tdir = _parent_dir(tf_path)
            base_scope = _clone_scope(
                self._get_dir_scope(tdir, conftest_by_dir, dir_fixture_scopes)
            )

            for anc in _ancestor_dirs(tdir):
                anc_cf = conftest_by_dir.get(anc)
                if anc_cf is not None and (
                    anc_cf.pytest_hooks
                    or anc_cf.module_level_used_names
                    or anc_cf.parse_error
                ):
                    self.graph.add_edge(
                        anc_cf.rel_path,
                        tf_path,
                        EdgeKind.CONFTEST_SCOPE,
                        anc_cf.rel_path,
                    )

            for pfile in self._resolve_pytest_plugins(tmod):
                self.graph.add_edge(pfile, tf_path, EdgeKind.CONFTEST_PLUGIN, pfile)
                pmod = self.index.modules[pfile]
                for fx in _module_fixtures(pmod):
                    base_scope.setdefault(fx.name, []).append((_fixture_node(fx), fx))

            for fx in _module_fixtures(tmod):
                base_scope.setdefault(fx.name, []).append((_fixture_node(fx), fx))

            self._wire_test_module(tmod, base_scope, wired_fixture_deps)

    def _active_imports(self, imports: Iterable[ImportRef]) -> list[ImportRef]:
        return [
            imp
            for imp in imports
            if self.include_type_checking or not imp.in_type_checking
        ]

    def _wire_literal_dynamic_imports(self, mod: ModuleInfo, target_node: str) -> None:
        for dyn in mod.dynamic_imports:
            if dyn.literal_target:
                prefix = "string" if dyn.kind == "string_literal" else "dynamic"
                self._wire_dotted_module(
                    dyn.literal_target,
                    target_node,
                    EdgeKind.IMPORTS,
                    f"{prefix}:{dyn.literal_target}",
                )

    def _resolve_pytest_plugins(self, mod: ModuleInfo) -> list[str]:
        """Resolve `pytest_plugins` entries recursively to repo paths."""
        resolved: list[str] = []
        visited: set[str] = set()
        queue: deque[str] = deque(mod.pytest_plugins)

        while queue:
            plugin_name = queue.popleft()
            pfile = self.index.module_to_file.get(plugin_name)
            if pfile is None or pfile in visited:
                continue
            visited.add(pfile)
            resolved.append(pfile)
            pmod = self.index.modules[pfile]
            for nested in pmod.pytest_plugins:
                queue.append(nested)
        return resolved

    def _wire_fixture_params(
        self,
        fx: FixtureDef,
        scope: dict[str, list[tuple[str, FixtureDef]]],
        wired: set[str],
    ) -> None:
        fnode = _fixture_node(fx)
        if fnode in wired:
            return
        wired.add(fnode)

        for param in fx.params:
            stack = scope.get(param)
            if not stack:
                continue
            dep_node = _lookup_fixture_in_stack(stack, exclude_node=fnode)
            if dep_node is not None:
                self.graph.add_edge(dep_node, fnode, EdgeKind.FIXTURE_PARAM, param)

        if fx.has_dynamic_getfixturevalue:
            for stack in scope.values():
                dep_node = _lookup_fixture_in_stack(stack, exclude_node=fnode)
                if dep_node is not None:
                    self.graph.add_edge(
                        dep_node, fnode, EdgeKind.FIXTURE_PARAM, "dynamic"
                    )

    def _wire_fixture_bearing_module(
        self,
        mod: ModuleInfo,
        *,
        already_wired_as_source: bool = False,
    ) -> None:
        """Wire top-level imports to fixtures and module-level code."""
        top_imports = self._active_imports(
            imp for imp in mod.imports if imp.scope == "module"
        )
        binding_map = _build_binding_map(top_imports)
        referenced_bindings: set[str] = set()

        for fx in mod.fixtures:
            fnode = _fixture_node(fx)
            exp_names, exp_attrs = self._expand_names(mod, fx.used_names, fx.used_attrs)
            referenced_bindings.update(exp_names & binding_map.keys())
            self._wire_selected_bindings(
                mod=mod,
                binding_map=binding_map,
                used_names=exp_names,
                used_attrs=exp_attrs,
                target_node=fnode,
                edge_kind=EdgeKind.FIXTURE_IMPORTS,
            )
            for limp in self._active_imports(fx.local_imports):
                self._wire_import_ref(
                    mod,
                    limp,
                    target_node=fnode,
                    used_attrs=exp_attrs,
                    bare_names=mod.bare_name_uses,
                    edge_kind=EdgeKind.FIXTURE_IMPORTS,
                )
            for patch in fx.patch_targets:
                self._wire_patch_ref(patch, fnode)

        if not already_wired_as_source:
            mod_seed_names = set(mod.module_level_used_names)
            mod_seed_attrs: dict[str, frozenset[str]] = dict(
                mod.module_level_used_attrs
            )
            for hook_name in mod.pytest_hooks:
                mod_seed_names.add(hook_name)
            exp_mod_names, exp_mod_attrs = self._expand_names(
                mod, frozenset(mod_seed_names), mod_seed_attrs
            )
            referenced_bindings.update(exp_mod_names & binding_map.keys())

            self._wire_selected_bindings(
                mod=mod,
                binding_map=binding_map,
                used_names=exp_mod_names,
                used_attrs=exp_mod_attrs,
                target_node=mod.rel_path,
                edge_kind=EdgeKind.IMPORTS,
            )

            for imp in top_imports:
                is_wildcard = "*" in imp.names
                locals_in_imp = {local for _, local in imp.aliases if local != "*"}
                if is_wildcard or (
                    locals_in_imp and not (locals_in_imp & referenced_bindings)
                ):
                    self._wire_import_ref(
                        mod,
                        imp,
                        target_node=mod.rel_path,
                        used_attrs=mod.all_used_attrs,
                        bare_names=mod.bare_name_uses,
                        edge_kind=EdgeKind.IMPORTS,
                    )

            self._wire_literal_dynamic_imports(mod, mod.rel_path)
            for patch in mod.patch_targets:
                if patch.scope == "module":
                    self._wire_patch_ref(patch, mod.rel_path)

    def _wire_test_module(
        self,
        tmod: ModuleInfo,
        base_scope: dict[str, list[tuple[str, FixtureDef]]],
        wired_fixture_deps: set[str],
    ) -> None:
        """Wire a test file's imports, local fixtures, autouse, and items."""
        top_imports = self._active_imports(
            imp for imp in tmod.imports if imp.scope == "module"
        )
        binding_map = _build_binding_map(top_imports)
        referenced_bindings: set[str] = set()

        # Without static test items (dynamic generation or parse error),
        # wire all imports and autouse fixtures to the test file itself.
        if not tmod.test_items:
            self._wire_module_all_imports(tmod, tmod.rel_path)
            for stack in base_scope.values():
                for fnode, fx in stack:
                    if fx.autouse:
                        self.graph.add_edge(
                            fnode,
                            tmod.rel_path,
                            EdgeKind.TEST_AUTOUSE_FIXTURE,
                            f"{fx.name} in {fx.file}",
                        )
            return

        class_scopes: dict[str, dict[str, list[tuple[str, FixtureDef]]]] = {}
        for fx in tmod.fixtures:
            fnode = _fixture_node(fx)
            exp_names, exp_attrs = self._expand_names(
                tmod, fx.used_names, fx.used_attrs
            )
            referenced_bindings.update(exp_names & binding_map.keys())
            self._wire_selected_bindings(
                mod=tmod,
                binding_map=binding_map,
                used_names=exp_names,
                used_attrs=exp_attrs,
                target_node=fnode,
                edge_kind=EdgeKind.FIXTURE_IMPORTS,
            )
            for limp in self._active_imports(fx.local_imports):
                self._wire_import_ref(
                    tmod,
                    limp,
                    target_node=fnode,
                    used_attrs=exp_attrs,
                    bare_names=tmod.bare_name_uses,
                    edge_kind=EdgeKind.FIXTURE_IMPORTS,
                )
            for patch in fx.patch_targets:
                self._wire_patch_ref(patch, fnode)

            if fx.class_name is not None:
                cscope = class_scopes.setdefault(
                    fx.class_name, _clone_scope(base_scope)
                )
                cscope.setdefault(fx.name, []).append((fnode, fx))

        for fx in tmod.fixtures:
            active = (
                class_scopes.get(fx.class_name, base_scope)
                if fx.class_name is not None
                else base_scope
            )
            self._wire_fixture_params(fx, active, wired_fixture_deps)

        for item in tmod.test_items:
            item_scope = (
                class_scopes.get(item.class_name, base_scope)
                if item.class_name
                else base_scope
            )

            exp_names, exp_attrs = self._expand_names(
                tmod, item.used_names, item.used_attrs
            )
            referenced_bindings.update(exp_names & binding_map.keys())
            self._wire_selected_bindings(
                mod=tmod,
                binding_map=binding_map,
                used_names=exp_names,
                used_attrs=exp_attrs,
                target_node=item.nodeid,
                edge_kind=EdgeKind.IMPORTS,
            )
            for limp in self._active_imports(item.local_imports):
                self._wire_import_ref(
                    tmod,
                    limp,
                    target_node=item.nodeid,
                    used_attrs=exp_attrs,
                    bare_names=tmod.bare_name_uses,
                    edge_kind=EdgeKind.IMPORTS,
                )
            for patch in item.patch_targets:
                self._wire_patch_ref(patch, item.nodeid)

            usefixtures_set = set(item.usefixtures)
            for fx_name in item.requested_fixtures:
                req_stack = item_scope.get(fx_name)
                if not req_stack:
                    continue
                fnode, fx = req_stack[-1]
                kind = (
                    EdgeKind.TEST_USEFIXTURES
                    if fx_name in usefixtures_set
                    else EdgeKind.TEST_FIXTURE
                )
                self.graph.add_edge(fnode, item.nodeid, kind, f"{fx.name} in {fx.file}")

            for stack in item_scope.values():
                # Outer autouse applies unless shadowed by a same-named inner
                # fixture.
                top_node, top_fx = stack[-1]
                if top_fx.autouse:
                    self.graph.add_edge(
                        top_node,
                        item.nodeid,
                        EdgeKind.TEST_AUTOUSE_FIXTURE,
                        f"{top_fx.name} in {top_fx.file}",
                    )

            if item.has_dynamic_getfixturevalue:
                for stack in item_scope.values():
                    top_node, top_fx = stack[-1]
                    self.graph.add_edge(
                        top_node,
                        item.nodeid,
                        EdgeKind.TEST_FIXTURE,
                        f"dynamic:{top_fx.name} in {top_fx.file}",
                    )

        mod_seed_names = set(tmod.module_level_used_names)
        for hook_name in tmod.pytest_hooks:
            mod_seed_names.add(hook_name)
        exp_mod_names, exp_mod_attrs = self._expand_names(
            tmod, frozenset(mod_seed_names), tmod.module_level_used_attrs
        )
        referenced_bindings.update(exp_mod_names & binding_map.keys())
        self._wire_selected_bindings(
            mod=tmod,
            binding_map=binding_map,
            used_names=exp_mod_names,
            used_attrs=exp_mod_attrs,
            target_node=tmod.rel_path,
            edge_kind=EdgeKind.IMPORTS,
        )

        for imp in top_imports:
            is_wildcard = "*" in imp.names
            locals_in_imp = {local for _, local in imp.aliases if local != "*"}
            if is_wildcard or (
                locals_in_imp and not (locals_in_imp & referenced_bindings)
            ):
                self._wire_import_ref(
                    tmod,
                    imp,
                    target_node=tmod.rel_path,
                    used_attrs=tmod.all_used_attrs,
                    bare_names=tmod.bare_name_uses,
                    edge_kind=EdgeKind.IMPORTS,
                )

        self._wire_literal_dynamic_imports(tmod, tmod.rel_path)
        for patch in tmod.patch_targets:
            if patch.scope == "module":
                self._wire_patch_ref(patch, tmod.rel_path)

    def _wire_module_all_imports(self, mod: ModuleInfo, target_node: str) -> None:
        """Wire runtime imports, dynamic imports, and patches of `mod`."""
        for imp in self._active_imports(mod.imports):
            self._wire_import_ref(
                mod,
                imp,
                target_node=target_node,
                used_attrs=mod.all_used_attrs,
                bare_names=mod.bare_name_uses,
                edge_kind=EdgeKind.IMPORTS,
            )
        self._wire_literal_dynamic_imports(mod, target_node)
        for patch in mod.patch_targets:
            self._wire_patch_ref(patch, target_node)

    def _wire_selected_bindings(
        self,
        *,
        mod: ModuleInfo,
        binding_map: dict[str, list[tuple[ImportRef, str, str]]],
        used_names: frozenset[str],
        used_attrs: dict[str, frozenset[str]],
        target_node: str,
        edge_kind: EdgeKind,
    ) -> None:
        for name in used_names:
            entries = binding_map.get(name)
            if not entries:
                continue
            for imp, orig, local in entries:
                single_imp = ImportRef(
                    module=imp.module,
                    names=(orig,) if imp.is_from else (),
                    aliases=((orig, local),),
                    level=imp.level,
                    lineno=imp.lineno,
                    in_type_checking=imp.in_type_checking,
                    is_from=imp.is_from,
                    scope=imp.scope,
                )
                self._wire_import_ref(
                    mod,
                    single_imp,
                    target_node=target_node,
                    used_attrs=used_attrs,
                    bare_names=mod.bare_name_uses,
                    edge_kind=edge_kind,
                )

    def _wire_import_ref(
        self,
        mod: ModuleInfo,
        imp: ImportRef,
        *,
        target_node: str,
        used_attrs: dict[str, frozenset[str]],
        bare_names: frozenset[str],
        edge_kind: EdgeKind,
    ) -> None:
        base_dotted, base_file = self._resolve_import_base(mod, imp)

        if not imp.is_from:
            self._wire_plain_import(
                imp=imp,
                target_node=target_node,
                used_attrs=used_attrs,
                bare_names=bare_names,
                edge_kind=edge_kind,
            )
            return

        if base_dotted:
            self._wire_ancestor_inits(base_dotted, target_node)

        for orig, local in imp.aliases:
            if orig == "*":
                if base_file is not None:
                    bmod = self.index.modules[base_file]
                    src = (
                        _closure_node(base_file) if bmod.is_package_init else base_file
                    )
                    self.graph.add_edge(
                        src, target_node, edge_kind, f"{base_dotted or '.'}.*"
                    )
                continue

            sub_file = self._resolve_submodule(mod, imp, base_dotted, orig)
            if base_file is not None:
                self._wire_from_base_file(
                    base_file=base_file,
                    base_dotted=base_dotted,
                    orig=orig,
                    local=local,
                    target_node=target_node,
                    used_attrs=used_attrs,
                    bare_names=bare_names,
                    edge_kind=edge_kind,
                )
            elif sub_file is not None:
                smod = self.index.modules[sub_file]
                self.graph.add_edge(sub_file, target_node, edge_kind, orig)
                if smod.is_package_init:
                    self.graph.add_edge(
                        _closure_node(sub_file), target_node, edge_kind, orig
                    )

    def _wire_plain_import(
        self,
        *,
        imp: ImportRef,
        target_node: str,
        used_attrs: dict[str, frozenset[str]],
        bare_names: frozenset[str],
        edge_kind: EdgeKind,
    ) -> None:
        module_name = imp.module or ""
        resolved_file = self.index.module_to_file.get(module_name)
        if resolved_file is None:
            return
        self._wire_ancestor_inits(module_name, target_node)
        local_name = imp.aliases[0][1] if imp.aliases else module_name.split(".", 1)[0]
        top_name = module_name.split(".", 1)[0]
        top_file = self.index.module_to_file.get(top_name)
        if (
            "." in module_name
            and local_name == top_name
            and top_file is not None
            and self.index.modules[top_file].is_package_init
        ):
            # `import pkg.sub` binds `pkg`, so `pkg.attr` reaches its exports.
            self._wire_package_attrs(
                package_file=top_file,
                module_name=top_name,
                local_name=top_name,
                target_node=target_node,
                used_attrs=used_attrs,
                bare_names=bare_names,
                edge_kind=edge_kind,
            )
        resolved_mod = self.index.modules[resolved_file]
        if not resolved_mod.is_package_init:
            self.graph.add_edge(resolved_file, target_node, edge_kind, module_name)
            return

        self.graph.add_edge(resolved_file, target_node, edge_kind, module_name)
        if "." in module_name and local_name == top_name:
            self.graph.add_edge(
                _closure_node(resolved_file), target_node, edge_kind, module_name
            )
            return

        self._wire_package_attrs(
            package_file=resolved_file,
            module_name=module_name,
            local_name=local_name,
            target_node=target_node,
            used_attrs=used_attrs,
            bare_names=bare_names,
            edge_kind=edge_kind,
        )

    def _wire_package_attrs(
        self,
        *,
        package_file: str,
        module_name: str,
        local_name: str,
        target_node: str,
        used_attrs: dict[str, frozenset[str]],
        bare_names: frozenset[str],
        edge_kind: EdgeKind,
    ) -> None:
        """Wire `local_name.attr` uses of a package to their leaf modules."""
        attrs = used_attrs.get(local_name, frozenset())
        if local_name in bare_names or not attrs:
            self.graph.add_edge(
                _closure_node(package_file), target_node, edge_kind, module_name
            )
            return

        needs_full_closure = False
        for attr in attrs:
            status, leaf_file, via = self._resolve_symbol_in_module(package_file, attr)
            if status == "reexport":
                detail = f"{attr} via {via[0]}" if via else attr
                self.graph.add_edge(leaf_file, target_node, EdgeKind.REEXPORTS, detail)
            elif status == "submodule":
                self.graph.add_edge(
                    leaf_file, target_node, edge_kind, f"{module_name}.{attr}"
                )
            else:
                needs_full_closure = True
        if needs_full_closure:
            self.graph.add_edge(
                _closure_node(package_file), target_node, edge_kind, module_name
            )

    def _wire_from_base_file(
        self,
        *,
        base_file: str,
        base_dotted: str | None,
        orig: str,
        local: str,
        target_node: str,
        used_attrs: dict[str, frozenset[str]],
        bare_names: frozenset[str],
        edge_kind: EdgeKind,
    ) -> None:
        bmod = self.index.modules[base_file]
        if bmod.is_package_init:
            self.graph.add_edge(base_file, target_node, EdgeKind.PACKAGE_INIT, orig)
            status, leaf_file, via = self._resolve_symbol_in_module(base_file, orig)
            if status == "reexport":
                detail = f"{orig} via {via[0]}" if via else orig
                self.graph.add_edge(leaf_file, target_node, EdgeKind.REEXPORTS, detail)
                if (
                    leaf_file != base_file
                    and self.index.modules[leaf_file].is_package_init
                ):
                    self.graph.add_edge(
                        _closure_node(leaf_file),
                        target_node,
                        EdgeKind.REEXPORTS,
                        detail,
                    )
                return
            if status == "submodule":
                sub_dotted = f"{base_dotted}.{orig}"
                self.graph.add_edge(leaf_file, target_node, edge_kind, sub_dotted)
                if self.index.modules[leaf_file].is_package_init:
                    self._wire_package_attrs(
                        package_file=leaf_file,
                        module_name=sub_dotted,
                        local_name=local,
                        target_node=target_node,
                        used_attrs=used_attrs,
                        bare_names=bare_names,
                        edge_kind=edge_kind,
                    )
                return
            self.graph.add_edge(_closure_node(base_file), target_node, edge_kind, orig)
            return

        if orig in bmod.reexport_bindings and orig not in bmod.defined_names:
            status, leaf_file, _via = self._resolve_symbol_in_module(base_file, orig)
            self.graph.add_edge(base_file, target_node, edge_kind, orig)
            if status == "reexport" and leaf_file != base_file:
                self.graph.add_edge(
                    leaf_file,
                    target_node,
                    EdgeKind.REEXPORTS,
                    f"{orig} via {base_file}",
                )
            return

        self.graph.add_edge(base_file, target_node, edge_kind, orig)

    def _wire_ancestor_inits(self, dotted_module: str, target_node: str) -> None:
        parts = dotted_module.split(".")
        for i in range(1, len(parts)):
            parent_dotted = ".".join(parts[:i])
            pfile = self.index.module_to_file.get(parent_dotted)
            if pfile is not None and self.index.modules[pfile].is_package_init:
                self.graph.add_edge(
                    pfile, target_node, EdgeKind.PACKAGE_INIT, parent_dotted
                )

    def _wire_dotted_module(
        self,
        dotted: str,
        target_node: str,
        kind: EdgeKind,
        detail: str,
    ) -> None:
        resolved = self.index.module_to_file.get(dotted)
        if resolved is None:
            return
        self._wire_ancestor_inits(dotted, target_node)
        rmod = self.index.modules[resolved]
        src = _closure_node(resolved) if rmod.is_package_init else resolved
        self.graph.add_edge(src, target_node, kind, detail)

    def _wire_patch_ref(self, patch: PatchRef, target_node: str) -> None:
        parts = patch.target.split(".")
        for i in range(len(parts), 0, -1):
            candidate = ".".join(parts[:i])
            pfile = self.index.module_to_file.get(candidate)
            if pfile is not None:
                self._wire_ancestor_inits(candidate, target_node)
                pmod = self.index.modules[pfile]
                if pmod.is_package_init and i < len(parts):
                    sym = parts[i]
                    status, leaf_file, _via = self._resolve_symbol_in_module(pfile, sym)
                    if status in ("reexport", "submodule"):
                        self.graph.add_edge(
                            leaf_file, target_node, EdgeKind.PATCH_TARGET, patch.target
                        )
                    else:
                        self.graph.add_edge(
                            _closure_node(pfile),
                            target_node,
                            EdgeKind.PATCH_TARGET,
                            patch.target,
                        )
                else:
                    self.graph.add_edge(
                        pfile, target_node, EdgeKind.PATCH_TARGET, patch.target
                    )
                return

    def _resolve_import_base(
        self, mod: ModuleInfo, imp: ImportRef
    ) -> tuple[str | None, str | None]:
        """Resolve base module of `imp` to `(dotted_name, rel_path)`."""
        dotted = resolve_relative_module(
            mod.primary_module,
            is_package_init=mod.is_package_init,
            target_module=imp.module,
            level=imp.level,
        )
        if imp.level == 0:
            return dotted, self.index.module_to_file.get(dotted or "")

        if dotted and dotted in self.index.module_to_file:
            return dotted, self.index.module_to_file[dotted]

        cur_dir = PurePosixPath(mod.rel_path).parent
        for _ in range(imp.level - 1):
            cur_dir = cur_dir.parent
        if imp.module:
            rel_sub = cur_dir / PurePosixPath(*imp.module.split("."))
            cand_py = f"{rel_sub.as_posix()}.py"
            cand_init = (rel_sub / "__init__.py").as_posix()
            if cand_py in self.index.modules:
                return dotted or self.index.modules[cand_py].primary_module, cand_py
            if cand_init in self.index.modules:
                return dotted or self.index.modules[cand_init].primary_module, cand_init
        else:
            cand_init = (cur_dir / "__init__.py").as_posix()
            if cand_init in self.index.modules:
                return dotted or self.index.modules[cand_init].primary_module, cand_init

        return dotted, None

    def _resolve_submodule(
        self,
        mod: ModuleInfo,
        imp: ImportRef,
        base_dotted: str | None,
        name: str,
    ) -> str | None:
        if base_dotted:
            cand = f"{base_dotted}.{name}"
            if cand in self.index.module_to_file:
                return self.index.module_to_file[cand]
        if imp.level > 0:
            cur_dir = PurePosixPath(mod.rel_path).parent
            for _ in range(imp.level - 1):
                cur_dir = cur_dir.parent
            if imp.module:
                cur_dir = cur_dir / PurePosixPath(*imp.module.split("."))
            cand_py = (cur_dir / f"{name}.py").as_posix()
            cand_init = (cur_dir / name / "__init__.py").as_posix()
            if cand_py in self.index.modules:
                return cand_py
            if cand_init in self.index.modules:
                return cand_init
        return None

    def _resolve_symbol_in_module(
        self,
        module_file: str,
        symbol: str,
        visited: frozenset[tuple[str, str]] = frozenset(),
    ) -> tuple[str, str, tuple[str, ...]]:
        """Resolve `symbol` through re-exports in `module_file`.

        Args:
            module_file: Repo-relative path to the module to inspect.
            symbol: Exported attribute or submodule name to resolve.
            visited: Cycle-detection set of `(module_file, symbol)` pairs.

        Returns:
            Tuple `(status, target_file, via_files)` where `status` is one of
            `'reexport'`, `'submodule'`, `'defined'`, or `'unknown'`.
        """
        cache_key = (module_file, symbol)
        if not visited and cache_key in self._symbol_cache:
            return self._symbol_cache[cache_key]
        if cache_key in visited:
            return ("unknown", module_file, ())

        result = self._resolve_symbol_uncached(
            module_file, symbol, visited | {cache_key}
        )
        if not visited:
            self._symbol_cache[cache_key] = result
        return result

    def _resolve_symbol_uncached(
        self,
        module_file: str,
        symbol: str,
        next_visited: frozenset[tuple[str, str]],
    ) -> tuple[str, str, tuple[str, ...]]:
        mod = self.index.modules[module_file]

        if symbol in mod.reexport_bindings:
            reexport = self._resolve_reexport_binding(
                module_file, mod, symbol, next_visited
            )
            if reexport is not None:
                return reexport

        if symbol in mod.defined_names:
            return ("defined", module_file, ())

        if mod.is_package_init and mod.primary_module:
            sub_file = self.index.module_to_file.get(f"{mod.primary_module}.{symbol}")
            if sub_file is not None:
                return ("submodule", sub_file, (module_file,))

        wild = self._resolve_wildcard_symbol(module_file, mod, symbol, next_visited)
        if wild is not None:
            return wild

        return ("unknown", module_file, ())

    def _resolve_reexport_binding(
        self,
        module_file: str,
        mod: ModuleInfo,
        symbol: str,
        next_visited: frozenset[tuple[str, str]],
    ) -> tuple[str, str, tuple[str, ...]] | None:
        imp = mod.reexport_bindings[symbol]
        base_dotted, base_file = self._resolve_import_base(mod, imp)
        orig_name = imp.aliases[0][0] if imp.aliases else symbol

        if not imp.is_from:
            if base_file is not None:
                return ("reexport", base_file, (module_file,))
            return None

        sub_file = self._resolve_submodule(mod, imp, base_dotted, orig_name)
        if base_file is not None:
            bmod = self.index.modules[base_file]
            if orig_name in bmod.reexport_bindings or bmod.is_package_init:
                sub_status, leaf, via = self._resolve_symbol_in_module(
                    base_file, orig_name, next_visited
                )
                if sub_status in ("reexport", "submodule"):
                    return ("reexport", leaf, (module_file, *via))
                if sub_status == "defined":
                    return ("reexport", base_file, (module_file,))
            else:
                return ("reexport", base_file, (module_file,))
        if sub_file is not None:
            return ("reexport", sub_file, (module_file,))
        return None

    def _resolve_wildcard_symbol(
        self,
        module_file: str,
        mod: ModuleInfo,
        symbol: str,
        next_visited: frozenset[tuple[str, str]],
    ) -> tuple[str, str, tuple[str, ...]] | None:
        for imp in mod.imports:
            if not (
                imp.scope == "module"
                and imp.is_from
                and "*" in imp.names
                and not imp.in_type_checking
            ):
                continue
            _, wild_file = self._resolve_import_base(mod, imp)
            if wild_file is None or wild_file == module_file:
                continue
            wmod = self.index.modules[wild_file]
            if wmod.all_exports is not None and symbol not in wmod.all_exports:
                continue
            if symbol in wmod.defined_names or symbol in wmod.reexport_bindings:
                sub_status, leaf, via = self._resolve_symbol_in_module(
                    wild_file, symbol, next_visited
                )
                if sub_status == "defined":
                    return ("reexport", wild_file, (module_file,))
                if sub_status in ("reexport", "submodule"):
                    return ("reexport", leaf, (module_file, *via))
        return None

    def _expand_names(
        self,
        mod: ModuleInfo,
        seed_names: frozenset[str],
        seed_attrs: dict[str, frozenset[str]],
    ) -> tuple[frozenset[str], dict[str, frozenset[str]]]:
        """Expand referenced names and attributes via intra-file helpers."""
        cache_key = (mod.rel_path, seed_names)
        if cache_key in self._expanded_cache:
            cached_names, cached_attrs = self._expanded_cache[cache_key]
            merged_attrs = _merge_frozen_attrs(seed_attrs, cached_attrs)
            return cached_names, merged_attrs

        visited: set[str] = set(seed_names)
        queue: deque[str] = deque(seed_names)
        extra_attrs: dict[str, set[str]] = {}

        while queue:
            name = queue.popleft()
            deps = mod.helper_deps.get(name)
            if deps:
                for dep in deps:
                    if dep not in visited:
                        visited.add(dep)
                        queue.append(dep)
            hattrs = mod.helper_attrs.get(name)
            if hattrs:
                for k, vals in hattrs.items():
                    extra_attrs.setdefault(k, set()).update(vals)

        frozen_names = frozenset(visited)
        frozen_extra = {k: frozenset(v) for k, v in extra_attrs.items()}
        self._expanded_cache[cache_key] = (frozen_names, frozen_extra)
        return frozen_names, _merge_frozen_attrs(seed_attrs, frozen_extra)


def _build_binding_map(
    imports: list[ImportRef],
) -> dict[str, list[tuple[ImportRef, str, str]]]:
    mapping: dict[str, list[tuple[ImportRef, str, str]]] = {}
    for imp in imports:
        for orig, local in imp.aliases:
            if local == "*":
                continue
            mapping.setdefault(local, []).append((imp, orig, local))
    return mapping


def _clone_scope(
    scope: dict[str, list[tuple[str, FixtureDef]]],
) -> dict[str, list[tuple[str, FixtureDef]]]:
    return {k: list(v) for k, v in scope.items()}


def _lookup_fixture_in_stack(
    stack: list[tuple[str, FixtureDef]],
    exclude_node: str,
) -> str | None:
    for fnode, _fx in reversed(stack):
        if fnode != exclude_node:
            return fnode
    return None


def _merge_frozen_attrs(
    a: dict[str, frozenset[str]],
    b: dict[str, frozenset[str]],
) -> dict[str, frozenset[str]]:
    if not b:
        return a
    if not a:
        return b
    out: dict[str, frozenset[str]] = dict(a)
    for k, vals in b.items():
        if k in out:
            out[k] = out[k] | vals
        else:
            out[k] = vals
    return out


def build_graph(
    index: ProjectIndex,
    *,
    include_type_checking: bool = False,
) -> DependencyGraph:
    """Build a unified `DependencyGraph` from a parsed `ProjectIndex`.

    Args:
        index: Parsed repository AST index.
        include_type_checking: Include imports inside `if TYPE_CHECKING:`.

    Returns:
        Populated `DependencyGraph`.
    """
    return _GraphBuilder(index, include_type_checking=include_type_checking).build()


def normalize_changed_paths(repo_root: Path, paths: Iterable[str]) -> list[str]:
    """Normalize changed file paths to unique sorted repo-relative POSIX paths.

    Args:
        repo_root: Resolved repository root directory.
        paths: Raw file path strings (relative or absolute).

    Returns:
        Sorted list of unique repo-relative POSIX paths.
    """
    root_pure = PurePath(repo_root)
    out: list[str] = []
    seen: set[str] = set()
    for raw in paths:
        stripped = raw.strip()
        if not stripped:
            continue
        candidate = PurePath(stripped)
        if candidate.is_absolute():
            try:
                norm = candidate.relative_to(root_pure).as_posix()
            except ValueError:
                continue
        else:
            norm = candidate.as_posix().lstrip("./")
        if norm and norm not in seen:
            seen.add(norm)
            out.append(norm)
    return sorted(out)


def _matches_sentinel(rel_path: str, patterns: tuple[str, ...]) -> str | None:
    basename = PurePosixPath(rel_path).name
    for pat in patterns:
        if fnmatch.fnmatch(rel_path, pat) or fnmatch.fnmatch(basename, pat):
            return pat
    return None


def _is_root_conftest(rel_path: str, mod: ModuleInfo | None) -> bool:
    if rel_path in ROOT_CONFTEST_PATHS:
        return True
    return bool(mod is not None and mod.is_conftest and "/" not in rel_path)


# Files inside packages that cannot change test outcomes.
_INERT_PACKAGE_FILE_PATTERNS: tuple[str, ...] = (
    "*.pyi",
    "py.typed",
    "*.pyc",
    "*.pyo",
    "__pycache__/*",
    ".gitignore",
)


def _package_data_owner(rel_path: str, graph: DependencyGraph) -> str | None:
    """Return the package directory owning non-Python `rel_path`, if any."""
    if rel_path.endswith(".py") or rel_path in graph.node_kinds:
        return None
    if _matches_sentinel(rel_path, _INERT_PACKAGE_FILE_PATTERNS) is not None:
        return None
    for parent in list(PurePosixPath(rel_path).parents)[:-1]:
        if f"{parent.as_posix()}/__init__.py" in graph.index.modules:
            return parent.as_posix()
    return None


def check_fail_open(
    changed_files: list[str],
    graph: DependencyGraph,
    config: FailOpenConfig,
) -> str | None:
    """Evaluate fail-open policy rules against changed files and graph state.

    Args:
        changed_files: Normalized repo-relative changed file paths.
        graph: Unified repository dependency graph.
        config: Active `FailOpenConfig` policy.

    Returns:
        Human-readable fallback reason if any fail-open rule triggers, else
        `None`.
    """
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

        if config.fail_open_on_package_data:
            owner = _package_data_owner(rel_path, graph)
            if owner is not None:
                return (
                    f"Non-Python file changed inside package {owner}: {rel_path} "
                    "(package data may be loaded at runtime)"
                )

    if config.fail_open_on_dynamic_imports and graph.unresolved_dynamic_imports:
        first = graph.unresolved_dynamic_imports[0]
        total_dyn = len(graph.unresolved_dynamic_imports)
        return (
            f"Unresolved dynamic import detected ({total_dyn} total, "
            f"e.g. {first.file}:{first.lineno} {first.kind})"
        )

    return None


def find_deleted_module_dependents(
    deleted_rel_path: str,
    graph: DependencyGraph,
) -> list[str]:
    """Find modules or test files referencing a deleted Python file.

    Args:
        deleted_rel_path: Repo-relative POSIX path of a deleted file.
        graph: Unified repository dependency graph.

    Returns:
        List of node identifiers impacted by the deletion.
    """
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
        local_imports = [
            *(imp for fx in mod.fixtures for imp in fx.local_imports),
            *(imp for item in mod.test_items for imp in item.local_imports),
        ]
        for imp in (*mod.imports, *local_imports):
            base = resolve_relative_module(
                mod.primary_module,
                is_package_init=mod.is_package_init,
                target_module=imp.module,
                level=imp.level,
            )
            if not base:
                continue
            if base in deleted_mod_names or any(
                f"{base}.{orig}" in deleted_mod_names for orig in imp.names
            ):
                seeds.append(rel_path)
                break
    return seeds


def _first_item_path(
    graph: DependencyGraph,
    test_file: str,
    parent_map: dict[str, Edge],
) -> list[Edge]:
    for item_id in graph.test_file_to_items.get(test_file, ()):
        if item_id in parent_map:
            return graph.reconstruct_path(item_id, parent_map)
    return []


def select_from_graph(
    graph: DependencyGraph,
    changed_files: Iterable[str],
    *,
    granularity: Literal["item", "file"] = "item",
    explain: bool = False,
    fail_open: bool | None = None,
    fail_open_config: FailOpenConfig | None = None,
    fail_open_on_dynamic_imports: bool | None = None,
    forced_fallback_reason: str | None = None,
) -> SelectionResult:
    """Select impacted pytest tests purely from `graph` and `changed_files`.

    Args:
        graph: Pre-built unified `DependencyGraph`.
        changed_files: Raw or normalized changed file paths.
        granularity: Selection granularity (`item` or `file`).
        explain: Compute shortest dependency paths for selected targets.
        fail_open: Optional override for enabling fail-open rules.
        fail_open_config: Optional explicit `FailOpenConfig` instance.
        fail_open_on_dynamic_imports: Fail open on unresolved dynamic imports.
        forced_fallback_reason: Optional pre-determined fallback reason (for
            example, a fail-open version-control error).

    Returns:
        `SelectionResult` containing selected/skipped tests and diagnostics.
    """
    select_start = time.perf_counter()
    index = graph.index
    root_path = index.root

    effective_config = (
        fail_open_config
        if fail_open_config is not None
        else FailOpenConfig.from_pyproject(
            index.pyproject_config,
            enabled=fail_open,
            fail_open_on_dynamic_imports=fail_open_on_dynamic_imports,
        )
    )

    resolved_changed = normalize_changed_paths(root_path, changed_files)
    all_test_files = list(graph.all_test_files)
    all_test_items = list(graph.all_test_items)

    warnings: list[str] = [
        f"Dynamic import in {dyn.file}:{dyn.lineno} ({dyn.kind}: {dyn.snippet})"
        for dyn in graph.unresolved_dynamic_imports
    ]

    fallback_reason = forced_fallback_reason or check_fail_open(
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
            seeds.extend(find_deleted_module_dependents(rel_path, graph))

    visited, parent_map = graph.impacted_from(seeds)

    selected_items_set: set[str] = set()
    selected_files_set: set[str] = set()
    impacted_modules_set: set[str] = set()

    for node in visited:
        kind = graph.node_kinds.get(node)
        if kind in (NodeKind.SOURCE, NodeKind.CONFTEST):
            impacted_modules_set.add(node)
        elif kind == NodeKind.PACKAGE_CLOSURE:
            impacted_modules_set.add(node.removeprefix("closure:"))
        elif kind == NodeKind.TEST_ITEM:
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
        impacted_modules=sorted(impacted_modules_set),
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


def explain_from_graph(
    graph: DependencyGraph,
    target: str,
    *,
    changed_files: Iterable[str] | None = None,
) -> ImpactExplanation:
    """Explain impact or upstream dependencies for `target` from `graph`.

    Args:
        graph: Pre-built unified `DependencyGraph`.
        target: Test file path or pytest node ID to explain.
        changed_files: Optional changed file paths; when `None`, returns all
            upstream dependencies of `target`.

    Returns:
        `ImpactExplanation` detailing impact paths or upstream dependencies.

    Raises:
        TargetNotFoundError: If `target` is absent from `graph`.
    """
    if target not in graph.node_kinds:
        raise TargetNotFoundError(
            f"Target '{target}' was not found in AST dependency graph."
        )

    if changed_files is None:
        upstream = {
            src: (graph.format_path(edges, target=target), tuple(edges))
            for src, edges in graph.upstream_dependencies(target).items()
        }
        return ImpactExplanation(
            repo_root=str(graph.index.root),
            target=target,
            upstream=upstream,
        )

    resolved_changed = normalize_changed_paths(graph.index.root, changed_files)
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
