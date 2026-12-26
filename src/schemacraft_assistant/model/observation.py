"""The information the player (and therefore the bot) has at a decision point.

An :class:`Observation` is deliberately UI-shaped: it carries node positions in
lattice coordinates *and* optional screen pixels, the currently reachable node
ids after a roll, the roll value and the remaining throws. A vision adapter
builds one of these from a screenshot; the policy consumes it without ever
touching the ground-truth :class:`~schemacraft_assistant.model.plane.Plane`.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any

from .enums import NodeType
from .graph import Edge, canonical_edge


@dataclass(frozen=True, slots=True)
class NodeView:
    """One node as the player sees it right now.

    ``known=False`` means "there is a diamond here (or maybe not), but no
    type/state information is available yet". Coordinates are always present
    when the node itself is known; screen pixels are optional.
    """

    id: int
    col: int
    row: int
    known: bool = False
    type: NodeType | None = None
    x: float | None = None
    y: float | None = None


@dataclass(frozen=True, slots=True)
class Observation:
    """Snapshot at a decision point (after the dice roll, before moving)."""

    position: int
    roll: int
    moves_left: int
    extra_moves: int
    nodes: Mapping[int, NodeView] = field(default_factory=dict)
    edges: frozenset[Edge] = field(default_factory=frozenset)
    reachable: tuple[int, ...] = ()
    visited: frozenset[int] = frozenset()
    target: int | None = None
    target_type_known: bool = False

    def __post_init__(self) -> None:
        if self.roll < 0:
            raise ValueError("roll must be >= 0")
        if not self.moves_left >= 0:
            raise ValueError("moves_left must be >= 0")
        if self.position not in self.nodes:
            raise ValueError(f"position {self.position} is not part of the observation")
        if self.target is not None and self.target not in self.nodes:
            raise ValueError(f"target {self.target} is not part of the observation")
        bad = set(self.reachable) - set(self.nodes)
        if bad:
            raise ValueError(f"reachable ids are not part of the observation: {sorted(bad)}")
        bad_edges = {e for e in self.edges if e[0] not in self.nodes or e[1] not in self.nodes}
        if bad_edges:
            raise ValueError(f"edges reference unknown nodes: {sorted(bad_edges)}")

    # ------------------------------------------------------------- inspection
    def is_known(self, node_id: int) -> bool:
        view = self.nodes.get(node_id)
        return view is not None and (view.known or node_id in self.visited)

    def known_type(self, node_id: int) -> NodeType | None:
        view = self.nodes.get(node_id)
        if view is None or not view.known:
            return None
        return view.type

    def candidates(self) -> tuple[int, ...]:
        """Legal landing nodes, sorted by id (deterministic tie-breaking)."""
        return tuple(sorted(self.reachable))

    def to_dict(self) -> dict[str, Any]:
        return {
            "position": self.position,
            "roll": self.roll,
            "moves_left": self.moves_left,
            "extra_moves": self.extra_moves,
            "visited": sorted(self.visited),
            "reachable": list(self.reachable),
            "target": self.target,
            "target_type_known": self.target_type_known,
            "nodes": [
                {
                    "id": v.id,
                    "col": v.col,
                    "row": v.row,
                    "known": v.known,
                    "type": None if v.type is None else str(v.type),
                    "x": v.x,
                    "y": v.y,
                }
                for v in sorted(self.nodes.values(), key=lambda view: view.id)
            ],
            "edges": [[a, b] for a, b in sorted(self.edges)],
        }

    @classmethod
    def from_dict(cls, payload: Mapping[str, Any]) -> Observation:
        nodes = {
            int(item["id"]): NodeView(
                id=int(item["id"]),
                col=int(item["col"]),
                row=int(item["row"]),
                known=bool(item.get("known", False)),
                type=None if item.get("type") is None else NodeType(item["type"]),
                x=None if item.get("x") is None else float(item["x"]),
                y=None if item.get("y") is None else float(item["y"]),
            )
            for item in payload["nodes"]
        }
        edges = frozenset(canonical_edge(int(a), int(b)) for a, b in payload.get("edges", ()))
        return cls(
            position=int(payload["position"]),
            roll=int(payload["roll"]),
            moves_left=int(payload["moves_left"]),
            extra_moves=int(payload.get("extra_moves", 0)),
            nodes=MappingProxyType(nodes),
            edges=edges,
            reachable=tuple(int(n) for n in payload.get("reachable", ())),
            visited=frozenset(int(n) for n in payload.get("visited", ())),
            target=None if payload.get("target") is None else int(payload["target"]),
            target_type_known=bool(payload.get("target_type_known", False)),
        )


def known_graph(observation: Observation) -> Mapping[int, tuple[int, ...]]:
    """Adjacency of the graph the player has drawn so far.

    An edge counts when both of its endpoints are part of the observation —
    i.e. the player has seen both diamonds. In the faithful fog mode
    (``FogMode.TYPES``) the whole topology is drawn from the start and only the
    *types/states* are hidden; in the hard mode (``FogMode.FULL``) unknown nodes
    are not part of the observation at all, so only explored edges survive.
    """
    adjacency: dict[int, list[int]] = {node_id: [] for node_id in observation.nodes}
    for a, b in observation.edges:
        if a not in adjacency or b not in adjacency:
            continue
        adjacency[a].append(b)
        adjacency[b].append(a)
    return MappingProxyType({k: tuple(sorted(v)) for k, v in adjacency.items()})


def known_distances(
    observation: Observation,
    source: int | None = None,
) -> Mapping[int, int]:
    """BFS distances over the topology the player has drawn so far.

    Unlike :meth:`Graph.distances` this is the player's belief: hops through
    nodes that have not appeared on screen are not counted.
    """
    start = observation.position if source is None else source
    adjacency = known_graph(observation)
    dist: dict[int, int] = {start: 0}
    queue: deque[int] = deque([start])
    while queue:
        current = queue.popleft()
        for nxt in adjacency.get(current, ()):
            if nxt not in dist:
                dist[nxt] = dist[current] + 1
                queue.append(nxt)
    return MappingProxyType(dist)


def reachable_within(adjacency: Mapping[int, Iterable[int]], source: int, limit: int) -> dict[int, int]:
    """Distances ``<= limit`` from ``source`` in ``adjacency`` (BFS)."""
    dist: dict[int, int] = {source: 0}
    frontier = [source]
    for step in range(1, limit + 1):
        next_frontier: list[int] = []
        for current in frontier:
            for nxt in adjacency.get(current, ()):
                if nxt not in dist:
                    dist[nxt] = step
                    next_frontier.append(nxt)
        frontier = next_frontier
        if not frontier:
            break
    return dist
