"""Decision policies.

The contract is intentionally tiny — a policy receives one immutable
:class:`~schemacraft_assistant.model.observation.Observation` and returns the id
of the node it wants to land on (or ``None`` to give up). Everything else
(screenshots, clicks, retries, dice animation) belongs to the adapter layer, so
the same policy runs unchanged against the simulator and against the real game.

Policies shipped here:

``SafePolicy``
    The guaranteed one. Each throw advances at least one hop along a shortest
    path to the boss, so a plane with ``d`` hops is cleared in exactly ``d``
    throws, for *every* dice sequence. With the in-game budget of five throws
    and maps whose boss sits at most five hops away this never triggers 图式扭曲.
``FarmingPolicy``
    Safe-with-slack: spends spare throws on the highest-value unvisited node
    (events first). May consume the whole budget; useful to measure how much
    reward the guarantee gives up.
``GreedyPolicy``
    Chooses the reachable node closest to the boss (ties: unvisited first).
    Equivalent to ``SafePolicy`` when no tie-breaking is involved, kept as a
    readable reference implementation.
``BlindPolicy``
    For hard mode (topology unknown): prefers unvisited nodes, otherwise random.
``RandomPolicy``
    Uniform baseline used to prove the guarantee is not an artefact of a kind
    generator.
"""

from __future__ import annotations

import random
from collections import deque
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Protocol, runtime_checkable

from .model.enums import NodeType
from .model.observation import Observation, known_graph


@dataclass(frozen=True, slots=True)
class Decision:
    """A policy choice plus the numbers that justified it."""

    target: int | None
    reason: str
    score: float = 0.0
    distance_to_target: float | None = None


@runtime_checkable
class Policy(Protocol):
    """Anything that can pick a landing node from an observation."""

    name: str

    def choose(self, observation: Observation) -> int | None: ...


@dataclass(frozen=True, slots=True)
class TypeValues:
    """Reward proxy for landing on a node type."""

    event: float = 1.0
    special: float = 0.8
    battle: float = 0.3
    elite: float = 0.1
    rest: float = 0.2
    boss: float = 100.0
    start: float = 0.0

    def get(self, node_type: NodeType | None) -> float:
        match node_type:
            case NodeType.EVENT:
                return self.event
            case NodeType.SPECIAL:
                return self.special
            case NodeType.BATTLE:
                return self.battle
            case NodeType.ELITE:
                return self.elite
            case NodeType.REST:
                return self.rest
            case NodeType.BOSS:
                return self.boss
            case _:
                return self.start


DEFAULT_TYPE_VALUES = TypeValues()


def target_distances(observation: Observation, target: int | None = None) -> Mapping[int, int]:
    """BFS distances from the target over the currently visible graph.

    Returns an empty mapping when the target is unknown; callers must then fall
    back to a structural heuristic.
    """
    goal = observation.target if target is None else target
    if goal is None:
        return {}
    adjacency = known_graph(observation)
    dist: dict[int, int] = {goal: 0}
    queue: deque[int] = deque([goal])
    while queue:
        current = queue.popleft()
        for nxt in adjacency.get(current, ()):
            if nxt not in dist:
                dist[nxt] = dist[current] + 1
                queue.append(nxt)
    return dist


def _exploration_score(observation: Observation, node_id: int, values: TypeValues) -> float:
    """Score used when the boss distance is not an option (unknown target)."""
    view = observation.nodes[node_id]
    visited_penalty = -2.0 if node_id in observation.visited else 0.0
    known_bonus = 0.3 if view.known else 0.0
    return values.get(view.type) + visited_penalty + known_bonus


class SafePolicy:
    """Guaranteed progress toward the boss within the throw budget."""

    name = "safe"

    def __init__(self, values: TypeValues = DEFAULT_TYPE_VALUES) -> None:
        self.values = values

    def decide(self, observation: Observation) -> Decision:
        candidates = observation.candidates()
        if not candidates:
            return Decision(None, "no legal landing node")
        dist_to_target = target_distances(observation)
        position = observation.position
        d_pos = dist_to_target.get(position)
        if d_pos is None:
            return self._explore(observation, candidates, "target distance unknown")

        safe: list[tuple[int, int, float, int]] = []
        for node_id in candidates:
            d_node = dist_to_target.get(node_id)
            if d_node is None:
                continue
            # Deadline: after this move `moves_left` throws remain, and even the
            # worst possible dice sequence (all 1s) advances one hop per throw.
            if d_node > observation.moves_left:
                continue
            # Strict progress keeps the invariant "distance <= throws left".
            if d_node >= d_pos:
                continue
            unvisited = 0 if node_id in observation.visited else 1
            value = self.values.get(observation.known_type(node_id))
            # Primary: maximum progress (minimises throws spent); then prefer
            # still-unvisited nodes; then prefer the more valuable encounter.
            safe.append((-d_node, unvisited, value, node_id))
        if not safe:
            return self._fallback(observation, candidates, dist_to_target, d_pos)
        safe.sort(reverse=True)
        _, _, value, chosen = safe[0]
        return Decision(
            target=chosen,
            reason="保证推进：沿最短路前进且不超过剩余投掷",
            score=value,
            distance_to_target=float(dist_to_target[chosen]),
        )

    def _fallback(
        self,
        observation: Observation,
        candidates: tuple[int, ...],
        dist_to_target: Mapping[int, int],
        d_pos: int,
    ) -> Decision:
        ranked = sorted(
            candidates,
            key=lambda node_id: (
                dist_to_target.get(node_id, 1 << 30),
                1 if node_id in observation.visited else 0,
                node_id,
            ),
        )
        chosen = ranked[0]
        return Decision(
            target=chosen,
            reason="无严格前进落点，退化为最小距离移动",
            distance_to_target=float(dist_to_target.get(chosen, d_pos)),
        )

    def _explore(
        self, observation: Observation, candidates: tuple[int, ...], reason: str
    ) -> Decision:
        scored = sorted(
            (
                (_exploration_score(observation, node_id, self.values), node_id)
                for node_id in candidates
            ),
            reverse=True,
        )
        scored.sort(reverse=True)
        return Decision(target=scored[0][1], reason=reason, score=scored[0][0])

    def choose(self, observation: Observation) -> int | None:
        return self.decide(observation).target


class GreedyPolicy(SafePolicy):
    """Closest-to-boss greedy, without the strict-progress filter."""

    name = "greedy"

    def decide(self, observation: Observation) -> Decision:
        candidates = observation.candidates()
        if not candidates:
            return Decision(None, "no legal landing node")
        dist_to_target = target_distances(observation)
        if not dist_to_target:
            return self._explore(observation, candidates, "target distance unknown")
        ranked = sorted(
            candidates,
            key=lambda node_id: (
                dist_to_target.get(node_id, 1 << 30),
                1 if node_id in observation.visited else 0,
                node_id,
            ),
        )
        chosen = ranked[0]
        return Decision(
            target=chosen,
            reason="贪心：选到首领距离最近的落点",
            distance_to_target=float(dist_to_target.get(chosen, 1 << 30)),
        )


class FarmingPolicy(SafePolicy):
    """Burns spare throws on valuable nodes while keeping the deadline safe."""

    name = "farming"

    def __init__(self, values: TypeValues = DEFAULT_TYPE_VALUES, slack: int = 1) -> None:
        super().__init__(values)
        if slack < 0:
            raise ValueError("slack must be >= 0")
        self.slack = slack

    def decide(self, observation: Observation) -> Decision:
        candidates = observation.candidates()
        if not candidates:
            return Decision(None, "no legal landing node")
        dist_to_target = target_distances(observation)
        if not dist_to_target:
            return self._explore(observation, candidates, "target distance unknown")
        deadline = observation.moves_left - self.slack
        feasible = [
            node_id
            for node_id in candidates
            if dist_to_target.get(node_id, 1 << 30) <= deadline
        ]
        if not feasible:
            return super().decide(observation)
        scored = []
        for node_id in feasible:
            value = self.values.get(observation.known_type(node_id))
            if node_id in observation.visited:
                value -= 1.5
            # Slight preference for real progress to avoid oscillating forever.
            moving_closer = dist_to_target.get(node_id, 0) < dist_to_target.get(
                observation.position, 0
            )
            progress = 0.25 if moving_closer else 0.0
            scored.append((value + progress, node_id))
        scored.sort(reverse=True)
        return Decision(
            target=scored[0][1],
            reason=f"收益优先（预留 {self.slack} 次投掷）",
            score=scored[0][0],
            distance_to_target=float(dist_to_target.get(scored[0][1], 0)),
        )


class BlindPolicy:
    """Hard mode: the topology is unknown, only the rolled reachable set is visible."""

    name = "blind"

    def __init__(self, rng: random.Random | None = None, values: TypeValues = DEFAULT_TYPE_VALUES) -> None:
        self.rng = rng if rng is not None else random.Random(0)
        self.values = values

    def choose(self, observation: Observation) -> int | None:
        candidates = observation.candidates()
        if not candidates:
            return None
        unvisited = [node_id for node_id in candidates if node_id not in observation.visited]
        pool = unvisited or list(candidates)
        return max(pool, key=lambda node_id: (self.values.get(observation.known_type(node_id)), -node_id))


class RandomPolicy:
    """Uniform random baseline."""

    name = "random"

    def __init__(self, rng: random.Random | None = None) -> None:
        self.rng = rng if rng is not None else random.Random(0)

    def choose(self, observation: Observation) -> int | None:
        candidates = observation.candidates()
        if not candidates:
            return None
        return self.rng.choice(candidates)


POLICY_NAMES: tuple[str, ...] = ("safe", "greedy", "farming", "blind", "random")


def make_policy(name: str, *, seed: int = 0) -> Policy:
    """Build a policy by name (used by the CLI and the benchmark)."""
    if name == "safe":
        return SafePolicy()
    if name == "greedy":
        return GreedyPolicy()
    if name == "farming":
        return FarmingPolicy()
    if name == "blind":
        return BlindPolicy(random.Random(seed))
    if name == "random":
        return RandomPolicy(random.Random(seed))
    raise ValueError(f"unknown policy {name!r}; choose from {', '.join(POLICY_NAMES)}")
