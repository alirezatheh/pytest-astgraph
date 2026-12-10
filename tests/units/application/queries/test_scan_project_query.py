"""Unit tests for `ScanProjectQuery`, request validation, and helpers."""

from pathlib import Path

import pytest

from pytest_astgraph.application.mediator import Mediator, ensure_handlers_registered
from pytest_astgraph.application.queries.scan_project_query import (
    ScanProjectQueryRequest,
    ScanProjectQueryResponse,
    _nested_dict,
    _string_list,
    load_pyproject,
    resolve_changed_paths,
)


def _write(root: Path, rel: str, content: str) -> Path:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


def test_scan_project_query_request_validation() -> None:
    """`ScanProjectQueryRequest` rejects empty or blank `repo_root`."""
    with pytest.raises(ValueError, match="repo_root"):
        ScanProjectQueryRequest(repo_root="   ")


def test_load_pyproject_valid_and_error_edge_cases(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`load_pyproject` parses valid TOML and handles read/decode errors."""
    assert load_pyproject(tmp_path) == {}

    pyproject_file = tmp_path / "pyproject.toml"
    pyproject_file.write_text(
        """
[tool.astgraph]
fail_open = true
extra_sentinel_patterns = ["a/*.sql"]
""",
        encoding="utf-8",
    )
    parsed = load_pyproject(tmp_path)
    assert parsed["tool"]["astgraph"]["fail_open"] is True
    assert parsed["tool"]["astgraph"]["extra_sentinel_patterns"] == ["a/*.sql"]

    pyproject_file.write_text("[invalid toml ===", encoding="utf-8")
    assert load_pyproject(tmp_path) == {}

    pyproject_file.write_bytes(b"\xff\xfe\xfd")
    assert load_pyproject(tmp_path) == {}

    def _raise_os_error(self: Path, encoding: str = "utf-8") -> str:
        raise OSError(f"permission denied ({encoding})")

    # Simulate an OS-level permission error reading pyproject.toml.
    monkeypatch.setattr(Path, "read_text", _raise_os_error)
    assert load_pyproject(tmp_path) == {}


def test_scan_project_query_src_layout_monorepo_and_pyproject_roots(
    tmp_path: Path,
) -> None:
    """`ScanProjectQuery` detects src/, subprojects, and pyproject roots."""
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
        "packages/flat_sub/pyproject.toml",
        '[project]\nname = "flat_sub"\n',
    )
    _write(tmp_path, "packages/flat_sub/mod.py", "X = 1\n")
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

    ensure_handlers_registered()
    response = Mediator.send(ScanProjectQueryRequest(repo_root=tmp_path))
    assert isinstance(response, ScanProjectQueryResponse)
    index = response.index

    assert index.module_to_file["cmod"] == "custom_py/cmod.py"
    assert index.module_to_file["wmod"] == "pkg_where/wmod.py"
    assert index.module_to_file["emod"] == "extra_root/emod.py"
    assert index.module_to_file["billing"] == "src/billing/__init__.py"
    assert index.module_to_file["billing.tax"] == "src/billing/tax.py"
    assert (
        index.module_to_file["payments.card"]
        == "packages/payments/src/payments/card.py"
    )
    assert index.module_to_file["mod"] == "packages/flat_sub/mod.py"
    assert "foo.egg-info/ignored.py" not in index.modules
    assert index.test_files == ("tests/check_tax.py",)
    assert index.parse_time_ms >= 0.0
    assert index.modules["src/billing/tax.py"].primary_module == "billing.tax"


def test_scan_project_query_lists_init_precedence_and_decode_errors(
    tmp_path: Path,
) -> None:
    """`ScanProjectQuery` handles list options, init precedence, and errors."""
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
    _write(tmp_path, "src/__init__.py", "ROOT_INIT = 1\n")
    _write(tmp_path, "dup.py", "X = 1\n")
    _write(tmp_path, "src/dup/__init__.py", "Y = 2\n")
    _write(tmp_path, "src/pkg/__init__.py", "P = 1\n")
    _write(tmp_path, "pkg.py", "FLAT_AFTER_INIT = 1\n")
    _write(tmp_path, "src/shared.py", "S1 = 1\n")
    _write(
        tmp_path,
        "packages/dup_sub/pyproject.toml",
        '[project]\nname = "dup_sub"\n',
    )
    _write(tmp_path, "packages/dup_sub/src/shared.py", "S2 = 2\n")
    _write(tmp_path, "tests/unit_basic.py", "def test_one(): assert True\n")
    _write(tmp_path, "bad-dir/not_ident.py", "Z = 0\n")
    bad_utf8 = tmp_path / "pkg_bad_bytes.py"
    bad_utf8.write_bytes(b"\xff\xfe\x00invalid")

    ensure_handlers_registered()
    response = Mediator.send(ScanProjectQueryRequest(repo_root=tmp_path))
    index = response.index

    assert index.module_to_file["alpha"] == "lib_a/alpha.py"
    assert index.module_to_file["beta"] == "lib_b/beta.py"
    assert index.module_to_file["dup"] == "src/dup/__init__.py"
    assert index.module_to_file["pkg"] == "src/pkg/__init__.py"
    assert index.test_files == ("tests/unit_basic.py",)
    assert index.modules["bad-dir/not_ident.py"].primary_module is None
    assert index.modules["pkg_bad_bytes.py"].parse_error is not None
    assert _nested_dict({"tool": "bad"}, "tool", "astgraph") == {}
    assert _string_list(123) == []


def test_resolve_changed_paths_handles_blank_relative_and_absolute(
    tmp_path: Path,
) -> None:
    """Path resolver drops blank entries and resolves absolute paths."""
    target = tmp_path / "src" / "a.py"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("X = 1\n", encoding="utf-8")

    resolved = resolve_changed_paths(["", "  ", "./src/b.py", str(target)])
    assert resolved == ["./src/b.py", str(target.resolve())]
