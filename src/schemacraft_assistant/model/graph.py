"""Immutable graph primitives used by maps, observations and policies.

Distances are counted in *edges* (one node-to-node hop == 1), which is what the
in-game dice value is compared against: after rolling ``r`` the player may move
to any node whose shortest-path distance is in ``1..r``.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any

from .enums import NodeType

Edge = tuple[int, int]
"""An undirected edge, stored with the smaller endpoint id first."""


def canonical_edge(a: int, b: int) -> Edge:
    """Return the undirected edge ``(a, b)`` in canonical (sorted) form."""
    if a == b:
        raise ValueError("self-loop edges are not allowed in a plane graph")
    return (a, b) if a < b else (b, a)


@dataclass(frozen=True, slots=True)
class Node:
    """A single map node.

    ``col``/``row`` are integer lattice coordinates (used for layout, distance
    heuristics and the ASCII renderer). ``x``/``y`` are optional screen pixels
    filled in by a future vision adapter; the simulator leaves them ``None``.
    """

    id: int
    col: int
    row: int
    type: NodeType | None = None
    x: float | None = None
    y: float | None = None

    def __post_init__(self) -> None:
        if self.id < 0:
            raise ValueError(f"node id must be >= 0, got {self.id}")

    def with_type(self, node_type: NodeType | None) -> Node:
        return Node(self.id, self.col, self.row, node_type, self.x, self.y)


class Graph:
    """An undirected, unweighted, immutable graph with cached BFS results."""

    __slots__ = ("_adj", "_dist_cache", "_edges", "_nodes")

    def __init__(self, nodes: Iterable[Node], edges: Iterable[Edge] = ()) -> None:
        node_map: dict[int, Node] = {}
        for node in nodes:
            if node.id in node_map:
                raise ValueError(f"duplicate node id {node.id}")
            node_map[node.id] = node
        edge_set: set[Edge] = set()
        for a, b in edges:
            edge = canonical_edge(a, b)
            if edge[0] not in node_map or edge[1] not in node_map:
                raise ValueError(f"edge {edge} references an unknown node")
            edge_set.add(edge)
        self._nodes: Mapping[int, Node] = MappingProxyType(dict(sorted(node_map.items())))
        self._edges: frozenset[Edge] = frozenset(edge_set)
        self._adj: Mapping[int, tuple[int, ...]] | None = None
        self._dist_cache: dict[int, Mapping[int, int]] = {}

    # ------------------------------------------------------------------ basics
    def __len__(self) -> int:
        return len(self._nodes)

    def __iter__(self) -> Iterator[Node]:
        return iter(self._nodes.values())

    def __contains__(self, node_id: object) -> bool:
        return node_id in self._nodes

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"Graph(nodes={len(self)}, edges={len(self._edges)})"

    @property
    def nodes(self) -> Mapping[int, Node]:
        return self._nodes

    @property
    def edges(self) -> frozenset[Edge]:
        return self._edges

    def node(self, node_id: int) -> Node:
        try:
            return self._nodes[node_id]
        except KeyError as exc:
            raise KeyError(f"unknown node id {node_id}") from exc

    def ids(self) -> tuple[int, ...]:
        return tuple(self._nodes)

    # -------------------------------------------------------------- adjacency
    @property
    def adjacency(self) -> Mapping[int, tuple[int, ...]]:
        if self._adj is None:
            buckets: dict[int, list[int]] = {node_id: [] for node_id in self._nodes}
            for a, b in self._edges:
                buckets[a].append(b)
                buckets[b].append(a)
            self._adj = MappingProxyType({k: tuple(sorted(v)) for k, v in buckets.items()})
        return self._adj

    def neighbors(self, node_id: int) -> tuple[int, ...]:
        try:
            return self.adjacency[node_id]
        except KeyError as exc:
            raise KeyError(f"unknown node id {node_id}") from exc

    def degree(self, node_id: int) -> int:
        return len(self.neighbors(node_id))

    def leaves(self) -> tuple[int, ...]:
        return tuple(sorted(n for n in self._nodes if self.degree(n) == 1))

    # --------------------------------------------------------------- distance
    def distances(self, source: int) -> Mapping[int, int]:
        """Shortest-path distances from ``source`` (BFS, cached).

        Nodes that are not connected to ``source`` are absent from the mapping.
        """
        if source not in self._nodes:
            raise KeyError(f"unknown node id {source}")
        cached = self._dist_cache.get(source)
        if cached is not None:
            return cached
        dist: dict[int, int] = {source: 0}
        queue: deque[int] = deque([source])
        while queue:
            current = queue.popleft()
            next_dist = dist[current] + 1
            for nxt in self.adjacency[current]:
                if nxt not in dist:
                    dist[nxt] = next_dist
                    queue.append(nxt)
        frozen = MappingProxyType(dist)
        self._dist_cache[source] = frozen
        return frozen

    def distance(self, source: int, target: int) -> int | None:
        """Shortest-path distance, or ``None`` if disconnected."""
        return self.distances(source).get(target)

    def shortest_path(self, source: int, target: int) -> tuple[int, ...] | None:
        """One shortest path inclusive of both endpoints, or ``None``."""
        if source not in self._nodes or target not in self._nodes:
            raise KeyError("unknown node id")
        if source == target:
            return (source,)
        dist = self.distances(source)
        if target not in dist:
            return None
        path: list[int] = [target]
        current = target
        while current != source:
            wanted = dist[current] - 1
            for nxt in self.adjacency[current]:
                if dist.get(nxt) == wanted:
                    path.append(nxt)
                    current = nxt
                    break
            else:  # pragma: no cover - BFS invariants make this unreachable
                raise RuntimeError("BFS parent reconstruction failed")
        path.reverse()
        return tuple(path)

    def is_connected(self) -> bool:
        if not self._nodes:
            return True
        return len(self.distances(next(iter(self._nodes)))) == len(self._nodes)

    # ------------------------------------------------------------- derivation
    def subgraph(self, keep: Iterable[int]) -> Graph:
        """Induced subgraph on ``keep`` (edges with both ends kept)."""
        keep_set = set(keep)
        unknown = keep_set - set(self._nodes)
        if unknown:
            raise KeyError(f"subgraph references unknown nodes: {sorted(unknown)}")
        nodes = [self._nodes[n] for n in sorted(keep_set)]
        edges = [e for e in self._edges if e[0] in keep_set and e[1] in keep_set]
        return Graph(nodes, edges)

    def with_types(self, types: Mapping[int, NodeType | None]) -> Graph:
        """Copy with node types replaced (missing entries keep ``None``)."""
        unknown = set(types) - set(self._nodes)
        if unknown:
            raise KeyError(f"types reference unknown nodes: {sorted(unknown)}")
        nodes = [self._nodes[n].with_type(types.get(n)) for n in self._nodes]
        return Graph(nodes, self._edges)

    # ------------------------------------------------------------ (de)serialise
    def to_dict(self) -> dict[str, Any]:
        return {
            "nodes": [
                {
                    "id": n.id,
                    "col": n.col,
                    "row": n.row,
                    "type": None if n.type is None else str(n.type),
                    **({"x": n.x, "y": n.y} if n.x is not None or n.y is not None else {}),
                }
                for n in self._nodes.values()
            ],
            "edges": [[a, b] for a, b in sorted(self._edges)],
        }

    @classmethod
    def from_dict(cls, payload: Mapping[str, Any]) -> Graph:
        nodes = [
            Node(
                id=int(item["id"]),
                col=int(item["col"]),
                row=int(item["row"]),
                type=None if item.get("type") is None else NodeType(item["type"]),
                x=None if item.get("x") is None else float(item["x"]),
                y=None if item.get("y") is None else float(item["y"]),
            )
            for item in payload["nodes"]
        ]
        edges = [(int(a), int(b)) for a, b in payload["edges"]]
        return cls(nodes, edges)
