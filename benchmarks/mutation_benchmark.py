"""Mutation-based safety and savings benchmark for `pytest-astgraph`.

Ground truth comes from actually running the test suite: each sampled
function in the target package has `raise RuntimeError(...)` injected as the
first statement of its body, the full suite is run, and every test that newly
fails is a test `pytest-astgraph` must select for that one-file change. A
mutant that no test catches is skipped, because it carries no ground truth.

For every caught mutant the benchmark reports whether all failing tests would
have been kept by the plugin, the share of collected tests skipped, and the
share of measured test runtime skipped.
"""

import ast
import json
import random
import re
import statistics

# Subprocess runs the target interpreter with fixed argument lists.
import subprocess  # nosec B404
import time
from collections import defaultdict
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Annotated

import typer

from pytest_astgraph import build_dependency_graph
from pytest_astgraph.domain.dependency_graph_domain_service import (
    DependencyGraph,
    select_from_graph,
)
from pytest_astgraph.domain.enums import NodeKind
from pytest_astgraph.domain.selection import SelectionResult

MUTANT_LINE = "raise RuntimeError('__astgraph_mutant__')"
_RESULT_RE = re.compile(r"^(FAILED|ERROR) (\S+)")
_DURATION_RE = re.compile(r"^\s*([\d.]+)s (?:setup|call|teardown)\s+(\S+)")


@dataclass
class Suite:
    """Outcome of one full pytest run."""

    failed: set[str]
    durations: dict[str, float]
    wall_s: float


@dataclass
class MutantResult:
    """Ground truth and selection outcome for one caught mutant."""

    mutant: str
    failing_tests: int
    missed_tests: list[str]
    unconfirmed_misses: list[str]
    detected: bool
    fallback: bool
    selected_collected: int
    total_collected: int
    skipped_test_pct: float
    skipped_time_pct: float
    file_level_skipped_time_pct: float
    select_ms: float


app = typer.Typer(add_completion=False, help=__doc__)


def _base(nodeid: str) -> str:
    return nodeid.split("[", 1)[0]


def _run_pytest(python: Path, repo: Path, args: list[str]) -> tuple[str, float]:
    start = time.perf_counter()
    # Fixed interpreter and pytest flags, shell=False.
    proc = subprocess.run(  # nosec B603
        [str(python), "-m", "pytest", "-p", "no:cacheprovider", *args],
        cwd=repo,
        capture_output=True,
        text=True,
        check=False,
    )
    return proc.stdout, time.perf_counter() - start


def run_suite(python: Path, repo: Path, extra: list[str]) -> Suite:
    """Run pytest, returning failures, per-test durations and wall time."""
    out, wall = _run_pytest(
        python,
        repo,
        [
            "-p",
            "no:astgraph",
            "-q",
            "--tb=no",
            "-rfE",
            "--durations=0",
            "--durations-min=0",
            *extra,
        ],
    )
    failed: set[str] = set()
    durations: dict[str, float] = defaultdict(float)
    for line in out.splitlines():
        if match := _RESULT_RE.match(line):
            failed.add(match.group(2))
        elif match := _DURATION_RE.match(line):
            durations[match.group(2)] += float(match.group(1))
    return Suite(failed=failed, durations=dict(durations), wall_s=wall)


def collect(python: Path, repo: Path, extra: list[str]) -> list[str]:
    """Return collected pytest node IDs."""
    out, _ = _run_pytest(
        python, repo, ["-p", "no:astgraph", "-q", "--collect-only", *extra]
    )
    return [line.strip() for line in out.splitlines() if "::" in line]


def keeps(result: SelectionResult, graph: DependencyGraph, nodeid: str) -> bool:
    """Mirror the plugin's keep/deselect rule for one collected node ID."""
    if result.fallback_triggered:
        return True
    rel_file = nodeid.split("::", 1)[0]
    if graph.node_kinds.get(rel_file) in (NodeKind.SOURCE, NodeKind.CONFTEST):
        return rel_file in result.impacted_modules
    if not rel_file.endswith(".py"):
        return True
    if result.granularity == "file":
        return rel_file in result.selected_files
    base = _base(nodeid)
    if base in graph.all_test_items:
        return base in result.selected_items
    return rel_file in result.selected_files


def mutation_sites(
    package_dir: Path, graph: DependencyGraph
) -> list[tuple[Path, str, int, int]]:
    """List `(file, function, lineno, col)` insertion points."""
    sites: list[tuple[Path, str, int, int]] = []
    for path in sorted(package_dir.rglob("*.py")):
        info = graph.index.modules.get(path.relative_to(graph.index.root).as_posix())
        if info is None or info.is_test_file or info.is_conftest:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
                continue
            body = node.body
            first = body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant):
                if len(body) == 1:
                    continue
                first = body[1]
            sites.append((path, node.name, first.lineno, first.col_offset))
    return sites


@app.command()
def run(
    repo: Annotated[Path, typer.Option(help="Local clone of the target repo.")],
    package: Annotated[
        str, typer.Option(help="Package directory to mutate, e.g. src/click.")
    ],
    python: Annotated[
        Path | None,
        typer.Option(help="Interpreter with the repo's test dependencies."),
    ] = None,
    mutants: Annotated[int, typer.Option(help="Caught mutants to evaluate.")] = 40,
    seed: Annotated[int, typer.Option(help="Sampling seed.")] = 0,
    pytest_arg: Annotated[
        list[str] | None,
        typer.Option("--pytest-arg", help="Extra pytest argument (repeatable)."),
    ] = None,
    output: Annotated[
        Path | None, typer.Option(help="Write full JSON results here.")
    ] = None,
) -> None:
    """Run the mutation benchmark against one repository."""
    repo = repo.resolve()
    interpreter = python or repo / ".venv/bin/python"
    extra = list(pytest_arg or [])

    start = time.perf_counter()
    graph = build_dependency_graph(repo)
    graph_ms = (time.perf_counter() - start) * 1000.0

    collected = collect(interpreter, repo, extra)
    baseline = run_suite(interpreter, repo, extra)
    total_time = sum(baseline.durations.values()) or 1.0
    typer.echo(
        f"{repo.name}: {len(collected)} collected tests, "
        f"{len(graph.all_test_items)} static items, graph {graph_ms:.0f} ms, "
        f"suite {baseline.wall_s:.1f} s, baseline failures {len(baseline.failed)}"
    )

    sites = mutation_sites(repo / package, graph)
    random.Random(seed).shuffle(sites)  # nosec B311
    results: list[MutantResult] = []
    uncaught = 0
    order_dependent = 0
    for path, name, lineno, col in sites:
        if len(results) >= mutants:
            break
        original = path.read_text(encoding="utf-8")
        lines = original.splitlines(keepends=True)
        lines.insert(lineno - 1, " " * col + MUTANT_LINE + "\n")
        path.write_text("".join(lines), encoding="utf-8")
        rel = path.relative_to(repo).as_posix()
        try:
            failed = run_suite(interpreter, repo, extra).failed - baseline.failed
            sel = select_from_graph(graph, [rel])
            missed = sorted(f for f in failed if not keeps(sel, graph, f))
            # A miss only counts if the test also fails when run on its own;
            # otherwise it failed through state leaked by an earlier test.
            confirmed = (
                run_suite(interpreter, repo, [*extra, *missed]).failed
                if missed
                else set()
            )
        finally:
            path.write_text(original, encoding="utf-8")
        unconfirmed = [m for m in missed if m not in confirmed]
        missed = [m for m in missed if m in confirmed]
        order_dependent += len(unconfirmed)
        failed -= set(unconfirmed)
        if not failed:
            uncaught += 1
            continue

        kept = [n for n in collected if keeps(sel, graph, n)]
        kept_time = sum(
            t for n, t in baseline.durations.items() if keeps(sel, graph, n)
        )
        file_sel = select_from_graph(graph, [rel], granularity="file")
        file_time = sum(
            t for n, t in baseline.durations.items() if keeps(file_sel, graph, n)
        )
        row = MutantResult(
            mutant=f"{rel}::{name}",
            failing_tests=len(failed),
            missed_tests=missed,
            unconfirmed_misses=unconfirmed,
            detected=any(keeps(sel, graph, f) for f in failed),
            fallback=sel.fallback_triggered,
            selected_collected=len(kept),
            total_collected=len(collected),
            skipped_test_pct=round(100 * (1 - len(kept) / len(collected)), 1),
            skipped_time_pct=round(100 * (1 - kept_time / total_time), 1),
            file_level_skipped_time_pct=round(100 * (1 - file_time / total_time), 1),
            select_ms=round(sel.select_time_ms, 2),
        )
        results.append(row)
        flag = "MISS" if missed else "ok"
        typer.echo(
            f"  {flag:4} {row.mutant} failing={row.failing_tests} "
            f"skipped={row.skipped_test_pct}% tests / {row.skipped_time_pct}% time"
        )

    fully_caught = sum(1 for r in results if not r.missed_tests)
    failing_total = sum(r.failing_tests for r in results)
    missed_total = sum(len(r.missed_tests) for r in results)
    summary = {
        "repo": repo.name,
        "collected_tests": len(collected),
        "static_items": len(graph.all_test_items),
        "graph_build_ms": round(graph_ms, 1),
        "full_suite_s": round(baseline.wall_s, 1),
        "mutants_caught_by_suite": len(results),
        "mutants_uncaught_by_suite": uncaught,
        "mutants_fully_selected": fully_caught,
        "mutants_detected": sum(1 for r in results if r.detected),
        "failing_tests": failing_total,
        "missed_failing_tests": missed_total,
        "order_dependent_failures_ignored": order_dependent,
        "median_skipped_test_pct": (
            statistics.median(r.skipped_test_pct for r in results) if results else 0
        ),
        "median_skipped_time_pct": (
            statistics.median(r.skipped_time_pct for r in results) if results else 0
        ),
        "mean_skipped_time_pct": (
            round(statistics.mean(r.skipped_time_pct for r in results), 1)
            if results
            else 0
        ),
        "mean_file_level_skipped_time_pct": (
            round(statistics.mean(r.file_level_skipped_time_pct for r in results), 1)
            if results
            else 0
        ),
        "fallbacks": sum(1 for r in results if r.fallback),
    }
    typer.echo(json.dumps(summary, indent=2))
    if output:
        output.write_text(
            json.dumps(
                {"summary": summary, "mutants": [asdict(r) for r in results]},
                indent=1,
            ),
            encoding="utf-8",
        )


if __name__ == "__main__":
    app()
