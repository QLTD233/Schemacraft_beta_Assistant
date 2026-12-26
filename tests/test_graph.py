"""Graph primitives: adjacency, BFS, derivation, (de)serialisation."""

from __future__ import annotations

import pytest

from schemacraft_assistant.model.enums import NodeType
from schemacraft_assistant.model.graph import Graph, Node, canonical_edge


def grid_graph() -> Graph:
    # 0 -- 1
    # |    |
    # 2 -- 3
    nodes = [
        Node(0, 0, 0, NodeType.START),
        Node(1, 1, 0, NodeType.BATTLE),
        Node(2, 0, 1, NodeType.EVENT),
        Node(3, 1, 1, NodeType.BOSS),
    ]
    return Graph(nodes, [(0, 1), (0, 2), (2, 3)])


def test_canonical_edge_orders_pair() -> None:
    assert canonical_edge(3, 1) == (1, 3)
    assert canonical_edge(1, 3) == (1, 3)


def test_nodes_and_edges_are_immutable() -> None:
    graph = grid_graph()
    assert len(graph) == 4
    assert graph.ids() == (0, 1, 2, 3)
    with pytest.raises(TypeError):
        graph.nodes[9] = Node(9, 9, 9)  # type: ignore[index]


def test_duplicate_nodes_and_dangling_edges_are_rejected() -> None:
    node = Node(0, 0, 0)
    with pytest.raises(ValueError, match="duplicate node id 0"):
        Graph([node, node])
    with pytest.raises(ValueError, match="unknown node"):
        Graph([node], [(0, 5)])


def test_adjacency_is_symmetric_and_sorted() -> None:
    graph = grid_graph()
    assert graph.neighbors(2) == (0, 3)
    assert graph.neighbors(0) == (1, 2)
    assert graph.degree(3) == 1
    assert graph.leaves() == (1, 3)


def test_distances_and_shortest_path() -> None:
    graph = grid_graph()
    assert graph.distance(0, 3) == 2
    assert dict(graph.distances(0)) == {0: 0, 1: 1, 2: 1, 3: 2}
    assert graph.shortest_path(0, 3)[0] == 0
    assert graph.shortest_path(0, 3)[-1] == 3
    assert len(graph.shortest_path(0, 3)) == 3
    assert graph.distance(1, 3) == 3  # 1 -> 0 -> 2 -> 3


def test_connected_flag() -> None:
    assert grid_graph().is_connected()
    island = Graph([Node(0, 0, 0), Node(1, 1, 0), Node(2, 2, 0)], [(0, 1)])
    assert not island.is_connected()
    assert island.distance(0, 2) is None


def test_subgraph_keeps_induced_edges() -> None:
    sub = grid_graph().subgraph([0, 1, 2])
    assert sub.ids() == (0, 1, 2)
    assert sub.edges == frozenset({(0, 1), (0, 2)})
    with pytest.raises(KeyError):
        grid_graph().subgraph([42])


def test_with_types_replaces_and_clears() -> None:
    graph = grid_graph()
    retyped = graph.with_types({1: NodeType.ELITE})
    assert retyped.node(1).type is NodeType.ELITE
    assert retyped.node(0).type is None  # missing entries reset to unknown
    with pytest.raises(KeyError):
        graph.with_types({99: NodeType.BATTLE})


def test_roundtrip_preserves_structure() -> None:
    graph = grid_graph()
    again = Graph.from_dict(graph.to_dict())
    assert again.to_dict() == graph.to_dict()
    assert again.edges == graph.edges
    assert again.node(3).type is NodeType.BOSS
