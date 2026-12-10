"""Unit tests for AST parser, config loading, and `AstSourceParser`."""

from pathlib import Path

import pytest

from pytest_astgraph import parse_project
from pytest_astgraph.infrastructure.services.ast_source_parser import (
    AstSourceParser,
    _load_pyproject,
    _nested_dict,
    _parse_toml_fallback,
    _resolve_toml_loader,
)


def _write(root: Path, rel: str, content: str) -> Path:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


def test_toml_fallback_and_load_pyproject_edge_cases(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Fallback TOML parser handles sections, lists, strings, and errors."""
    raw = """
# Comment line
ignored_line_without_equals
tool = "scalar"

[tool.astgraph]
fail_open = true
strict = false
timeout = 30
single_str = 'hello'
double_str = "world"
extra_sentinel_patterns = ["a/*.sql", 'b/*.cfg']
"""

    parsed = _parse_toml_fallback(raw)

    assert parsed["tool"] == "scalar"
    assert parsed["astgraph"]["fail_open"] is True
    assert parsed["astgraph"]["strict"] is False
    assert parsed["astgraph"]["single_str"] == "hello"
    assert parsed["astgraph"]["double_str"] == "world"
    assert parsed["astgraph"]["extra_sentinel_patterns"] == ["a/*.sql", "b/*.cfg"]

    assert _resolve_toml_loader(("nonexistent_toml_mod_xyz",)) is _parse_toml_fallback

    assert _load_pyproject(tmp_path) == {}

    bad_toml = tmp_path / "pyproject.toml"
    bad_toml.write_text("[invalid toml ===", encoding="utf-8")
    assert _load_pyproject(tmp_path) == {}

    bad_toml.write_bytes(b"\xff\xfe\xfd")
    assert _load_pyproject(tmp_path) == {}

    # Simulate an unreadable pyproject.toml raising OSError on read_bytes.
    def _raise_os_error(self: Path) -> bytes:
        raise OSError("permission denied")

    monkeypatch.setattr(Path, "read_bytes", _raise_os_error)
    assert _load_pyproject(tmp_path) == {}


def test_src_layout_monorepo_and_pyproject_source_roots(
    tmp_path: Path,
) -> None:
    """Parser detects src/, nested subprojects, and pyproject source roots."""
    _write(
        tmp_path,
        "pyproject.toml",
        """
[tool.pytest.ini_options]
pythonpath = "custom_py"
python_files = "check_*.py spec_*.py"

[tool.setuptools.packages.find]
where = "pkg_where"

[tool.astgraph]
source_roots = ["extra_root"]
""",
    )
    _write(tmp_path, "custom_py/cmod.py", "C = 1\n")
    _write(tmp_path, "pkg_where/wmod.py", "W = 1\n")
    _write(tmp_path, "extra_root/emod.py", "E = 1\n")
    _write(tmp_path, "src/billing/__init__.py", "from .tax import compute_tax\n")
    _write(
        tmp_path,
        "src/billing/tax.py",
        "def compute_tax(x: float) -> float:\n    return x * 0.1\n",
    )
    _write(
        tmp_path,
        "packages/payments/pyproject.toml",
        '[project]\nname = "payments"\n',
    )
    _write(tmp_path, "packages/payments/src/payments/__init__.py", "")
    _write(
        tmp_path,
        "packages/payments/src/payments/card.py",
        "def charge() -> bool:\n    return True\n",
    )
    _write(
        tmp_path,
        "a/b/c/d/deep_sub/pyproject.toml",
        '[project]\nname = "too_deep"\n',
    )
    _write(tmp_path, "foo.egg-info/ignored.py", "X = 1\n")
    _write(
        tmp_path,
        "tests/check_tax.py",
        "from billing.tax import compute_tax\ndef test_ok(): assert compute_tax(10)\n",
    )

    index = parse_project(tmp_path)
    assert AstSourceParser().get_test_file_patterns({"tool": "bad"}) == (
        "test_*.py",
        "*_test.py",
    )
    assert _nested_dict({"tool": "bad"}, "tool", "pytest") == {}

    assert index.module_to_file["cmod"] == "custom_py/cmod.py"
    assert index.module_to_file["wmod"] == "pkg_where/wmod.py"
    assert index.module_to_file["emod"] == "extra_root/emod.py"
    assert index.module_to_file["billing"] == "src/billing/__init__.py"
    assert index.module_to_file["billing.tax"] == "src/billing/tax.py"
    assert (
        index.module_to_file["payments.card"]
        == "packages/payments/src/payments/card.py"
    )
    assert "foo.egg-info/ignored.py" not in index.modules
    assert index.test_files == ("tests/check_tax.py",)
    assert index.parse_time_ms >= 0.0
    assert index.modules["src/billing/tax.py"].primary_module == "billing.tax"


def test_pyproject_list_pythonpath_where_and_python_files(
    tmp_path: Path,
) -> None:
    """List forms of pythonpath, where, and python_files are parsed."""
    _write(
        tmp_path,
        "pyproject.toml",
        """
[tool.pytest.ini_options]
pythonpath = ["lib_a"]
python_files = ["unit_*.py"]

[tool.setuptools.packages.find]
where = ["lib_b"]
""",
    )
    _write(tmp_path, "lib_a/alpha.py", "A = 1\n")
    _write(tmp_path, "lib_b/beta.py", "B = 2\n")
    _write(tmp_path, "tests/unit_basic.py", "def test_one(): assert True\n")
    _write(tmp_path, "bad-dir/not_ident.py", "Z = 0\n")

    index = parse_project(tmp_path)

    assert index.module_to_file["alpha"] == "lib_a/alpha.py"
    assert index.module_to_file["beta"] == "lib_b/beta.py"
    assert index.test_files == ("tests/unit_basic.py",)
    assert index.modules["bad-dir/not_ident.py"].primary_module is None


def test_init_overrides_same_named_flat_module(tmp_path: Path) -> None:
    """Package `__init__.py` takes precedence over flat non-init mapping."""
    _write(tmp_path, "dup.py", "X = 1\n")
    _write(tmp_path, "src/dup/__init__.py", "Y = 2\n")

    index = parse_project(tmp_path)

    assert index.module_to_file["dup"] == "src/dup/__init__.py"


def test_type_checking_and_control_flow_top_level_imports(
    tmp_path: Path,
) -> None:
    """Imports under TYPE_CHECKING, if/else, try, with, and for are tracked."""
    _write(
        tmp_path,
        "pkg/mod.py",
        """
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
""",
    )

    index = parse_project(tmp_path)
    mod = index.modules["pkg/mod.py"]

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


def test_pytest_fixtures_marks_plugins_all_and_classes(tmp_path: Path) -> None:
    """Parser extracts fixtures, parametrize variants, marks, and plugins."""
    _write(
        tmp_path,
        "tests/conftest.py",
        """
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
""",
    )
    _write(
        tmp_path,
        "tests/test_sample.py",
        """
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
""",
    )

    index = parse_project(tmp_path)
    cf = index.modules["tests/conftest.py"]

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

    tf = index.modules["tests/test_sample.py"]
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


def test_dynamic_imports_patches_syntax_and_decode_errors(
    tmp_path: Path,
) -> None:
    """Parser records dynamic imports, patches, syntax, and UTF-8 errors."""
    _write(
        tmp_path,
        "pkg/loader.py",
        """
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
""",
    )
    _write(tmp_path, "pkg/broken.py", "def bad(:\n    pass\n")
    bad_utf8 = tmp_path / "pkg" / "bad_bytes.py"
    bad_utf8.write_bytes(b"\xff\xfe\x00invalid")

    index = parse_project(tmp_path)
    loader = index.modules["pkg/loader.py"]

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
    assert "SyntaxError" in (index.modules["pkg/broken.py"].parse_error or "")
    assert index.modules["pkg/bad_bytes.py"].parse_error is not None


def test_parser_additional_syntax_and_root_branches(tmp_path: Path) -> None:
    """Flat subprojects, empty test patterns, and AST edge branches parse."""
    _write(
        tmp_path,
        "pyproject.toml",
        '[tool.pytest.ini_options]\npython_files = "   "\n',
    )
    _write(
        tmp_path,
        "packages/flat_sub/pyproject.toml",
        '[project]\nname = "flat_sub"\n',
    )
    _write(tmp_path, "packages/flat_sub/mod.py", "X = 1\n")
    _write(tmp_path, "src/__init__.py", "ROOT_INIT = 1\n")
    _write(tmp_path, "src/pkg/__init__.py", "P = 1\n")
    _write(tmp_path, "pkg.py", "FLAT_AFTER_INIT = 1\n")
    _write(tmp_path, "src/alpha.py", "A1 = 1\n")
    _write(
        tmp_path,
        "packages/dup_sub/pyproject.toml",
        '[project]\nname = "dup_sub"\n',
    )
    _write(tmp_path, "packages/dup_sub/src/alpha.py", "A2 = 2\n")
    _write(
        tmp_path,
        "tests/test_edge_ast.py",
        """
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
""",
    )

    index = parse_project(tmp_path)

    assert index.module_to_file["mod"] == "packages/flat_sub/mod.py"
    assert index.module_to_file["pkg"] == "src/pkg/__init__.py"
    assert "tests/test_edge_ast.py" in index.test_files
    assert "HelperWithAttr" in index.modules["tests/test_edge_ast.py"].helper_attrs

    # Empty list python_files also falls back to DEFAULT_TEST_PATTERNS.
    _write(
        tmp_path,
        "pyproject.toml",
        "[tool.pytest.ini_options]\npython_files = []\n",
    )
    index_empty_list = parse_project(tmp_path)
    assert "tests/test_edge_ast.py" in index_empty_list.test_files

