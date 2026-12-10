"""CLI (`astgraph`) for selection, explanations, graph export, and MCP."""

import json
import sys
from collections.abc import Sequence
from enum import Enum
from pathlib import Path
from typing import Annotated, Any, Literal

import typer

from pytest_astgraph.graph import build_graph
from pytest_astgraph.mcp_server import run_stdio_server
from pytest_astgraph.parser import parse_project
from pytest_astgraph.selector import (
    GitDiffError,
    get_changed_files,
    select_affected_tests,
)


class Granularity(str, Enum):
    """Supported test selection granularity levels."""

    ITEM = "item"
    FILE = "file"


class GraphFormat(str, Enum):
    """Supported output formats for the `graph` subcommand."""

    SUMMARY = "summary"
    JSON = "json"
    DOT = "dot"


app = typer.Typer(
    name="astgraph",
    help="Stateless AST source-import and pytest fixture dependency graph.",
    add_completion=False,
    no_args_is_help=True,
    pretty_exceptions_enable=False,
)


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


@app.command("select")
def select_command(
    repo: Annotated[
        str,
        typer.Option("--repo", help="Path to repository root."),
    ] = ".",
    diff: Annotated[
        str | None,
        typer.Option(
            "--diff",
            help="Git diff ref or range (e.g. HEAD~1, origin/main).",
        ),
    ] = None,
    changed: Annotated[
        list[str] | None,
        typer.Option(
            "--changed",
            help="Changed file paths (comma-separated or repeated; bypasses git).",
        ),
    ] = None,
    no_working_tree: Annotated[
        bool,
        typer.Option(
            "--no-working-tree",
            help="Exclude unstaged and untracked working tree changes.",
        ),
    ] = False,
    granularity: Annotated[
        Granularity,
        typer.Option(
            "--granularity",
            help="Selection granularity: item (default) or file.",
        ),
    ] = Granularity.ITEM,
    explain: Annotated[
        bool,
        typer.Option(
            "--explain",
            help="Include shortest dependency path explanations.",
        ),
    ] = False,
    no_fail_open: Annotated[
        bool,
        typer.Option(
            "--no-fail-open",
            help="Disable fail-open sentinel rules.",
        ),
    ] = False,
    strict_dynamic: Annotated[
        bool,
        typer.Option(
            "--strict-dynamic",
            help="Fail open if unresolved dynamic imports exist.",
        ),
    ] = False,
    include_type_checking: Annotated[
        bool,
        typer.Option(
            "--include-type-checking",
            help="Include imports inside `if TYPE_CHECKING:` blocks.",
        ),
    ] = False,
    as_json: Annotated[
        bool,
        typer.Option("--json", help="Emit JSON output."),
    ] = False,
    paths_only: Annotated[
        bool,
        typer.Option(
            "--paths-only",
            help="Print one selected pytest target per line.",
        ),
    ] = False,
) -> None:
    """Select impacted pytest tests from git diff or explicit changed files.

    Args:
        repo: Path to the repository root.
        diff: Optional git diff ref or range.
        changed: Explicit changed file paths bypassing git.
        no_working_tree: Exclude unstaged and untracked working tree changes.
        granularity: Selection granularity (`item` or `file`).
        explain: Include dependency path explanations.
        no_fail_open: Disable fail-open sentinel rules.
        strict_dynamic: Fail open when unresolved dynamic imports exist.
        include_type_checking: Include `if TYPE_CHECKING:` imports.
        as_json: Emit machine-readable JSON output.
        paths_only: Emit one selected pytest target per line.
    """
    changed_list = _flatten_changed(changed)
    granularity_lit: Literal["item", "file"] = (
        "file" if granularity == Granularity.FILE else "item"
    )
    try:
        result = select_affected_tests(
            repo,
            diff_ref=diff,
            changed_files=changed_list,
            include_working_tree=not no_working_tree,
            granularity=granularity_lit,
            explain=explain,
            fail_open=not no_fail_open,
            fail_open_on_dynamic_imports=True if strict_dynamic else None,
            include_type_checking=include_type_checking,
        )
    except GitDiffError as exc:
        print(f"error: {exc}", file=sys.stderr)
        raise typer.Exit(code=2)

    if as_json:
        print(json.dumps(result.to_dict(include_explanations=explain), indent=2))
        return

    if paths_only:
        targets = (
            result.selected_files
            if granularity_lit == "file"
            else result.selected_items
        )
        for target in targets:
            print(target)
        return

    total_ms = result.parse_time_ms + result.select_time_ms
    if result.fallback_triggered:
        print(
            f"FAIL-OPEN: running all {result.total_test_items} test items "
            f"across {result.total_test_files} files ({result.fallback_reason})"
        )
        return

    print(
        f"Selected {len(result.selected_items)}/{result.total_test_items} test items "
        f"across {len(result.selected_files)}/{result.total_test_files} test files "
        f"({result.skipped_item_ratio * 100:.1f}% skipped) in {total_ms:.1f}ms"
    )
    if result.changed_files:
        changed_summary = ", ".join(result.changed_files)
        print(f"Changed files ({len(result.changed_files)}): {changed_summary}")
    else:
        print("Changed files: (none)")

    targets = (
        result.selected_files if granularity_lit == "file" else result.selected_items
    )
    if targets:
        print("Selected targets:")
        for target in targets:
            if explain and target in result.formatted_explanations:
                print(f"  - {target}")
                print(f"      {result.formatted_explanations[target]}")
            else:
                print(f"  - {target}")

    if result.warnings:
        print(f"Warnings ({len(result.warnings)}):")
        for warning in result.warnings:
            print(f"  ! {warning}")


@app.command("explain")
def explain_command(
    target: Annotated[
        str,
        typer.Argument(
            help="Test file path or pytest node ID (e.g. tests/test_a.py::test_x).",
        ),
    ],
    repo: Annotated[
        str,
        typer.Option("--repo", help="Path to repository root."),
    ] = ".",
    diff: Annotated[
        str | None,
        typer.Option("--diff", help="Git diff ref or range."),
    ] = None,
    changed: Annotated[
        list[str] | None,
        typer.Option("--changed", help="Explicit changed file paths."),
    ] = None,
    no_working_tree: Annotated[
        bool,
        typer.Option(
            "--no-working-tree",
            help="Exclude unstaged and untracked working tree changes.",
        ),
    ] = False,
    include_type_checking: Annotated[
        bool,
        typer.Option(
            "--include-type-checking",
            help="Include `if TYPE_CHECKING:` imports.",
        ),
    ] = False,
    as_json: Annotated[
        bool,
        typer.Option("--json", help="Emit JSON output."),
    ] = False,
) -> None:
    """Explain why a test target is impacted or list its upstream dependencies.

    Args:
        target: Test file path or pytest node ID to inspect.
        repo: Path to the repository root.
        diff: Optional git diff ref or range.
        changed: Explicit changed file paths.
        no_working_tree: Exclude unstaged and untracked working tree changes.
        include_type_checking: Include `if TYPE_CHECKING:` imports.
        as_json: Emit machine-readable JSON output.
    """
    root = Path(repo).resolve()
    index = parse_project(root)
    graph = build_graph(index, include_type_checking=include_type_checking)

    if target not in graph.node_kinds:
        print(
            f"error: target '{target}' not found in AST dependency graph",
            file=sys.stderr,
        )
        raise typer.Exit(code=1)

    changed_list = _flatten_changed(changed)
    if changed_list is None and diff is not None:
        try:
            changed_list = get_changed_files(
                root,
                diff_ref=diff,
                include_working_tree=not no_working_tree,
            )
        except GitDiffError as exc:
            print(f"error: {exc}", file=sys.stderr)
            raise typer.Exit(code=2)

    if changed_list is not None:
        norm_changed = [p.strip().lstrip("./") for p in changed_list if p.strip()]
        directly_changed = target in norm_changed
        path = graph.explain(target, norm_changed)
        impacted = directly_changed or bool(path)
        summary = (
            graph.format_path(path, target=target)
            if impacted
            else f"{target} is not impacted by the specified changed files"
        )
        if as_json:
            payload: dict[str, Any] = {
                "target": target,
                "changed_files": norm_changed,
                "impacted": impacted,
                "summary": summary,
                "path": [edge.to_dict() for edge in path],
            }
            print(json.dumps(payload, indent=2))
        else:
            print(summary)
        return

    upstream = graph.upstream_dependencies(target)
    if as_json:
        payload = {
            "target": target,
            "upstream_count": len(upstream),
            "upstream": {
                src: {
                    "summary": graph.format_path(edges, target=target),
                    "path": [edge.to_dict() for edge in edges],
                }
                for src, edges in upstream.items()
            },
        }
        print(json.dumps(payload, indent=2))
        return

    print(f"Upstream dependencies for {target} ({len(upstream)}):")
    for edges in upstream.values():
        print(f"  - {graph.format_path(edges, target=target)}")


@app.command("graph")
def graph_command(
    repo: Annotated[
        str,
        typer.Option("--repo", help="Path to repository root."),
    ] = ".",
    output_format: Annotated[
        GraphFormat,
        typer.Option("--format", help="Output format (summary, json, or dot)."),
    ] = GraphFormat.SUMMARY,
    as_json: Annotated[
        bool,
        typer.Option("--json", help="Shortcut for `--format json`."),
    ] = False,
    include_type_checking: Annotated[
        bool,
        typer.Option(
            "--include-type-checking",
            help="Include `if TYPE_CHECKING:` imports.",
        ),
    ] = False,
) -> None:
    """Inspect or export the unified AST dependency graph.

    Args:
        repo: Path to the repository root.
        output_format: Output format (`summary`, `json`, or `dot`).
        as_json: Override `output_format` and emit JSON.
        include_type_checking: Include `if TYPE_CHECKING:` imports.
    """
    index = parse_project(repo)
    graph = build_graph(index, include_type_checking=include_type_checking)
    fmt = GraphFormat.JSON if as_json else output_format
    if fmt == GraphFormat.JSON:
        print(json.dumps(graph.to_dict(), indent=2))
    elif fmt == GraphFormat.DOT:
        print(graph.to_dot())
    else:
        st = graph.stats()
        print(f"Repository:   {st['repo_root']}")
        print(f"Source roots: {', '.join(st['source_roots'])}")
        print(f"Parse time:   {st['parse_time_ms']} ms")
        print(f"Nodes:        {st['nodes']}")
        print(f"Edges:        {st['total_edges']} {st['edges_by_kind']}")
        print(f"Dynamic imp:  {st['unresolved_dynamic_imports']} unresolved")


@app.command("stats")
def stats_command(
    repo: Annotated[
        str,
        typer.Option("--repo", help="Path to repository root."),
    ] = ".",
    include_type_checking: Annotated[
        bool,
        typer.Option(
            "--include-type-checking",
            help="Include `if TYPE_CHECKING:` imports.",
        ),
    ] = False,
    as_json: Annotated[
        bool,
        typer.Option("--json", help="Emit JSON output."),
    ] = False,
) -> None:
    """Display parse timing and graph node/edge statistics.

    Args:
        repo: Path to the repository root.
        include_type_checking: Include `if TYPE_CHECKING:` imports.
        as_json: Emit machine-readable JSON output.
    """
    index = parse_project(repo)
    graph = build_graph(index, include_type_checking=include_type_checking)
    st = graph.stats()
    if as_json:
        print(json.dumps(st, indent=2))
        return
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


@app.command("mcp")
def mcp_command() -> None:
    """Run the built-in MCP stdio JSON-RPC 2.0 server."""
    run_stdio_server()


def main(argv: Sequence[str] | None = None) -> int:
    """Run the `astgraph` CLI and return its process exit code.

    Args:
        argv: Optional sequence of CLI arguments (without program name).

    Returns:
        Numeric exit status code.
    """
    try:
        app(
            args=list(argv) if argv is not None else None,
            prog_name="astgraph",
        )
    except SystemExit as exc:
        return exc.code if isinstance(exc.code, int) else 1
    return 0
