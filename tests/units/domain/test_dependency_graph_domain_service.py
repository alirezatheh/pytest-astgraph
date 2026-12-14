"""Unit tests for DependencyGraph construction, scoping, and exports."""

from pathlib import Path

import pytest

from pytest_astgraph import parse_project
from pytest_astgraph.domain.dependency_graph_domain_service import (
    DependencyGraph,
    _format_edge_label,
    _merge_frozen_attrs,
    build_graph,
    explain_from_graph,
    normalize_changed_paths,
    select_from_graph,
)
from pytest_astgraph.domain.enums import EdgeKind, NodeKind
from pytest_astgraph.domain.exceptions import TargetNotFoundError
from pytest_astgraph.domain.module import Edge
from pytest_astgraph.domain.selection import FailOpenConfig


def _write(root: Path, rel: str, content: str) -> Path:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


def _impacted_items(
    root: Path,
    changed: list[str],
    *,
    include_type_checking: bool = False,
) -> set[str]:
    graph = build_graph(
        parse_project(root),
        include_type_checking=include_type_checking,
    )
    visited, _ = graph.impacted_from(changed)
    return {n for n in visited if graph.node_kinds.get(n) == NodeKind.TEST_ITEM}


def test_init_reexports_precision_and_init_edit_safety(tmp_path: Path) -> None:
    """Package `__init__.py` narrows attribute/from imports and guards init."""
    _write(
        tmp_path,
        "src/billing/__init__.py",
        """
from .tax import compute_tax
from .shipping import calc_shipping
from . import rates
__all__ = ["compute_tax", "calc_shipping", "rates"]
LOCAL_CONST = 1
""",
    )
    _write(tmp_path, "src/billing/tax.py", "def compute_tax(x): return x * 0.1\n")
    _write(
        tmp_path,
        "src/billing/shipping.py",
        "def calc_shipping(w): return w * 2\n",
    )
    _write(tmp_path, "src/billing/rates.py", "RATE = 5\n")
    _write(
        tmp_path,
        "tests/test_tax.py",
        "from billing import compute_tax\ndef test_tax(): assert compute_tax(10)\n",
    )
    _write(
        tmp_path,
        "tests/test_shipping.py",
        "import billing\ndef test_shipping(): assert billing.calc_shipping(5)\n",
    )
    _write(
        tmp_path,
        "tests/test_submod.py",
        """
import billing
from billing import rates

def test_attr_submod():
    assert billing.rates.RATE == 5

def test_from_submod():
    assert rates.RATE == 5
""",
    )
    _write(
        tmp_path,
        "tests/test_bare_and_const.py",
        """
import billing
import billing as b_mod
from billing import LOCAL_CONST

def test_bare():
    assert billing is not None

def test_const_attr():
    assert b_mod.LOCAL_CONST == 1

def test_from_const():
    assert LOCAL_CONST == 1
""",
    )
    _write(
        tmp_path,
        "tests/test_wildcard.py",
        "from billing import *\ndef test_both(): assert compute_tax(10)\n",
    )

    tax_hits = _impacted_items(tmp_path, ["src/billing/tax.py"])
    assert "tests/test_tax.py::test_tax" in tax_hits
    assert "tests/test_wildcard.py::test_both" in tax_hits
    assert "tests/test_bare_and_const.py::test_bare" in tax_hits
    assert "tests/test_bare_and_const.py::test_const_attr" in tax_hits
    assert "tests/test_bare_and_const.py::test_from_const" in tax_hits
    assert "tests/test_shipping.py::test_shipping" not in tax_hits

    ship_hits = _impacted_items(tmp_path, ["src/billing/shipping.py"])
    assert "tests/test_shipping.py::test_shipping" in ship_hits
    assert "tests/test_wildcard.py::test_both" in ship_hits
    assert "tests/test_tax.py::test_tax" not in ship_hits

    rate_hits = _impacted_items(tmp_path, ["src/billing/rates.py"])
    assert "tests/test_submod.py::test_attr_submod" in rate_hits
    assert "tests/test_submod.py::test_from_submod" in rate_hits

    init_hits = _impacted_items(tmp_path, ["src/billing/__init__.py"])
    assert {
        "tests/test_tax.py::test_tax",
        "tests/test_shipping.py::test_shipping",
        "tests/test_wildcard.py::test_both",
    }.issubset(init_hits)


def test_dotted_import_regular_reexport_wildcard_and_cycle(
    tmp_path: Path,
) -> None:
    """Chained, wildcard, regular-module, and cyclic re-exports resolve."""
    _write(tmp_path, "src/app/__init__.py", "from .core import Engine\n")
    _write(
        tmp_path,
        "src/app/core/__init__.py",
        "from .engine import *\nimport app.subpkg as sp\n",
    )
    _write(
        tmp_path,
        "src/app/core/engine.py",
        """
from ..utils import fmt
__all__ = ["Engine", "Reexp"]
from .facade import Reexp
class Engine:
    pass
""",
    )
    _write(tmp_path, "src/app/core/facade.py", "from ..utils import fmt as Reexp\n")
    _write(tmp_path, "src/app/utils.py", "def fmt(s): return s\n")
    _write(tmp_path, "src/app/subpkg/__init__.py", "from .leaf import LEAF\n")
    _write(tmp_path, "src/app/subpkg/leaf.py", "LEAF = 9\n")
    _write(tmp_path, "src/app/cycle_a.py", "from .cycle_b import Loop\n")
    _write(tmp_path, "src/app/cycle_b.py", "from .cycle_a import Loop\n")
    _write(tmp_path, "src/app/unrelated.py", "X = 1\n")

    _write(
        tmp_path,
        "tests/test_engine.py",
        """
import app.subpkg
from app import Engine
from app.core import Reexp, sp
from app.core.facade import Reexp as FacadeReexp
from app.cycle_a import Loop

def test_engine():
    assert Engine

def test_reexp():
    assert Reexp("x")

def test_facade():
    assert FacadeReexp("x")

def test_subpkg_dotted():
    assert app.subpkg is not None

def test_subpkg_reexport():
    assert sp is not None

def test_cycle():
    assert Loop is not None
""",
    )
    _write(
        tmp_path,
        "tests/test_other.py",
        "from app.unrelated import X\ndef test_other(): assert X == 1\n",
    )

    utils_hits = _impacted_items(tmp_path, ["src/app/utils.py"])
    assert utils_hits == {
        "tests/test_engine.py::test_engine",
        "tests/test_engine.py::test_reexp",
        "tests/test_engine.py::test_facade",
    }

    leaf_hits = _impacted_items(tmp_path, ["src/app/subpkg/leaf.py"])
    assert "tests/test_engine.py::test_subpkg_dotted" in leaf_hits
    assert "tests/test_engine.py::test_subpkg_reexport" in leaf_hits

    cycle_hits = _impacted_items(tmp_path, ["src/app/cycle_a.py"])
    assert "tests/test_engine.py::test_cycle" in cycle_hits


def test_namespace_package_and_relative_filesystem_fallback(
    tmp_path: Path,
) -> None:
    """Namespace packages and relative imports without `__init__` resolve."""
    _write(tmp_path, "ns_pkg/child.py", "VAL = 1\n")
    _write(tmp_path, "ns_pkg/sub/__init__.py", "SUB = 2\n")
    _write(tmp_path, "bad-folder/helper.py", "H = 1\n")
    _write(tmp_path, "bad-folder/pkg/__init__.py", "P = 2\n")
    _write(
        tmp_path,
        "bad-folder/sub/consumer.py",
        """
from .. import helper
from .. import pkg
from ..helper import H
from ..pkg import P
""",
    )
    _write(
        tmp_path,
        "tests/test_ns.py",
        """
from ns_pkg import child, sub

def test_child():
    assert child.VAL == 1

def test_sub():
    assert sub.SUB == 2
""",
    )

    assert _impacted_items(tmp_path, ["ns_pkg/child.py"]) == {
        "tests/test_ns.py::test_child",
    }
    assert _impacted_items(tmp_path, ["ns_pkg/sub/__init__.py"]) == {
        "tests/test_ns.py::test_sub",
    }

    graph = build_graph(parse_project(tmp_path))
    visited, _ = graph.impacted_from(["bad-folder/helper.py"])
    assert "bad-folder/sub/consumer.py" in visited
    visited_pkg, _ = graph.impacted_from(["bad-folder/pkg/__init__.py"])
    assert "bad-folder/sub/consumer.py" in visited_pkg


def test_conftest_fixtures_chains_scoping_overrides_and_dynamic(
    tmp_path: Path,
) -> None:
    """Conftest fixtures, class fixtures, autouse, and dynamic lookups wire."""
    _write(tmp_path, "src/svc/auth.py", "def token(): return 't'\n")
    _write(tmp_path, "src/svc/db.py", "def connect(): return 'db'\n")
    _write(tmp_path, "src/svc/override.py", "def wrap(x): return x\n")
    _write(tmp_path, "src/svc/local_dep.py", "def local_fn(): return 1\n")
    _write(tmp_path, "src/svc/patch_dep.py", "def send(): return 1\n")
    _write(tmp_path, "src/svc/hook_dep.py", "def hook_fn(): return 1\n")
    _write(tmp_path, "src/svc/unused_dep.py", "UNUSED = 1\n")

    _write(
        tmp_path,
        "tests/conftest.py",
        """
import importlib
import pytest
from svc.db import connect
from svc.hook_dep import hook_fn
import svc.unused_dep

def pytest_configure(config):
    hook_fn()

def _load_dyn():
    return importlib.import_module("svc.local_dep")

@pytest.fixture
def client():
    from svc.local_dep import local_fn
    return (connect(), local_fn())

@pytest.fixture
def patched_fx():
    from unittest import mock
    with mock.patch("svc.patch_dep.send"):
        yield True

@pytest.fixture
def dyn_fx(request, name):
    return request.getfixturevalue(name)
""",
    )
    _write(
        tmp_path,
        "tests/unit/conftest.py",
        """
import pytest
from svc.auth import token
from svc.override import wrap

@pytest.fixture(autouse=True)
def unit_auth():
    return token()

@pytest.fixture
def client(client):
    return wrap(client)
""",
    )
    _write(
        tmp_path,
        "tests/unit/test_u.py",
        """
import pytest

@pytest.fixture
def mod_fx():
    from svc.override import wrap
    return wrap(1)

class TestClassScope:
    @pytest.fixture
    def cls_fx(self, client):
        return client

    def test_cls(self, cls_fx):
        assert cls_fx

def test_u_plain():
    assert True

def test_u_client(client):
    assert client

def test_u_dynamic(request):
    key = "client"
    assert request.getfixturevalue(key)

def test_u_local_imp():
    from svc.patch_dep import send
    assert send()
""",
    )
    _write(
        tmp_path,
        "tests/integration/test_i.py",
        """
def test_i_plain():
    assert True

def test_i_client(client):
    assert client

def test_i_patched(patched_fx):
    assert patched_fx

def test_i_dyn(dyn_fx):
    assert dyn_fx
""",
    )
    _write(
        tmp_path,
        "tests/unit/test_empty.py",
        """
from svc.override import wrap
""",
    )

    auth_hits = _impacted_items(tmp_path, ["src/svc/auth.py"])
    assert "tests/unit/test_u.py::test_u_plain" in auth_hits
    assert "tests/unit/test_u.py::test_u_client" in auth_hits
    assert "tests/integration/test_i.py::test_i_plain" not in auth_hits

    patch_hits = _impacted_items(tmp_path, ["src/svc/patch_dep.py"])
    assert "tests/integration/test_i.py::test_i_patched" in patch_hits
    assert "tests/unit/test_u.py::test_u_local_imp" in patch_hits

    db_hits = _impacted_items(tmp_path, ["src/svc/db.py"])
    assert {
        "tests/unit/test_u.py::test_u_client",
        "tests/unit/test_u.py::TestClassScope::test_cls",
        "tests/unit/test_u.py::test_u_dynamic",
        "tests/integration/test_i.py::test_i_client",
        "tests/integration/test_i.py::test_i_dyn",
    }.issubset(db_hits)

    graph = build_graph(parse_project(tmp_path))
    visited_empty, _ = graph.impacted_from(["src/svc/auth.py"])
    assert "tests/unit/test_empty.py" in visited_empty

    visited_hook, _ = graph.impacted_from(["src/svc/hook_dep.py"])
    assert "tests/integration/test_i.py" in visited_hook

    visited_unused, _ = graph.impacted_from(["src/svc/unused_dep.py"])
    assert "tests/conftest.py" in visited_unused


def test_plugins_helpers_patches_and_dynamic_literal_imports(
    tmp_path: Path,
) -> None:
    """Plugins, intra-file helpers, `__init__` patches, and literal imports."""
    _write(
        tmp_path,
        "src/lib/__init__.py",
        "from .mailer import send\nDIRECT = 1\n",
    )
    _write(tmp_path, "src/lib/cache.py", "def clear(): pass\n")
    _write(tmp_path, "src/lib/mailer.py", "def send(): pass\n")
    _write(tmp_path, "src/lib/dyn_target.py", "DYN = 1\n")

    _write(
        tmp_path,
        "tests/nested_plugin.py",
        """
import pytest
from lib.cache import clear

@pytest.fixture
def fresh_cache():
    clear()
""",
    )
    _write(
        tmp_path,
        "tests/outer_plugin.py",
        'pytest_plugins = ["tests.nested_plugin"]\n',
    )
    _write(
        tmp_path,
        "tests/conftest.py",
        'pytest_plugins = ["tests.outer_plugin"]\n',
    )
    _write(
        tmp_path,
        "tests/test_features.py",
        """
import importlib
import pytest
from unittest import mock
from lib import mailer

mock.patch("lib.DIRECT")

def _helper_inner():
    return mailer.send()

def _helper_outer():
    return _helper_inner()

@pytest.mark.usefixtures("fresh_cache")
def test_uses_plugin_fixture():
    assert True

def test_helper_chain():
    assert _helper_outer() is None

def test_helper_cache_hit():
    assert _helper_outer() is None

def test_mocks_init_reexport():
    with mock.patch("lib.send"):
        assert True

def test_mocks_init_direct():
    with mock.patch("lib.DIRECT"):
        assert True

def test_literal_dynamic():
    importlib.import_module("lib.dyn_target")
""",
    )
    _write(
        tmp_path,
        "tests/test_file_plugin.py",
        """
pytest_plugins = ["tests.nested_plugin"]

def test_file_level_plugin(fresh_cache):
    assert fresh_cache is None
""",
    )

    assert _impacted_items(tmp_path, ["src/lib/cache.py"]) == {
        "tests/test_features.py::test_uses_plugin_fixture",
        "tests/test_file_plugin.py::test_file_level_plugin",
    }
    mailer_hits = _impacted_items(tmp_path, ["src/lib/mailer.py"])
    assert {
        "tests/test_features.py::test_helper_chain",
        "tests/test_features.py::test_helper_cache_hit",
        "tests/test_features.py::test_mocks_init_reexport",
    }.issubset(mailer_hits)

    dyn_hits = _impacted_items(tmp_path, ["src/lib/dyn_target.py"])
    assert "tests/test_features.py::test_literal_dynamic" in dyn_hits


def test_type_checking_explain_upstream_format_and_exports(
    tmp_path: Path,
) -> None:
    """`TYPE_CHECKING`, `explain`, `upstream_dependencies`, and DOT work."""
    _write(tmp_path, "src/pkg/__init__.py", "from .worker import run\n")
    _write(tmp_path, "src/pkg/types_mod.py", "class Payload: pass\n")
    _write(
        tmp_path,
        "src/pkg/worker.py",
        """
from typing import TYPE_CHECKING
if TYPE_CHECKING:
    from pkg.types_mod import Payload

def run(p: "Payload | None" = None) -> bool:
    return True
""",
    )
    _write(
        tmp_path,
        "tests/test_worker.py",
        "from pkg import run\ndef test_run(): assert run()\n",
    )

    assert (
        _impacted_items(
            tmp_path,
            ["src/pkg/types_mod.py"],
            include_type_checking=False,
        )
        == set()
    )
    assert _impacted_items(
        tmp_path,
        ["src/pkg/types_mod.py"],
        include_type_checking=True,
    ) == {"tests/test_worker.py::test_run"}

    graph = build_graph(parse_project(tmp_path))
    assert graph.all_test_files == ("tests/test_worker.py",)
    assert graph.all_test_items == ("tests/test_worker.py::test_run",)

    assert graph.explain("tests/test_worker.py::test_run", None) == []
    assert (
        graph.explain(
            "tests/test_worker.py::test_run",
            ["tests/test_worker.py::test_run"],
        )
        == []
    )
    assert (
        graph.explain("tests/test_worker.py::test_run", ["src/pkg/types_mod.py"]) == []
    )

    assert graph.upstream_dependencies("nonexistent") == {}
    upstream = graph.upstream_dependencies("tests/test_worker.py::test_run")
    assert "src/pkg/worker.py" in upstream

    assert (
        graph.format_path([], target="tests/test_worker.py")
        == "tests/test_worker.py (directly modified)"
    )
    assert graph.format_path([]) == ""

    closure_hop = [
        Edge(
            source="src/pkg/__init__.py",
            target="closure:src/pkg/__init__.py",
            kind=EdgeKind.PACKAGE_INIT,
        ),
        Edge(
            source="closure:src/pkg/__init__.py",
            target="tests/test_worker.py::test_run",
            kind=EdgeKind.IMPORTS,
            detail="pkg",
        ),
    ]
    formatted_closure = graph.format_path(closure_hop)
    assert "closure:" not in formatted_closure
    assert "imports: pkg" in formatted_closure

    fx_fallback = _format_edge_label(
        Edge(
            source="fixture:missing",
            target="tests/test_worker.py::test_run",
            kind=EdgeKind.TEST_AUTOUSE_FIXTURE,
            detail="auto_fx",
        ),
        {},
    )
    assert fx_fallback == "autouse fixture: auto_fx"
    plain_edge = _format_edge_label(
        Edge(source="a", target="b", kind=EdgeKind.IMPORTS, detail=""),
        {},
    )
    assert plain_edge == "imports"

    merged = _merge_frozen_attrs(
        {"a": frozenset({"x"})},
        {"a": frozenset({"y"}), "b": frozenset({"z"})},
    )
    assert merged == {"a": frozenset({"x", "y"}), "b": frozenset({"z"})}
    assert _merge_frozen_attrs({}, {"a": frozenset({"x"})}) == {"a": frozenset({"x"})}

    dot = graph.to_dot()
    assert "digraph astgraph" in dot
    assert "tests/test_worker.py::test_run" in dot

    as_dict = graph.to_dict()
    assert set(as_dict) == {"stats", "nodes", "edges"}
    assert isinstance(graph, DependencyGraph)


def test_graph_additional_edge_cases(tmp_path: Path) -> None:
    """Conftest/fixture patches, source dynamic imports, and wildcards work."""
    _write(
        tmp_path,
        "src/ext/__init__.py",
        "from .inner import DEFINED_IN_INIT_REEXP\nfrom .star import *\nfrom .missing"
        " import *\n",
    )
    _write(tmp_path, "src/ext/inner/__init__.py", "DEFINED_IN_INIT_REEXP = 1\n")
    _write(
        tmp_path,
        "src/ext/star.py",
        '__all__ = ["VISIBLE"]\nVISIBLE = 1\nHIDDEN = 2\n',
    )
    _write(
        tmp_path,
        "src/ext/runner.py",
        """
import importlib
from unittest import mock

def run():
    importlib.import_module("ext.target")
    importlib.import_module("nonexistent.module")
    with mock.patch("ext.target.VAL"):
        return 1
""",
    )
    _write(tmp_path, "src/ext/target.py", "VAL = 1\n")
    _write(tmp_path, "src/ext/submod.py", "S = 1\n")
    _write(tmp_path, "src/ext/hook_src.py", "H = 1\n")
    _write(tmp_path, "bad-dir/__init__.py", "BD = 1\n")
    _write(tmp_path, "bad-dir/child.py", "from . import BD\n")

    _write(
        tmp_path,
        "tests/conftest.py",
        """
from unittest import mock
pytest_plugins = ["tests.missing_plugin"]
mock.patch("ext.target.VAL")
""",
    )
    _write(
        tmp_path,
        "tests/test_edges.py",
        """
import pytest
from unittest import mock
import ext
from ext import DEFINED_IN_INIT_REEXP, HIDDEN
from ext.hook_src import H
from ext.runner import run

def pytest_collection_modifyitems(items):
    return H

@pytest.fixture
def local_patched():
    with mock.patch("ext.target.VAL"):
        yield True

def test_runner():
    assert run() == 1

def test_local_patch(local_patched):
    assert local_patched

def test_submod_attr():
    assert ext.submod.S == 1

def test_reexp_init():
    assert DEFINED_IN_INIT_REEXP == 1

def test_hidden_star():
    assert HIDDEN == 2
""",
    )

    graph = build_graph(parse_project(tmp_path))

    # Self-loop add_edge is a no-op.
    before = graph.stats()["total_edges"]
    graph.add_edge("src/ext/target.py", "src/ext/target.py", EdgeKind.IMPORTS)
    assert graph.stats()["total_edges"] == before

    assert "tests/test_edges.py::test_runner" in _impacted_items(
        tmp_path, ["src/ext/target.py"]
    )
    assert "tests/test_edges.py::test_local_patch" in _impacted_items(
        tmp_path, ["src/ext/target.py"]
    )
    assert "tests/test_edges.py::test_submod_attr" in _impacted_items(
        tmp_path, ["src/ext/submod.py"]
    )
    assert "tests/test_edges.py::test_reexp_init" in _impacted_items(
        tmp_path, ["src/ext/inner/__init__.py"]
    )

    visited_hook, _ = graph.impacted_from(["src/ext/hook_src.py"])
    assert "tests/test_edges.py" in visited_hook

    visited_bd, _ = graph.impacted_from(["bad-dir/__init__.py"])
    assert "bad-dir/child.py" in visited_bd

    # Starting format_path at a closure node strips the internal prefix.
    closure_start = graph.format_path(
        [
            Edge(
                source="closure:src/ext/__init__.py",
                target="tests/test_edges.py::test_reexp_init",
                kind=EdgeKind.IMPORTS,
                detail="ext",
            )
        ]
    )
    assert closure_start.startswith("src/ext/__init__.py ")


def test_graph_cycle_diamond_plugin_and_unresolved_reexport_branches(
    tmp_path: Path,
) -> None:
    """Cycles, diamonds, repeated plugins, and unresolved re-exports work."""
    _write(
        tmp_path,
        "src/edge/__init__.py",
        """
import third_party_missing as ext_alias
from external_missing import missing_sym
from .star_no_all import *
from .star_broken import *
""",
    )
    _write(tmp_path, "src/edge/star_no_all.py", "OTHER = 1\n")
    _write(
        tmp_path,
        "src/edge/star_broken.py",
        "from nonexistent_pkg import GHOST\n",
    )
    _write(tmp_path, "src/edge/common.py", "COMMON = 1\n")
    _write(tmp_path, "src/edge/left.py", "from edge.common import COMMON\nL = COMMON\n")
    _write(
        tmp_path, "src/edge/right.py", "from edge.common import COMMON\nR = COMMON\n"
    )
    _write(
        tmp_path,
        "src/edge/rel_bounds.py",
        """
from .....too_deep import x
from .. import top_level_empty_anchor
""",
    )
    _write(
        tmp_path,
        "tests/shared_plugin.py",
        """
import pytest

@pytest.fixture
def shared_fx():
    return 1
""",
    )
    _write(
        tmp_path,
        "tests/conftest.py",
        """
import pytest
pytest_plugins = ["tests.shared_plugin", "tests.conftest"]

@pytest.fixture
def self_named(self_named):
    return self_named
""",
    )
    _write(
        tmp_path,
        "tests/sub/conftest.py",
        'pytest_plugins = ["tests.shared_plugin"]\n',
    )
    _write(
        tmp_path,
        "tests/sub/test_branches.py",
        """
from unittest import mock
from edge import ext_alias, missing_sym, GHOST, NOT_ANYWHERE
from edge.left import L
from edge.right import R

def _ping():
    return _pong()

def _pong():
    return _ping() + L

def test_diamond_and_cycle():
    with mock.patch("external_unmapped_lib.mod.fn"):
        assert L + R + _ping()

def test_reexports(shared_fx, self_named):
    assert (ext_alias, missing_sym, GHOST, NOT_ANYWHERE, shared_fx, self_named)
""",
    )

    graph = build_graph(parse_project(tmp_path))

    # Diamond upstream dependencies visit `common.py` from both branches.
    upstream = graph.upstream_dependencies(
        "tests/sub/test_branches.py::test_diamond_and_cycle"
    )
    assert "src/edge/common.py" in upstream
    assert "src/edge/left.py" in upstream
    assert "src/edge/right.py" in upstream

    # `reconstruct_path` breaks safely if passed a cyclic parent mapping.
    cyclic_parent = {
        "a": Edge(source="b", target="a", kind=EdgeKind.IMPORTS),
        "b": Edge(source="a", target="b", kind=EdgeKind.IMPORTS),
    }
    cycle_path = graph.reconstruct_path("a", cyclic_parent)
    assert len(cycle_path) == 2


def test_normalize_changed_paths_handles_edge_cases(tmp_path: Path) -> None:
    """Path normalization handles blank, relative, absolute, and outside."""
    inside = tmp_path / "src" / "a.py"
    outside = tmp_path.parent / "outside_file.py"
    normalized = normalize_changed_paths(
        tmp_path.resolve(),
        ["", "  ", "./src/a.py", str(inside), str(outside), "src/b.py"],
    )
    assert normalized == ["src/a.py", "src/b.py"]


def test_domain_fail_open_sentinels_and_root_conftest_rules(
    tmp_path: Path,
) -> None:
    """Pure domain `select_from_graph` evaluates sentinel and root conftest."""
    _write(tmp_path, "pyproject.toml", '[project]\nname = "demo"\n')
    _write(tmp_path, "src/demo/__init__.py", "")
    _write(tmp_path, "src/demo/math_ops.py", "def add(a, b): return a + b\n")
    _write(
        tmp_path,
        "tests/conftest.py",
        """
import pytest
from demo.math_ops import add

@pytest.fixture
def adder():
    return add
""",
    )
    _write(
        tmp_path,
        "tests/test_math.py",
        """
def test_add_one(adder):
    assert adder(1, 2) == 3

def test_math_plain():
    assert 2 * 2 == 4
""",
    )

    graph = build_graph(parse_project(tmp_path))

    res_cfg = select_from_graph(graph, ["pyproject.toml"])
    assert res_cfg.fallback_triggered is True
    assert "pyproject.toml" in (res_cfg.fallback_reason or "")

    res_no_fo = select_from_graph(graph, ["pyproject.toml"], fail_open=False)
    assert res_no_fo.fallback_triggered is False
    assert res_no_fo.selected_items == []

    res_cf_clean = select_from_graph(graph, ["tests/conftest.py"])
    assert res_cf_clean.fallback_triggered is False
    assert res_cf_clean.selected_items == ["tests/test_math.py::test_add_one"]

    _write(
        tmp_path,
        "tests/conftest.py",
        "def pytest_configure(config):\n    pass\n",
    )
    graph_hook = build_graph(parse_project(tmp_path))
    res_hook_only = select_from_graph(graph_hook, ["tests/conftest.py"])
    assert res_hook_only.fallback_triggered is True
    assert "pytest hooks" in (res_hook_only.fallback_reason or "")
    assert "autouse fixtures" not in (res_hook_only.fallback_reason or "")

    res_no_root_fo = select_from_graph(
        graph_hook,
        ["tests/conftest.py"],
        fail_open_config=FailOpenConfig(
            enabled=True,
            fail_open_on_root_conftest=False,
        ),
    )
    assert res_no_root_fo.fallback_triggered is False

    _write(
        tmp_path,
        "tests/conftest.py",
        """
import pytest

def pytest_configure(config):
    pass

@pytest.fixture(autouse=True)
def global_setup():
    return True
""",
    )
    res_both = select_from_graph(
        build_graph(parse_project(tmp_path)),
        ["tests/conftest.py"],
    )
    assert res_both.fallback_triggered is True
    assert "autouse fixtures" in (res_both.fallback_reason or "")
    assert "pytest hooks" in (res_both.fallback_reason or "")

    _write(tmp_path, "tests/conftest.py", "def bad(:\n    pass\n")
    res_err = select_from_graph(
        build_graph(parse_project(tmp_path)),
        ["tests/conftest.py"],
    )
    assert res_err.fallback_triggered is True
    assert "parse error" in (res_err.fallback_reason or "")

    (tmp_path / "tests/conftest.py").unlink()
    res_del = select_from_graph(
        build_graph(parse_project(tmp_path)),
        ["tests/conftest.py"],
    )
    assert res_del.fallback_triggered is True
    assert "deleted or unreadable" in (res_del.fallback_reason or "")

    _write(
        tmp_path,
        "conftest.py",
        "@pytest.fixture(autouse=True)\ndef root_auto(): return True\n",
    )
    res_top = select_from_graph(
        build_graph(parse_project(tmp_path)),
        ["conftest.py"],
    )
    assert res_top.fallback_triggered is True

    res_docs = select_from_graph(
        build_graph(parse_project(tmp_path)),
        ["README.md"],
    )
    assert res_docs.fallback_triggered is False
    assert res_docs.selected_items == []


def test_domain_dynamic_imports_deleted_modules_and_explanations(
    tmp_path: Path,
) -> None:
    """Domain service handles dynamic imports, deleted modules, and explain."""
    _write(
        tmp_path,
        "src/pkg/__init__.py",
        "from . import alive\n",
    )
    _write(
        tmp_path,
        "src/pkg/plugins.py",
        "import importlib\ndef load(name): return importlib.import_module(name)\n",
    )
    _write(tmp_path, "src/pkg/gone.py", "X = 1\n")
    _write(tmp_path, "src/pkg/sub/__init__.py", "Y = 2\n")
    _write(tmp_path, "src/pkg/alive.py", "Z = 3\n")
    _write(
        tmp_path,
        "tests/sub/test_uses_gone.py",
        """
from pkg.gone import X
from pkg import sub

def test_gone():
    assert X == 1

def test_sub():
    assert sub.Y == 2
""",
    )
    _write(tmp_path, "tests/test_empty.py", "from pkg.gone import X\n")
    _write(tmp_path, "tests/test_keep.py", "def test_keep(): assert True\n")
    _write(
        tmp_path,
        "tests/test_alive.py",
        """
from pkg.alive import Z

def test_unrelated_first():
    assert True

def test_z():
    assert Z == 3
""",
    )

    (tmp_path / "src/pkg/gone.py").unlink()
    (tmp_path / "src/pkg/sub/__init__.py").unlink()
    graph = build_graph(parse_project(tmp_path))

    res = select_from_graph(
        graph,
        [
            "src/pkg/gone.py",
            "src/pkg/sub/__init__.py",
            "notes/deleted.txt",
            "bad-dir/not_ident.py",
        ],
        explain=True,
    )
    assert not res.fallback_triggered
    assert len(res.warnings) == 1
    assert "importlib.import_module" in res.warnings[0]
    assert "tests/sub/test_uses_gone.py::test_gone" in res.selected_items
    assert "tests/sub/test_uses_gone.py::test_sub" in res.selected_items
    assert "tests/test_empty.py" in res.formatted_explanations

    res_strict = select_from_graph(
        graph,
        ["src/pkg/alive.py"],
        fail_open_on_dynamic_imports=True,
    )
    assert res_strict.fallback_triggered is True
    assert "dynamic import" in (res_strict.fallback_reason or "").lower()

    res_sub_cf = select_from_graph(
        graph,
        ["tests/sub/conftest.py"],
        fail_open=False,
    )
    assert res_sub_cf.selected_files == ["tests/sub/test_uses_gone.py"]

    res_file_exp = select_from_graph(
        graph,
        ["src/pkg/alive.py"],
        granularity="file",
        explain=True,
    )
    assert (
        "src/pkg/alive.py" in res_file_exp.formatted_explanations["tests/test_alive.py"]
    )

    res_item_seed = select_from_graph(
        graph,
        ["tests/test_alive.py::test_z"],
        granularity="file",
        explain=True,
    )
    assert (
        "directly modified"
        in res_item_seed.formatted_explanations["tests/test_alive.py"]
    )

    res_direct = select_from_graph(
        graph,
        ["tests/test_keep.py"],
        granularity="file",
        explain=True,
    )
    assert (
        "directly modified" in res_direct.formatted_explanations["tests/test_keep.py"]
    )

    impacted = explain_from_graph(
        graph,
        "tests/test_alive.py::test_z",
        changed_files=["src/pkg/alive.py"],
    )
    assert impacted.impacted is True

    unimpacted = explain_from_graph(
        graph,
        "tests/test_keep.py::test_keep",
        changed_files=["src/pkg/alive.py"],
    )
    assert unimpacted.impacted is False

    upstream = explain_from_graph(graph, "tests/test_alive.py::test_z")
    assert upstream.upstream is not None
    assert "src/pkg/alive.py" in upstream.upstream

    with pytest.raises(TargetNotFoundError):
        explain_from_graph(graph, "tests/missing.py")


def test_deleted_module_found_through_relative_and_local_imports(
    tmp_path: Path,
) -> None:
    """Deleted modules are traced through relative and local imports."""
    _write(tmp_path, "pkg/__init__.py", "")
    _write(tmp_path, "toplevel.py", "from . import _frames\n")
    _write(tmp_path, "pkg/spinner.py", "from ._frames import FRAMES\n")
    _write(tmp_path, "pkg/loader.py", "from . import _frames\n")
    _write(tmp_path, "pkg/other.py", "V = 1\n")
    _write(
        tmp_path,
        "tests/test_spinner.py",
        "from pkg.spinner import FRAMES\ndef test_frames(): assert FRAMES\n",
    )
    _write(
        tmp_path,
        "tests/test_loader.py",
        "from pkg import loader\ndef test_loader(): assert loader\n",
    )
    _write(
        tmp_path,
        "tests/test_local.py",
        "def test_local():\n    from pkg._frames import FRAMES\n    assert FRAMES\n",
    )
    _write(
        tmp_path,
        "tests/test_other.py",
        "from pkg.other import V\ndef test_other(): assert V\n",
    )
    graph = build_graph(parse_project(tmp_path))

    res = select_from_graph(graph, ["pkg/_frames.py"])

    assert not res.fallback_triggered
    assert res.selected_files == [
        "tests/test_loader.py",
        "tests/test_local.py",
        "tests/test_spinner.py",
    ]


def test_package_data_change_fails_open(tmp_path: Path) -> None:
    """Non-Python files inside a package fail open unless inert or disabled."""
    _write(tmp_path, "pkg/__init__.py", "")
    _write(tmp_path, "pkg/core.py", "V = 1\n")
    _write(tmp_path, "pkg/templates/page.html", "<p></p>\n")
    _write(
        tmp_path,
        "tests/test_core.py",
        "from pkg.core import V\ndef test_core(): assert V\n",
    )
    graph = build_graph(parse_project(tmp_path))

    res = select_from_graph(graph, ["pkg/templates/page.html"])
    assert res.fallback_triggered is True
    assert "inside package pkg" in (res.fallback_reason or "")

    for inert in ("pkg/py.typed", "pkg/core.pyi", "docs/index.md"):
        res_inert = select_from_graph(graph, [inert])
        assert res_inert.fallback_triggered is False, inert
        assert res_inert.selected_files == [], inert

    res_disabled = select_from_graph(
        graph,
        ["pkg/templates/page.html"],
        fail_open_config=FailOpenConfig(fail_open_on_package_data=False),
    )
    assert res_disabled.fallback_triggered is False
    assert res_disabled.selected_files == []


def test_subpackage_and_dotted_imports_reach_reexported_leaves(
    tmp_path: Path,
) -> None:
    """Subpackage and dotted-import attribute uses reach their leaves."""
    _write(tmp_path, "pkg/__init__.py", "from .core import prompt\n")
    _write(tmp_path, "pkg/core.py", "def prompt(): return 1\n")
    _write(tmp_path, "pkg/impl.py", "V = 1\n")
    _write(tmp_path, "pkg/sub/__init__.py", "from .leaf import Thing\n")
    _write(tmp_path, "pkg/sub/leaf.py", "class Thing: ...\n")
    _write(
        tmp_path,
        "tests/test_sub.py",
        "from pkg import sub as s\ndef test_thing(): assert s.Thing\n",
    )
    _write(
        tmp_path,
        "tests/test_dotted.py",
        "import pkg.impl\ndef test_prompt(): assert pkg.prompt()\n",
    )
    graph = build_graph(parse_project(tmp_path))

    assert select_from_graph(graph, ["pkg/sub/leaf.py"]).selected_items == [
        "tests/test_sub.py::test_thing"
    ]
    assert select_from_graph(graph, ["pkg/core.py"]).selected_items == [
        "tests/test_dotted.py::test_prompt"
    ]


def test_module_named_in_string_is_a_dependency(tmp_path: Path) -> None:
    """Modules loaded by name from a string registry are dependencies."""
    _write(tmp_path, "app/__init__.py", "")
    _write(tmp_path, "app/ext/__init__.py", "")
    _write(tmp_path, "app/ext/code.py", "def setup(): return 1\n")
    _write(tmp_path, "app/other.py", "V = 1\n")
    _write(
        tmp_path,
        "app/application.py",
        """
import importlib

BUILTIN = ("app.ext.code", "not.a.module", "app.ext.code")

def load():
    return [importlib.import_module(n) for n in BUILTIN]
""",
    )
    _write(
        tmp_path,
        "tests/test_app.py",
        "from app.application import load\ndef test_load(): assert load()\n",
    )
    graph = build_graph(parse_project(tmp_path))

    assert select_from_graph(graph, ["app/ext/code.py"]).selected_items == [
        "tests/test_app.py::test_load"
    ]
    assert select_from_graph(graph, ["app/other.py"]).selected_items == []
    assert graph.unresolved_dynamic_imports[0].kind == "importlib.import_module"
    assert len(graph.unresolved_dynamic_imports) == 1
