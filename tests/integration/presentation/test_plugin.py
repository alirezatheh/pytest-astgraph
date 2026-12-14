"""End-to-end pytest plugin integration tests using `pytester`."""

import subprocess
from pathlib import Path

import pytest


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


def test_plugin_selects_fixture_and_parametrized_tests(
    pytester: pytest.Pytester,
) -> None:
    """Plugin selects fixture consumers and prints explanations."""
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


def test_plugin_file_granularity_fail_open_and_dynamic_warnings(
    pytester: pytest.Pytester,
) -> None:
    """File granularity, fail-open toggle, and dynamic warnings work."""
    root = _create_project(pytester)
    (root / "src" / "shop" / "loader.py").write_text(
        "import importlib\ndef load(n): return importlib.import_module(n)\n",
        encoding="utf-8",
    )

    result_file = pytester.runpytest(
        "--astgraph-changed=src/shop/shipping.py",
        "--astgraph-granularity=file",
    )
    result_file.assert_outcomes(passed=4)
    assert "dynamic import warning" in result_file.stdout.str()

    result_fo = pytester.runpytest(
        "--astgraph-changed=pyproject.toml",
        "--astgraph-fail-open",
    )
    result_fo.assert_outcomes(passed=4)
    assert "FAIL-OPEN" in result_fo.stdout.str()

    result_strict = pytester.runpytest(
        "--astgraph-changed=src/shop/shipping.py",
        "--astgraph-strict-dynamic",
    )
    result_strict.assert_outcomes(passed=4)
    assert "FAIL-OPEN" in result_strict.stdout.str()

    result_no_fo = pytester.runpytest(
        "--astgraph-changed=pyproject.toml",
        "--no-astgraph-fail-open",
    )
    result_no_fo.assert_outcomes(deselected=4)


def test_plugin_with_real_git_diff_and_empty_collection(
    pytester: pytest.Pytester,
) -> None:
    """Plugin runs against real git diffs and handles zero collected items."""
    root = _create_project(pytester)
    subprocess.run(
        ["git", "init", "-b", "main"],
        cwd=root,
        check=True,
        capture_output=True,
    )
    subprocess.run(
        ["git", "config", "user.email", "t@example.com"],
        cwd=root,
        check=True,
    )
    subprocess.run(["git", "config", "user.name", "Tester"], cwd=root, check=True)
    subprocess.run(["git", "add", "-A"], cwd=root, check=True)
    subprocess.run(
        ["git", "commit", "-m", "init"],
        cwd=root,
        check=True,
        capture_output=True,
    )

    (root / "src" / "shop" / "shipping.py").write_text(
        "def ship_cost(weight: float) -> float:\n    return weight * 2.0 + 0.0\n",
        encoding="utf-8",
    )

    result = pytester.runpytest("--astgraph-diff=HEAD")
    result.assert_outcomes(passed=1, deselected=3)

    # Inactive by default when no --astgraph flags are passed.
    result_inactive = pytester.runpytest()
    result_inactive.assert_outcomes(passed=4)

    empty_dir = root / "empty_tests"
    empty_dir.mkdir()
    result_empty = pytester.runpytest(
        "--astgraph-changed=src/shop/shipping.py",
        str(empty_dir),
    )
    assert "Selected 0/0 collected tests" in result_empty.stdout.str()


def test_plugin_preserves_inherited_and_outside_root_tests(
    pytester: pytest.Pytester,
    tmp_path_factory: pytest.TempPathFactory,
) -> None:
    """Inherited test methods and tests outside rootdir normalize cleanly."""
    root = pytester.path
    (root / "src" / "pkg").mkdir(parents=True)
    (root / "tests").mkdir(parents=True)
    (root / "pyproject.toml").write_text(
        '[tool.pytest.ini_options]\npythonpath = [".", "src"]\n',
        encoding="utf-8",
    )
    (root / "src" / "pkg" / "__init__.py").write_text("", encoding="utf-8")
    (root / "src" / "pkg" / "core.py").write_text("VAL = 7\n", encoding="utf-8")
    (root / "tests" / "base_suite.py").write_text(
        "from pkg.core import VAL\n"
        "class BaseCheck:\n"
        "    def test_inherited(self):\n"
        "        assert VAL == 7\n",
        encoding="utf-8",
    )
    (root / "tests" / "test_child.py").write_text(
        "from tests.base_suite import BaseCheck\n"
        "class TestChild(BaseCheck):\n"
        "    def test_own(self):\n"
        "        assert True\n",
        encoding="utf-8",
    )
    (root / "tests" / "test_other.py").write_text(
        "def test_unrelated():\n    assert True\n", encoding="utf-8"
    )

    result = pytester.runpytest("--astgraph-changed=src/pkg/core.py")
    result.assert_outcomes(passed=2, deselected=1)

    outside_dir = tmp_path_factory.mktemp("outside_tests")
    outside_test = outside_dir / "test_ext.py"
    outside_test.write_text("def test_ext():\n    assert True\n", encoding="utf-8")

    result_out = pytester.runpytest(
        f"--rootdir={root}",
        "--astgraph-changed=src/pkg/core.py",
        str(outside_test),
    )
    result_out.assert_outcomes(deselected=1)


def test_plugin_keeps_doctests_of_impacted_modules(
    pytester: pytest.Pytester,
) -> None:
    """Source-module doctests follow the graph; non-Python doctests run."""
    root = pytester.path
    (root / "pkg").mkdir()
    (root / "pkg" / "__init__.py").write_text("", encoding="utf-8")
    (root / "pkg" / "core.py").write_text(
        'def double(x):\n    """\n    >>> double(2)\n    4\n    """\n'
        "    return x * 2\n",
        encoding="utf-8",
    )
    (root / "pkg" / "user.py").write_text(
        'from pkg.core import double\n\ndef quad(x):\n    """\n'
        '    >>> quad(1)\n    4\n    """\n    return double(double(x))\n',
        encoding="utf-8",
    )
    (root / "pkg" / "other.py").write_text(
        'def one():\n    """\n    >>> one()\n    1\n    """\n    return 1\n',
        encoding="utf-8",
    )
    (root / "guide.txt").write_text(">>> 1 + 1\n2\n", encoding="utf-8")

    result = pytester.runpytest(
        "--doctest-modules", "--doctest-glob=*.txt", "--astgraph-changed=pkg/core.py"
    )

    result.assert_outcomes(passed=3, deselected=1)
