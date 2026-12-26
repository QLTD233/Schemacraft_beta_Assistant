"""Hand-drawn mask helpers (paint, invert, crop, compose with the auto mask)."""

from __future__ import annotations

import pytest

from schemacraft_assistant.tools.mask_compose import (
    KEEP,
    blank_mask,
    compose,
    crop,
    filled_mask,
    invert,
    paint_circle,
    paint_polygon,
    validate,
)


def test_blank_and_filled() -> None:
    width, height = 6, 4
    blank = blank_mask(width, height)
    filled = filled_mask(width, height)
    assert len(blank) == len(filled) == 24
    assert set(blank) == {0}
    assert set(filled) == {255}


def test_invert_swaps_keep_and_clear() -> None:
    mask = bytes([0, 255, 0, 255])
    assert invert(mask) == bytes([255, 0, 255, 0])


def test_paint_circle_marks_only_its_disc() -> None:
    mask = blank_mask(10, 10)
    paint_circle(mask, 10, 10, (5, 5), 2.0)
    assert mask[5 * 10 + 5] == KEEP
    assert mask[5 * 10 + 6] == KEEP
    assert mask[0] == 0
    assert mask[9 * 10 + 9] == 0


def test_paint_circle_clips_at_the_border() -> None:
    mask = blank_mask(10, 10)
    paint_circle(mask, 10, 10, (0, 0), 3.0)
    assert mask[0] == KEEP
    assert mask[2 * 10 + 2] == KEEP


def test_paint_polygon_fills_triangle() -> None:
    mask = blank_mask(12, 12)
    paint_polygon(mask, 12, 12, [(0, 0), (11, 0), (0, 11)])
    assert mask[1 * 12 + 1] == KEEP
    assert mask[0] == KEEP
    assert mask[11 * 12 + 11] == 0


def test_crop_extracts_rows() -> None:
    mask = bytes(range(20))
    cropped = crop(mask, 5, 4, (1, 1, 4, 3))
    assert cropped == bytes([6, 7, 8, 11, 12, 13])


def test_compose_prefers_manual_mask() -> None:
    auto = filled_mask(4, 4)
    manual = blank_mask(4, 4)
    manual[0] = KEEP
    assert compose(auto=bytes(auto), manual=bytes(manual), width=4, height=4) == bytes(manual)
    assert compose(auto=bytes(auto), manual=None, width=4, height=4) == bytes(auto)
    assert compose(auto=None, manual=None, width=4, height=4) is None


def test_validation_rejects_wrong_sizes() -> None:
    with pytest.raises(ValueError):
        validate(b"\x00" * 3, 2, 2)
    with pytest.raises(ValueError):
        blank_mask(0, 2)
    with pytest.raises(ValueError):
        compose(auto=None, manual=b"\x00" * 3, width=2, height=2)
