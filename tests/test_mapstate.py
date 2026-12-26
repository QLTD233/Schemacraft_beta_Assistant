"""Tests for the incremental route memory."""

from __future__ import annotations

from pathlib import Path

from schemacraft_assistant.model.enums import NodeState
from schemacraft_assistant.perception.mapscan import DetectedMap, MapNode
from schemacraft_assistant.perception.mapstate import MapState


def _node(node_id: int, x: float, y: float, state: NodeState = NodeState.REACHABLE, icon: str = "battle") -> MapNode:
    return MapNode(node_id, x, y, 90, state, icon, 0.9)


def _map(nodes: list[MapNode], edges: set[tuple[int, int]]) -> DetectedMap:
    return DetectedMap(width=2560, height=1440, step=200.0, nodes=tuple(nodes), edges=frozenset(edges))


def test_first_scan_seeds_the_memory() -> None:
    memory = MapState()
    nodes = [_node(0, 100, 100), _node(1, 300, 100), _node(2, 100, 300, NodeState.CURRENT)]
    result = memory.merge(_map(nodes, {(0, 1)}))
    assert memory.size == 3
    assert len(memory.edges) == 1
    assert memory.current == 2
    assert result.new_nodes == 3
    assert result.new_edges == 1
    assert memory.history[-1]["matched"] == 3


def test_second_scan_aligns_and_adds_deltas() -> None:
    memory = MapState()
    memory.merge(_map([_node(0, 100, 100), _node(1, 300, 100), _node(2, 100, 300, NodeState.CURRENT)], {(0, 1)}))
    shifted = _map(
        [
            _node(0, 160, 140, NodeState.CURRENT),
            _node(1, 360, 140),
            _node(2, 160, 340),
            _node(3, 560, 140, NodeState.KNOWN, "rest"),
        ],
        {(0, 1), (0, 3), (2, 3)},
    )
    result = memory.merge(shifted)
    assert memory.size == 4
    assert result.new_nodes == 1
    assert result.new_edges == 2
    assert memory.current == 0  # the second CURRENT marker sits on world node 0
    identity = {node.id: node for node in memory.nodes.values()}
    assert identity[0].state is NodeState.CURRENT
    assert identity[2].state is NodeState.COMPLETED
    assert identity[3].icon == "rest"


def test_repeated_scan_is_idempotent() -> None:
    memory = MapState()
    scan = _map([_node(0, 100, 100), _node(1, 300, 100, NodeState.CURRENT)], {(0, 1)})
    memory.merge(scan)
    result = memory.merge(scan)
    assert result.new_nodes == 0
    assert result.new_edges == 0
    assert memory.size == 2


def test_state_ranks_prefer_completed() -> None:
    memory = MapState()
    memory.merge(_map([_node(0, 100, 100, NodeState.REACHABLE)], set()))
    memory.merge(_map([_node(0, 100, 100, NodeState.COMPLETED)], set()))
    assert memory.nodes[0].state is NodeState.COMPLETED


def test_save_and_load_roundtrip(tmp_path: Path) -> None:
    memory = MapState(step=200.0, plane=2)
    memory.merge(_map([_node(0, 100, 100), _node(1, 300, 100, NodeState.CURRENT)], {(0, 1)}))
    path = memory.save(tmp_path / "state.json")
    loaded = MapState.load(path)
    assert loaded.size == 2
    assert loaded.current == 1
    assert loaded.plane == 2
    assert loaded.edges == memory.edges
    assert loaded.history == memory.history


def test_merges_across_zoom_levels() -> None:
    memory = MapState()
    memory.merge(_map([_node(0, 100, 100), _node(1, 300, 100, NodeState.CURRENT)], {(0, 1)}))
    zoomed = DetectedMap(
        width=2560,
        height=1440,
        step=100.0,
        nodes=(
            MapNode(0, 50, 50, 45, NodeState.CURRENT, "battle", 0.9),
            MapNode(1, 150, 50, 45, NodeState.REACHABLE, "battle", 0.9),
            MapNode(2, 250, 50, 45, NodeState.REACHABLE, "battle", 0.9),
        ),
        edges=frozenset({(0, 1), (1, 2)}),
    )
    result = memory.merge(zoomed)
    assert result.new_nodes == 1
    assert memory.current == 0
    assert memory.step == 200.0


def test_connected_only_drops_the_previous_plane_board() -> None:
    """At a plane transition the finished board is still drawn in a frame."""
    scan = DetectedMap(
        width=2560,
        height=1440,
        step=200.0,
        nodes=(
            MapNode(0, 100, 100, 90, NodeState.CURRENT, None, 0.9),
            MapNode(1, 300, 100, 90, NodeState.REACHABLE, "battle", 0.9),
            MapNode(2, 900, 100, 90, NodeState.COMPLETED, None, 0.8),
            MapNode(3, 1100, 100, 90, NodeState.COMPLETED, None, 0.8),
        ),
        edges=frozenset({(0, 1)}),
    )
    memory = MapState()
    result = memory.merge(scan, connected_only=True)
    assert result.new_nodes == 2
    assert memory.size == 2
    assert len(memory.edges) == 1
