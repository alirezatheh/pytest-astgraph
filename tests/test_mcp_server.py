"""Unit and real subprocess stdio JSON-RPC 2.0 tests for the built-in MCP server."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

from pytest_astgraph.mcp_server import handle_request


def _write(root: Path, rel: str, content: str) -> Path:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


def _setup_git_repo(root: Path) -> None:
    _write(root, "src/billing/__init__.py", "from .tax import calc_tax\n")
    _write(root, "src/billing/tax.py", "def calc_tax(x): return x * 0.1\n")
    _write(root, "src/billing/invoice.py", "def render(): return 'ok'\n")
    _write(
        root,
        "tests/conftest.py",
        """
import pytest
from billing import calc_tax

@pytest.fixture
def tax_service():
    return calc_tax
""",
    )
    _write(
        root,
        "tests/test_billing.py",
        """
from billing.invoice import render

def test_tax(tax_service):
    assert tax_service(10) == 1.0

def test_invoice():
    assert render() == "ok"
""",
    )
    subprocess.run(["git", "init", "-b", "main"], cwd=root, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "dev@example.com"], cwd=root, check=True)
    subprocess.run(["git", "config", "user.name", "Dev"], cwd=root, check=True)
    subprocess.run(["git", "add", "-A"], cwd=root, check=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=root, check=True, capture_output=True)

    # Modify tax.py in working tree
    _write(root, "src/billing/tax.py", "def calc_tax(x): return x * 0.2\n")


def test_mcp_protocol_unit_edge_cases() -> None:
    # Notification returns None
    assert handle_request({"jsonrpc": "2.0", "method": "notifications/initialized"}) is None

    # Ping succeeds
    ping = handle_request({"jsonrpc": "2.0", "id": 1, "method": "ping"})
    assert ping == {"jsonrpc": "2.0", "id": 1, "result": {}}

    # Unknown method returns -32601
    unknown = handle_request({"jsonrpc": "2.0", "id": 2, "method": "nope/unknown"})
    assert unknown is not None
    assert unknown["error"]["code"] == -32601

    # Unknown tool returns -32602
    bad_tool = handle_request(
        {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "bogus", "arguments": {}}}
    )
    assert bad_tool is not None
    assert bad_tool["error"]["code"] == -32602


def test_mcp_server_real_subprocess_stdio_roundtrip(tmp_path: Path) -> None:
    _setup_git_repo(tmp_path)

    proc = subprocess.Popen(
        [sys.executable, "-m", "pytest_astgraph", "mcp"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    assert proc.stdin is not None
    assert proc.stdout is not None

    def send_and_recv(msg: dict[str, Any]) -> dict[str, Any]:
        assert proc.stdin is not None
        assert proc.stdout is not None
        proc.stdin.write(json.dumps(msg) + "\n")
        proc.stdin.flush()
        line = proc.stdout.readline()
        assert line, "MCP server closed stdout unexpectedly"
        parsed = json.loads(line)
        assert isinstance(parsed, dict)
        return parsed

    try:
        # 1. initialize
        init_resp = send_and_recv(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2025-03-26",
                    "capabilities": {},
                    "clientInfo": {"name": "test-client", "version": "1.0"},
                },
            }
        )
        assert init_resp["id"] == 1
        assert init_resp["result"]["protocolVersion"] == "2025-03-26"
        assert init_resp["result"]["serverInfo"]["name"] == "pytest-astgraph"
        assert "tools" in init_resp["result"]["capabilities"]

        # 2. notifications/initialized (must produce NO response before next request)
        proc.stdin.write(json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}) + "\n")
        proc.stdin.flush()

        # 3. tools/list
        list_resp = send_and_recv({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
        assert list_resp["id"] == 2
        tools = {t["name"]: t for t in list_resp["result"]["tools"]}
        assert set(tools) == {"select_affected_tests", "explain_test_impact"}
        assert "repo_path" in tools["select_affected_tests"]["inputSchema"]["properties"]
        assert "diff_ref" in tools["select_affected_tests"]["inputSchema"]["properties"]
        assert "include_working_tree" in tools["select_affected_tests"]["inputSchema"]["properties"]
        assert "explain" in tools["select_affected_tests"]["inputSchema"]["properties"]
        assert "changed_files" in tools["explain_test_impact"]["inputSchema"]["required"]

        # 4. tools/call -> select_affected_tests (using working tree diff)
        sel_resp = send_and_recv(
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {
                    "name": "select_affected_tests",
                    "arguments": {
                        "repo_path": str(tmp_path),
                        "diff_ref": "HEAD",
                        "include_working_tree": True,
                        "explain": True,
                    },
                },
            }
        )
        assert sel_resp["id"] == 3
        sel_res = sel_resp["result"]
        assert sel_res["isError"] is False
        sel_data = json.loads(sel_res["content"][0]["text"])
        assert sel_data["selected_items"] == ["tests/test_billing.py::test_tax"]
        assert sel_data["skipped_items"] == ["tests/test_billing.py::test_invoice"]
        assert "tests/test_billing.py::test_tax" in sel_data["explanations"]
        assert (
            "fixture: tax_service in tests/conftest.py"
            in sel_data["explanations"]["tests/test_billing.py::test_tax"]["summary"]
        )

        # 5. tools/call -> explain_test_impact (specific target)
        exp_resp = send_and_recv(
            {
                "jsonrpc": "2.0",
                "id": 4,
                "method": "tools/call",
                "params": {
                    "name": "explain_test_impact",
                    "arguments": {
                        "repo_path": str(tmp_path),
                        "changed_files": ["src/billing/tax.py"],
                        "target": "tests/test_billing.py::test_tax",
                    },
                },
            }
        )
        assert exp_resp["id"] == 4
        exp_data = json.loads(exp_resp["result"]["content"][0]["text"])
        assert exp_data["impacted"] is True
        assert len(exp_data["path"]) >= 2

        # 6. Malformed JSON returns -32700 and keeps server alive
        proc.stdin.write("{not-valid-json\n")
        proc.stdin.flush()
        err_line = proc.stdout.readline()
        err_resp = json.loads(err_line)
        assert err_resp["error"]["code"] == -32700

        # Server still responds to ping after malformed JSON
        ping_resp = send_and_recv({"jsonrpc": "2.0", "id": 5, "method": "ping"})
        assert ping_resp == {"jsonrpc": "2.0", "id": 5, "result": {}}

    finally:
        proc.stdin.close()
        stderr_out = proc.stderr.read() if proc.stderr else ""
        proc.wait(timeout=10)
        assert proc.returncode == 0, f"MCP server exited with {proc.returncode}: {stderr_out}"
        assert stderr_out == ""
