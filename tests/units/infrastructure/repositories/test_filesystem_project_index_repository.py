"""Unit tests for `FilesystemProjectIndexRepository` and source root detection."""

from pathlib import Path

from pytest_astgraph.infrastructure.repositories.filesystem_project_index_repository import (  # noqa: E501
    FilesystemProjectIndexRepository,
    _nested_dict,
    _string_list,
)
from pytest_astgraph.infrastructure.services.ast_source_parser import AstSourceParser


def _write(root: Path, rel: str, content: str) -> Path:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


def test_src_layout_monorepo_and_pyproject_source_roots(
    tmp_path: Path,
) -> None:
    """Repository detects src/, nested subprojects, and pyproject roots."""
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

    repo = FilesystemProjectIndexRepository(source_parser=AstSourceParser())
    index = repo.load_index(tmp_path)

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


def test_pyproject_list_pythonpath_where_and_init_precedence(
    tmp_path: Path,
) -> None:
    """List forms of pythonpath/where and `__init__.py` precedence work."""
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
    _write(tmp_path, "dup.py", "X = 1\n")
    _write(tmp_path, "src/dup/__init__.py", "Y = 2\n")
    _write(tmp_path, "tests/unit_basic.py", "def test_one(): assert True\n")
    _write(tmp_path, "bad-dir/not_ident.py", "Z = 0\n")

    repo = FilesystemProjectIndexRepository(source_parser=AstSourceParser())
    index = repo.load_index(tmp_path)

    assert index.module_to_file["alpha"] == "lib_a/alpha.py"
    assert index.module_to_file["beta"] == "lib_b/beta.py"
    assert index.module_to_file["dup"] == "src/dup/__init__.py"
    assert index.test_files == ("tests/unit_basic.py",)
    assert index.modules["bad-dir/not_ident.py"].primary_module is None
    assert _nested_dict({"tool": "bad"}, "tool", "astgraph") == {}
    assert _string_list(123) == []
