"""Incremental map memory: keep a route across rolls.

Each roll reveals new nodes; the screen only shows the current viewport, and the
current marker moves.  This module keeps a persistent world-space map that
survives pans, zooms and rolls:

* the first scan defines the world origin;
* later scans are aligned to the remembered nodes by voting on a translation
  (the same idea as :mod:`schemacraft_assistant.perception.stitch`, but against
  the accumulated map instead of a single frame);
* nodes and edges are merged (new ones are reported in :class:`MergeResult`);
* the current node is remembered per step so the caller knows where the bot is
  after every move.

The state is JSON-serialisable, so a long run can survive restarts.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..model.enums import NodeState
from .mapscan import DetectedMap, MapNode

SCHEMA_VERSION = 1
ALIGN_TOLERANCE = 0.35  # share of the lattice step
MERGE_TOLERANCE = 0.30
STATE_RANK = {
    NodeState.UNKNOWN: 0,
    NodeState.KNOWN: 1,
    NodeState.REACHABLE: 2,
    NodeState.CURRENT: 3,
    NodeState.COMPLETED: 4,
}


@dataclass(slots=True)
class RememberedNode:
    """A node in world coordinates (frame of the first scan)."""

    id: int
    x: float
    y: float
    state: NodeState = NodeState.KNOWN
    icon: str | None = None
    confidence: float = 0.0

    def to_dict(self) -> dict[str, object]:
        return {
            "id": self.id,
            "x": round(self.x, 1),
            "y": round(self.y, 1),
            "state": self.state.value,
            "icon": self.icon,
            "confidence": round(self.confidence, 3),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> RememberedNode:
        return cls(
            id=int(data["id"]),
            x=float(data["x"]),
            y=float(data["y"]),
            state=NodeState(str(data.get("state", "known"))),
            icon=data.get("icon"),
            confidence=float(data.get("confidence", 0.0)),
        )


@dataclass(slots=True)
class MergeResult:
    """What one scan added to the memory."""

    new_nodes: int = 0
    new_edges: int = 0
    moved: bool = False
    current_id: int | None = None
    unmatched: bool = False  # nothing lined up with the memory
    step: float = 0.0

    def describe(self) -> str:
        if self.unmatched:
            return "没有与记忆对齐（第一次扫描或画面完全不同）"
        parts = [f"新增 {self.new_nodes} 节点", f"新增 {self.new_edges} 连线"]
        if self.moved:
            parts.append("当前位置更新")
        return "，".join(parts)


@dataclass
class MapState:
    """Accumulated world-space map and the per-roll history."""

    step: float = 0.0
    nodes: dict[int, RememberedNode] = field(default_factory=dict)
    edges: set[tuple[int, int]] = field(default_factory=set)
    current: int | None = None
    history: list[dict[str, object]] = field(default_factory=list)
    plane: int | None = None

    # -- queries -------------------------------------------------------
    @property
    def size(self) -> int:
        return len(self.nodes)

    def node(self, node_id: int) -> RememberedNode | None:
        return self.nodes.get(node_id)

    def nearest(self, x: float, y: float, *, tolerance: float | None = None) -> RememberedNode | None:
        limit = tolerance if tolerance is not None else self.step * MERGE_TOLERANCE
        best: RememberedNode | None = None
        best_distance = limit
        for node in self.nodes.values():
            distance = ((node.x - x) ** 2 + (node.y - y) ** 2) ** 0.5
            if distance <= best_distance:
                best = node
                best_distance = distance
        return best

    # -- merging -------------------------------------------------------
    def alignment(self, detected: DetectedMap) -> tuple[float, float, int]:
        """Vote for the (dx, dy) that maps the scan onto the memory."""
        if not self.nodes or not detected.nodes:
            return 0.0, 0.0, 0
        tolerance = max(8.0, (detected.step or self.step or 100.0) * ALIGN_TOLERANCE)
        best: tuple[float, float, int] = (0.0, 0.0, 0)
        best_score = 0
        for source in detected.nodes:
            for target in self.nodes.values():
                dx = target.x - source.x
                dy = target.y - source.y
                score = 0
                for node in detected.nodes:
                    for other in self.nodes.values():
                        if abs(node.x + dx - other.x) <= tolerance and abs(node.y + dy - other.y) <= tolerance:
                            score += 1
                            break
                if score > best_score:
                    best_score = score
                    best = (dx, dy, score)
        return best

    def merge(
        self,
        detected: DetectedMap,
        *,
        position: tuple[float, float] | None = None,
        note: str = "",
        connected_only: bool = False,
    ) -> MergeResult:
        """Merge one scan; ``position`` is the current marker in scan space.

        ``connected_only`` keeps just the nodes reachable from the current
        marker through the scan's edges.  It is useful right after a plane
        transition, when the finished board of the previous plane is still
        drawn inside a frame and would otherwise be recorded as a cluster of
        completed nodes.
        """
        if connected_only:
            detected = _connected_view(detected)
        if detected.step > 0 and self.step <= 0:
            self.step = detected.step
        if not detected.nodes:
            return MergeResult(step=self.step)
        if self.step > 0 and detected.step > 0 and abs(detected.step - self.step) > 0.5:
            # The scan may be taken at another zoom level: rescale it so one
            # world unit always means one lattice step of the first scan.
            scale = self.step / detected.step
            detected = DetectedMap(
                width=detected.width,
                height=detected.height,
                step=self.step,
                nodes=tuple(
                    MapNode(
                        node.id,
                        node.x * scale,
                        node.y * scale,
                        max(8, round(node.size * scale)),
                        node.state,
                        node.icon,
                        node.confidence,
                    )
                    for node in detected.nodes
                ),
                edges=detected.edges,
                note=detected.note,
            )
        if not self.nodes:
            dx, dy, matched = 0.0, 0.0, len(detected.nodes)
        else:
            dx, dy, matched = self.alignment(detected)
            if matched < 2 and position is None:
                # fall back to the current marker if the memory already knows it
                current = self.nodes.get(self.current) if self.current is not None else None
                scan_current = next((n for n in detected.nodes if n.state is NodeState.CURRENT), None)
                if current is not None and scan_current is not None:
                    dx = current.x - scan_current.x
                    dy = current.y - scan_current.y
        tolerance = max(8.0, (detected.step or self.step or 100.0) * MERGE_TOLERANCE)
        remap: dict[int, int] = {}
        new_nodes = 0
        for node in detected.nodes:
            x = node.x + dx
            y = node.y + dy
            existing = self.nearest(x, y, tolerance=tolerance)
            if existing is None:
                node_id = (max(self.nodes) + 1) if self.nodes else 0
                self.nodes[node_id] = RememberedNode(
                    id=node_id,
                    x=x,
                    y=y,
                    state=node.state,
                    icon=node.icon,
                    confidence=node.confidence,
                )
                remap[node.id] = node_id
                new_nodes += 1
            else:
                remap[node.id] = existing.id
                self.nodes[existing.id] = RememberedNode(
                    id=existing.id,
                    x=existing.x,
                    y=existing.y,
                    state=_merge_state(existing.state, node.state),
                    icon=existing.icon or node.icon,
                    confidence=max(existing.confidence, node.confidence),
                )
        new_edges = 0
        for a, b in detected.edges:
            left, right = remap.get(a), remap.get(b)
            if left is None or right is None or left == right:
                continue
            edge = (min(left, right), max(left, right))
            if edge not in self.edges:
                self.edges.add(edge)
                new_edges += 1
        moved = False
        previous = self.current
        if position is not None:
            found = self.nearest(position[0] + dx, position[1] + dy, tolerance=tolerance)
            if found is not None:
                self.current = found.id
                moved = found.id != previous
        else:
            scan_current = next((n for n in detected.nodes if n.state is NodeState.CURRENT), None)
            if scan_current is not None:
                found = self.nearest(scan_current.x + dx, scan_current.y + dy, tolerance=tolerance)
                if found is not None:
                    self.current = found.id
                    moved = found.id != previous
        if previous is not None and previous != self.current and previous in self.nodes:
            old_node = self.nodes[previous]
            self.nodes[previous] = RememberedNode(
                id=old_node.id,
                x=old_node.x,
                y=old_node.y,
                state=NodeState.COMPLETED if old_node.state is NodeState.CURRENT else old_node.state,
                icon=old_node.icon,
                confidence=old_node.confidence,
            )
        if self.current is not None and self.current in self.nodes:
            here = self.nodes[self.current]
            self.nodes[self.current] = RememberedNode(
                id=here.id,
                x=here.x,
                y=here.y,
                state=NodeState.CURRENT,
                icon=here.icon,
                confidence=here.confidence,
            )
        self.history.append(
            {
                "step": len(self.history) + 1,
                "dx": round(dx, 1),
                "dy": round(dy, 1),
                "matched": matched,
                "new_nodes": new_nodes,
                "new_edges": new_edges,
                "current": self.current,
                "note": note,
            }
        )
        return MergeResult(
            new_nodes=new_nodes,
            new_edges=new_edges,
            moved=moved,
            current_id=self.current,
            unmatched=bool(self.nodes) and matched < 2 and new_nodes == len(detected.nodes),
            step=self.step,
        )

    # -- rendering / serialisation ------------------------------------
    def to_detected(self, *, width: int = 2560, height: int = 1440) -> DetectedMap:
        size = int(self.step * 0.85) if self.step else 90
        nodes = tuple(
            MapNode(node.id, node.x, node.y, size, node.state, node.icon, node.confidence)
            for node in sorted(self.nodes.values(), key=lambda item: (round(item.y / 40), item.x))
        )
        return DetectedMap(
            width=width,
            height=height,
            step=self.step,
            nodes=nodes,
            edges=frozenset(self.edges),
        )

    def to_dict(self) -> dict[str, object]:
        return {
            "schema": "schemacraft.mapstate/1",
            "version": SCHEMA_VERSION,
            "plane": self.plane,
            "step": round(self.step, 2),
            "current": self.current,
            "nodes": [node.to_dict() for node in self.nodes.values()],
            "edges": [list(edge) for edge in sorted(self.edges)],
            "history": self.history,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> MapState:
        state = cls(
            step=float(data.get("step", 0.0)),
            plane=data.get("plane"),
            current=data.get("current"),
            history=list(data.get("history", [])),
        )
        for item in data.get("nodes", []):
            node = RememberedNode.from_dict(item)
            state.nodes[node.id] = node
        state.edges = {(int(edge[0]), int(edge[1])) for edge in data.get("edges", [])}
        return state

    def save(self, path: str | Path) -> Path:
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(self.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
        return target

    @classmethod
    def load(cls, path: str | Path) -> MapState:
        return cls.from_dict(json.loads(Path(path).read_text(encoding="utf-8")))


def _merge_state(old: NodeState, new: NodeState) -> NodeState:
    """Keep the more advanced state (completed > current > reachable > known)."""
    return old if STATE_RANK.get(old, 0) >= STATE_RANK.get(new, 0) else new


def _connected_view(detected: DetectedMap) -> DetectedMap:
    """Keep the component around the current marker (fallback: first node)."""
    if not detected.nodes:
        return detected
    ids = {node.id for node in detected.nodes}
    neighbours: dict[int, set[int]] = {node_id: set() for node_id in ids}
    for left, right in detected.edges:
        if left in ids and right in ids:
            neighbours[left].add(right)
            neighbours[right].add(left)
    anchor = next((node.id for node in detected.nodes if node.state is NodeState.CURRENT), None)
    if anchor is None:
        anchor = detected.nodes[0].id
    seen = {anchor}
    stack = [anchor]
    while stack:
        current = stack.pop()
        for neighbour in neighbours[current]:
            if neighbour not in seen:
                seen.add(neighbour)
                stack.append(neighbour)
    return DetectedMap(
        width=detected.width,
        height=detected.height,
        step=detected.step,
        nodes=tuple(node for node in detected.nodes if node.id in seen),
        edges=frozenset(edge for edge in detected.edges if edge[0] in seen and edge[1] in seen),
        note=detected.note,
    )
