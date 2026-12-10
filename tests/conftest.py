"""Shared pytest configuration, auto integration marking, and time budget."""

import os
import time
from typing import Any

import pytest

pytest_plugins = ["pytester"]

TEST_BUDGET_SECONDS = float(os.getenv("TEST_BUDGET_SECONDS", "4"))
_SUITE_WIDE_SCOPES = frozenset({"session", "package"})
_TEST_DURATIONS: dict[str, float] = {}
_SHARED_SETUP: dict[str, float] = {}
_RUNNING: dict[str, Any] = {"nodeid": "", "depth": 0}


def pytest_addoption(parser: Any) -> None:
    """Add the switch that turns the per-test time budget into a failure.

    The budget is always measured and always reported, but only fails the run
    when asked, so that a busy machine does not turn a slow run into a red
    suite. CI passes the flag.

    Args:
        parser: The pytest command line parser.
    """
    parser.addoption(
        "--enforce-test-budget",
        action="store_true",
        default=False,
        help=(
            "Fail the run if any test takes longer than "
            f"{TEST_BUDGET_SECONDS:g}s without an @pytest.mark.slow."
        ),
    )


def pytest_configure(config: Any) -> None:
    """Register the `integration` and `slow` markers for this test suite.

    Args:
        config: The pytest config object.
    """
    config.addinivalue_line(
        "markers",
        "integration: test collected from a path under integration/. "
        "Applied automatically; do not add it by hand.",
    )
    config.addinivalue_line(
        "markers",
        "slow(reason): test excused from the "
        f"{TEST_BUDGET_SECONDS:g}s budget. State what makes it unavoidably "
        "slow, so the excuse can be challenged in review.",
    )


def pytest_collection_modifyitems(config: Any, items: list[Any]) -> None:
    """Apply `@pytest.mark.integration` automatically by file location.

    Every test under `tests/integration/` receives the `integration` mark so
    that `-m "not integration"` is a reliable fast lane and marks cannot drift
    from directory layout.

    Args:
        config: The pytest config object.
        items: The collected test items.
    """
    for item in items:
        if "integration" in item.nodeid.split("/"):
            item.add_marker(pytest.mark.integration)


def pytest_runtest_logstart(nodeid: str, location: Any) -> None:
    """Record which test the next fixture setups belong to.

    Args:
        nodeid: The identifier of the test about to run.
        location: Where the test was collected from.
    """
    _RUNNING["nodeid"] = nodeid


@pytest.hookimpl(wrapper=True)
def pytest_fixture_setup(fixturedef: Any, request: Any) -> Any:
    """Time suite-wide fixtures built while a test is starting up.

    Only the outermost suite-wide fixture is timed, since a fixture that pulls
    in another already contains that one's cost.

    Args:
        fixturedef: The fixture being set up.
        request: The request that asked for it.

    Returns:
        Whatever the fixture setup produced.
    """
    outermost = fixturedef.scope in _SUITE_WIDE_SCOPES and not _RUNNING["depth"]
    if outermost:
        _RUNNING["depth"] = 1
    started = time.perf_counter()
    try:
        return (yield)
    finally:
        if outermost:
            _RUNNING["depth"] = 0
            nodeid = _RUNNING["nodeid"]
            _SHARED_SETUP[nodeid] = _SHARED_SETUP.get(nodeid, 0.0) + (
                time.perf_counter() - started
            )


def pytest_runtest_logreport(report: Any) -> None:
    """Charge every phase of a test to that test's running total.

    Function- and module-scoped setup is included because it belongs to the
    test or its file. Suite-wide fixture setup is subtracted in
    `pytest_sessionfinish` so whichever test runs first is not penalized.

    Args:
        report: The report for one finished setup, call, or teardown phase.
    """
    if "slow" in report.keywords:
        return
    _TEST_DURATIONS[report.nodeid] = (
        _TEST_DURATIONS.get(report.nodeid, 0.0) + report.duration
    )


@pytest.hookimpl(trylast=True)
def pytest_sessionfinish(session: Any, exitstatus: int) -> None:
    """Report, and optionally fail on, tests that outran the time budget.

    Args:
        session: The finished pytest session.
        exitstatus: The status pytest arrived at on its own.
    """
    over = sorted(
        (
            (duration - _SHARED_SETUP.get(nodeid, 0.0), nodeid)
            for nodeid, duration in _TEST_DURATIONS.items()
            if duration - _SHARED_SETUP.get(nodeid, 0.0) > TEST_BUDGET_SECONDS
        ),
        reverse=True,
    )
    _TEST_DURATIONS.clear()
    _SHARED_SETUP.clear()
    if not over:
        return

    enforcing = session.config.getoption("--enforce-test-budget")
    reporter = session.config.pluginmanager.getplugin("terminalreporter")
    if reporter is not None:
        reporter.write_sep(
            "=",
            f"{len(over)} test(s) over the {TEST_BUDGET_SECONDS:g}s budget",
            red=enforcing,
            yellow=not enforcing,
        )
        for duration, nodeid in over:
            reporter.write_line(f"{duration:8.2f}s  {nodeid}")
        reporter.write_line(
            "Make them faster, or mark one @pytest.mark.slow('why') to accept the cost."
        )
    if enforcing:
        session.exitstatus = 1
