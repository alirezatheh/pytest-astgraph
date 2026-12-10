"""Integration tests for the `astgraph` CLI against real git repositories."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

from pytest_astgraph.presentation.cli import main


def _write(root: Path, rel: str, content: str) -> Path:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


def _init_calc_repo(root: Path) -> None:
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
    subprocess.run(
        ["git", "init", "-b", "main"],
        cwd=root,
        check=True,
        capture_output=True,
    )
    subprocess.run(
        ["git", "config", "user.email", "a@example.com"],
        cwd=root,
        check=True,
    )
    subprocess.run(["git", "config", "user.name", "A"], cwd=root, check=True)
    subprocess.run(["git", "add", "-A"], cwd=root, check=True)
    subprocess.run(
        ["git", "commit", "-m", "base"],
        cwd=root,
        check=True,
        capture_output=True,
    )


def test_cli_select_and_explain_with_real_git_diff(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """`select --diff` and `explain --diff` read real git commit history."""
    _init_calc_repo(tmp_path)
    _write(tmp_path, "src/calc/fmt.py", "def fmt(x): return f'{x}'\n")
    subprocess.run(["git", "add", "-A"], cwd=tmp_path, check=True)
    subprocess.run(
        ["git", "commit", "-m", "fmt"],
        cwd=tmp_path,
        check=True,
        capture_output=True,
    )

    rc = main(["select", "--repo", str(tmp_path), "--diff", "HEAD~1", "--json"])
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["selected_items"] == ["tests/test_calc.py::test_fmt"]

    rc_exp = main(
        [
            "explain",
            "tests/test_calc.py::test_fmt",
            "--repo",
            str(tmp_path),
            "--diff",
            "HEAD~1",
            "--json",
        ]
    )
    assert rc_exp == 0
    exp = json.loads(capsys.readouterr().out)
    assert exp["impacted"] is True


def test_python_module_cli_subprocess(tmp_path: Path) -> None:
    """`python -m pytest_astgraph stats --json` executes as a subprocess."""
    _init_calc_repo(tmp_path)

    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest_astgraph",
            "stats",
            "--repo",
            str(tmp_path),
            "--json",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    data = json.loads(proc.stdout)
    assert data["total_files"] == 5
    assert proc.stderr == ""
