"""Stitch map views captured at different scroll positions.

The game draws the nodes and the blue wires on a separate layer that moves
when the map is dragged, while the background city art stays put.  Background
registration therefore cannot measure the pan; instead every node from one
view votes on a translation ``(dx, dy)`` that would map it onto a node of the
other view.  The most supported translation wins.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

from ..model.enums import NodeState
from .mapscan import DetectedMap, MapNode


class StitchError(RuntimeError):
    """Raised when two views cannot be related by a translation."""


@dataclass(frozen=True, slots=True)
class Shift:
    """Translation from the previous view to the current one, in screen px."""

    dx: float
    dy: float
    score: float
    support: int
    matched: int
    scale: float = 1.0

    @property
    def length(self) -> float:
        return math.hypot(self.dx, self.dy)

    def to_dict(self) -> dict[str, float | int]:
        return {
            "dx": round(self.dx, 1),
            "dy": round(self.dy, 1),
            "score": round(self.score, 3),
            "support": self.support,
            "matched": self.matched,
            "scale": round(self.scale, 3),
        }


def estimate_shift(
    previous: DetectedMap,
    current: DetectedMap,
    *,
    tolerance: float = 14.0,
    min_support: int = 2,
) -> Shift | None:
    """Estimate the screen translation that maps ``previous`` onto ``current``."""
    if not previous.nodes or not current.nodes:
        return None
    scale = _size_ratio(previous, current)
    candidates = [
        (b.x - a.x, b.y - a.y)
        for a in previous.nodes
        for b in current.nodes
        if abs(a.size * scale - b.size) <= max(12.0, a.size * 0.35)
    ]
    if not candidates:
        return None
    best: Shift | None = None
    for dx, dy in candidates:
        support = 0
        for a in previous.nodes:
            for b in current.nodes:
                if abs(b.x - a.x - dx) <= tolerance and abs(b.y - a.y - dy) <= tolerance:
                    support += 1
                    break
        score = support / max(1, min(len(previous.nodes), len(current.nodes)))
        shift = Shift(
            dx=dx,
            dy=dy,
            score=score,
            support=support,
            matched=min(len(previous.nodes), len(current.nodes)),
            scale=scale,
        )
        if best is None or (shift.score, shift.support) > (best.score, best.support):
            best = shift
    if best is None or best.support < min_support:
        return None
    return best


def merge(previous: DetectedMap, current: DetectedMap, shift: Shift) -> DetectedMap:
    """Merge ``current`` (shifted by ``shift``) into ``previous``."""
    moved = [
        MapNode(
            node.id,
            node.x - shift.dx,
            node.y - shift.dy,
            node.size,
            node.state,
            node.icon,
            node.confidence,
        )
        for node in current.nodes
    ]
    nodes = _dedupe([*previous.nodes, *moved], tolerance=max(28.0, _step_of(previous, current) * 0.3))
    id_map_prev = _match_ids(previous.nodes, nodes)
    id_map_cur = _match_ids(moved, nodes)
    edges: set[tuple[int, int]] = set()
    for edge in previous.edges:
        mapped = _remap(edge, id_map_prev)
        if mapped is not None:
            edges.add(mapped)
    for edge in current.edges:
        mapped = _remap(edge, id_map_cur)
        if mapped is not None:
            edges.add(mapped)
    nodes.sort(key=lambda node: (round(node.y / 40), node.x))
    renumbered = [
        MapNode(i, node.x, node.y, node.size, node.state, node.icon, node.confidence)
        for i, node in enumerate(nodes)
    ]
    id_final = {old.id: new.id for old, new in zip(nodes, renumbered, strict=True)}
    final_ids = {node.id for node in renumbered}
    clean_edges = {
        (id_final[a], id_final[b]) if id_final[a] < id_final[b] else (id_final[b], id_final[a])
        for a, b in edges
        if a in id_final and b in id_final
    }
    clean_edges = {edge for edge in clean_edges if edge[0] in final_ids and edge[1] in final_ids}
    step = _step_of(previous, current) or _median_neighbour(renumbered)
    return DetectedMap(
        width=max(previous.width, current.width),
        height=max(previous.height, current.height),
        step=step,
        nodes=tuple(renumbered),
        edges=frozenset(clean_edges),
        note=f"stitched {shift.support}/{shift.matched}",
    )


def stitch(views: list[DetectedMap], *, tolerance: float = 14.0) -> DetectedMap:
    """Merge several views left-to-right, estimating every consecutive shift."""
    if not views:
        raise StitchError("no views to stitch")
    merged = views[0]
    for view in views[1:]:
        shift = estimate_shift(merged, view, tolerance=tolerance)
        if shift is None:
            raise StitchError("views share too few nodes to estimate the camera shift")
        merged = merge(merged, view, shift)
    return merged


def _size_ratio(previous: DetectedMap, current: DetectedMap) -> float:
    left = sorted(node.size for node in previous.nodes)
    right = sorted(node.size for node in current.nodes)
    if not left or not right:
        return 1.0
    a = left[len(left) // 2]
    b = right[len(right) // 2]
    return b / a if a else 1.0


def _step_of(previous: DetectedMap, current: DetectedMap) -> float:
    values = [value for value in (previous.step, current.step) if value > 0]
    return sum(values) / len(values) if values else 0.0


def _dedupe(nodes: list[MapNode], *, tolerance: float) -> list[MapNode]:
    kept: list[MapNode] = []
    for node in nodes:
        duplicate = None
        for existing in kept:
            if math.hypot(existing.x - node.x, existing.y - node.y) <= tolerance:
                duplicate = existing
                break
        if duplicate is None:
            kept.append(node)
            continue
        # prefer the higher-confidence icon and the CURRENT state
        state = (
            NodeState.CURRENT
            if NodeState.CURRENT in (duplicate.state, node.state)
            else duplicate.state
        )
        icon = node.icon if node.confidence > duplicate.confidence else duplicate.icon
        index = kept.index(duplicate)
        kept[index] = MapNode(
            duplicate.id,
            duplicate.x,
            duplicate.y,
            max(duplicate.size, node.size),
            state,
            icon,
            max(duplicate.confidence, node.confidence),
        )
    return kept


def _match_ids(old_nodes: Sequence[MapNode], merged: list[MapNode]) -> dict[int, int]:
    mapping: dict[int, int] = {}
    for old in old_nodes:
        best = min(merged, key=lambda node: math.hypot(node.x - old.x, node.y - old.y))
        mapping[old.id] = best.id
    return mapping


def _remap(edge: tuple[int, int], mapping: dict[int, int]) -> tuple[int, int] | None:
    a = mapping.get(edge[0])
    b = mapping.get(edge[1])
    if a is None or b is None or a == b:
        return None
    return (a, b) if a < b else (b, a)


def _median_neighbour(nodes: list[MapNode]) -> float:
    if len(nodes) < 2:
        return 0.0
    distances = sorted(
        math.hypot(a.x - b.x, a.y - b.y)
        for i, a in enumerate(nodes)
        for b in nodes[i + 1 :]
    )
    return distances[len(distances) // 4] if distances else 0.0
