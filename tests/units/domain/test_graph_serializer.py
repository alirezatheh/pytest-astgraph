"""Unit tests for pure domain graph serializers (`domain.graph_serializer`)."""

import json
from pathlib import Path

from pytest_astgraph.domain.ast_parser import parse_python_source
from pytest_astgraph.domain.dependency_graph_domain_service import build_graph
from pytest_astgraph.domain.graph_serializer import (
    serialize_graph_dot,
    serialize_graph_json,
)
from pytest_astgraph.domain.module import ProjectIndex


def test_serialize_graph_json_and_dot() -> None:
    """Domain serializers emit valid JSON and Graphviz DOT without I/O."""
    core_mod = parse_python_source(
        "VAL = 1\n",
        rel_path="src/demo/core.py",
        module_names=("demo.core",),
    )
    test_mod = parse_python_source(
        "from demo.core import VAL\ndef test_val(): assert VAL == 1\n",
        rel_path="tests/test_core.py",
        module_names=("tests.test_core",),
    )
    index = ProjectIndex(
        root=Path("/repo"),
        source_roots=(Path("/repo/src"), Path("/repo")),
        modules={
            core_mod.rel_path: core_mod,
            test_mod.rel_path: test_mod,
        },
        module_to_file={
            "demo.core": core_mod.rel_path,
            "tests.test_core": test_mod.rel_path,
        },
        package_dirs={},
        test_files=(test_mod.rel_path,),
        conftest_files=(),
        parse_time_ms=0.0,
    )
    graph = build_graph(index)

    json_text = serialize_graph_json(graph)
    payload = json.loads(json_text)
    assert set(payload) == {"stats", "nodes", "edges"}
    assert "tests/test_core.py::test_val" in {node["id"] for node in payload["nodes"]}

    dot_text = serialize_graph_dot(graph)
    assert "digraph astgraph" in dot_text
    assert "tests/test_core.py::test_val" in dot_text
