"""Pytest plugin entry point (`pytest_astgraph.presentation.plugin`)."""

from pathlib import Path
from typing import TYPE_CHECKING, Literal, cast

import pytest

from pytest_astgraph.domain.enums import NodeKind

if TYPE_CHECKING:
    from pytest_astgraph.domain.selection import SelectionResult

_PLUGIN_NAME = "_pytest_astgraph_session"


def pytest_addoption(parser: pytest.Parser) -> None:
    """Register `--astgraph*` command-line options with pytest.

    Args:
        parser: Pytest option parser instance.
    """
    group = parser.getgroup(
        "astgraph", "AST source & fixture dependency impact selection"
    )
    group.addoption(
        "--astgraph",
        action="store_true",
        default=False,
        help=(
            "Select only tests impacted by changed files using AST source "
            "and fixture graph."
        ),
    )
    group.addoption(
        "--astgraph-diff",
        action="store",
        default=None,
        metavar="REF",
        help="Git diff ref or range (e.g. origin/main, HEAD~1). Implies --astgraph.",
    )
    group.addoption(
        "--astgraph-changed",
        action="store",
        default=None,
        metavar="PATHS",
        help=(
            "Comma-separated repo-relative changed file paths "
            "(bypasses git). Implies --astgraph."
        ),
    )
    group.addoption(
        "--astgraph-no-working-tree",
        action="store_true",
        default=False,
        help=(
            "Exclude unstaged/untracked working tree changes when using "
            "--astgraph-diff."
        ),
    )
    group.addoption(
        "--astgraph-explain",
        action="store_true",
        default=False,
        help=(
            "Print shortest AST dependency paths explaining why each test was selected."
        ),
    )
    group.addoption(
        "--astgraph-granularity",
        action="store",
        choices=("item", "file"),
        default="item",
        help="Selection granularity: 'item' (default) or 'file'.",
    )
    group.addoption(
        "--astgraph-fail-open",
        action="store_true",
        dest="astgraph_fail_open",
        default=True,
        help=(
            "Run all tests when sentinel config files or root conftest "
            "hooks change (default)."
        ),
    )
    group.addoption(
        "--no-astgraph-fail-open",
        action="store_false",
        dest="astgraph_fail_open",
        help="Disable fail-open fallback rules.",
    )
    group.addoption(
        "--astgraph-strict-dynamic",
        action="store_true",
        default=False,
        help="Trigger fail-open if unresolved dynamic imports are detected.",
    )


def pytest_configure(config: pytest.Config) -> None:
    """Initialize AST graph selection session plugin when enabled.

    Args:
        config: Active pytest configuration object.
    """
    diff_ref: str | None = config.getoption("astgraph_diff")
    changed_csv: str | None = config.getoption("astgraph_changed")
    enabled: bool = bool(config.getoption("astgraph") or diff_ref or changed_csv)
    if not enabled:
        return

    from pytest_astgraph.application.mediator import (
        Mediator,
        ensure_handlers_registered,
    )
    from pytest_astgraph.application.queries.select_affected_tests_query import (
        SelectAffectedTestsQueryRequest,
    )

    changed_list: list[str] | None = None
    if changed_csv is not None:
        changed_list = [p.strip() for p in changed_csv.split(",") if p.strip()]

    granularity_raw = str(config.getoption("astgraph_granularity"))
    granularity: Literal["item", "file"] = (
        "file" if granularity_raw == "file" else "item"
    )
    explain: bool = bool(config.getoption("astgraph_explain"))
    fail_open: bool = bool(config.getoption("astgraph_fail_open"))
    strict_dynamic: bool = bool(config.getoption("astgraph_strict_dynamic"))
    include_working_tree: bool = not bool(config.getoption("astgraph_no_working_tree"))

    root_path = Path(str(config.rootpath)).resolve()
    ensure_handlers_registered()
    result = cast(
        "SelectionResult",
        Mediator.send(
            SelectAffectedTestsQueryRequest(
                repo_root=root_path,
                diff_ref=diff_ref,
                changed_files=changed_list,
                include_working_tree=include_working_tree,
                granularity=granularity,
                explain=explain,
                fail_open=fail_open,
                fail_open_on_dynamic_imports=strict_dynamic if strict_dynamic else None,
            )
        ),
    )

    plugin = _AstGraphSessionPlugin(
        root_path=root_path,
        result=result,
        diff_ref=diff_ref,
        explain=explain,
    )
    config.pluginmanager.register(plugin, name=_PLUGIN_NAME)


def pytest_unconfigure(config: pytest.Config) -> None:
    """Unregister the session plugin when pytest tears down.

    Args:
        config: Active pytest configuration object.
    """
    plugin = config.pluginmanager.get_plugin(_PLUGIN_NAME)
    if plugin is not None:
        config.pluginmanager.unregister(plugin)


class _AstGraphSessionPlugin:
    """Session-scoped plugin applying `SelectionResult` during collection."""

    def __init__(
        self,
        *,
        root_path: Path,
        result: "SelectionResult",
        diff_ref: str | None,
        explain: bool,
    ) -> None:
        self.root_path = root_path
        self.result = result
        self.diff_ref = diff_ref
        self.explain = explain
        self.collected_total: int = 0
        self.collected_selected: int = 0
        self.collected_deselected: int = 0

    def pytest_report_header(self, config: pytest.Config) -> list[str]:
        """Emit impact selection header lines at pytest startup.

        Args:
            config: Active pytest configuration object.

        Returns:
            Header lines to display in the pytest banner.
        """
        res = self.result
        total_ms = res.parse_time_ms + res.select_time_ms
        source_desc = f"diff: {self.diff_ref}" if self.diff_ref else "working tree"
        lines: list[str] = []
        if res.fallback_triggered:
            lines.append(
                f"astgraph: FAIL-OPEN ({total_ms:.1f}ms) — selecting full suite "
                f"(reason: {res.fallback_reason})"
            )
        else:
            lines.append(
                f"astgraph: {len(res.selected_items)}/{res.total_test_items} "
                f"static test items impacted across {len(res.selected_files)}/"
                f"{res.total_test_files} files in {total_ms:.1f}ms "
                f"[{source_desc}, {len(res.changed_files)} changed file(s)]"
            )
        if res.warnings:
            lines.append(
                f"astgraph: {len(res.warnings)} dynamic import warning(s) detected"
            )
        return lines

    def pytest_collection_modifyitems(
        self,
        session: pytest.Session,
        config: pytest.Config,
        items: list[pytest.Item],
    ) -> None:
        """Deselect pytest items unaffected by the changed files.

        Args:
            session: Active pytest session.
            config: Active pytest configuration object.
            items: Collected pytest items modified in place.
        """
        self.collected_total = len(items)
        if self.result.fallback_triggered:
            self.collected_selected = len(items)
            self.collected_deselected = 0
            return

        selected_items_set = set(self.result.selected_items)
        selected_files_set = set(self.result.selected_files)
        known_static_items = (
            set(self.result.graph.all_test_items)
            if self.result.graph is not None
            else set()
        )
        node_kinds = (
            self.result.graph.node_kinds if self.result.graph is not None else {}
        )
        impacted_modules = set(self.result.impacted_modules)

        selected: list[pytest.Item] = []
        deselected: list[pytest.Item] = []

        for item in items:
            rel_file, base_nodeid = self._normalize_item_ids(item)
            file_kind = node_kinds.get(rel_file)
            if file_kind in (NodeKind.SOURCE, NodeKind.CONFTEST):
                # Source-module doctests run when the module is impacted.
                keep = rel_file in impacted_modules
            elif Path(str(item.path)).suffix != ".py":
                # Items from non-Python files (e.g. `.rst` doctests).
                keep = True
            elif self.result.granularity == "file":
                keep = rel_file in selected_files_set
            elif base_nodeid in known_static_items:
                keep = base_nodeid in selected_items_set
            else:
                # Inherited or dynamic item falls back to file-level match.
                keep = rel_file in selected_files_set

            if keep:
                selected.append(item)
            else:
                deselected.append(item)

        self.collected_selected = len(selected)
        self.collected_deselected = len(deselected)

        if deselected:
            config.hook.pytest_deselected(items=deselected)
            items[:] = selected

    def pytest_terminal_summary(
        self,
        terminalreporter: pytest.TerminalReporter,
        exitstatus: int,
        config: pytest.Config,
    ) -> None:
        """Print selection summary and optional explanations after tests run.

        Args:
            terminalreporter: Pytest terminal reporter instance.
            exitstatus: Pytest exit status code.
            config: Active pytest configuration object.
        """
        res = self.result
        terminalreporter.section("astgraph summary", sep="-")
        if res.fallback_triggered:
            terminalreporter.write_line(
                f"Fail-open triggered: ran all {self.collected_selected} "
                f"collected tests ({res.fallback_reason})"
            )
            return

        pct = (
            (self.collected_deselected / self.collected_total * 100.0)
            if self.collected_total
            else 0.0
        )
        terminalreporter.write_line(
            f"Selected {self.collected_selected}/{self.collected_total} collected "
            f"tests ({self.collected_deselected} skipped, {pct:.1f}% reduction) "
            f"[parse: {res.parse_time_ms:.1f}ms, select: {res.select_time_ms:.1f}ms]"
        )

        if self.explain and res.formatted_explanations:
            terminalreporter.write_line("Impact explanations:")
            for target, chain in res.formatted_explanations.items():
                terminalreporter.write_line(f"  * {target}: {chain}")

    def _normalize_item_ids(self, item: pytest.Item) -> tuple[str, str]:
        """Compute repo-relative POSIX path and base node ID for `item`."""
        raw_nodeid = item.nodeid.split("[", 1)[0]
        parts = raw_nodeid.split("::")
        try:
            item_path = Path(str(item.path)).resolve()
            rel_file = item_path.relative_to(self.root_path).as_posix()
        except (OSError, ValueError):
            rel_file = parts[0].replace("\\", "/")

        base_nodeid = "::".join([rel_file, *parts[1:]]) if len(parts) > 1 else rel_file
        return rel_file, base_nodeid
