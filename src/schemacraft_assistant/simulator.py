"""Closed-loop simulation of the policy against generated or loaded planes.

The simulator is the oracle part of the project: it owns the real plane and the
real engine, builds the fog-limited observation a vision adapter would produce,
feeds it to the policy and applies the returned move. That is precisely how the
future screenshot bot will work, only the observation source changes.
"""

from __future__ import annotations

import random
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from enum import StrEnum

from .config import DEFAULT_RULES, Rules
from .engine import Engine
from .model.enums import NodeType
from .model.observation import NodeView, Observation
from .model.plane import Plane
from .policies import Policy


class FogMode(StrEnum):
    """How much of the plane the policy is allowed to see."""

    NONE = "none"
    """Everything visible (debug/analysis; not what the player sees)."""

    TYPES = "types"
    """Faithful mode: topology and the boss marker visible, node types only for
    visited / currently reachable nodes (the blue splash after a roll)."""

    FULL = "full"
    """Hard mode: only visited and reachable nodes exist in the observation."""


@dataclass(frozen=True, slots=True)
class Step:
    """Everything that happened in one throw (for the replay renderer / JSON)."""

    index: int
    roll: int
    position_before: int
    position_after: int
    node_type: NodeType
    distance: int
    moves_left: int
    extra_throws: int
    reachable: tuple[int, ...]
    reason: str = ""


@dataclass(frozen=True, slots=True)
class PlaneOutcome:
    plane: int
    cleared: bool
    rolls: int
    budget: int
    distortion: int
    throws_left: int
    extra_throws: int
    path: tuple[int, ...]
    log: tuple[str, ...] = ()
    steps: tuple[Step, ...] = ()

    @property
    def success(self) -> bool:
        """Cleared without ever triggering 图式扭曲."""
        return self.cleared and self.distortion == 0

    @property
    def spare_throws(self) -> int:
        return self.budget - self.rolls

    def to_dict(self) -> dict[str, object]:
        return {
            "plane": self.plane,
            "cleared": self.cleared,
            "success": self.success,
            "rolls": self.rolls,
            "budget": self.budget,
            "distortion": self.distortion,
            "spare_throws": self.spare_throws,
            "path": list(self.path),
            "steps": [
                {
                    "index": step.index,
                    "roll": step.roll,
                    "from": step.position_before,
                    "to": step.position_after,
                    "node_type": str(step.node_type),
                    "distance": step.distance,
                    "moves_left": step.moves_left,
                    "extra_throws": step.extra_throws,
                    "reachable": list(step.reachable),
                    "reason": step.reason,
                }
                for step in self.steps
            ],
            "log": list(self.log),
        }


@dataclass(frozen=True, slots=True)
class RunOutcome:
    policy: str
    planes: tuple[PlaneOutcome, ...]

    @property
    def cleared(self) -> int:
        return sum(1 for plane in self.planes if plane.cleared)

    @property
    def all_cleared(self) -> bool:
        return self.cleared == len(self.planes)

    @property
    def total_rolls(self) -> int:
        return sum(plane.rolls for plane in self.planes)

    @property
    def total_distortion(self) -> int:
        return sum(plane.distortion for plane in self.planes)

    @property
    def success(self) -> bool:
        return all(plane.success for plane in self.planes)

    def to_dict(self) -> dict[str, object]:
        return {
            "policy": self.policy,
            "cleared": self.cleared,
            "planes": len(self.planes),
            "all_cleared": self.all_cleared,
            "success": self.success,
            "total_rolls": self.total_rolls,
            "total_distortion": self.total_distortion,
            "detail": [plane.to_dict() for plane in self.planes],
        }


class Simulator:
    """Runs a policy over one plane or a full five-plane run."""

    def __init__(
        self,
        policy: Policy,
        rules: Rules = DEFAULT_RULES,
        *,
        fog: FogMode | str = FogMode.TYPES,
        target_visible: bool = True,
        max_steps: int = 64,
        rng: random.Random | None = None,
        verbose: bool = False,
        roll_sequence: tuple[int, ...] | None = None,
    ) -> None:
        self.policy = policy
        self.rules = rules
        self.fog = FogMode(fog)
        self.target_visible = target_visible
        self.max_steps = max_steps
        self.rng = rng if rng is not None else random.Random(0)
        self.verbose = verbose
        self.roll_sequence = roll_sequence

    # ------------------------------------------------------------- observation
    def observe(self, engine: Engine) -> Observation:
        plane = engine.plane
        reachable = engine.reachable()
        visible: set[int] = set(engine.visited) | set(reachable)
        if self.target_visible:
            visible.add(plane.boss)

        nodes: dict[int, NodeView] = {}
        for node in plane.graph:
            if self.fog is FogMode.FULL and node.id not in visible:
                continue
            known = self.fog is FogMode.NONE or node.id in visible
            nodes[node.id] = NodeView(
                id=node.id,
                col=node.col,
                row=node.row,
                known=known,
                type=node.type if known else None,
                x=node.x,
                y=node.y,
            )
        if self.fog is FogMode.FULL:
            edges = frozenset(
                edge
                for edge in plane.graph.edges
                if edge[0] in nodes and edge[1] in nodes
            )
        else:
            edges = plane.graph.edges
        target = plane.boss if self.target_visible else None
        return Observation(
            position=engine.current,
            roll=engine.last_roll or 0,
            moves_left=engine.throws_left,
            extra_moves=engine.extra_throws,
            nodes=nodes,
            edges=edges,
            reachable=tuple(sorted(reachable)),
            visited=frozenset(engine.visited),
            target=target,
            target_type_known=target is not None,
        )

    # --------------------------------------------------------------- execution
    def run_plane(self, plane: Plane) -> PlaneOutcome:
        engine = Engine(plane, self.rules, rng=self.rng, roll_sequence=self.roll_sequence)
        path: list[int] = [plane.start]
        log: list[str] = []
        steps: list[Step] = []
        steps_taken = 0
        decide = getattr(self.policy, "decide", None)
        while not engine.cleared and steps_taken < self.max_steps:
            roll = engine.roll()
            steps_taken += 1
            observation = self.observe(engine)
            origin = engine.current
            reason = ""
            if callable(decide):
                decision = decide(observation)
                target = decision.target
                reason = decision.reason
            else:
                target = self.policy.choose(observation)
            if target is None:
                log.append(f"[{engine.rolls}] roll={roll} 无可落点，停止")
                break
            move = engine.move(target)
            path.append(move.to_node)
            steps.append(
                Step(
                    index=engine.rolls,
                    roll=roll,
                    position_before=origin,
                    position_after=move.to_node,
                    node_type=move.node_type,
                    distance=move.distance,
                    moves_left=engine.throws_left,
                    extra_throws=engine.extra_throws,
                    reachable=observation.reachable,
                    reason=reason,
                )
            )
            log.append(
                f"[{engine.rolls}] roll={roll} left={engine.throws_left}"
                f" +extra={engine.extra_throws} -> node {move.to_node}"
                f" ({move.node_type.label_zh}) dist={move.distance}"
            )
            if self.verbose:
                print(f"  plane {plane.index} | {log[-1]}")
        if steps_taken >= self.max_steps and not engine.cleared:  # pragma: no cover - guard
            log.append(f"达到步数上限 {self.max_steps}，仍未抵达首领")
        return PlaneOutcome(
            plane=plane.index,
            cleared=engine.cleared,
            rolls=engine.rolls,
            budget=self.rules.throws_per_plane + engine.extras_gained,
            distortion=engine.distortion,
            throws_left=engine.throws_left,
            extra_throws=engine.extra_throws,
            path=tuple(path),
            log=tuple(log),
            steps=tuple(steps),
        )

    def run(self, planes: Iterable[Plane]) -> RunOutcome:
        outcomes = tuple(self.run_plane(plane) for plane in planes)
        return RunOutcome(policy=self.policy.name, planes=outcomes)


def simulate_plane(
    plane: Plane,
    policy: Policy,
    rules: Rules = DEFAULT_RULES,
    *,
    fog: FogMode | str = FogMode.TYPES,
    target_visible: bool = True,
    rng: random.Random | None = None,
    verbose: bool = False,
) -> PlaneOutcome:
    """One-shot helper used by tests and the CLI."""
    simulator = Simulator(
        policy,
        rules,
        fog=fog,
        target_visible=target_visible,
        rng=rng,
        verbose=verbose,
    )
    return simulator.run_plane(plane)


def summarize(outcomes: Mapping[str, RunOutcome]) -> str:
    """Render a small text table for the CLI/benchmark."""
    header = f"{'policy':<10} {'cleared':>7} {'success':>7} {'distortion':>10} {'avg_rolls':>9}"
    lines = [header, "-" * len(header)]
    for name, outcome in outcomes.items():
        planes = len(outcome.planes)
        avg = outcome.total_rolls / planes if planes else 0.0
        lines.append(
            f"{name:<10} {outcome.cleared:>4}/{planes:<2} "
            f"{'yes' if outcome.success else 'no':>7} "
            f"{outcome.total_distortion:>10} {avg:>9.2f}"
        )
    return "\n".join(lines)
