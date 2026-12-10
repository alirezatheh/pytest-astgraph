"""Zero-dependency MCP stdio JSON-RPC 2.0 server."""

import json
import sys
from pathlib import Path
from typing import Any, Literal, TextIO

from pytest_astgraph.graph import build_graph
from pytest_astgraph.parser import parse_project
from pytest_astgraph.selector import GitDiffError, select_affected_tests

SERVER_NAME = "pytest-astgraph"
SERVER_VERSION = "0.1.0"
DEFAULT_PROTOCOL_VERSION = "2025-03-26"
SUPPORTED_PROTOCOL_VERSIONS = frozenset({"2024-11-05", "2025-03-26", "2025-06-18"})

TOOLS: list[dict[str, Any]] = [
    {
        "name": "select_affected_tests",
        "description": (
            "Select pytest test files and test items impacted by git diff or "
            "explicit changed files using a stateless unified AST graph of "
            "Python imports, re-exports, and pytest conftest/fixtures."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "repo_path": {
                    "type": "string",
                    "description": (
                        "Absolute or relative path to the Python repository root."
                    ),
                    "default": ".",
                },
                "diff_ref": {
                    "type": ["string", "null"],
                    "description": (
                        "Optional git diff ref or range (e.g. 'origin/main', 'HEAD~1')."
                    ),
                    "default": None,
                },
                "changed_files": {
                    "type": ["array", "null"],
                    "items": {"type": "string"},
                    "description": (
                        "Optional explicit list of repo-relative changed files "
                        "(bypasses git diff)."
                    ),
                    "default": None,
                },
                "include_working_tree": {
                    "type": "boolean",
                    "description": (
                        "Include staged, unstaged, and untracked working tree changes."
                    ),
                    "default": True,
                },
                "explain": {
                    "type": "boolean",
                    "description": (
                        "Include shortest AST dependency paths explaining why "
                        "each test was selected."
                    ),
                    "default": False,
                },
                "granularity": {
                    "type": "string",
                    "enum": ["item", "file"],
                    "description": (
                        "Selection granularity: 'item' (pytest node IDs) or 'file'."
                    ),
                    "default": "item",
                },
                "fail_open": {
                    "type": "boolean",
                    "description": (
                        "Select full test suite when sentinel config or root "
                        "conftest hooks change."
                    ),
                    "default": True,
                },
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "explain_test_impact",
        "description": (
            "Explain why pytest tests are impacted by a set of changed files, "
            "returning shortest dependency paths through source imports, "
            "package re-exports, and conftest/fixture chains."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "repo_path": {
                    "type": "string",
                    "description": (
                        "Absolute or relative path to the Python repository root."
                    ),
                    "default": ".",
                },
                "changed_files": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "List of repo-relative changed file paths.",
                },
                "target": {
                    "type": ["string", "null"],
                    "description": (
                        "Optional specific test file or pytest nodeid to "
                        "explain; omit to explain all impacted tests."
                    ),
                    "default": None,
                },
                "granularity": {
                    "type": "string",
                    "enum": ["item", "file"],
                    "description": "Granularity when explaining all impacted tests.",
                    "default": "item",
                },
            },
            "required": ["changed_files"],
            "additionalProperties": False,
        },
    },
]


def _jsonrpc_result(req_id: Any, result: dict[str, Any]) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": req_id, "result": result}


def _jsonrpc_error(
    req_id: Any,
    code: int,
    message: str,
    data: Any = None,
) -> dict[str, Any]:
    err: dict[str, Any] = {"code": code, "message": message}
    if data is not None:
        err["data"] = data
    return {"jsonrpc": "2.0", "id": req_id, "error": err}


def _tool_success(payload: dict[str, Any]) -> dict[str, Any]:
    return {
        "content": [{"type": "text", "text": json.dumps(payload, indent=2)}],
        "structuredContent": payload,
        "isError": False,
    }


def _tool_error(message: str) -> dict[str, Any]:
    return {
        "content": [{"type": "text", "text": message}],
        "isError": True,
    }


def _call_select_affected_tests(arguments: dict[str, Any]) -> dict[str, Any]:
    repo_path = str(arguments.get("repo_path", "."))
    if not Path(repo_path).is_dir():
        return _tool_error(
            f"Repository path does not exist or is not a directory: {repo_path}"
        )

    diff_ref = arguments.get("diff_ref")
    if diff_ref is not None and not isinstance(diff_ref, str):
        return _tool_error("Invalid parameter: 'diff_ref' must be a string or null.")

    changed_files = arguments.get("changed_files")
    if changed_files is not None and (
        not isinstance(changed_files, list)
        or not all(isinstance(x, str) for x in changed_files)
    ):
        return _tool_error(
            "Invalid parameter: 'changed_files' must be an array of strings."
        )

    include_working_tree = bool(arguments.get("include_working_tree", True))
    explain = bool(arguments.get("explain", False))
    fail_open = bool(arguments.get("fail_open", True))
    granularity_raw = str(arguments.get("granularity", "item"))
    if granularity_raw not in ("item", "file"):
        return _tool_error("Invalid parameter: 'granularity' must be 'item' or 'file'.")
    granularity: Literal["item", "file"] = (
        "file" if granularity_raw == "file" else "item"
    )

    try:
        result = select_affected_tests(
            repo_path,
            diff_ref=diff_ref,
            changed_files=changed_files,
            include_working_tree=include_working_tree,
            granularity=granularity,
            explain=explain,
            fail_open=fail_open,
        )
    except GitDiffError as exc:
        return _tool_error(str(exc))

    return _tool_success(result.to_dict(include_explanations=explain))


def _call_explain_test_impact(arguments: dict[str, Any]) -> dict[str, Any]:
    repo_path = str(arguments.get("repo_path", "."))
    if not Path(repo_path).is_dir():
        return _tool_error(
            f"Repository path does not exist or is not a directory: {repo_path}"
        )

    changed_files = arguments.get("changed_files")
    if not isinstance(changed_files, list) or not all(
        isinstance(x, str) for x in changed_files
    ):
        return _tool_error(
            "Invalid parameter: 'changed_files' must be an array of strings."
        )

    target = arguments.get("target")
    if target is not None and not isinstance(target, str):
        return _tool_error("Invalid parameter: 'target' must be a string or null.")

    granularity_raw = str(arguments.get("granularity", "item"))
    if granularity_raw not in ("item", "file"):
        return _tool_error("Invalid parameter: 'granularity' must be 'item' or 'file'.")
    granularity: Literal["item", "file"] = (
        "file" if granularity_raw == "file" else "item"
    )

    if target is not None:
        index = parse_project(repo_path)
        graph = build_graph(index)
        if target not in graph.node_kinds:
            return _tool_error(f"Target '{target}' was not found in repository graph.")
        norm_changed = [p.strip().lstrip("./") for p in changed_files if p.strip()]
        directly_changed = target in norm_changed
        path = graph.explain(target, norm_changed)
        impacted = directly_changed or bool(path)
        payload: dict[str, Any] = {
            "repo_root": str(index.root),
            "target": target,
            "changed_files": norm_changed,
            "impacted": impacted,
            "summary": (
                graph.format_path(path, target=target)
                if impacted
                else f"{target} is not impacted by the changed files"
            ),
            "path": [edge.to_dict() for edge in path],
        }
        return _tool_success(payload)

    result = select_affected_tests(
        repo_path,
        changed_files=changed_files,
        granularity=granularity,
        explain=True,
        fail_open=True,
    )
    return _tool_success(result.to_dict(include_explanations=True))


def handle_request(message: dict[str, Any]) -> dict[str, Any] | None:
    """Process a single JSON-RPC 2.0 request or notification mapping.

    Args:
        message: Decoded JSON-RPC 2.0 payload dictionary.

    Returns:
        A JSON-RPC 2.0 response mapping, or `None` for notifications.
    """
    method = message.get("method")
    req_id = message.get("id")
    is_notification = "id" not in message

    if not isinstance(method, str):
        if is_notification:
            return None
        return _jsonrpc_error(
            req_id, -32600, "Invalid Request: missing string 'method'"
        )

    params = message.get("params")
    if params is None:
        params = {}
    if not isinstance(params, dict):
        if is_notification:
            return None
        return _jsonrpc_error(req_id, -32602, "Invalid params: expected JSON object")

    if method == "initialize":
        requested_ver = params.get("protocolVersion")
        protocol_version = (
            requested_ver
            if isinstance(requested_ver, str)
            and requested_ver in SUPPORTED_PROTOCOL_VERSIONS
            else DEFAULT_PROTOCOL_VERSION
        )
        return _jsonrpc_result(
            req_id,
            {
                "protocolVersion": protocol_version,
                "capabilities": {"tools": {}},
                "serverInfo": {
                    "name": SERVER_NAME,
                    "version": SERVER_VERSION,
                },
            },
        )

    if method == "notifications/initialized":
        return None

    if method == "ping":
        return None if is_notification else _jsonrpc_result(req_id, {})

    if method == "tools/list":
        return None if is_notification else _jsonrpc_result(req_id, {"tools": TOOLS})

    if method == "tools/call":
        if is_notification:
            return None
        tool_name = params.get("name")
        arguments = params.get("arguments", {})
        if not isinstance(tool_name, str):
            return _jsonrpc_error(
                req_id, -32602, "Invalid params: 'name' must be a string"
            )
        if not isinstance(arguments, dict):
            return _jsonrpc_error(
                req_id, -32602, "Invalid params: 'arguments' must be an object"
            )

        if tool_name == "select_affected_tests":
            return _jsonrpc_result(req_id, _call_select_affected_tests(arguments))
        if tool_name == "explain_test_impact":
            return _jsonrpc_result(req_id, _call_explain_test_impact(arguments))
        return _jsonrpc_error(req_id, -32602, f"Unknown tool: {tool_name}")

    if is_notification:
        return None
    return _jsonrpc_error(req_id, -32601, f"Method not found: {method}")


def run_stdio_server(
    stdin: TextIO | None = None,
    stdout: TextIO | None = None,
) -> None:
    """Run the newline-delimited JSON-RPC 2.0 MCP server loop over stdio.

    Args:
        stdin: Optional input text stream; defaults to `sys.stdin`.
        stdout: Optional output text stream; defaults to `sys.stdout`.
    """
    in_stream = stdin if stdin is not None else sys.stdin
    out_stream = stdout if stdout is not None else sys.stdout

    for raw_line in in_stream:
        line = raw_line.strip()
        if not line:
            continue
        try:
            payload = json.loads(line)
        except json.JSONDecodeError as exc:
            response: dict[str, Any] | None = _jsonrpc_error(
                None, -32700, f"Parse error: {exc}"
            )
        else:
            if not isinstance(payload, dict):
                response = _jsonrpc_error(
                    None, -32600, "Invalid Request: expected JSON object"
                )
            else:
                response = handle_request(payload)

        if response is not None:
            out_stream.write(json.dumps(response, separators=(",", ":")) + "\n")
            out_stream.flush()
