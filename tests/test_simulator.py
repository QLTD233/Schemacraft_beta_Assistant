"""Simulator: fog of war, observations, outcome accounting."""

from __future__ import annotations

import random

from schemacraft_assistant.config import DEFAULT_RULES, Rules
from schemacraft_assistant.engine import Engine
from schemacraft_assistant.generator import PlaneGenerator
from schemacraft_assistant.model.observation import Observation
from schemacraft_assistant.policies import make_policy
from schemacraft_assistant.simulator import FogMode, Simulator, simulate_plane


def rolled_engine(seed: int = 3) -> tuple[Engine, object]:
    plane = PlaneGenerator(seed=seed).generate(1)
    engine = Engine(plane, DEFAULT_RULES, roll_sequence=(2,))
    engine.roll()
    return engine, plane


def test_observation_masks_unrevealed_types() -> None:
    engine, plane = rolled_engine()
    observation = Simulator(make_policy("safe")).observe(engine)
    assert set(observation.nodes) == set(plane.graph.ids())
    for node_id in observation.reachable:
        view = observation.nodes[node_id]
        assert view.known
        assert view.type is not None
    hidden = [
        node_id
        for node_id in plane.graph.ids()
        if node_id not in observation.visited
        and node_id not in observation.reachable
        and node_id != plane.boss
    ]
    for node_id in hidden:
        assert not observation.nodes[node_id].known
        assert observation.nodes[node_id].type is None


def test_observation_sets_deadline_fields() -> None:
    engine, plane = rolled_engine()
    observation = Simulator(make_policy("safe")).observe(engine)
    assert observation.position == plane.start
    assert observation.roll == 2
    assert observation.moves_left == 4
    assert observation.target == plane.boss
    assert observation.candidates() == observation.reachable


def test_full_fog_drops_unknown_nodes_and_edges() -> None:
    engine, plane = rolled_engine()
    observation = Simulator(make_policy("blind"), fog=FogMode.FULL).observe(engine)
    expected = set(observation.visited) | set(observation.reachable) | {plane.boss}
    assert set(observation.nodes) == expected
    for a, b in observation.edges:
        assert a in observation.nodes and b in observation.nodes


def test_oracle_mode_reveals_everything() -> None:
    engine, plane = rolled_engine()
    observation = Simulator(make_policy("safe"), fog=FogMode.NONE).observe(engine)
    assert all(view.known for view in observation.nodes.values())
    assert observation.edges == plane.graph.edges


def test_target_visibility_is_configurable() -> None:
    engine, plane = rolled_engine()
    observation = Simulator(make_policy("safe"), target_visible=False).observe(engine)
    assert observation.target is None
    assert not observation.nodes[plane.boss].known


def test_observation_json_roundtrip() -> None:
    engine, _ = rolled_engine()
    observation = Simulator(make_policy("safe")).observe(engine)
    again = Observation.from_dict(observation.to_dict())
    assert again.to_dict() == observation.to_dict()
    assert again.candidates() == observation.candidates()


def test_outcome_accounting_and_json() -> None:
    plane = PlaneGenerator(seed=5).generate(1)
    outcome = simulate_plane(plane, make_policy("safe"), rng=random.Random(0))
    assert outcome.cleared
    assert outcome.success
    assert outcome.distortion == 0
    assert outcome.rolls == len(outcome.steps)
    assert outcome.path[0] == plane.start
    assert outcome.path[-1] == plane.boss
    payload = outcome.to_dict()
    assert payload["path"] == list(outcome.path)
    assert len(payload["steps"]) == outcome.rolls  # type: ignore[arg-type]


def test_extra_throws_extend_the_reported_budget() -> None:
    rules = Rules(event_extra_throw_prob=1.0)
    plane = PlaneGenerator(seed=9).generate(1)
    outcome = simulate_plane(plane, make_policy("farming"), rules, rng=random.Random(1))
    assert outcome.budget >= rules.throws_per_plane
    if outcome.extra_throws:
        assert outcome.budget == rules.throws_per_plane + outcome.extra_throws


def test_full_run_over_five_planes() -> None:
    planes = PlaneGenerator(seed=5).generate_run(5)
    run = Simulator(make_policy("safe"), rng=random.Random(0)).run(planes)
    assert run.all_cleared
    assert run.success
    assert run.total_distortion == 0
    assert len(run.planes) == 5
    payload = run.to_dict()
    assert payload["cleared"] == 5  # type: ignore[index]
