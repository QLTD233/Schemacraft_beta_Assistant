"""Background flood-fill masks (OpenCV path and the pure-Python fallback)."""

from __future__ import annotations

import sys

from schemacraft_assistant.tools.masks import (
    DEFAULT_TOLERANCE,
    build_mask,
    default_border_seeds,
)


def _frame() -> tuple[bytes, int, int]:
    # 12x10 white canvas with a 4x3 red block at (4, 3..6).
    width, height = 12, 10
    pixels = bytearray()
    for y in range(height):
        for x in range(width):
            if 4 <= x < 8 and 3 <= y < 6:
                pixels.extend((200, 30, 30))
            else:
                pixels.extend((250, 250, 250))
    return bytes(pixels), width, height


def test_default_border_seeds_cover_corners_and_midpoints() -> None:
    seeds = default_border_seeds(100, 50)
    assert len(seeds) == 8
    assert (2, 2) in seeds and (97, 2) in seeds and (2, 47) in seeds
    assert all(0 <= x < 100 and 0 <= y < 50 for x, y in seeds)
    assert default_border_seeds(0, 10) == []


def test_mask_keeps_the_subject_and_clears_the_background() -> None:
    pixels, width, height = _frame()
    alpha = build_mask(pixels, width, height, [(0, 0)], tolerance=DEFAULT_TOLERANCE)
    assert len(alpha) == width * height
    assert alpha[0] == 0  # background corner is transparent
    assert alpha[4 * width + 5] == 255  # the red block is opaque


def test_tolerance_controls_how_much_is_masked() -> None:
    pixels, width, height = _frame()
    strict = build_mask(pixels, width, height, [(0, 0)], tolerance=0)
    assert strict[0] == 0
    assert strict[4 * width + 5] == 255


def test_pure_python_fallback_masks_like_cv2(monkeypatch) -> None:
    pixels, width, height = _frame()
    with_cv2 = build_mask(pixels, width, height, [(0, 0)])
    monkeypatch.setitem(sys.modules, "cv2", None)
    monkeypatch.setitem(sys.modules, "numpy", None)
    without_cv2 = build_mask(pixels, width, height, [(0, 0)])
    assert with_cv2 == without_cv2


def test_out_of_range_seeds_are_ignored_and_no_seeds_keeps_everything() -> None:
    pixels, width, height = _frame()
    assert build_mask(pixels, width, height, [(99, 99)]) == b"\xff" * (width * height)
    assert build_mask(pixels, width, height, []) == b"\xff" * (width * height)


def test_bad_pixel_buffer_raises() -> None:
    try:
        build_mask(b"\x00\x00", 4, 4, [(0, 0)])
    except ValueError as exc:
        assert "pixel buffer" in str(exc)
    else:  # pragma: no cover
        raise AssertionError("expected ValueError")
