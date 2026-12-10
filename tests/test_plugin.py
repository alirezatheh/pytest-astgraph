"""End-to-end pytest plugin integration tests using pytest's `pytester` fixture."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

pytest_plugins = ["pytester"]


def _create_project(pytester: pytest.Pytester) -> Path:
    root = pytester.path
    (root / "src" / "shop").mkdir(parents=True)
    (root / "tests").mkdir(parents=True)

    (root / "pyproject.toml").write_text(
        '[project]\nname = "shop"\n[tool.pytest.ini_options]\npythonpath = ["src"]\n',
        encoding="utf-8",
    )
    (root / "src" / "shop" / "__init__.py").write_text(
        "from .tax import tax_rate\nfrom .shipping import ship_cost\n",
        encoding="utf-8",
    )
    (root / "src" / "shop" / "tax.py").write_text(
        "def tax_rate(amount: float) -> float:\n    return round(amount * 0.1, 2)\n",
        encoding="utf-8",
    )
    (root / "src" / "shop" / "shipping.py").write_text(
        "def ship_cost(weight: float) -> float:\n    return weight * 2.0\n",
        encoding="utf-8",
    )
    (root / "tests" / "conftest.py").write_text(
        """
import pytest
from shop import tax_rate

@pytest.fixture
def tax_fn():
    return tax_rate
""",
        encoding="utf-8",
    )
    (root / "tests" / "test_shop.py").write_text(
        """
import pytest
from shop import ship_cost

@pytest.mark.parametrize("amount, expected", [(10.0, 1.0), (20.0, 2.0)])
def test_tax_fixture(tax_fn, amount, expected):
    assert tax_fn(amount) == expected

def test_shipping_direct():
    assert ship_cost(3.0) == 6.0

def test_constant():
    assert 1 + 1 == 2
""",
        encoding="utf-8",
    )
    return root


def test_plugin_selects_fixture_and_parametrized_tests(pytester: pytest.Pytester) -> None:
    _create_project(pytester)

    result = pytester.runpytest(
        "--astgraph",
        "--astgraph-changed=src/shop/tax.py",
        "--astgraph-explain",
    )
    result.assert_outcomes(passed=2, deselected=2)
    stdout = result.stdout.str()
    assert "astgraph:" in stdout
    assert "astgraph summary" in stdout
    assert "Selected 2/4 collected tests" in stdout
    assert "fixture: tax_fn in tests/conftest.py" in stdout


def test_plugin_file_granularity_and_fail_open(pytester: pytest.Pytester) -> None:
    _create_project(pytester)

    # File granularity runs all tests inside tests/test_shop.py
    result_file = pytester.runpytest(
        "--astgraph-changed=src/shop/shipping.py",
        "--astgraph-granularity=file",
    )
    result_file.assert_outcomes(passed=4)

    # Fail-open sentinel (pyproject.toml) runs all 4 tests
    result_fo = pytester.runpytest(
        "--astgraph-changed=pyproject.toml",
        "--astgraph-fail-open",
    )
    result_fo.assert_outcomes(passed=4)
    assert "FAIL-OPEN" in result_fo.stdout.str()

    # Disabling fail-open deselects all 4 tests for pyproject.toml
    result_no_fo = pytester.runpytest(
        "--astgraph-changed=pyproject.toml",
        "--no-astgraph-fail-open",
    )
    result_no_fo.assert_outcomes(deselected=4)


def test_plugin_with_real_git_diff(pytester: pytest.Pytester) -> None:
    root = _create_project(pytester)
    subprocess.run(["git", "init", "-b", "main"], cwd=root, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "t@example.com"], cwd=root, check=True)
    subprocess.run(["git", "config", "user.name", "Tester"], cwd=root, check=True)
    subprocess.run(["git", "add", "-A"], cwd=root, check=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=root, check=True, capture_output=True)

    # Modify only shipping.py
    (root / "src" / "shop" / "shipping.py").write_text(
        "def ship_cost(weight: float) -> float:\n    return weight * 2.0 + 0.0\n",
        encoding="utf-8",
    )

    result = pytester.runpytest("--astgraph-diff=HEAD")
    result.assert_outcomes(passed=1, deselected=3)


def test_plugin_preserves_inherited_test_methods(pytester: pytest.Pytester) -> None:
    root = pytester.path
    (root / "src" / "pkg").mkdir(parents=True)
    (root / "tests").mkdir(parents=True)
    (root / "pyproject.toml").write_text(
        '[tool.pytest.ini_options]\npythonpath = [".", "src"]\n', encoding="utf-8"
    )
    (root / "src" / "pkg" / "__init__.py").write_text("", encoding="utf-8")
    (root / "src" / "pkg" / "core.py").write_text("VAL = 7\n", encoding="utf-8")
    (root / "tests" / "__init__.py").write_text("", encoding="utf-8")
    (root / "tests" / "base_suite.py").write_text(
        "from pkg.core import VAL\nclass BaseCheck:\n    def test_inherited(self):\n        assert VAL == 7\n",
        encoding="utf-8",
    )
    (root / "tests" / "test_child.py").write_text(
        "from tests.base_suite import BaseCheck\nclass TestChild(BaseCheck):\n    def test_own(self):\n        assert True\n",
        encoding="utf-8",
    )
    (root / "tests" / "test_other.py").write_text(
        "def test_unrelated():\n    assert True\n",
        encoding="utf-8",
    )

    result = pytester.runpytest("--astgraph-changed=src/pkg/core.py")
    # Both TestChild::test_own and TestChild::test_inherited must run; test_unrelated skipped
    result.assert_outcomes(passed=2, deselected=1)
