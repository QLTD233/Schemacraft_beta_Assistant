"""Plane (位面) definition and structural validation."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .enums import NodeType
from .graph import Graph


@dataclass(frozen=True, slots=True)
class Plane:
    """One plane of a run: a graph plus its start / rest / boss anchors.

    A plane is *the ground truth*: the planner never sees it directly, it sees
    :class:`~schemacraft_assistant.model.observation.Observation` snapshots.
    """

    index: int
    graph: Graph
    start: int
    boss: int
    rest: int
    seed: int = 0

    # ------------------------------------------------------------------ shapes
    @property
    def node_count(self) -> int:
        return len(self.graph)

    @property
    def distance_to_boss(self) -> int:
        dist = self.graph.distance(self.start, self.boss)
        if dist is None:
            raise ValueError("plane graph is disconnected: start cannot reach boss")
        return dist

    def path_to_boss(self) -> tuple[int, ...]:
        path = self.graph.shortest_path(self.start, self.boss)
        if path is None:
            raise ValueError("plane graph is disconnected: start cannot reach boss")
        return path

    # -------------------------------------------------------------- validation
    def validate(
        self,
        *,
        min_boss_distance: int = 3,
        max_boss_distance: int | None = None,
        require_boss_leaf: bool = True,
        require_single_rest: bool = True,
    ) -> tuple[str, ...]:
        """Return a tuple of human-readable structural problems (empty == valid).

        The defaults encode the rules observed in game:

        * the graph is connected and every node is reachable from ``start``;
        * the boss sits at least ``min_boss_distance`` hops from the start;
        * entering the boss is only possible right after the rest node
          (boss is a leaf whose only neighbour is the rest node);
        * exactly one rest node exists and it is adjacent to the boss.
        """
        problems: list[str] = []
        for node_id, label in (
            (self.start, "start"),
            (self.boss, "boss"),
            (self.rest, "rest"),
        ):
            if node_id not in self.graph:
                problems.append(f"{label} node {node_id} is not part of the graph")
        if problems:
            return tuple(problems)

        if not self.graph.is_connected():
            return (*problems, "graph is not connected")

        if self.start == self.boss:
            problems.append("start and boss must differ")

        dist = self.graph.distance(self.start, self.boss)
        if dist is None:  # pragma: no cover - connected graph guarantees this
            problems.append("boss is unreachable from start")
        else:
            if dist < min_boss_distance:
                problems.append(
                    f"boss is {dist} hops from start, expected >= {min_boss_distance}"
                )
            if max_boss_distance is not None and dist > max_boss_distance:
                problems.append(
                    f"boss is {dist} hops from start, expected <= {max_boss_distance}"
                )

        boss_node = self.graph.node(self.boss)
        if boss_node.type is not NodeType.BOSS:
            problems.append(f"boss node {self.boss} has type {boss_node.type!r}, expected 'boss'")
        start_node = self.graph.node(self.start)
        if start_node.type is not NodeType.START:
            problems.append(
                f"start node {self.start} has type {start_node.type!r}, expected 'start'"
            )
        rest_node = self.graph.node(self.rest)
        if rest_node.type is not NodeType.REST:
            problems.append(f"rest node {self.rest} has type {rest_node.type!r}, expected 'rest'")
        if self.rest not in self.graph.neighbors(self.boss):
            problems.append(f"rest node {self.rest} is not adjacent to boss {self.boss}")
        if require_boss_leaf and self.graph.degree(self.boss) != 1:
            problems.append(
                f"boss {self.boss} has degree {self.graph.degree(self.boss)}, expected 1 (leaf)"
            )
        if require_single_rest:
            rest_nodes = [n.id for n in self.graph if n.type is NodeType.REST]
            if rest_nodes != [self.rest]:
                problems.append(f"rest nodes are {rest_nodes}, expected exactly [{self.rest}]")
        boss_nodes = [n.id for n in self.graph if n.type is NodeType.BOSS]
        if boss_nodes != [self.boss]:
            problems.append(f"boss nodes are {boss_nodes}, expected exactly [{self.boss}]")
        return tuple(problems)

    def assert_valid(self, **kwargs: Any) -> None:
        problems = self.validate(**kwargs)
        if problems:
            raise ValueError("invalid plane: " + "; ".join(problems))

    # ------------------------------------------------------------ (de)serialise
    def to_dict(self) -> dict[str, Any]:
        return {
            "index": self.index,
            "start": self.start,
            "boss": self.boss,
            "rest": self.rest,
            "seed": self.seed,
            "graph": self.graph.to_dict(),
        }

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> Plane:
        return cls(
            index=int(payload["index"]),
            graph=Graph.from_dict(payload["graph"]),
            start=int(payload["start"]),
            boss=int(payload["boss"]),
            rest=int(payload["rest"]),
            seed=int(payload.get("seed", 0)),
        )
