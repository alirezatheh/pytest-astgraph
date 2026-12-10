"""Reproducible benchmarks for `pytest-astgraph` on synthetic and git repos."""

import json
import shutil
import statistics

# Subprocess runs fixed git subcommands with argument lists and shell=False.
import subprocess  # nosec B404
import time
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Annotated, Any

import typer

from pytest_astgraph.graph import build_graph
from pytest_astgraph.parser import parse_project
from pytest_astgraph.selector import select_affected_tests


class BenchmarkMode(str, Enum):
    """Supported benchmark execution modes."""

    SYNTHETIC = "synthetic"
    GIT = "git"
    BOTH = "both"


@dataclass
class CommitEval:
    """Evaluation metrics for a single historical git commit replay."""

    commit: str
    subject: str
    changed_non_test: list[str]
    ground_truth_test_files: list[str]
    selected_files: int
    total_files: int
    selected_items: int
    total_items: int
    skipped_file_pct: float
    skipped_item_pct: float
    matched_gt_files: int
    missed_gt_files: list[str]
    fallback_triggered: bool
    parse_build_ms: float


app = typer.Typer(
    name="run-benchmark",
    help="Run `pytest-astgraph` benchmarks on synthetic or git repositories.",
    add_completion=False,
)


def _run_git(cwd: Path, *args: str) -> str:
    # Fixed git subcommand invocation with shell=False.
    proc = subprocess.run(  # nosec B603 B607
        ["git", *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        check=True,
    )
    return proc.stdout


def _is_test_file(rel: str) -> bool:
    name = Path(rel).name
    return name.endswith(".py") and (
        name.startswith("test_") or name.endswith("_test.py")
    )


def _is_source_or_conftest(rel: str) -> bool:
    if not rel.endswith(".py"):
        return False
    return not _is_test_file(rel)


def benchmark_git_repo(
    repo_path: Path,
    *,
    num_commits: int = 20,
    max_scan: int = 400,
    fail_open: bool = True,
) -> dict[str, Any]:
    """Replay historical commits touching source/conftest and test files.

    Args:
        repo_path: Path to the local git repository to benchmark.
        num_commits: Maximum number of matching commits to evaluate.
        max_scan: Maximum number of recent non-merge commits to inspect.
        fail_open: Enable fail-open sentinel rules during replay.

    Returns:
        Aggregated benchmark metrics and per-commit evaluation rows.
    """
    repo = repo_path.resolve()
    orig_head = _run_git(repo, "rev-parse", "HEAD").strip()

    log_out = _run_git(
        repo,
        "log",
        f"-n{max_scan}",
        "--no-merges",
        "--pretty=format:%H\t%s",
    )

    candidate_commits: list[tuple[str, str, list[str], list[str]]] = []
    for line in log_out.splitlines():
        if not line.strip() or "\t" not in line:
            continue
        sha, subject = line.split("\t", 1)
        try:
            diff_out = _run_git(repo, "diff", "--name-only", f"{sha}~1", sha)
        except subprocess.CalledProcessError:
            continue
        files = [f.strip() for f in diff_out.splitlines() if f.strip()]
        non_test = [f for f in files if not _is_test_file(f)]
        src_py = [f for f in non_test if _is_source_or_conftest(f)]
        gt_tests = [f for f in files if _is_test_file(f)]
        if src_py and gt_tests:
            candidate_commits.append((sha, subject, non_test, gt_tests))
            if len(candidate_commits) >= num_commits:
                break

    evals: list[CommitEval] = []
    try:
        for sha, subject, non_test, gt_tests in candidate_commits:
            _run_git(repo, "checkout", "--quiet", "--force", sha)

            t0 = time.perf_counter()
            index = parse_project(repo)
            graph = build_graph(index)
            parse_build_ms = (time.perf_counter() - t0) * 1000.0

            existing_gt = [tf for tf in gt_tests if tf in graph.index.modules]
            if not existing_gt:
                continue

            res = select_affected_tests(
                repo,
                changed_files=non_test,
                granularity="item",
                fail_open=fail_open,
                graph=graph,
            )
            selected_set = set(res.selected_files)
            matched = [tf for tf in existing_gt if tf in selected_set]
            missed = [tf for tf in existing_gt if tf not in selected_set]

            evals.append(
                CommitEval(
                    commit=sha[:8],
                    subject=subject[:72],
                    changed_non_test=non_test,
                    ground_truth_test_files=existing_gt,
                    selected_files=len(res.selected_files),
                    total_files=res.total_test_files,
                    selected_items=len(res.selected_items),
                    total_items=res.total_test_items,
                    skipped_file_pct=round(res.skipped_file_ratio * 100.0, 1),
                    skipped_item_pct=round(res.skipped_item_ratio * 100.0, 1),
                    matched_gt_files=len(matched),
                    missed_gt_files=missed,
                    fallback_triggered=res.fallback_triggered,
                    parse_build_ms=round(parse_build_ms, 2),
                )
            )
    finally:
        _run_git(repo, "checkout", "--quiet", "--force", orig_head)

    total_gt = sum(len(e.ground_truth_test_files) for e in evals)
    total_matched = sum(e.matched_gt_files for e in evals)
    recall_pct = (total_matched / total_gt * 100.0) if total_gt else 100.0

    non_fallback = [e for e in evals if not e.fallback_triggered]
    return {
        "repo": repo.name,
        "commits_evaluated": len(evals),
        "fallback_commits": len(evals) - len(non_fallback),
        "total_files_in_head": len(parse_project(repo).modules),
        "median_cold_parse_build_ms": (
            round(statistics.median(e.parse_build_ms for e in evals), 2)
            if evals
            else 0.0
        ),
        "median_skipped_item_pct": (
            round(statistics.median(e.skipped_item_pct for e in evals), 1)
            if evals
            else 0.0
        ),
        "median_skipped_file_pct": (
            round(statistics.median(e.skipped_file_pct for e in evals), 1)
            if evals
            else 0.0
        ),
        "median_skipped_item_pct_non_fallback": (
            round(statistics.median(e.skipped_item_pct for e in non_fallback), 1)
            if non_fallback
            else 0.0
        ),
        "ground_truth_test_files": total_gt,
        "matched_ground_truth_test_files": total_matched,
        "recall_pct": round(recall_pct, 2),
        "commits": [
            {
                "commit": e.commit,
                "subject": e.subject,
                "changed_non_test": e.changed_non_test,
                "ground_truth_test_files": e.ground_truth_test_files,
                "selected_files": f"{e.selected_files}/{e.total_files}",
                "selected_items": f"{e.selected_items}/{e.total_items}",
                "skipped_item_pct": e.skipped_item_pct,
                "skipped_file_pct": e.skipped_file_pct,
                "missed": e.missed_gt_files,
                "fallback": e.fallback_triggered,
                "parse_build_ms": e.parse_build_ms,
            }
            for e in evals
        ],
    }


def _write(root: Path, rel: str, content: str) -> None:
    target = root / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")


def benchmark_synthetic_monorepo(workdir: Path) -> dict[str, Any]:
    """Build a synthetic multi-package fixture repo and benchmark 20 scenarios.

    Args:
        workdir: Directory where the temporary synthetic repository is created.

    Returns:
        Aggregated timing, reduction, recall, and per-scenario benchmark data.
    """
    repo = workdir / "synthetic_monorepo"
    if repo.exists():
        shutil.rmtree(repo)
    repo.mkdir(parents=True)

    domains = [
        "billing",
        "orders",
        "inventory",
        "shipping",
        "accounts",
        "analytics",
    ]
    _write(repo, "pyproject.toml", '[project]\nname = "acme-platform"\n')
    _write(
        repo,
        "src/shared/__init__.py",
        "from .config import Settings\nfrom .clock import now_ts\n",
    )
    _write(repo, "src/shared/config.py", "class Settings:\n    currency = 'USD'\n")
    _write(repo, "src/shared/clock.py", "def now_ts() -> int:\n    return 1700000000\n")

    # Root conftest with regular shared fixtures (non-autouse).
    _write(
        repo,
        "tests/conftest.py",
        """
import pytest
from shared import Settings, now_ts

@pytest.fixture
def app_settings():
    return Settings()

@pytest.fixture
def clock_fn():
    return now_ts
""",
    )

    for domain in domains:
        # Ten modules per domain plus a barrel __init__.py.
        reexports: list[str] = []
        for idx in range(10):
            mod_name = f"mod_{idx}"
            cls_name = f"{domain.title()}Service{idx}"
            reexports.append(f"from .{mod_name} import {cls_name}")
            if idx == 0:
                body = (
                    "from shared import Settings\n\n"
                    f"class {cls_name}:\n"
                    "    settings = Settings\n"
                    f"    def run(self) -> int:\n        return {idx}\n"
                )
            elif idx % 2 == 1:
                prev_mod = f"mod_{idx - 1}"
                prev_cls = f"{domain.title()}Service{idx - 1}"
                body = (
                    f"from .{prev_mod} import {prev_cls}\n\n"
                    f"class {cls_name}:\n"
                    f"    dep = {prev_cls}\n"
                    f"    def run(self) -> int:\n        return {idx}\n"
                )
            else:
                body = (
                    f"class {cls_name}:\n"
                    f"    def run(self) -> int:\n        return {idx}\n"
                )
            _write(repo, f"src/{domain}/{mod_name}.py", body)

        _write(repo, f"src/{domain}/__init__.py", "\n".join(reexports) + "\n")

        # Domain-scoped conftest.py with fixture chain and autouse on mod_8.
        _write(
            repo,
            f"tests/{domain}/conftest.py",
            f"""
import pytest
from {domain} import (
    {domain.title()}Service2,
    {domain.title()}Service4,
    {domain.title()}Service8,
)

@pytest.fixture
def {domain}_core(app_settings):
    return ({domain.title()}Service2(), app_settings)

@pytest.fixture
def {domain}_client({domain}_core):
    return ({domain.title()}Service4(), {domain}_core)

@pytest.fixture(autouse=True)
def {domain}_audit():
    return {domain.title()}Service8()
""",
        )

        # Eight test files per domain, four test items each (192 total).
        for t_idx in range(8):
            svc_cls = f"{domain.title()}Service{t_idx}"
            _write(
                repo,
                f"tests/{domain}/test_{domain}_{t_idx}.py",
                f"""
import pytest
from {domain} import {svc_cls}

def test_{domain}_{t_idx}_direct():
    assert {svc_cls}().run() == {t_idx}

def test_{domain}_{t_idx}_client({domain}_client):
    assert {domain}_client is not None

@pytest.mark.usefixtures("{domain}_core")
def test_{domain}_{t_idx}_core_mark():
    assert True

def test_{domain}_{t_idx}_clock(clock_fn):
    assert clock_fn() > 0
""",
            )

    # Measure cold parse and graph build across 5 runs (take median).
    cold_times: list[float] = []
    graph = None
    for _ in range(5):
        t0 = time.perf_counter()
        idx_obj = parse_project(repo)
        graph = build_graph(idx_obj)
        cold_times.append((time.perf_counter() - t0) * 1000.0)
    if graph is None:
        raise RuntimeError("Failed to build synthetic benchmark graph.")

    # Twenty realistic change scenarios with known expected test files.
    scenarios: list[tuple[str, list[str], set[str]]] = [
        (
            "billing leaf mod_6",
            ["src/billing/mod_6.py"],
            {"tests/billing/test_billing_6.py", "tests/billing/test_billing_7.py"},
        ),
        (
            "orders leaf mod_7",
            ["src/orders/mod_7.py"],
            {"tests/orders/test_orders_7.py"},
        ),
        (
            "inventory leaf mod_5",
            ["src/inventory/mod_5.py"],
            {"tests/inventory/test_inventory_5.py"},
        ),
        ("shipping leaf mod_9", ["src/shipping/mod_9.py"], set()),
        (
            "accounts leaf mod_3",
            ["src/accounts/mod_3.py"],
            {"tests/accounts/test_accounts_3.py"},
        ),
        (
            "analytics leaf mod_1",
            ["src/analytics/mod_1.py"],
            {"tests/analytics/test_analytics_1.py"},
        ),
        (
            "billing mod_0 -> mod_1",
            ["src/billing/mod_0.py"],
            {"tests/billing/test_billing_0.py", "tests/billing/test_billing_1.py"},
        ),
        (
            "orders mod_6 -> mod_7",
            ["src/orders/mod_6.py"],
            {"tests/orders/test_orders_6.py", "tests/orders/test_orders_7.py"},
        ),
        (
            "billing fixture-chain mod_2 -> billing_core -> billing_client",
            ["src/billing/mod_2.py"],
            {f"tests/billing/test_billing_{i}.py" for i in range(8)},
        ),
        (
            "orders fixture mod_4 -> orders_client",
            ["src/orders/mod_4.py"],
            {f"tests/orders/test_orders_{i}.py" for i in range(8)},
        ),
        (
            "inventory fixture mod_2",
            ["src/inventory/mod_2.py"],
            {f"tests/inventory/test_inventory_{i}.py" for i in range(8)},
        ),
        (
            "shipping fixture mod_4",
            ["src/shipping/mod_4.py"],
            {f"tests/shipping/test_shipping_{i}.py" for i in range(8)},
        ),
        (
            "accounts autouse mod_8",
            ["src/accounts/mod_8.py"],
            {f"tests/accounts/test_accounts_{i}.py" for i in range(8)},
        ),
        (
            "analytics autouse mod_8",
            ["src/analytics/mod_8.py"],
            {f"tests/analytics/test_analytics_{i}.py" for i in range(8)},
        ),
        (
            "shared clock fixture",
            ["src/shared/clock.py"],
            {f"tests/{d}/test_{d}_{i}.py" for d in domains for i in range(8)},
        ),
        (
            "shipping conftest edit",
            ["tests/shipping/conftest.py"],
            {f"tests/shipping/test_shipping_{i}.py" for i in range(8)},
        ),
        (
            "single test file edit",
            ["tests/billing/test_billing_3.py"],
            {"tests/billing/test_billing_3.py"},
        ),
        (
            "billing + shipping leaves",
            ["src/billing/mod_7.py", "src/shipping/mod_5.py"],
            {
                "tests/billing/test_billing_7.py",
                "tests/shipping/test_shipping_5.py",
            },
        ),
        ("docs only", ["README.md"], set()),
        (
            "pyproject.toml sentinel",
            ["pyproject.toml"],
            {f"tests/{d}/test_{d}_{i}.py" for d in domains for i in range(8)},
        ),
    ]

    item_skips: list[float] = []
    file_skips: list[float] = []
    gt_total = 0
    gt_matched = 0
    scenario_rows: list[dict[str, Any]] = []

    for label, changed, expected_files in scenarios:
        res = select_affected_tests(
            repo,
            changed_files=changed,
            granularity="item",
            fail_open=True,
            graph=graph,
        )
        selected_files_set = set(res.selected_files)
        gt_total += len(expected_files)
        matched = len(expected_files & selected_files_set)
        gt_matched += matched
        missed = sorted(expected_files - selected_files_set)
        item_skips.append(res.skipped_item_ratio * 100.0)
        file_skips.append(res.skipped_file_ratio * 100.0)
        scenario_rows.append(
            {
                "scenario": label,
                "selected_items": f"{len(res.selected_items)}/{res.total_test_items}",
                "selected_files": f"{len(res.selected_files)}/{res.total_test_files}",
                "skipped_item_pct": round(res.skipped_item_ratio * 100.0, 1),
                "skipped_file_pct": round(res.skipped_file_ratio * 100.0, 1),
                "missed": missed,
                "fallback": res.fallback_triggered,
            }
        )

    st = graph.stats()
    return {
        "repo": "synthetic_monorepo",
        "total_python_files": st["total_files"],
        "total_test_files": len(graph.all_test_files),
        "total_test_items": len(graph.all_test_items),
        "total_edges": st["total_edges"],
        "scenarios": len(scenarios),
        "median_cold_parse_build_ms": round(statistics.median(cold_times), 2),
        "median_skipped_item_pct": round(statistics.median(item_skips), 1),
        "median_skipped_file_pct": round(statistics.median(file_skips), 1),
        "recall_pct": round((gt_matched / gt_total * 100.0) if gt_total else 100.0, 2),
        "scenario_details": scenario_rows,
    }


@app.command()
def run(
    mode: Annotated[
        BenchmarkMode,
        typer.Option("--mode", help="Benchmark mode (synthetic, git, or both)."),
    ] = BenchmarkMode.SYNTHETIC,
    repo: Annotated[
        str | None,
        typer.Option("--repo", help="Path to an existing local git repo to replay."),
    ] = None,
    clone: Annotated[
        str | None,
        typer.Option(
            "--clone",
            help="Git URL to shallow-clone into --workdir and replay.",
        ),
    ] = None,
    commits: Annotated[
        int,
        typer.Option("--commits", help="Number of historical commits to evaluate."),
    ] = 20,
    workdir: Annotated[
        str,
        typer.Option(
            "--workdir",
            help=(
                "Scratch directory relative to cwd for synthetic/cloned repos "
                "(cleaned unless --keep)."
            ),
        ),
    ] = ".bench_repos",
    keep: Annotated[
        bool,
        typer.Option("--keep", help="Keep scratch repos after benchmarking."),
    ] = False,
    as_json: Annotated[
        bool,
        typer.Option("--json", help="Emit JSON results."),
    ] = False,
) -> None:
    """Execute synthetic and/or historical git repository benchmarks.

    Args:
        mode: Benchmark mode (`synthetic`, `git`, or `both`).
        repo: Optional local git repository path to replay.
        clone: Optional git URL to shallow-clone and replay.
        commits: Number of matching historical commits to replay.
        workdir: Scratch directory for synthetic or cloned repositories.
        keep: Retain scratch repositories after completion.
        as_json: Emit machine-readable JSON output.
    """
    workdir_path = Path(workdir).resolve()
    workdir_path.mkdir(parents=True, exist_ok=True)
    results: dict[str, Any] = {}
    created_paths: list[Path] = []

    try:
        if mode in (BenchmarkMode.SYNTHETIC, BenchmarkMode.BOTH):
            syn_res = benchmark_synthetic_monorepo(workdir_path)
            results["synthetic"] = syn_res
            created_paths.append(workdir_path / "synthetic_monorepo")

        if mode in (BenchmarkMode.GIT, BenchmarkMode.BOTH) or repo or clone:
            if clone:
                clone_name = clone.rstrip("/").split("/")[-1].removesuffix(".git")
                target_repo = workdir_path / clone_name
                if target_repo.exists():
                    shutil.rmtree(target_repo)
                # Shallow clone of user-requested git URL without shell.
                subprocess.run(  # nosec B603 B607
                    ["git", "clone", "--depth", "300", clone, str(target_repo)],
                    check=True,
                    capture_output=True,
                    text=True,
                )
                created_paths.append(target_repo)
                results[clone_name] = benchmark_git_repo(
                    target_repo, num_commits=commits
                )
            elif repo:
                target_repo = Path(repo).resolve()
                results[target_repo.name] = benchmark_git_repo(
                    target_repo, num_commits=commits
                )
    finally:
        if not keep:
            for path in created_paths:
                if path.exists():
                    shutil.rmtree(path, ignore_errors=True)
            if workdir_path.exists() and not any(workdir_path.iterdir()):
                workdir_path.rmdir()

    if as_json:
        print(json.dumps(results, indent=2))
        return

    for name, data in results.items():
        print(f"\n=== Benchmark: {name} ===")
        print(
            f"Cold parse+graph: {data['median_cold_parse_build_ms']} ms | "
            f"Median skipped items: {data['median_skipped_item_pct']}% | "
            f"Median skipped files: {data['median_skipped_file_pct']}% | "
            f"Recall: {data['recall_pct']}%"
        )
        if "commits" in data:
            for commit in data["commits"]:
                miss_str = f" MISSED={commit['missed']}" if commit["missed"] else ""
                fb_str = " [FAIL-OPEN]" if commit["fallback"] else ""
                print(
                    f"  {commit['commit']} | items {commit['selected_items']} "
                    f"({commit['skipped_item_pct']}% skipped) "
                    f"| {commit['parse_build_ms']}ms{fb_str}{miss_str} "
                    f"| {commit['subject']}"
                )
        if "scenario_details" in data:
            for row in data["scenario_details"]:
                miss_str = f" MISSED={row['missed']}" if row["missed"] else ""
                fb_str = " [FAIL-OPEN]" if row["fallback"] else ""
                print(
                    f"  {row['scenario']:<55} | items {row['selected_items']:<8} "
                    f"({row['skipped_item_pct']:>5.1f}% skipped){fb_str}{miss_str}"
                )


def main() -> int:
    """Run the benchmark CLI and return its numeric exit status."""
    try:
        app(prog_name="run-benchmark")
    except SystemExit as exc:
        return exc.code if isinstance(exc.code, int) else 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
