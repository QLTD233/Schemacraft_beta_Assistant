"""Engine: dice budget, reachability, boss gate, extras and distortion."""

from __future__ import annotations

import pytest

from schemacraft_assistant.config import DEFAULT_RULES, Rules
from schemacraft_assistant.engine import Engine, IllegalMoveError
from schemacraft_assistant.model.enums import NodeType
from schemacraft_assistant.model.graph import Graph, Node
from schemacraft_assistant.model.plane import Plane


def branchy_plane() -> Plane:
    # start(0) -- event(1)
    #    |
    # battle(2) -- rest(3) -- boss(4)
    nodes = [
        Node(0, 0, 3, NodeType.START),
        Node(1, 1, 3, NodeType.EVENT),
        Node(2, 0, 2, NodeType.BATTLE),
        Node(3, 0, 1, NodeType.REST),
        Node(4, 0, 0, NodeType.BOSS),
    ]
    return Plane(
        index=1,
        graph=Graph(nodes, [(0, 1), (0, 2), (2, 3), (3, 4)]),
        start=0,
        boss=4,
        rest=3,
    )


def test_roll_spends_budget_and_uses_scripted_value() -> None:
    engine = Engine(branchy_plane(), DEFAULT_RULES, roll_sequence=(2,))
    assert engine.rolls == 0
    assert engine.roll() == 2
    assert engine.rolls == 1
    assert engine.throws_left == 4  # throws_left excludes the throw just spent
    assert engine.last_roll == 2
    assert engine.events[0].value == 2


def test_reachable_excludes_current_and_respects_roll() -> None:
    engine = Engine(branchy_plane(), DEFAULT_RULES, roll_sequence=(2,))
    engine.roll()
    landing = engine.reachable()
    assert 0 not in landing
    assert landing[1] == 1
    assert landing[2] == 1
    assert 3 in landing  # 0 -> 2 -> 3 is 2 hops
    assert all(1 <= dist <= 2 for dist in landing.values())


def test_boss_is_gated_behind_the_rest_node() -> None:
    engine = Engine(branchy_plane(), DEFAULT_RULES, roll_sequence=(3, 1))
    engine.roll()
    assert 4 not in engine.reachable()
    engine.move(3)
    assert engine.current == 3
    engine.roll()
    landing = engine.reachable()
    assert landing[4] == 1
    assert landing[2] == 1  # the battle node behind the rest is a legal step back
    engine.move(4)
    assert engine.cleared
    assert engine.events[-1].plane == 1


def test_illegal_move_is_rejected() -> None:
    engine = Engine(branchy_plane(), DEFAULT_RULES, roll_sequence=(1,))
    engine.roll()
    with pytest.raises(IllegalMoveError):
        engine.move(3)
    assert engine.current == 0


def test_roll_beyond_budget_raises_distortion() -> None:
    rules = Rules(throws_per_plane=1)
    engine = Engine(branchy_plane(), rules, roll_sequence=(1, 1))
    engine.roll()
    engine.move(2)
    assert engine.throws_left == 0
    engine.roll()
    assert engine.distortion == 1


def test_event_node_grants_extra_throw() -> None:
    rules = Rules(throws_per_plane=1, event_extra_throw_prob=1.0)
    engine = Engine(branchy_plane(), rules, roll_sequence=(1, 1))
    engine.roll()
    engine.move(1)  # event node
    assert engine.extra_throws == 1
    assert engine.extras_gained == 1
    engine.roll()
    assert engine.extra_throws == 0
    assert engine.distortion == 0


def test_completed_nodes_are_reusable() -> None:
    engine = Engine(branchy_plane(), DEFAULT_RULES, roll_sequence=(1, 1))
    engine.roll()
    engine.move(2)
    engine.roll()
    engine.move(0)  # step back over a completed node
    assert engine.current == 0
    assert engine.visited == {0, 2}


def test_cannot_roll_after_clearing() -> None:
    engine = Engine(branchy_plane(), DEFAULT_RULES, roll_sequence=(3, 1))
    engine.roll()
    engine.move(3)
    engine.roll()
    engine.move(4)
    with pytest.raises(RuntimeError):
        engine.roll()


def test_budget_and_status_snapshot() -> None:
    engine = Engine(branchy_plane(), DEFAULT_RULES, roll_sequence=(1,))
    assert engine.budget == 5
    assert engine.remaining_total == 5
    engine.roll()
    snapshot = engine.status()
    assert snapshot["position"] == 0
    assert snapshot["rolls"] == 1
    assert snapshot["throws_left"] == 4
    assert snapshot["cleared"] is False
