"""Policies only ever see observations, and SafePolicy respects the deadline."""

from __future__ import annotations

import random

import pytest

from schemacraft_assistant.config import DEFAULT_RULES
from schemacraft_assistant.engine import Engine
from schemacraft_assistant.generator import PlaneGenerator
from schemacraft_assistant.model.enums import NodeType
from schemacraft_assistant.model.observation import NodeView, Observation
from schemacraft_assistant.policies import (
    POLICY_NAMES,
    Decision,
    SafePolicy,
    make_policy,
    target_distances,
)
from schemacraft_assistant.simulator import Simulator


def safe_observation() -> Observation:
    plane = PlaneGenerator(seed=11).generate(1)
    engine = Engine(plane, DEFAULT_RULES, roll_sequence=(3,))
    engine.roll()
    return Simulator(make_policy("safe")).observe(engine)


def test_safe_policy_makes_progress_within_deadline() -> None:
    observation = safe_observation()
    policy = SafePolicy()
    decision = policy.decide(observation)
    assert isinstance(decision, Decision)
    assert decision.target is not None
    assert decision.target in observation.candidates()
    dist = target_distances(observation)
    assert dist[decision.target] < dist[observation.position]
    assert dist[decision.target] <= observation.moves_left


def test_safe_policy_returns_none_without_candidates() -> None:
    observation = Observation(
        position=0,
        roll=1,
        moves_left=4,
        extra_moves=0,
        nodes={0: NodeView(0, 0, 0, known=True, type=NodeType.START)},
        edges=frozenset(),
        reachable=(),
        visited=frozenset({0}),
        target=None,
        target_type_known=False,
    )
    assert SafePolicy().decide(observation).target is None
    assert SafePolicy().choose(observation) is None


def test_target_distances_are_measured_from_the_boss() -> None:
    observation = safe_observation()
    dist = target_distances(observation)
    assert dist[observation.target] == 0  # type: ignore[index]
    assert dist[observation.position] == PlaneGenerator(seed=11).generate(1).distance_to_boss


def test_unknown_policy_name_is_rejected() -> None:
    with pytest.raises(ValueError, match="unknown policy"):
        make_policy("does-not-exist")


@pytest.mark.parametrize("name", POLICY_NAMES)
def test_every_policy_hands_back_a_legal_node(name: str) -> None:
    plane = PlaneGenerator(seed=2).generate(1)
    policy = make_policy(name, seed=0)
    simulator = Simulator(policy, rng=random.Random(0), max_steps=40)
    outcome = simulator.run_plane(plane)
    assert outcome.rolls >= 1


def test_seeded_policies_are_reproducible() -> None:
    observation = safe_observation()
    for name in ("blind", "random"):
        first = make_policy(name, seed=3).choose(observation)
        second = make_policy(name, seed=3).choose(observation)
        assert first == second
