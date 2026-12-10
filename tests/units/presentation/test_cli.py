"""Unit tests for the Typer `astgraph` CLI presentation adapter."""

import json
from pathlib import Path

import pytest

import pytest_astgraph.presentation.cli as cli_module
from pytest_astgraph.presentation.cli import main


def _write(root: Path, rel: str, content: str) -> Path:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


def _make_repo(root: Path) -> None:
    _write(root, "src/calc/__init__.py", "from .ops import mul\n")
    _write(root, "src/calc/ops.py", "def mul(a, b): return a * b\n")
    _write(root, "src/calc/fmt.py", "def fmt(x): return str(x)\n")
    _write(
        root,
        "tests/conftest.py",
        """
import pytest
from calc import mul

@pytest.fixture
def multiplier():
    return mul
""",
    )
    _write(
        root,
        "tests/test_calc.py",
        """
from calc.fmt import fmt

def test_mul(multiplier):
    assert multiplier(2, 3) == 6

def test_fmt():
    assert fmt(5) == "5"
""",
    )


def test_cli_select_json_paths_and_human_outputs(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """`select` emits JSON, paths, explanations, warnings, and fail-open."""
    _make_repo(tmp_path)
    _write(
        tmp_path,
        "src/calc/dyn.py",
        "import importlib\ndef load(n): return importlib.import_module(n)\n",
    )

    rc = main(
        [
            "select",
            "--repo",
            str(tmp_path),
            "--changed",
            "src/calc/ops.py, ",
            "--explain",
            "--json",
        ]
    )
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["selected_items"] == ["tests/test_calc.py::test_mul"]
    assert payload["skipped_items"] == ["tests/test_calc.py::test_fmt"]
    assert payload["fallback_triggered"] is False
    assert "tests/test_calc.py::test_mul" in payload["explanations"]

    rc_paths = main(
        [
            "select",
            "--repo",
            str(tmp_path),
            "--changed",
            "src/calc/ops.py",
            "--granularity",
            "file",
            "--paths-only",
        ]
    )
    assert rc_paths == 0
    assert capsys.readouterr().out.strip() == "tests/test_calc.py"

    rc_text = main(
        [
            "select",
            "--repo",
            str(tmp_path),
            "--changed",
            "src/calc/ops.py",
            "--explain",
        ]
    )
    assert rc_text == 0
    out_text = capsys.readouterr().out
    assert "Selected 1/2 test items" in out_text
    assert "Changed files (1): src/calc/ops.py" in out_text
    assert "fixture: multiplier in tests/conftest.py" in out_text
    assert "Warnings (1):" in out_text

    # Select human output with zero warnings covers the clean-run path.
    clean_select_root = tmp_path / "clean_select"
    _make_repo(clean_select_root)
    assert (
        main(
            [
                "select",
                "--repo",
                str(clean_select_root),
                "--changed",
                "src/calc/ops.py",
            ]
        )
        == 0
    )
    assert "Warnings" not in capsys.readouterr().out

    rc_plain = main(
        [
            "select",
            "--repo",
            str(tmp_path),
            "--changed",
            "src/calc/ops.py",
        ]
    )
    assert rc_plain == 0
    assert "  - tests/test_calc.py::test_mul" in capsys.readouterr().out

    rc_none = main(
        [
            "select",
            "--repo",
            str(tmp_path),
            "--changed",
            " ",
        ]
    )
    assert rc_none == 0
    assert "Changed files: (none)" in capsys.readouterr().out

    rc_fo = main(
        [
            "select",
            "--repo",
            str(tmp_path),
            "--changed",
            "pyproject.toml",
        ]
    )
    assert rc_fo == 0
    assert "FAIL-OPEN:" in capsys.readouterr().out

    rc_strict = main(
        [
            "select",
            "--repo",
            str(tmp_path),
            "--changed",
            "src/calc/ops.py",
            "--strict-dynamic",
        ]
    )
    assert rc_strict == 0
    assert "FAIL-OPEN:" in capsys.readouterr().out

    rc_err = main(
        [
            "select",
            "--repo",
            str(tmp_path),
            "--diff",
            "HEAD~1",
            "--no-fail-open",
        ]
    )
    assert rc_err == 2
    assert "error:" in capsys.readouterr().err


def test_cli_explain_modes_and_errors(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """`explain` supports changed, upstream, JSON, text, and error exits."""
    _make_repo(tmp_path)

    rc = main(
        [
            "explain",
            "tests/test_calc.py::test_mul",
            "--repo",
            str(tmp_path),
            "--changed",
            "src/calc/ops.py",
            "--json",
        ]
    )
    assert rc == 0
    exp = json.loads(capsys.readouterr().out)
    assert exp["impacted"] is True
    assert "fixture: multiplier in tests/conftest.py" in exp["summary"]

    rc_text = main(
        [
            "explain",
            "tests/test_calc.py::test_mul",
            "--repo",
            str(tmp_path),
            "--changed",
            "src/calc/fmt.py",
        ]
    )
    assert rc_text == 0
    assert "is not impacted" in capsys.readouterr().out

    rc_impacted_text = main(
        [
            "explain",
            "tests/test_calc.py::test_mul",
            "--repo",
            str(tmp_path),
            "--changed",
            "src/calc/ops.py",
        ]
    )
    assert rc_impacted_text == 0
    assert "fixture: multiplier in tests/conftest.py" in capsys.readouterr().out

    rc_up_json = main(
        [
            "explain",
            "tests/test_calc.py::test_mul",
            "--repo",
            str(tmp_path),
            "--json",
        ]
    )
    assert rc_up_json == 0
    up = json.loads(capsys.readouterr().out)
    assert "src/calc/ops.py" in up["upstream"]

    rc_up_text = main(
        [
            "explain",
            "tests/test_calc.py::test_mul",
            "--repo",
            str(tmp_path),
        ]
    )
    assert rc_up_text == 0
    assert "Upstream dependencies for tests/test_calc.py::test_mul" in (
        capsys.readouterr().out
    )

    rc_unknown = main(["explain", "tests/does_not_exist.py", "--repo", str(tmp_path)])
    assert rc_unknown == 1
    assert "not found" in capsys.readouterr().err

    rc_git_err = main(
        [
            "explain",
            "tests/test_calc.py::test_mul",
            "--repo",
            str(tmp_path),
            "--diff",
            "HEAD~1",
        ]
    )
    assert rc_git_err == 2
    assert "error:" in capsys.readouterr().err


def test_cli_graph_and_stats_formats(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """`graph` and `stats` render summary, JSON, DOT, and diagnostics."""
    _make_repo(tmp_path)
    _write(
        tmp_path,
        "src/calc/dyn.py",
        "import importlib\ndef load(n): return importlib.import_module(n)\n",
    )
    _write(tmp_path, "src/calc/broken.py", "def broken(:\n    pass\n")

    assert main(["graph", "--repo", str(tmp_path), "--format", "summary"]) == 0
    assert "Repository:" in capsys.readouterr().out

    assert main(["graph", "--repo", str(tmp_path), "--json"]) == 0
    gdata = json.loads(capsys.readouterr().out)
    assert "nodes" in gdata

    out_dot = tmp_path / "out" / "graph.dot"
    assert (
        main(
            [
                "graph",
                "--repo",
                str(tmp_path),
                "--format",
                "dot",
                "--output",
                str(out_dot),
            ]
        )
        == 0
    )
    assert "digraph astgraph" in capsys.readouterr().out
    assert "digraph astgraph" in out_dot.read_text(encoding="utf-8")

    assert main(["stats", "--repo", str(tmp_path), "--json"]) == 0
    st = json.loads(capsys.readouterr().out)
    assert st["total_files"] == 7
    assert st["nodes"]["test_item"] == 2
    assert st["nodes"]["fixture"] == 1

    # Clean stats output without dynamic imports or parse errors.
    clean_root = tmp_path / "clean"
    _make_repo(clean_root)
    assert main(["stats", "--repo", str(clean_root)]) == 0
    clean_out = capsys.readouterr().out
    assert "Unresolved dynamic imports" not in clean_out
    assert "Parse errors" not in clean_out

    assert main(["stats", "--repo", str(tmp_path)]) == 0
    st_out = capsys.readouterr().out
    assert "Files parsed:" in st_out
    assert "Unresolved dynamic imports: 1" in st_out
    assert "Parse errors: 1" in st_out


def test_cli_mcp_command_and_main_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`mcp` delegates to stdio server and `main()` handles non-exit return."""
    called: list[bool] = []

    # Avoid blocking on real process stdin during a unit test.
    monkeypatch.setattr(
        cli_module,
        "run_stdio_server",
        lambda: called.append(True),
    )

    assert main(["mcp"]) == 0
    assert called == [True]

    # Cover main() fallback when Typer returns normally without SystemExit.
    monkeypatch.setattr(cli_module, "app", lambda **_kwargs: None)
    assert main(["stats"]) == 0
