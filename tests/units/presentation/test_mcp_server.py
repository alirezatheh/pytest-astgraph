"""Unit tests for MCP JSON-RPC 2.0 protocol handling and stdio loop."""

import io
import json
from pathlib import Path

from pytest_astgraph.presentation.mcp_server import (
    DEFAULT_PROTOCOL_VERSION,
    _jsonrpc_error,
    handle_request,
    run_stdio_server,
)


def _write(root: Path, rel: str, content: str) -> Path:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


def _make_repo(root: Path) -> None:
    _write(root, "src/app/__init__.py", "")
    _write(root, "src/app/core.py", "VAL = 1\n")
    _write(root, "src/app/other.py", "OTHER = 2\n")
    _write(
        root,
        "tests/test_app.py",
        """
from app.core import VAL

def test_core():
    assert VAL == 1

def test_plain():
    assert True
""",
    )


def test_handle_request_protocol_validation_and_notifications() -> None:
    """Protocol errors, notifications, initialize, ping, and tools/list."""
    assert handle_request({"jsonrpc": "2.0"}) is None
    bad_method = handle_request({"jsonrpc": "2.0", "id": 1})
    assert bad_method is not None
    assert bad_method["error"]["code"] == -32600

    assert handle_request({"jsonrpc": "2.0", "method": "ping", "params": []}) is None
    bad_params = handle_request(
        {"jsonrpc": "2.0", "id": 2, "method": "ping", "params": []}
    )
    assert bad_params is not None
    assert bad_params["error"]["code"] == -32602

    init_supported = handle_request(
        {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "initialize",
            "params": {"protocolVersion": "2024-11-05"},
        }
    )
    assert init_supported is not None
    assert init_supported["result"]["protocolVersion"] == "2024-11-05"

    init_fallback = handle_request(
        {
            "jsonrpc": "2.0",
            "id": 4,
            "method": "initialize",
            "params": {"protocolVersion": "1999-01-01"},
        }
    )
    assert init_fallback is not None
    assert init_fallback["result"]["protocolVersion"] == DEFAULT_PROTOCOL_VERSION

    assert (
        handle_request({"jsonrpc": "2.0", "method": "notifications/initialized"})
        is None
    )
    assert handle_request({"jsonrpc": "2.0", "method": "ping"}) is None
    assert handle_request({"jsonrpc": "2.0", "id": 5, "method": "ping"}) == {
        "jsonrpc": "2.0",
        "id": 5,
        "result": {},
    }

    assert handle_request({"jsonrpc": "2.0", "method": "tools/list"}) is None
    tools_resp = handle_request({"jsonrpc": "2.0", "id": 6, "method": "tools/list"})
    assert tools_resp is not None
    assert len(tools_resp["result"]["tools"]) == 2
    for tool in tools_resp["result"]["tools"]:
        assert tool["annotations"] == {
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        }

    assert handle_request({"jsonrpc": "2.0", "method": "tools/call"}) is None
    bad_name = handle_request(
        {"jsonrpc": "2.0", "id": 7, "method": "tools/call", "params": {"name": 123}}
    )
    assert bad_name is not None
    assert bad_name["error"]["code"] == -32602

    bad_args = handle_request(
        {
            "jsonrpc": "2.0",
            "id": 8,
            "method": "tools/call",
            "params": {"name": "select_affected_tests", "arguments": "bad"},
        }
    )
    assert bad_args is not None
    assert bad_args["error"]["code"] == -32602

    unknown_tool = handle_request(
        {
            "jsonrpc": "2.0",
            "id": 9,
            "method": "tools/call",
            "params": {"name": "bogus", "arguments": {}},
        }
    )
    assert unknown_tool is not None
    assert unknown_tool["error"]["code"] == -32602

    assert handle_request({"jsonrpc": "2.0", "method": "unknown/notif"}) is None
    unknown_method = handle_request(
        {"jsonrpc": "2.0", "id": 10, "method": "unknown/method"}
    )
    assert unknown_method is not None
    assert unknown_method["error"]["code"] == -32601

    err_with_data = _jsonrpc_error(11, -32000, "err", data={"detail": "x"})
    assert err_with_data["error"]["data"] == {"detail": "x"}


def test_select_affected_tests_tool_validation_and_execution(
    tmp_path: Path,
) -> None:
    """`select_affected_tests` validates parameters and returns selections."""
    _make_repo(tmp_path)

    def _call(arguments: dict[str, object]) -> dict[str, object]:
        resp = handle_request(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {
                    "name": "select_affected_tests",
                    "arguments": arguments,
                },
            }
        )
        assert resp is not None
        return resp["result"]

    assert _call({"repo_path": str(tmp_path / "missing")})["isError"] is True
    assert _call({"repo_path": str(tmp_path), "diff_ref": 123})["isError"] is True
    assert _call({"repo_path": str(tmp_path), "changed_files": "a.py"})["isError"]
    assert _call({"repo_path": str(tmp_path), "granularity": "bad"})["isError"]
    assert (
        _call(
            {
                "repo_path": str(tmp_path),
                "diff_ref": "HEAD~1",
                "fail_open": False,
            }
        )["isError"]
        is True
    )

    ok_file = _call(
        {
            "repo_path": str(tmp_path),
            "changed_files": ["src/app/core.py"],
            "granularity": "file",
            "explain": True,
            "verbose": True,
        }
    )
    assert ok_file["isError"] is False
    structured = ok_file["structuredContent"]
    assert isinstance(structured, dict)
    assert structured["selected_files"] == ["tests/test_app.py"]
    assert "tests/test_app.py" in structured["explanations"]

    compact = _call(
        {
            "repo_path": str(tmp_path),
            "changed_files": ["src/app/core.py"],
            "granularity": "file",
        }
    )["structuredContent"]
    assert isinstance(compact, dict)
    assert compact["pytest_args"] == ["tests/test_app.py"]
    assert compact["selected_files"] == 1
    assert "skipped_items" not in compact
    assert "explanations" not in compact


def test_explain_test_impact_tool_validation_and_modes(
    tmp_path: Path,
) -> None:
    """`explain_test_impact` validates inputs and handles single/all modes."""
    _make_repo(tmp_path)

    def _call(arguments: dict[str, object]) -> dict[str, object]:
        resp = handle_request(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {
                    "name": "explain_test_impact",
                    "arguments": arguments,
                },
            }
        )
        assert resp is not None
        return resp["result"]

    assert _call({"repo_path": str(tmp_path / "missing")})["isError"] is True
    assert _call({"repo_path": str(tmp_path), "changed_files": "bad"})["isError"]
    assert (
        _call(
            {
                "repo_path": str(tmp_path),
                "changed_files": ["src/app/core.py"],
                "target": 123,
            }
        )["isError"]
        is True
    )
    assert (
        _call(
            {
                "repo_path": str(tmp_path),
                "changed_files": ["src/app/core.py"],
                "granularity": "nope",
            }
        )["isError"]
        is True
    )
    assert (
        _call(
            {
                "repo_path": str(tmp_path),
                "changed_files": ["src/app/core.py"],
                "target": "tests/missing.py",
            }
        )["isError"]
        is True
    )

    impacted = _call(
        {
            "repo_path": str(tmp_path),
            "changed_files": ["src/app/core.py"],
            "target": "tests/test_app.py::test_core",
        }
    )
    assert impacted["isError"] is False
    assert isinstance(impacted["structuredContent"], dict)
    assert impacted["structuredContent"]["impacted"] is True

    not_impacted = _call(
        {
            "repo_path": str(tmp_path),
            "changed_files": ["src/app/other.py"],
            "target": "tests/test_app.py::test_core",
        }
    )
    assert not_impacted["isError"] is False
    assert isinstance(not_impacted["structuredContent"], dict)
    assert not_impacted["structuredContent"]["impacted"] is False

    all_mode = _call(
        {
            "repo_path": str(tmp_path),
            "changed_files": ["src/app/core.py"],
            "granularity": "file",
        }
    )
    assert all_mode["isError"] is False
    assert isinstance(all_mode["structuredContent"], dict)
    assert all_mode["structuredContent"]["selected_files"] == ["tests/test_app.py"]


def test_run_stdio_server_in_memory_streams() -> None:
    """`run_stdio_server` handles blank lines, bad JSON, lists, and pings."""
    incoming = (
        "\n".join(
            [
                "",
                "   ",
                "{broken-json",
                "[1, 2, 3]",
                json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}),
                json.dumps({"jsonrpc": "2.0", "id": 7, "method": "ping"}),
            ]
        )
        + "\n"
    )
    stdin = io.StringIO(incoming)
    stdout = io.StringIO()

    run_stdio_server(stdin=stdin, stdout=stdout)

    lines = [json.loads(line) for line in stdout.getvalue().splitlines()]
    assert len(lines) == 3
    assert lines[0]["error"]["code"] == -32700
    assert lines[1]["error"]["code"] == -32600
    assert lines[2] == {"jsonrpc": "2.0", "id": 7, "result": {}}
