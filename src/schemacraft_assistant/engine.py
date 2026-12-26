"""Deterministic, oracle-side engine for one plane.

The engine owns the *true* state (which nodes exist, which are completed, how
many throws are left). Policies never touch it; they only see an
:class:`~schemacraft_assistant.model.observation.Observation` produced by the
simulator (or, later, by a vision adapter).

Movement model (see ``docs/RULES.md`` for the evidence):

* a throw yields ``roll`` in ``1..max_roll``;
* after the throw the player may land on any node whose shortest-path distance
  is in ``1..roll`` — intermediate nodes are *not* triggered (the source
  screenshot shows the whole corridor highlighted and only one node becomes
  current);
* completed nodes stay traversable and may be landed on again;
* the boss may only be entered from the rest node;
* the first ``throws_per_plane`` throws are free, later ones raise
  ``distortion`` (图式扭曲) — the thing the planner must avoid.
"""

from __future__ import annotations

import random
from collections import deque
from dataclasses import dataclass
from typing import Literal

from .config import DEFAULT_RULES, Rules
from .model.enums import NodeType
from .model.plane import Plane


@dataclass(frozen=True, slots=True)
class RollEvent:
    index: int
    value: int
    throws_left: int
    extra_throws: int
    distortion: int


@dataclass(frozen=True, slots=True)
class MoveEvent:
    index: int
    from_node: int
    to_node: int
    distance: int
    node_type: NodeType
    extra_throw_gained: int = 0


@dataclass(frozen=True, slots=True)
class PlaneClearedEvent:
    plane: int
    rolls: int
    throws_spent: int
    extra_throws: int
    distortion: int


Event = RollEvent | MoveEvent | PlaneClearedEvent
EventKind = Literal["roll", "move", "cleared"]


class IllegalMoveError(ValueError):
    """Raised when a policy tries to land on a node it cannot reach."""


class Engine:
    """Mutable ground truth for a single plane."""

    __slots__ = (
        "cleared",
        "current",
        "distortion",
        "events",
        "extra_throws",
        "extras_gained",
        "last_roll",
        "moves_made",
        "plane",
        "rng",
        "roll_sequence",
        "rolls",
        "rules",
        "sequence_index",
        "throws_left",
        "visited",
    )

    def __init__(
        self,
        plane: Plane,
        rules: Rules = DEFAULT_RULES,
        rng: random.Random | None = None,
        roll_sequence: tuple[int, ...] | None = None,
    ) -> None:
        self.plane = plane
        self.rules = rules
        self.rng = rng if rng is not None else random.Random(plane.seed)
        # A scripted dice sequence is handy for demos, replays and regression
        # tests; once it is exhausted the seeded RNG takes over.
        self.roll_sequence = roll_sequence
        self.sequence_index = 0
        self.current: int = plane.start
        self.visited: set[int] = {plane.start}
        self.throws_left: int = rules.throws_per_plane
        self.extra_throws: int = 0
        self.extras_gained: int = 0
        self.distortion: int = 0
        self.rolls: int = 0
        self.moves_made: int = 0
        self.cleared: bool = False
        self.events: list[Event] = []
        self.last_roll: int | None = None

    # ------------------------------------------------------------------ state
    @property
    def throws_spent(self) -> int:
        return self.rolls

    @property
    def budget(self) -> int:
        return self.rules.throws_per_plane + self.extra_throws

    @property
    def remaining_total(self) -> int:
        """Throws still free of distortion."""
        return self.throws_left + self.extra_throws

    # ----------------------------------------------------------------- rolling
    def roll(self) -> int:
        """Spend one throw and return the dice value."""
        if self.cleared:
            raise RuntimeError("plane already cleared; cannot roll")
        if self.throws_left > 0:
            self.throws_left -= 1
        elif self.extra_throws > 0:
            self.extra_throws -= 1
        elif self.rules.allow_overthrow:
            self.distortion += 1
        else:  # pragma: no cover - only used by strict experiments
            raise RuntimeError("out of throws and overthrows are disabled")
        self.rolls += 1
        if self.roll_sequence is not None and self.sequence_index < len(self.roll_sequence):
            value = self.roll_sequence[self.sequence_index]
            self.sequence_index += 1
        else:
            value = self.rng.randint(self.rules.min_roll, self.rules.max_roll)
        if not self.rules.min_roll <= value <= self.rules.max_roll:
            raise ValueError(
                f"scripted roll {value} outside {self.rules.min_roll}..{self.rules.max_roll}"
            )
        self.last_roll = value
        self.events.append(
            RollEvent(
                index=self.rolls,
                value=value,
                throws_left=self.throws_left,
                extra_throws=self.extra_throws,
                distortion=self.distortion,
            )
        )
        return value

    def reachable(self, roll: int | None = None) -> dict[int, int]:
        """Landing nodes and their distances for the given (or last) roll.

        The current node itself (distance 0) is excluded: a throw must move.
        """
        value = self.last_roll if roll is None else roll
        if value is None:
            raise RuntimeError("roll first: reachable() needs a dice value")
        limit = min(value, len(self.plane.graph))
        boss = self.plane.boss
        dist: dict[int, int] = {self.current: 0}
        queue: deque[int] = deque([self.current])
        landing: dict[int, int] = {}
        while queue:
            node = queue.popleft()
            node_dist = dist[node]
            if node_dist >= limit:
                continue
            for nxt in self.plane.graph.neighbors(node):
                if nxt in dist:
                    continue
                dist[nxt] = node_dist + 1
                if nxt == boss:
                    landing[nxt] = node_dist + 1
                    continue  # the boss ends the plane; never walk through it
                landing[nxt] = node_dist + 1
                queue.append(nxt)
        if self.rules.boss_gate_rest and self.current != self.plane.rest:
            landing.pop(boss, None)
        if not self.rules.allow_revisit:
            landing = {n: d for n, d in landing.items() if n not in self.visited}
        landing.pop(self.current, None)
        return landing

    # ------------------------------------------------------------------ moving
    def move(self, target: int) -> MoveEvent:
        landing = self.reachable()
        if target not in landing:
            raise IllegalMoveError(
                f"node {target} is not reachable from {self.current} with roll {self.last_roll}"
            )
        distance = landing[target]
        node = self.plane.graph.node(target)
        origin = self.current
        self.current = target
        self.visited.add(target)
        self.moves_made += 1
        gained = self._arrival_effect(node.type)
        event = MoveEvent(
            index=self.moves_made,
            from_node=origin,
            to_node=target,
            distance=distance,
            node_type=node.type or NodeType.SPECIAL,
            extra_throw_gained=gained,
        )
        self.events.append(event)
        if target == self.plane.boss:
            self.cleared = True
            self.events.append(
                PlaneClearedEvent(
                    plane=self.plane.index,
                    rolls=self.rolls,
                    throws_spent=self.rolls,
                    extra_throws=self.extra_throws,
                    distortion=self.distortion,
                )
            )
        return event

    def _arrival_effect(self, node_type: NodeType | None) -> int:
        if (
            node_type is NodeType.EVENT
            and self.rules.event_extra_throw_prob > 0
            and self.rng.random() < self.rules.event_extra_throw_prob
        ) or (
            node_type is NodeType.SPECIAL
            and self.rules.special_extra_throw_prob > 0
            and self.rng.random() < self.rules.special_extra_throw_prob
        ):
            self.extra_throws += 1
            self.extras_gained += 1
            return 1
        return 0

    # ---------------------------------------------------------------- convenience
    def node_type(self, node_id: int) -> NodeType | None:
        return self.plane.graph.node(node_id).type

    def status(self) -> dict[str, int | bool]:
        return {
            "position": self.current,
            "rolls": self.rolls,
            "throws_left": self.throws_left,
            "extra_throws": self.extra_throws,
            "distortion": self.distortion,
            "visited": len(self.visited),
            "cleared": self.cleared,
        }
