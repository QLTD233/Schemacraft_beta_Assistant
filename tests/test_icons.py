"""Icon classification must survive the map's opacity pulse.

The live client pulses node icons between opaque and semi-transparent phases
(~0.5 s).  A raw-pixel template fails on the dim phase because the splash and
the city behind it dominate the correlation; the stroke representation used by
the package keeps the same line art, so the same template matches both phases.
"""

from __future__ import annotations

import pytest

cv2 = pytest.importorskip("cv2")
np = pytest.importorskip("numpy")

from schemacraft_assistant.perception.icons import (  # noqa: E402
    IconTemplates,
    _canonical,
    _ncc,
    patch_for_node,
)

BLUE = (215, 120, 45)  # BGR splash behind icons


def _canvas(size: int = 76, *, alpha: float = 1.0) -> np.ndarray:
    image = np.empty((size, size, 3), dtype=np.uint8)
    image[:] = BLUE
    ink = tuple(int(value) for value in np.clip(np.array(BLUE) + (255 - np.array(BLUE)) * alpha, 0, 255))
    thick = max(2, size // 18)
    cv2.line(image, (size // 2, size // 5), (size // 2, size * 4 // 5), ink, thick)
    cv2.line(image, (size // 5, size // 2), (size * 4 // 5, size // 2), ink, thick)
    cv2.circle(image, (size // 2, size // 5), thick, ink, -1)
    return image


def _question(size: int = 76, *, alpha: float = 1.0) -> np.ndarray:
    image = np.empty((size, size, 3), dtype=np.uint8)
    image[:] = BLUE
    ink = tuple(int(value) for value in np.clip(np.array(BLUE) + (255 - np.array(BLUE)) * alpha, 0, 255))
    cv2.putText(image, "?", (size // 4, size * 3 // 4), cv2.FONT_HERSHEY_SIMPLEX, 1.6, ink, 4)
    return image


def _grayscale(image: np.ndarray) -> np.ndarray:
    return cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)


def _write_templates(root, *, bright: bool = True) -> IconTemplates:
    cv2.imwrite(str(root / "battle.png"), _grayscale(_canvas(alpha=1.0 if bright else 0.45)))
    cv2.imwrite(str(root / "event.png"), _grayscale(_question(alpha=1.0 if bright else 0.45)))
    return IconTemplates(root)


def test_stroke_template_is_phase_invariant(tmp_path) -> None:
    bright = _canonical(cv2, np, _grayscale(_canvas(alpha=1.0)))
    dim = _canonical(cv2, np, _grayscale(_canvas(alpha=0.45)))
    assert bright is not None and dim is not None
    assert _ncc(np, bright, dim) > 0.8


def test_stroke_template_ignores_background() -> None:
    left = _canvas(alpha=0.6).copy()
    right = cv2.add(_canvas(alpha=0.6).copy(), np.full_like(left, 40))
    assert _ncc(
        np,
        _canonical(cv2, np, _grayscale(left)),
        _canonical(cv2, np, _grayscale(right)),
    ) > 0.95


def test_classify_patch_separates_types(tmp_path) -> None:
    icons = _write_templates(tmp_path)
    battle = icons.classify_patch(cv2, np, _grayscale(_canvas(alpha=0.5)))
    event = icons.classify_patch(cv2, np, _grayscale(_question(alpha=0.5)))
    assert battle[0] == "battle" and battle[2] > 0.45
    assert event[0] == "event" and event[2] > 0.45


def test_patch_for_node_clamps_at_the_border() -> None:
    gray = np.zeros((100, 120), dtype=np.uint8)

    class _Node:
        x = 4.0
        y = 96.0
        size = 40.0

    patch = patch_for_node(np, gray, _Node())
    assert patch is not None
    assert patch.shape[0] <= 100 and patch.shape[1] <= 120


def test_state_prefixes_are_parsed_and_filtered(tmp_path) -> None:
    cv2.imwrite(str(tmp_path / "blue_battle.png"), _grayscale(_canvas(alpha=1.0)))
    cv2.imwrite(str(tmp_path / "gray_battle.png"), _grayscale(_canvas(alpha=0.45)))
    cv2.imwrite(str(tmp_path / "event.png"), _grayscale(_question(alpha=1.0)))
    icons = IconTemplates(tmp_path)
    states = {(item.name, item.state) for item in icons.items}
    assert ("blue_battle", "blue") in states
    assert ("gray_battle", "gray") in states
    assert ("event", "any") in states
    blue_only = IconTemplates(tmp_path, state="blue")
    assert [item.name for item in blue_only.items] == ["blue_battle", "event"]


def test_glyph_box_ignores_splash_texture() -> None:
    from schemacraft_assistant.perception.icons import glyph_box

    rng = np.random.default_rng(3)
    image = np.empty((140, 140, 3), dtype=np.uint8)
    image[:] = BLUE
    # bright speckles mimic the brush texture of the blue splash
    noise = (rng.random((140, 140)) < 0.03).astype(np.uint8)
    image[noise == 1] = (235, 235, 235)
    cv2.line(image, (70, 30), (70, 110), (245, 245, 245), 5)
    cv2.line(image, (30, 70), (110, 70), (245, 245, 245), 5)
    box = glyph_box(cv2, np, _grayscale(image))
    assert box is not None
    left, top, right, bottom = box
    assert 10 <= right - left <= 120 and 10 <= bottom - top <= 120
