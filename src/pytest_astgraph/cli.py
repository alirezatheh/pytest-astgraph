"""Command-line interface (`astgraph`) for impact selection, explanations, graph export, and MCP."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any, Literal

from pytest_astgraph.graph import build_graph
from pytest_astgraph.mcp_server import run_stdio_server
from pytest_astgraph.parser import parse_project
from pytest_astgraph.selector import GitDiffError, get_changed_files, select_affected_tests


def _flatten_changed(values: Sequence[str] | None) -> list[str] | None:
    if values is None:
        return None
    out: list[str] = []
    for item in values:
        for part in item.split(","):
            stripped = part.strip()
            if stripped:
                out.append(stripped)
    return out


def _cmd_select(args: argparse.Namespace) -> int:
    changed_list = _flatten_changed(args.changed)
    granularity: Literal["item", "file"] = "file" if args.granularity == "file" else "item"
    try:
        result = select_affected_tests(
            args.repo,
            diff_ref=args.diff,
            changed_files=changed_list,
            include_working_tree=not args.no_working_tree,
            granularity=granularity,
            explain=bool(args.explain),
            fail_open=not args.no_fail_open,
            fail_open_on_dynamic_imports=True if args.strict_dynamic else None,
            include_type_checking=bool(args.include_type_checking),
        )
    except GitDiffError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    if args.json:
        print(json.dumps(result.to_dict(include_explanations=bool(args.explain)), indent=2))
        return 0

    if args.paths_only:
        targets = result.selected_files if granularity == "file" else result.selected_items
        for target in targets:
            print(target)
        return 0

    total_ms = result.parse_time_ms + result.select_time_ms
    if result.fallback_triggered:
        print(
            f"FAIL-OPEN: running all {result.total_test_items} test items "
            f"across {result.total_test_files} files ({result.fallback_reason})"
        )
        return 0

    print(
        f"Selected {len(result.selected_items)}/{result.total_test_items} test items "
        f"across {len(result.selected_files)}/{result.total_test_files} test files "
        f"({result.skipped_item_ratio * 100:.1f}% skipped) in {total_ms:.1f}ms"
    )
    if result.changed_files:
        print(f"Changed files ({len(result.changed_files)}): {', '.join(result.changed_files)}")
    else:
        print("Changed files: (none)")

    targets = result.selected_files if granularity == "file" else result.selected_items
    if targets:
        print("Selected targets:")
        for target in targets:
            if args.explain and target in result.formatted_explanations:
                print(f"  - {target}")
                print(f"      {result.formatted_explanations[target]}")
            else:
                print(f"  - {target}")

    if result.warnings:
        print(f"Warnings ({len(result.warnings)}):")
        for w in result.warnings:
            print(f"  ! {w}")
    return 0


def _cmd_explain(args: argparse.Namespace) -> int:
    root = Path(args.repo).resolve()
    index = parse_project(root)
    graph = build_graph(index, include_type_checking=bool(args.include_type_checking))
    target: str = args.target

    if target not in graph.node_kinds:
        print(f"error: target '{target}' not found in AST dependency graph", file=sys.stderr)
        return 1

    changed_list = _flatten_changed(args.changed)
    if changed_list is None and args.diff is not None:
        try:
            changed_list = get_changed_files(
                root,
                diff_ref=args.diff,
                include_working_tree=not args.no_working_tree,
            )
        except GitDiffError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2

    if changed_list is not None:
        # Explain shortest impact path from changed_list to target
        norm_changed = [p.strip().lstrip("./") for p in changed_list if p.strip()]
        directly_changed = target in norm_changed
        path = graph.explain(target, norm_changed)
        impacted = directly_changed or bool(path)
        summary = (
            graph.format_path(path, target=target)
            if impacted
            else f"{target} is not impacted by the specified changed files"
        )
        if args.json:
            payload: dict[str, Any] = {
                "target": target,
                "changed_files": norm_changed,
                "impacted": impacted,
                "summary": summary,
                "path": [e.to_dict() for e in path],
            }
            print(json.dumps(payload, indent=2))
        else:
            print(summary)
        return 0

    # No changed files specified: show all upstream dependencies of target
    upstream = graph.upstream_dependencies(target)
    if args.json:
        payload = {
            "target": target,
            "upstream_count": len(upstream),
            "upstream": {
                src: {
                    "summary": graph.format_path(edges, target=target),
                    "path": [e.to_dict() for e in edges],
                }
                for src, edges in upstream.items()
            },
        }
        print(json.dumps(payload, indent=2))
        return 0

    print(f"Upstream dependencies for {target} ({len(upstream)}):")
    for _src, edges in upstream.items():
        print(f"  - {graph.format_path(edges, target=target)}")
    return 0


def _cmd_graph(args: argparse.Namespace) -> int:
    index = parse_project(args.repo)
    graph = build_graph(index, include_type_checking=bool(args.include_type_checking))
    fmt = "json" if args.json else args.format
    if fmt == "json":
        print(json.dumps(graph.to_dict(), indent=2))
    elif fmt == "dot":
        print(graph.to_dot())
    else:
        st = graph.stats()
        print(f"Repository:   {st['repo_root']}")
        print(f"Source roots: {', '.join(st['source_roots'])}")
        print(f"Parse time:   {st['parse_time_ms']} ms")
        print(f"Nodes:        {st['nodes']}")
        print(f"Edges:        {st['total_edges']} {st['edges_by_kind']}")
        print(f"Dynamic imp:  {st['unresolved_dynamic_imports']} unresolved")
    return 0


def _cmd_stats(args: argparse.Namespace) -> int:
    index = parse_project(args.repo)
    graph = build_graph(index, include_type_checking=bool(args.include_type_checking))
    st = graph.stats()
    if args.json:
        print(json.dumps(st, indent=2))
        return 0
    print(f"Repository:   {st['repo_root']}")
    print(f"Source roots: {', '.join(st['source_roots'])}")
    print(f"Files parsed: {st['total_files']} ({st['parse_time_ms']} ms)")
    print(f"Nodes:        {st['nodes']}")
    print(f"Total edges:  {st['total_edges']}")
    for kind, count in sorted(st["edges_by_kind"].items()):
        print(f"  - {kind}: {count}")
    if st["unresolved_dynamic_imports"]:
        print(f"Unresolved dynamic imports: {st['unresolved_dynamic_imports']}")
    if st["parse_errors"]:
        print(f"Parse errors: {st['parse_errors']}")
    return 0


def _cmd_mcp(_args: argparse.Namespace) -> int:
    run_stdio_server()
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="astgraph",
        description="Stateless AST source-import and pytest fixture dependency graph.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    # astgraph select
    p_select = subparsers.add_parser(
        "select",
        help="Select impacted pytest tests from git diff or explicit changed files.",
    )
    p_select.add_argument("--repo", default=".", help="Path to repository root (default: .).")
    p_select.add_argument("--diff", default=None, help="Git diff ref or range (e.g. HEAD~1, origin/main).")
    p_select.add_argument(
        "--changed",
        nargs="+",
        default=None,
        help="Changed file paths (comma- or space-separated; bypasses git).",
    )
    p_select.add_argument(
        "--no-working-tree",
        action="store_true",
        help="Exclude unstaged/untracked working tree changes.",
    )
    p_select.add_argument(
        "--granularity",
        choices=("item", "file"),
        default="item",
        help="Selection granularity: item (default) or file.",
    )
    p_select.add_argument("--explain", action="store_true", help="Include dependency path explanations.")
    p_select.add_argument("--no-fail-open", action="store_true", help="Disable fail-open sentinel rules.")
    p_select.add_argument(
        "--strict-dynamic",
        action="store_true",
        help="Fail open if unresolved dynamic imports exist.",
    )
    p_select.add_argument(
        "--include-type-checking",
        action="store_true",
        help="Include imports inside `if TYPE_CHECKING:` blocks.",
    )
    p_select.add_argument("--json", action="store_true", help="Emit JSON output.")
    p_select.add_argument(
        "--paths-only",
        action="store_true",
        help="Print one selected pytest target per line.",
    )
    p_select.set_defaults(func=_cmd_select)

    # astgraph explain <target>
    p_explain = subparsers.add_parser(
        "explain",
        help="Explain why a test file or test item is impacted, or list its upstream dependencies.",
    )
    p_explain.add_argument("target", help="Test file path or pytest node ID (e.g. tests/test_orders.py::test_checkout).")
    p_explain.add_argument("--repo", default=".", help="Path to repository root (default: .).")
    p_explain.add_argument("--diff", default=None, help="Git diff ref or range.")
    p_explain.add_argument("--changed", nargs="+", default=None, help="Explicit changed file paths.")
    p_explain.add_argument("--no-working-tree", action="store_true", help="Exclude working tree changes.")
    p_explain.add_argument("--include-type-checking", action="store_true", help="Include TYPE_CHECKING imports.")
    p_explain.add_argument("--json", action="store_true", help="Emit JSON output.")
    p_explain.set_defaults(func=_cmd_explain)

    # astgraph graph
    p_graph = subparsers.add_parser(
        "graph",
        help="Inspect or export the unified AST dependency graph.",
    )
    p_graph.add_argument("--repo", default=".", help="Path to repository root (default: .).")
    p_graph.add_argument(
        "--format",
        choices=("summary", "json", "dot"),
        default="summary",
        help="Output format (default: summary).",
    )
    p_graph.add_argument("--json", action="store_true", help="Shortcut for --format json.")
    p_graph.add_argument("--include-type-checking", action="store_true", help="Include TYPE_CHECKING imports.")
    p_graph.set_defaults(func=_cmd_graph)

    # astgraph stats
    p_stats = subparsers.add_parser(
        "stats",
        help="Display parse timing and graph node/edge statistics.",
    )
    p_stats.add_argument("--repo", default=".", help="Path to repository root (default: .).")
    p_stats.add_argument("--include-type-checking", action="store_true", help="Include TYPE_CHECKING imports.")
    p_stats.add_argument("--json", action="store_true", help="Emit JSON output.")
    p_stats.set_defaults(func=_cmd_stats)

    # astgraph mcp
    p_mcp = subparsers.add_parser(
        "mcp",
        help="Run the built-in Model Context Protocol (MCP) stdio JSON-RPC 2.0 server.",
    )
    p_mcp.set_defaults(func=_cmd_mcp)

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    func = args.func
    return int(func(args))
