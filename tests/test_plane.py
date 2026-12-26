"""Plane invariants observed in the beta build."""

from __future__ import annotations

import pytest

from schemacraft_assistant.model.enums import NodeType
from schemacraft_assistant.model.graph import Graph, Node
from schemacraft_assistant.model.plane import Plane


def line_plane(*, extra_boss_edge: bool = False, rest_gap: bool = False) -> Plane:
    """start -- battle -- rest -- boss (3 hops), optionally broken."""
    if rest_gap:
        # rest hangs off the main path: start -- battle -- rest
        #                                        \-- battle -- boss
        nodes = [
            Node(0, 0, 3, NodeType.START),
            Node(1, 0, 2, NodeType.BATTLE),
            Node(2, 1, 2, NodeType.REST),
            Node(3, 0, 1, NodeType.BATTLE),
            Node(4, 0, 0, NodeType.BOSS),
        ]
        return Plane(
            index=1,
            graph=Graph(nodes, [(0, 1), (1, 2), (1, 3), (3, 4)]),
            start=0,
            boss=4,
            rest=2,
        )
    nodes = [
        Node(0, 0, 3, NodeType.START),
        Node(1, 0, 2, NodeType.BATTLE),
        Node(2, 0, 1, NodeType.REST),
        Node(3, 0, 0, NodeType.BOSS),
    ]
    edges = [(0, 1), (1, 2), (2, 3)]
    if extra_boss_edge:
        nodes.append(Node(4, 1, 0, NodeType.BATTLE))
        edges.append((3, 4))
    return Plane(index=1, graph=Graph(nodes, edges), start=0, boss=3, rest=2)


def test_valid_plane_has_no_problems() -> None:
    plane = line_plane()
    assert plane.validate() == ()
    plane.assert_valid()
    assert plane.distance_to_boss == 3
    assert plane.path_to_boss() == (0, 1, 2, 3)


def test_boss_too_close_is_reported() -> None:
    plane = Plane(
        index=1,
        graph=Graph(
            [
                Node(0, 0, 1, NodeType.START),
                Node(1, 0, 0, NodeType.REST),
                Node(2, 1, 0, NodeType.BOSS),
            ],
            [(0, 1), (1, 2)],
        ),
        start=0,
        boss=2,
        rest=1,
    )
    problems = plane.validate()
    assert any("hops from start" in problem for problem in problems)


def test_boss_must_be_a_leaf() -> None:
    problems = line_plane(extra_boss_edge=True).validate()
    assert any("expected 1 (leaf)" in problem for problem in problems)


def test_rest_must_touch_the_boss() -> None:
    problems = line_plane(rest_gap=True).validate()
    assert any("not adjacent to boss" in problem for problem in problems)


def test_types_are_checked() -> None:
    plane = line_plane()
    graph = plane.graph.with_types({0: NodeType.BATTLE})
    broken = Plane(index=1, graph=graph, start=0, boss=3, rest=2)
    assert any("expected 'start'" in problem for problem in broken.validate())


def test_single_rest_and_single_boss_are_required() -> None:
    plane = line_plane()
    graph = plane.graph.with_types({1: NodeType.REST})
    broken = Plane(index=1, graph=graph, start=0, boss=3, rest=2)
    problems = broken.validate()
    assert any("rest nodes are" in problem for problem in problems)


def test_unknown_node_ids_are_reported() -> None:
    plane = Plane(index=1, graph=line_plane().graph, start=0, boss=99, rest=2)
    assert any("not part of the graph" in problem for problem in plane.validate())
    with pytest.raises(ValueError, match="invalid plane"):
        line_plane(extra_boss_edge=True).assert_valid()


def test_roundtrip_json_payload() -> None:
    plane = line_plane()
    again = Plane.from_dict(plane.to_dict())
    assert again.to_dict() == plane.to_dict()
    assert again.distance_to_boss == plane.distance_to_boss
