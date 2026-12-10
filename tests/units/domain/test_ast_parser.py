"""Unit tests for pure domain AST and TOML parsing in `domain.ast_parser`."""

from pytest_astgraph.domain.ast_parser import (
    _nested_dict,
    get_test_file_patterns,
    is_test_filename,
    parse_fail_open_toml,
    parse_pyproject_toml,
    parse_python_source,
    resolve_relative_module,
)


def test_parse_pyproject_toml_and_fail_open_toml() -> None:
    """Pure TOML parsers decode valid config and safely handle bad TOML."""
    valid_toml = """
[tool.astgraph]
fail_open = true
extra_sentinel_patterns = ["a/*.sql", "b/*.cfg"]
fail_open_on_dynamic_imports = true

[tool.pytest.ini_options]
python_files = "check_*.py spec_*.py"
"""
    parsed = parse_pyproject_toml(valid_toml)
    assert parsed["tool"]["astgraph"]["fail_open"] is True
    assert parsed["tool"]["astgraph"]["extra_sentinel_patterns"] == [
        "a/*.sql",
        "b/*.cfg",
    ]
    assert get_test_file_patterns(parsed) == ("check_*.py", "spec_*.py")
    assert is_test_filename("check_tax.py", ("check_*.py",)) is True
    assert is_test_filename("tax.py", ("check_*.py",)) is False

    cfg = parse_fail_open_toml(valid_toml)
    assert cfg.enabled is True
    assert cfg.fail_open_on_dynamic_imports is True
    assert "a/*.sql" in cfg.sentinel_patterns
    assert "b/*.cfg" in cfg.sentinel_patterns

    cfg_override = parse_fail_open_toml(
        valid_toml,
        enabled=False,
        fail_open_on_dynamic_imports=False,
    )
    assert cfg_override.enabled is False
    assert cfg_override.fail_open_on_dynamic_imports is False

    assert parse_pyproject_toml("[invalid toml ===") == {}
    assert _nested_dict({"tool": "bad"}, "tool", "pytest") == {}
    assert get_test_file_patterns({"tool": "bad"}) == ("test_*.py", "*_test.py")
    assert get_test_file_patterns(
        {"tool": {"pytest": {"ini_options": {"python_files": "   "}}}}
    ) == ("test_*.py", "*_test.py")
    assert get_test_file_patterns(
        {"tool": {"pytest": {"ini_options": {"python_files": ["unit_*.py"]}}}}
    ) == ("unit_*.py",)
    assert get_test_file_patterns(
        {"tool": {"pytest": {"ini_options": {"python_files": []}}}}
    ) == ("test_*.py", "*_test.py")


def test_resolve_relative_module_absolute_relative_and_overflow() -> None:
    """Relative module resolution handles absolute, init, leaf, and root."""
    assert (
        resolve_relative_module(
            "pkg.sub.mod",
            is_package_init=False,
            target_module="other.mod",
            level=0,
        )
        == "other.mod"
    )
    assert (
        resolve_relative_module(
            None,
            is_package_init=False,
            target_module="sibling",
            level=1,
        )
        is None
    )
    assert (
        resolve_relative_module(
            "pkg.sub",
            is_package_init=True,
            target_module="child",
            level=1,
        )
        == "pkg.sub.child"
    )
    assert (
        resolve_relative_module(
            "pkg.sub.leaf",
            is_package_init=False,
            target_module="helper",
            level=2,
        )
        == "pkg.helper"
    )
    assert (
        resolve_relative_module(
            "pkg.sub.leaf",
            is_package_init=False,
            target_module=None,
            level=1,
        )
        == "pkg.sub"
    )
    assert (
        resolve_relative_module(
            "pkg.leaf",
            is_package_init=False,
            target_module=None,
            level=2,
        )
        is None
    )
    assert (
        resolve_relative_module(
            "pkg.leaf",
            is_package_init=False,
            target_module="too_far",
            level=5,
        )
        is None
    )


def test_type_checking_and_control_flow_top_level_imports() -> None:
    """Imports under TYPE_CHECKING, if/else, try, with, and for are tracked."""
    source = """
from typing import TYPE_CHECKING
import typing

if TYPE_CHECKING:
    from pkg.only_types import TypeOnly
else:
    from pkg.runtime_fallback import Fallback

if typing.TYPE_CHECKING and True:
    import pkg.another_type

if True:
    import pkg.branch_true
else:
    import pkg.branch_false

try:
    import pkg.try_body
except ImportError:
    import pkg.try_except
else:
    import pkg.try_else
finally:
    import pkg.try_finally

with open(__file__):
    import pkg.with_body

for _ in (1,):
    import pkg.for_body
else:
    import pkg.for_else

def helper():
    if TYPE_CHECKING:
        import pkg.fn_tc
    else:
        import pkg.fn_else
    from pkg.local_mod import local_fn
    return local_fn()
"""
    mod = parse_python_source(source, rel_path="pkg/mod.py", module_names=("pkg.mod",))

    tc_modules = {imp.module for imp in mod.imports if imp.in_type_checking}
    runtime_modules = {imp.module for imp in mod.imports if not imp.in_type_checking}

    assert tc_modules == {"pkg.only_types", "pkg.another_type", "pkg.fn_tc"}
    for expected in (
        "pkg.runtime_fallback",
        "pkg.branch_true",
        "pkg.branch_false",
        "pkg.try_body",
        "pkg.try_except",
        "pkg.try_else",
        "pkg.try_finally",
        "pkg.with_body",
        "pkg.for_body",
        "pkg.for_else",
        "pkg.fn_else",
        "pkg.local_mod",
    ):
        assert expected in runtime_modules


def test_pytest_fixtures_marks_plugins_all_and_classes() -> None:
    """Parser extracts fixtures, parametrize variants, marks, and plugins."""
    conftest_src = """
import pytest as pt
from pytest import fixture as fx, mark as mk

pytest_plugins: list[str] = ["tests.helpers.ann_plugin"]
pytest_plugins += ["tests.helpers.aug_plugin"]

__all__ = ["env_setup"]
__all__ += ["pos_named"]

def pytest_configure(config):
    pass

@pt.fixture(scope="session", autouse=True)
def env_setup():
    return True

@fx("module")
def _pos_fixture():
    return 1

@fx(name="custom_client")
def _make_client(env_setup, request):
    other = request.getfixturevalue("db_conn")
    return (env_setup, other)

@fx
def dyn_fixture(request, name):
    return request.getfixturevalue(name)
"""
    test_src = """
import pytest
from pytest import mark as m

pytestmark = [
    m.usefixtures("mod_fx"),
    m.parametrize("mod_p", [1]),
]

FLAG = False
DATA = len([1, 2])

@pytest.mark.parametrize("amount, expected", [(10, 1), (20, 2)])
def test_parametrized_plain(amount, expected, custom_client):
    assert amount > expected

@pytest.mark.parametrize(argnames="user, role", argvalues=[("a", "b")], indirect=["user"])
def test_parametrized_partial_indirect(user, role):
    assert user and role

@pytest.mark.parametrize("flag_arg", [1], indirect=False)
def test_parametrized_indirect_false(flag_arg):
    assert flag_arg

@pytest.mark.parametrize("dyn_arg", [1], indirect=FLAG)
def test_parametrized_dynamic_indirect(dyn_arg):
    assert dyn_arg

@pytest.mark.parametrize("item", ["x"], indirect=True)
@pytest.mark.usefixtures("extra_fx")
async def test_async_indirect(item):
    assert item

@pytest.mark.usefixtures("cls_fx")
@pytest.mark.parametrize(["c_arg"], [(1,)])
class TestSuite:
    @staticmethod
    def test_static(c_arg, static_fx):
        assert c_arg and static_fx

    @pytest.mark.parametrize(["a", "b"], [(1, 2)])
    def test_method(self, a, b, method_fx):
        assert a < b

    def _helper(self):
        return DATA

    class TestNested:
        def test_inner(self, inner_fx):
            assert inner_fx

class TestNotCollected:
    def __init__(self):
        pass

    def test_ignored(self):
        pass

class HelperBox:
    def run(self):
        return DATA

    class Inner:
        pass

def testing_helper():
    return 42
"""
    cf = parse_python_source(conftest_src, rel_path="tests/conftest.py")
    assert cf.is_conftest
    assert cf.pytest_plugins == (
        "tests.helpers.ann_plugin",
        "tests.helpers.aug_plugin",
    )
    assert cf.all_exports == ("env_setup", "pos_named")
    assert cf.pytest_hooks == ("pytest_configure",)

    fx_by_name = {f.name: f for f in cf.fixtures}
    assert set(fx_by_name) == {
        "env_setup",
        "_pos_fixture",
        "custom_client",
        "dyn_fixture",
    }
    assert fx_by_name["_pos_fixture"].scope == "module"
    assert fx_by_name["env_setup"].autouse is True
    assert fx_by_name["env_setup"].scope == "session"
    assert fx_by_name["custom_client"].func_name == "_make_client"
    assert "env_setup" in fx_by_name["custom_client"].params
    assert "db_conn" in fx_by_name["custom_client"].params
    assert fx_by_name["dyn_fixture"].has_dynamic_getfixturevalue is True

    tf = parse_python_source(test_src, rel_path="tests/test_sample.py")
    assert tf.is_test_file
    items = {item.nodeid: item for item in tf.test_items}
    assert set(items) == {
        "tests/test_sample.py::test_parametrized_plain",
        "tests/test_sample.py::test_parametrized_partial_indirect",
        "tests/test_sample.py::test_parametrized_indirect_false",
        "tests/test_sample.py::test_parametrized_dynamic_indirect",
        "tests/test_sample.py::test_async_indirect",
        "tests/test_sample.py::TestSuite::test_static",
        "tests/test_sample.py::TestSuite::test_method",
        "tests/test_sample.py::TestSuite::TestNested::test_inner",
    }

    plain = items["tests/test_sample.py::test_parametrized_plain"]
    assert plain.parametrized_args == frozenset({"amount", "expected", "mod_p"})
    assert "custom_client" in plain.requested_fixtures
    assert "mod_fx" in plain.requested_fixtures

    partial = items["tests/test_sample.py::test_parametrized_partial_indirect"]
    assert "user" in partial.requested_fixtures
    assert "role" not in partial.requested_fixtures

    ind_false = items["tests/test_sample.py::test_parametrized_indirect_false"]
    assert "flag_arg" not in ind_false.requested_fixtures

    dyn_ind = items["tests/test_sample.py::test_parametrized_dynamic_indirect"]
    assert "dyn_arg" in dyn_ind.requested_fixtures

    static_item = items["tests/test_sample.py::TestSuite::test_static"]
    assert "static_fx" in static_item.requested_fixtures
    assert "c_arg" not in static_item.requested_fixtures

    nested_item = items["tests/test_sample.py::TestSuite::TestNested::test_inner"]
    assert "inner_fx" in nested_item.requested_fixtures
    assert "HelperBox" in tf.helper_deps


def test_dynamic_imports_patches_syntax_and_edge_branches() -> None:
    """Parser records dynamic imports, patches, syntax errors, and edges."""
    loader_src = """
import importlib as il
from importlib import import_module as im
import importlib.util
import pkgutil as pu
from unittest import mock
from unittest.mock import patch

def load_all(name: str):
    il.import_module("pkg.pos_literal")
    im(name="pkg.kw_literal")
    il.import_module(".relative_ignored")
    il.import_module(name)
    __import__("pkg.dunder_literal")
    __import__(name)
    importlib.util.spec_from_file_location("m", "/dev/null")
    pu.iter_modules([])
    pu.walk_packages([])

def patch_all(monkeypatch):
    with patch(target="pkg.target.kw_val"):
        pass
    with mock.patch("pkg.target.pos_val"):
        pass
    with mock.patch("single_name_ignored"):
        pass
    monkeypatch.setattr("pkg.target.attr_val", 1)
"""
    loader = parse_python_source(loader_src, rel_path="pkg/loader.py")
    kinds = [d.kind for d in loader.dynamic_imports]
    literals = {d.literal_target for d in loader.dynamic_imports}
    assert "importlib.import_module" in kinds
    assert "__import__" in kinds
    assert "spec_from_file_location" in kinds
    assert "pkgutil.iter_modules" in kinds
    assert "pkgutil.walk_packages" in kinds
    assert {
        "pkg.pos_literal",
        "pkg.kw_literal",
        "pkg.dunder_literal",
        None,
    }.issubset(literals)
    assert [p.target for p in loader.patch_targets] == [
        "pkg.target.kw_val",
        "pkg.target.pos_val",
        "pkg.target.attr_val",
    ]

    broken = parse_python_source("def bad(:\n    pass\n", rel_path="pkg/broken.py")
    assert "SyntaxError" in (broken.parse_error or "")

    edge_src = """
import importlib
import pytest
from pytest import raises
from unittest.mock import patch

A, B = 1, 2
COUNT = 0
COUNT += 1
TYPED_VAL: int = 1
DYNAMIC_ALL = ["A"]
__all__ = DYNAMIC_ALL

if True:
    from pkg import P

class DummyDecorators:
    @staticmethod
    def usefixtures(*_args):
        return lambda fn: fn

other = DummyDecorators()

@pytest.fixture(params=[1, 2])
def param_fx():
    return 1

@other.usefixtures("not_pytest")
@pytest.mark.parametrize(argvalues=[(1,)])
@pytest.mark.parametrize(DYNAMIC_ALL, [(1,)])
def test_edge_calls(*, kw_only=TYPED_VAL, kw_no_default):
    importlib.import_module(package="pkg", name="pkg.sub")
    patch(new=1)
    assert raises and kw_only and kw_no_default

class HelperWithAttr:
    def run(self):
        return other.usefixtures

class TestWithNestedHelper:
    class InnerHelper:
        val = other.usefixtures

    def test_ok(self, param_fx):
        assert param_fx == 1
"""
    edge_mod = parse_python_source(edge_src, rel_path="tests/test_edge_ast.py")
    assert edge_mod.is_test_file
    assert "HelperWithAttr" in edge_mod.helper_attrs
