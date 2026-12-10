"""Tests for the `astgraph` CLI subcommands (select, explain, graph, stats)."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from pytest_astgraph.cli import main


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


def test_cli_select_json_and_paths_only(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _make_repo(tmp_path)

    rc = main(
        [
            "select",
            "--repo",
            str(tmp_path),
            "--changed",
            "src/calc/ops.py",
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
            "--paths-only",
        ]
    )
    assert rc_paths == 0
    assert capsys.readouterr().out.strip() == "tests/test_calc.py::test_mul"


def test_cli_explain_graph_and_stats(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _make_repo(tmp_path)

    # Explain with --changed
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

    # Explain without --changed lists upstream dependencies
    rc_up = main(
        [
            "explain",
            "tests/test_calc.py::test_mul",
            "--repo",
            str(tmp_path),
            "--json",
        ]
    )
    assert rc_up == 0
    up = json.loads(capsys.readouterr().out)
    assert "src/calc/ops.py" in up["upstream"]

    # Unknown target returns exit code 1
    rc_err = main(["explain", "tests/does_not_exist.py", "--repo", str(tmp_path)])
    assert rc_err == 1
    assert "not found" in capsys.readouterr().err

    # Graph DOT and stats JSON
    rc_dot = main(["graph", "--repo", str(tmp_path), "--format", "dot"])
    assert rc_dot == 0
    assert "digraph astgraph" in capsys.readouterr().out

    rc_stats = main(["stats", "--repo", str(tmp_path), "--json"])
    assert rc_stats == 0
    st = json.loads(capsys.readouterr().out)
    assert st["total_files"] == 5
    assert st["nodes"]["test_item"] == 2
    assert st["nodes"]["fixture"] == 1


def test_cli_git_diff_integration(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _make_repo(tmp_path)
    subprocess.run(["git", "init", "-b", "main"], cwd=tmp_path, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "a@example.com"], cwd=tmp_path, check=True)
    subprocess.run(["git", "config", "user.name", "A"], cwd=tmp_path, check=True)
    subprocess.run(["git", "add", "-A"], cwd=tmp_path, check=True)
    subprocess.run(["git", "commit", "-m", "base"], cwd=tmp_path, check=True, capture_output=True)

    _write(tmp_path, "src/calc/fmt.py", "def fmt(x): return f'{x}'\n")
    subprocess.run(["git", "add", "-A"], cwd=tmp_path, check=True)
    subprocess.run(["git", "commit", "-m", "fmt"], cwd=tmp_path, check=True, capture_output=True)

    rc = main(["select", "--repo", str(tmp_path), "--diff", "HEAD~1", "--json"])
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["selected_items"] == ["tests/test_calc.py::test_fmt"]
