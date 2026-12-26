"""The guarantee the user asked for: the boss is reachable within five throws.

``SafePolicy`` keeps the invariant ``distance(current, boss) <= moves_left`` —
the worst dice sequence (all 1s) then still advances one hop per remaining
throw, so the plane is always cleared with ``rolls <= distance <= 5`` and
``distortion == 0``. These tests brute-force that over many planes and roll
sequences.
"""

from __future__ import annotations

import random

import pytest

from schemacraft_assistant.config import DEFAULT_RULES, Rules
from schemacraft_assistant.generator import PlaneGenerator
from schemacraft_assistant.model.observation import Observation
from schemacraft_assistant.policies import make_policy
from schemacraft_assistant.simulator import Simulator

ROLL_SEQUENCES = (
    (1, 1, 1, 1, 1),
    (2, 2, 2, 2, 2),
    (3, 3, 3, 3, 3),
    (1, 3, 2, 1, 3),
    (3, 1, 2, 2, 1),
)


@pytest.mark.parametrize("seed", list(range(40)))
def test_safe_policy_clears_within_five_throws(seed: int) -> None:
    planes = PlaneGenerator(seed=seed).generate_run(5)
    for plane in planes:
        assert plane.distance_to_boss <= DEFAULT_RULES.throws_per_plane
        for rolls in ROLL_SEQUENCES:
            simulator = Simulator(
                make_policy("safe"),
                DEFAULT_RULES,
                rng=random.Random(seed),
                roll_sequence=rolls,
            )
            outcome = simulator.run_plane(plane)
            assert outcome.cleared, (seed, plane.index, rolls, outcome.path)
            assert outcome.distortion == 0
            assert outcome.rolls <= DEFAULT_RULES.throws_per_plane
            assert outcome.spare_throws >= 0


@pytest.mark.parametrize("policy", ["safe", "greedy", "farming"])
def test_heuristics_never_distort_with_random_dice(policy: str) -> None:
    for seed in range(60):
        plane = PlaneGenerator(seed=seed).generate(seed % 5 + 1)
        outcome = Simulator(
            make_policy(policy), DEFAULT_RULES, rng=random.Random(seed)
        ).run_plane(plane)
        assert outcome.cleared
        assert outcome.distortion == 0


def test_overthrow_still_finishes_but_is_counted() -> None:
    strict_budget = Rules(throws_per_plane=1)
    plane = PlaneGenerator(seed=2).generate(1)
    outcome = Simulator(
        make_policy("safe"), strict_budget, rng=random.Random(0)
    ).run_plane(plane)
    assert outcome.cleared
    assert outcome.rolls > strict_budget.throws_per_plane
    assert outcome.distortion == outcome.rolls - strict_budget.throws_per_plane


class SpyPolicy:
    """Fails loudly if the planner is ever handed an un-revealed node type."""

    name = "spy"

    def __init__(self) -> None:
        self.calls = 0
        self.inner = make_policy("safe")

    def choose(self, observation: Observation) -> int | None:
        self.calls += 1
        for node_id in observation.candidates():
            view = observation.nodes[node_id]
            assert view.known, f"node {node_id} offered without being revealed"
            assert view.type is not None
        return self.inner.choose(observation)


def test_policy_only_sees_revealed_types() -> None:
    spy = SpyPolicy()
    plane = PlaneGenerator(seed=13).generate(1)
    outcome = Simulator(spy, DEFAULT_RULES, rng=random.Random(0)).run_plane(plane)
    assert spy.calls > 0
    assert outcome.cleared
