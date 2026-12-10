"""Unit tests for AST parser: layouts, imports, re-exports, and pytest metadata."""

from __future__ import annotations

from pathlib import Path

from pytest_astgraph.parser import parse_project


def _write(root: Path, rel: str, content: str) -> Path:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


def test_src_layout_and_monorepo_root_detection(tmp_path: Path) -> None:
    _write(tmp_path, "src/billing/__init__.py", "from .tax import compute_tax\n")
    _write(tmp_path, "src/billing/tax.py", "def compute_tax(x: float) -> float:\n    return x * 0.1\n")
    _write(tmp_path, "packages/payments/pyproject.toml", '[project]\nname = "payments"\n')
    _write(tmp_path, "packages/payments/src/payments/__init__.py", "")
    _write(tmp_path, "packages/payments/src/payments/card.py", "def charge() -> bool:\n    return True\n")
    _write(tmp_path, "tests/test_tax.py", "from billing.tax import compute_tax\ndef test_ok(): assert compute_tax(10) == 1\n")

    index = parse_project(tmp_path)

    assert index.module_to_file["billing"] == "src/billing/__init__.py"
    assert index.module_to_file["billing.tax"] == "src/billing/tax.py"
    assert index.module_to_file["payments.card"] == "packages/payments/src/payments/card.py"
    assert index.test_files == ("tests/test_tax.py",)
    assert index.parse_time_ms >= 0.0


def test_type_checking_guard_and_else_branch(tmp_path: Path) -> None:
    _write(
        tmp_path,
        "pkg/mod.py",
        """
from __future__ import annotations
from typing import TYPE_CHECKING
import typing

if TYPE_CHECKING:
    from pkg.only_types import TypeOnly
else:
    from pkg.runtime_fallback import Fallback

if typing.TYPE_CHECKING:
    import pkg.another_type
""",
    )
    index = parse_project(tmp_path)
    mod = index.modules["pkg/mod.py"]

    tc_modules = {imp.module for imp in mod.imports if imp.in_type_checking}
    runtime_modules = {imp.module for imp in mod.imports if not imp.in_type_checking}

    assert tc_modules == {"pkg.only_types", "pkg.another_type"}
    assert "pkg.runtime_fallback" in runtime_modules
    assert "pkg.only_types" not in runtime_modules


def test_pytest_fixtures_parametrize_usefixtures_and_plugins(tmp_path: Path) -> None:
    _write(
        tmp_path,
        "tests/conftest.py",
        """
import pytest
from pytest import fixture as fx

pytest_plugins = ["tests.helpers.db_plugin"]

def pytest_configure(config):
    pass

@pytest.fixture(scope="session", autouse=True)
def env_setup():
    return True

@fx(name="custom_client")
def _make_client(env_setup, request):
    other = request.getfixturevalue("db_conn")
    return (env_setup, other)
""",
    )
    _write(
        tmp_path,
        "tests/test_sample.py",
        """
import pytest

pytestmark = [pytest.mark.usefixtures("mod_fx")]

@pytest.mark.parametrize("amount, expected", [(10, 1), (20, 2)])
def test_parametrized_plain(amount, expected, custom_client):
    assert amount > expected

@pytest.mark.parametrize("user, role", [("a", "admin")], indirect=["user"])
def test_parametrized_partial_indirect(user, role):
    assert user and role

@pytest.mark.parametrize("item", ["x"], indirect=True)
@pytest.mark.usefixtures("extra_fx")
async def test_async_indirect(item):
    assert item

@pytest.mark.usefixtures("cls_fx")
class TestSuite:
    @pytest.mark.parametrize(["a", "b"], [(1, 2)])
    def test_method(self, a, b, method_fx):
        assert a < b

class TestNotCollected:
    def __init__(self):
        pass
    def test_ignored(self):
        pass

def testing_helper():
    return 42
""",
    )

    index = parse_project(tmp_path)
    cf = index.modules["tests/conftest.py"]
    assert cf.is_conftest
    assert cf.pytest_plugins == ("tests.helpers.db_plugin",)
    assert cf.pytest_hooks == ("pytest_configure",)

    fx_by_name = {f.name: f for f in cf.fixtures}
    assert set(fx_by_name) == {"env_setup", "custom_client"}
    assert fx_by_name["env_setup"].autouse is True
    assert fx_by_name["env_setup"].scope == "session"
    assert fx_by_name["custom_client"].func_name == "_make_client"
    assert "env_setup" in fx_by_name["custom_client"].params
    assert "db_conn" in fx_by_name["custom_client"].params

    tf = index.modules["tests/test_sample.py"]
    assert tf.is_test_file
    items = {item.nodeid: item for item in tf.test_items}
    assert set(items) == {
        "tests/test_sample.py::test_parametrized_plain",
        "tests/test_sample.py::test_parametrized_partial_indirect",
        "tests/test_sample.py::test_async_indirect",
        "tests/test_sample.py::TestSuite::test_method",
    }

    plain = items["tests/test_sample.py::test_parametrized_plain"]
    assert plain.parametrized_args == frozenset({"amount", "expected"})
    assert "custom_client" in plain.requested_fixtures
    assert "mod_fx" in plain.requested_fixtures
    assert "amount" not in plain.requested_fixtures
    assert "expected" not in plain.requested_fixtures

    partial = items["tests/test_sample.py::test_parametrized_partial_indirect"]
    assert "user" in partial.requested_fixtures
    assert "role" not in partial.requested_fixtures
    assert partial.parametrized_args == frozenset({"role"})

    async_item = items["tests/test_sample.py::test_async_indirect"]
    assert "item" in async_item.requested_fixtures
    assert "extra_fx" in async_item.usefixtures
    assert "mod_fx" in async_item.usefixtures

    method_item = items["tests/test_sample.py::TestSuite::test_method"]
    assert "method_fx" in method_item.requested_fixtures
    assert "cls_fx" in method_item.usefixtures
    assert "a" not in method_item.requested_fixtures
    assert "b" not in method_item.requested_fixtures


def test_dynamic_imports_patch_targets_and_syntax_error_resilience(tmp_path: Path) -> None:
    _write(
        tmp_path,
        "pkg/loader.py",
        """
import importlib
from unittest import mock

def load_static():
    return importlib.import_module("pkg.target")

def load_dynamic(name: str):
    return importlib.import_module(name)

def patch_something():
    with mock.patch("pkg.target.value", 1):
        pass
""",
    )
    _write(tmp_path, "pkg/broken.py", "def bad(:\n    pass\n")

    index = parse_project(tmp_path)
    loader = index.modules["pkg/loader.py"]
    assert len(loader.dynamic_imports) == 2
    literals = [d.literal_target for d in loader.dynamic_imports]
    assert "pkg.target" in literals
    assert None in literals
    assert [p.target for p in loader.patch_targets] == ["pkg.target.value"]

    broken = index.modules["pkg/broken.py"]
    assert broken.parse_error is not None
    assert "SyntaxError" in broken.parse_error
