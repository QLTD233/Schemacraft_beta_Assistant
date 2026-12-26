from __future__ import annotations

import pytest

from schemacraft_assistant.model.enums import NodeState
from schemacraft_assistant.perception.fit import (
    EDGE_MARGIN,
    VIEW_BOTTOM,
    VIEW_TOP,
    clipped_nodes,
    needs_pan,
    vertical_shift,
    visible_nodes,
)
from schemacraft_assistant.perception.mapscan import DetectedMap, MapNode


def _map(*nodes: MapNode) -> DetectedMap:
    return DetectedMap(width=2560, height=1440, step=200.0, nodes=tuple(nodes))


def _node(node_id: int, x: float, y: float, size: int = 90) -> MapNode:
    return MapNode(node_id, x, y, size, NodeState.REACHABLE)


def test_node_inside_the_canvas_is_not_clipped() -> None:
    detected = _map(_node(0, 1000, 600), _node(1, 1200, 900))
    assert clipped_nodes(detected) == {}
    assert vertical_shift(detected) == 0.0
    assert needs_pan(detected) == 0.0


def test_bottom_node_hidden_by_the_party_bar() -> None:
    detected = _map(_node(0, 1000, 600), _node(1, 1000, 1180))
    assert clipped_nodes(detected) == {1: "bottom"}
    # content must move up: (VIEW_BOTTOM - EDGE_MARGIN) - (y + half)
    expected = (VIEW_BOTTOM - EDGE_MARGIN) - (1180 + 45)
    assert vertical_shift(detected) == pytest.approx(expected)
    assert vertical_shift(detected) < 0
    assert needs_pan(detected) == pytest.approx(expected)


def test_top_node_hidden_by_the_title_band() -> None:
    detected = _map(_node(0, 900, 140))
    expected = (VIEW_TOP + EDGE_MARGIN) - (140 - 45)
    assert clipped_nodes(detected) == {0: "top"}
    assert vertical_shift(detected) == pytest.approx(expected)


def test_small_shift_is_ignored() -> None:
    detected = _map(_node(0, 1000, VIEW_BOTTOM - EDGE_MARGIN - 20))
    assert clipped_nodes(detected) == {0: "bottom"}
    assert needs_pan(detected, min_shift=40.0) == 0.0


def test_visible_nodes_skips_clipped() -> None:
    detected = _map(_node(0, 1000, 600), _node(1, 1000, 1180))
    assert [node.id for node in visible_nodes(detected)] == [0]
