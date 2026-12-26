"""Stitching two views that differ by a camera pan."""

from __future__ import annotations

from schemacraft_assistant.model.enums import NodeState
from schemacraft_assistant.perception.mapscan import DetectedMap, MapNode
from schemacraft_assistant.perception.stitch import estimate_shift, merge, stitch


def _view(dx: float) -> DetectedMap:
    nodes = (
        MapNode(0, 100 + dx, 100, 100, NodeState.CURRENT),
        MapNode(1, 400 + dx, 100, 100, NodeState.REACHABLE, "battle", 0.8),
        MapNode(2, 100 + dx, 400, 100, NodeState.REACHABLE, "event", 0.7),
        MapNode(3, 400 + dx, 400, 100, NodeState.REACHABLE, "rest", 0.6),
    )
    edges = frozenset({(0, 1), (0, 2), (1, 3), (2, 3)})
    return DetectedMap(2560, 1440, 300.0, nodes, edges)


def test_estimate_shift_finds_pan() -> None:
    shift = estimate_shift(_view(0.0), _view(-900.0))
    assert shift is not None
    assert shift.dx == -900.0 and shift.dy == 0.0
    assert shift.support == 4
    assert shift.score == 1.0


def test_merge_dedupes_overlapping_nodes() -> None:
    merged = merge(_view(0.0), _view(-900.0), estimate_shift(_view(0.0), _view(-900.0)))  # type: ignore[arg-type]
    assert len(merged.nodes) == 4
    assert merged.edges == _view(0.0).edges
    assert any(node.state is NodeState.CURRENT for node in merged.nodes)


def test_stitch_requires_overlap() -> None:
    import pytest

    from schemacraft_assistant.perception.stitch import StitchError

    far = DetectedMap(
        2560,
        1440,
        300.0,
        (MapNode(0, 2000, 1200, 100),),
        frozenset(),
    )
    with pytest.raises(StitchError):
        stitch([_view(0.0), far])
