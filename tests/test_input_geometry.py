"""Pure geometry behind panning (no Windows API needed)."""

from __future__ import annotations

from schemacraft_assistant.capture.input import PAN_RATIO, pan_delta


def test_pan_delta_scales_same_direction() -> None:
    dx, dy = pan_delta(294.0, 0.0, ratio=2.94)
    assert round(dx, 3) == 100.0
    assert dy == 0.0


def test_pan_delta_uses_default_ratio() -> None:
    dx, dy = pan_delta(-PAN_RATIO, PAN_RATIO)
    assert dx == -1.0
    assert dy == 1.0
