"""Unit tests for DependencyGraph: imports, re-exports, conftest scoping, fixture chains, explanations."""

from __future__ import annotations

from pathlib import Path

from pytest_astgraph.graph import EdgeKind, NodeKind, build_graph
from pytest_astgraph.parser import parse_project


def _write(root: Path, rel: str, content: str) -> Path:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


def _impacted_items(root: Path, changed: list[str], *, include_type_checking: bool = False) -> set[str]:
    graph = build_graph(parse_project(root), include_type_checking=include_type_checking)
    visited, _ = graph.impacted_from(changed)
    return {n for n in visited if graph.node_kinds.get(n) == NodeKind.TEST_ITEM}


def test_init_reexports_precision_and_init_edit_safety(tmp_path: Path) -> None:
    _write(
        tmp_path,
        "src/billing/__init__.py",
        """
from .tax import compute_tax
from .shipping import calc_shipping
__all__ = ["compute_tax", "calc_shipping"]
""",
    )
    _write(tmp_path, "src/billing/tax.py", "def compute_tax(x):\n    return x * 0.1\n")
    _write(tmp_path, "src/billing/shipping.py", "def calc_shipping(w):\n    return w * 2\n")
    _write(
        tmp_path,
        "tests/test_tax.py",
        """
from billing import compute_tax

def test_tax():
    assert compute_tax(10) == 1
""",
    )
    _write(
        tmp_path,
        "tests/test_shipping.py",
        """
import billing

def test_shipping():
    assert billing.calc_shipping(5) == 10
""",
    )
    _write(
        tmp_path,
        "tests/test_wildcard.py",
        """
from billing import *

def test_both():
    assert compute_tax(10) == 1
""",
    )

    # Editing tax.py selects test_tax and wildcard test, NOT test_shipping
    assert _impacted_items(tmp_path, ["src/billing/tax.py"]) == {
        "tests/test_tax.py::test_tax",
        "tests/test_wildcard.py::test_both",
    }

    # Editing shipping.py selects test_shipping (via attribute access billing.calc_shipping) and wildcard
    assert _impacted_items(tmp_path, ["src/billing/shipping.py"]) == {
        "tests/test_shipping.py::test_shipping",
        "tests/test_wildcard.py::test_both",
    }

    # Editing __init__.py itself selects ALL three!
    assert _impacted_items(tmp_path, ["src/billing/__init__.py"]) == {
        "tests/test_tax.py::test_tax",
        "tests/test_shipping.py::test_shipping",
        "tests/test_wildcard.py::test_both",
    }


def test_relative_imports_and_chained_reexports(tmp_path: Path) -> None:
    _write(tmp_path, "src/app/__init__.py", "from .core import Engine\n")
    _write(tmp_path, "src/app/core/__init__.py", "from .engine import Engine\n")
    _write(tmp_path, "src/app/core/engine.py", "from ..utils import fmt\nclass Engine:\n    pass\n")
    _write(tmp_path, "src/app/utils.py", "def fmt(s): return s\n")
    _write(tmp_path, "src/app/unrelated.py", "X = 1\n")
    _write(
        tmp_path,
        "tests/test_engine.py",
        "from app import Engine\ndef test_engine(): assert Engine\n",
    )
    _write(
        tmp_path,
        "tests/test_other.py",
        "from app.unrelated import X\ndef test_other(): assert X == 1\n",
    )

    assert _impacted_items(tmp_path, ["src/app/utils.py"]) == {"tests/test_engine.py::test_engine"}


def test_conftest_fixture_chains_scoping_override_and_explain(tmp_path: Path) -> None:
    _write(tmp_path, "src/billing/__init__.py", "")
    _write(tmp_path, "src/billing/tax.py", "def calc_tax(): return 0.1\n")
    _write(tmp_path, "src/billing/checkout.py", "from billing.tax import calc_tax\nclass Cart:\n    rate = calc_tax\n")
    _write(tmp_path, "src/billing/promo.py", "class Promo:\n    pass\n")
    _write(
        tmp_path,
        "tests/conftest.py",
        """
import pytest
from billing.checkout import Cart
from billing.promo import Promo

@pytest.fixture
def base_cart():
    return Cart()

@pytest.fixture
def cart_service(base_cart):
    return base_cart

@pytest.fixture
def promo_service():
    return Promo()
""",
    )
    _write(
        tmp_path,
        "tests/test_orders.py",
        """
def test_checkout(cart_service):
    assert cart_service is not None

def test_promo(promo_service):
    assert promo_service is not None
""",
    )

    graph = build_graph(parse_project(tmp_path))
    visited, _ = graph.impacted_from(["src/billing/tax.py"])
    selected_items = {n for n in visited if graph.node_kinds.get(n) == NodeKind.TEST_ITEM}

    assert selected_items == {"tests/test_orders.py::test_checkout"}

    path = graph.explain("tests/test_orders.py::test_checkout", ["src/billing/tax.py"])
    assert len(path) >= 4
    assert path[0].source == "src/billing/tax.py"
    assert path[-1].target == "tests/test_orders.py::test_checkout"
    assert path[-1].kind == EdgeKind.TEST_FIXTURE

    formatted = graph.format_path(path, target="tests/test_orders.py::test_checkout")
    assert "src/billing/tax.py" in formatted
    assert "src/billing/checkout.py" in formatted
    assert "fixture: cart_service in tests/conftest.py" in formatted
    assert "tests/test_orders.py::test_checkout" in formatted


def test_conftest_directory_isolation_autouse_and_shadowing(tmp_path: Path) -> None:
    _write(tmp_path, "src/svc/auth.py", "def token(): return 't'\n")
    _write(tmp_path, "src/svc/db.py", "def connect(): return 'db'\n")
    _write(tmp_path, "src/svc/override.py", "def wrap(x): return x\n")

    # Root conftest provides `client` using db
    _write(
        tmp_path,
        "tests/conftest.py",
        """
import pytest
from svc.db import connect

@pytest.fixture
def client():
    return connect()
""",
    )

    # Unit conftest adds scoped autouse fixture using auth AND overrides client(client) using override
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

    _write(tmp_path, "tests/unit/test_u.py", "def test_u_plain(): assert True\ndef test_u_client(client): assert client\n")
    _write(tmp_path, "tests/integration/test_i.py", "def test_i_plain(): assert True\ndef test_i_client(client): assert client\n")

    # Changing svc/auth.py hits unit_auth autouse -> ONLY tests under tests/unit/!
    assert _impacted_items(tmp_path, ["src/svc/auth.py"]) == {
        "tests/unit/test_u.py::test_u_plain",
        "tests/unit/test_u.py::test_u_client",
    }

    # Changing svc/override.py hits overridden unit client -> ONLY test_u_client!
    assert _impacted_items(tmp_path, ["src/svc/override.py"]) == {
        "tests/unit/test_u.py::test_u_client",
    }

    # Changing svc/db.py hits root client -> BOTH test_i_client AND test_u_client (via super override client(client)!)
    assert _impacted_items(tmp_path, ["src/svc/db.py"]) == {
        "tests/unit/test_u.py::test_u_client",
        "tests/integration/test_i.py::test_i_client",
    }


def test_usefixtures_and_pytest_plugins_and_patch_targets(tmp_path: Path) -> None:
    _write(tmp_path, "src/lib/cache.py", "def clear(): pass\n")
    _write(tmp_path, "src/lib/mailer.py", "def send(): pass\n")
    _write(
        tmp_path,
        "tests/fixtures_plugin.py",
        """
import pytest
from lib.cache import clear

@pytest.fixture
def fresh_cache():
    clear()
""",
    )
    _write(tmp_path, "tests/conftest.py", 'pytest_plugins = ["tests.fixtures_plugin"]\n')
    _write(
        tmp_path,
        "tests/test_features.py",
        """
import pytest
from unittest import mock

@pytest.mark.usefixtures("fresh_cache")
def test_uses_plugin_fixture():
    assert True

def test_mocks_mailer():
    with mock.patch("lib.mailer.send"):
        assert True

def test_unrelated():
    assert 1 + 1 == 2
""",
    )

    assert _impacted_items(tmp_path, ["src/lib/cache.py"]) == {
        "tests/test_features.py::test_uses_plugin_fixture",
    }
    assert _impacted_items(tmp_path, ["src/lib/mailer.py"]) == {
        "tests/test_features.py::test_mocks_mailer",
    }


def test_type_checking_flag_and_graph_exports(tmp_path: Path) -> None:
    _write(tmp_path, "src/pkg/types_mod.py", "class Payload: pass\n")
    _write(
        tmp_path,
        "src/pkg/worker.py",
        """
from __future__ import annotations
from typing import TYPE_CHECKING
if TYPE_CHECKING:
    from pkg.types_mod import Payload

def run(p: Payload | None = None) -> bool:
    return True
""",
    )
    _write(tmp_path, "tests/test_worker.py", "from pkg.worker import run\ndef test_run(): assert run()\n")

    assert _impacted_items(tmp_path, ["src/pkg/types_mod.py"], include_type_checking=False) == set()
    assert _impacted_items(tmp_path, ["src/pkg/types_mod.py"], include_type_checking=True) == {
        "tests/test_worker.py::test_run",
    }

    graph = build_graph(parse_project(tmp_path))
    dot = graph.to_dot()
    assert "digraph astgraph" in dot
    assert "tests/test_worker.py::test_run" in dot

    as_dict = graph.to_dict()
    assert "stats" in as_dict
    assert "nodes" in as_dict
    assert "edges" in as_dict

    upstream = graph.upstream_dependencies("tests/test_worker.py::test_run")
    assert "src/pkg/worker.py" in upstream
