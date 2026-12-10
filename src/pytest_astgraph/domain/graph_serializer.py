"""Pure domain serializers for exporting a `DependencyGraph`."""

import json

from pytest_astgraph.domain.dependency_graph_domain_service import DependencyGraph


def serialize_graph_json(graph: DependencyGraph) -> str:
    """Serialize a dependency graph to formatted JSON text.

    Args:
        graph: Populated dependency graph to serialize.

    Returns:
        Indented JSON representation containing stats, nodes, and edges.
    """
    return json.dumps(graph.to_dict(), indent=2)


def serialize_graph_dot(graph: DependencyGraph) -> str:
    """Serialize a dependency graph to Graphviz DOT text.

    Args:
        graph: Populated dependency graph to serialize.

    Returns:
        Graphviz DOT source text for the dependency graph.
    """
    return graph.to_dot()
