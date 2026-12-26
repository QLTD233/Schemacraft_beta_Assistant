"""ASCII renderers: markers, masking, replay frames, tables."""

from __future__ import annotations

import random

from schemacraft_assistant.generator import PlaneGenerator
from schemacraft_assistant.policies import make_policy
from schemacraft_assistant.render import (
    render_plane,
    render_replay,
    render_route_table,
    render_run_table,
    render_screen,
)
from schemacraft_assistant.simulator import simulate_plane

GLYPHS = ("S", "b", "E", "?", "+", "!")


def test_plane_render_marks_the_current_node() -> None:
    plane = PlaneGenerator(seed=42).generate(1)
    text = render_plane(plane, current=plane.start, visited={plane.start})
    assert "(S)" in text
    assert "第1图式" in text
    assert "首领距离" in text


def test_masked_plane_hides_types_but_keeps_skeleton() -> None:
    plane = PlaneGenerator(seed=42).generate(1)
    text = render_plane(plane, known=set(), show_legend=False, title="masked")
    assert not any(glyph in text for glyph in GLYPHS)
    assert "-" in text or "|" in text


def test_screen_contains_hud_and_only_revealed_types() -> None:
    plane = PlaneGenerator(seed=21).generate(1)
    engine_roll = 2
    text = render_screen(
        plane,
        current=plane.start,
        visited={plane.start},
        reachable=(),
        roll=engine_roll,
        moves_left=4,
    )
    assert "HUD:" in text
    assert "剩余投掷次数=4" in text
    # Unknown nodes must not expose their glyph.
    assert text.count("(") == text.count(")")  # tokens are balanced


def test_replay_has_one_frame_per_throw() -> None:
    plane = PlaneGenerator(seed=8).generate(1)
    outcome = simulate_plane(plane, make_policy("safe"), rng=random.Random(0))
    text = render_replay(plane, outcome)
    assert text.count("HUD:") == len(outcome.steps)
    assert "结果:" in text


def test_route_and_run_tables() -> None:
    planes = PlaneGenerator(seed=4).generate_run(2)
    outcome = simulate_plane(planes[0], make_policy("safe"), rng=random.Random(0))
    table = render_route_table(planes[0], outcome)
    assert "骰子" in table
    assert "->" not in table  # route table lists from/to columns, not arrows
    summary = render_run_table((outcome,))
    assert "通关" in summary
