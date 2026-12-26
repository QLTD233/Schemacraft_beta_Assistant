"""Tests for the dark node detectors (grey and passed nodes)."""

from __future__ import annotations

from typing import Any

import numpy as np
import pytest

cv2 = pytest.importorskip("cv2")

from schemacraft_assistant.model.enums import NodeState  # noqa: E402
from schemacraft_assistant.perception.darknodes import (  # noqa: E402
    MAP_BOUNDS,
    GlyphTemplates,
    _lattice_ok,
    _ring_mask,
    _splash_state,
    _stamp_score,
    find_gray_nodes,
    find_passed_nodes,
    load_diamond_template,
)
from schemacraft_assistant.perception.mapscan import MapNode  # noqa: E402


def test_ring_mask_is_a_thin_rhombus() -> None:
    mask = _ring_mask(cv2, np, 130)
    assert mask.shape == (130, 130)
    on = np.argwhere(mask > 0)
    assert 1500 < len(on) < 6000
    assert mask[0, 0] == 0 and mask[129, 129] == 0
    assert mask[65, 4] > 0 or mask[4, 65] > 0


def test_lattice_ok_snaps_to_the_grid() -> None:
    assert _lattice_ok(MapNode(0, 300.0, 200.0, 90), (0.0, 0.0), 100.0, 0.35)
    assert not _lattice_ok(MapNode(0, 345.0, 200.0, 90), (0.0, 0.0), 100.0, 0.35)
    assert _lattice_ok(MapNode(0, 345.0, 200.0, 90), None, None, 0.35)


def test_splash_state_uses_the_blue_channel() -> None:
    blue = np.zeros((40, 40, 3), np.uint8)
    blue[:, :] = (215, 120, 110)
    assert _splash_state(np, cv2, blue, MapNode(0, 20, 20, 30)) is NodeState.REACHABLE
    grey = np.zeros((40, 40, 3), np.uint8)
    grey[:, :] = (92, 84, 80)
    assert _splash_state(np, cv2, grey, MapNode(0, 20, 20, 30)) is NodeState.KNOWN


def test_stamp_score_finds_the_stamp_at_its_offset() -> None:
    _template, _mask, stamp, stamp_mask = load_diamond_template(cv2, np)
    assert stamp is not None and stamp_mask is not None
    gray = np.full((200, 200), 70, np.uint8)
    x, y = 100.0, 100.0
    width, height = stamp.shape[1], stamp.shape[0]
    left = round(x - 2 - width / 2)
    top = round(y + 8 - height / 2)
    gray[top : top + height, left : left + width] = stamp
    assert _stamp_score(np, cv2, gray, x, y, 1.0, stamp, stamp_mask) > 0.95
    assert _stamp_score(np, cv2, np.full_like(gray, 70), x, y, 1.0, stamp, stamp_mask) < 0.3


def test_find_passed_nodes_needs_the_stamp(tmp_path) -> None:
    gray = np.full((400, 400), 80, np.uint8)
    template, mask, stamp, stamp_mask = load_diamond_template(cv2, np)
    scaled = cv2.resize(template, None, fx=1.0, fy=1.0)
    left, top = 60, 60
    gray[top : top + scaled.shape[0], left : left + scaled.shape[1]] = scaled
    found = find_passed_nodes(
        np,
        cv2,
        gray,
        template=template,
        mask=mask,
        stamp=stamp,
        stamp_mask=stamp_mask,
        scales=(1.0,),
    )
    assert found == []


def test_find_gray_nodes_matches_a_dull_icon(tmp_path) -> None:
    cross = np.zeros((48, 48), np.uint8)
    cv2.rectangle(cross, (18, 4), (30, 44), 235, -1)
    cv2.rectangle(cross, (4, 18), (44, 30), 235, -1)
    cv2.imwrite(str(tmp_path / "gray_rest.png"), cross)

    bgr = np.full((400, 600, 3), 60, np.uint8)
    cv2.circle(bgr, (200, 200), 55, (84, 76, 72), -1)
    roi = bgr[200 - 24 : 200 + 24, 200 - 24 : 200 + 24]
    roi[:] = np.maximum(roi, cross[:, :, None])

    glyphs = GlyphTemplates(tmp_path)
    nodes = find_gray_nodes(np, cv2, bgr, glyphs, threshold=0.55)
    hits = [node for node in nodes if abs(node.x - 200) < 8 and abs(node.y - 200) < 8]
    assert hits, nodes
    assert hits[0].icon == "rest"
    assert hits[0].state is NodeState.KNOWN


def test_map_bounds_are_sane() -> None:
    left, top, right, bottom = MAP_BOUNDS
    assert left < right and top < bottom
    assert right < 2560 and bottom < 1440


def _canvas(cv2: Any, np: Any) -> Any:
    return np.full((600, 900, 3), 40, dtype=np.uint8)


def test_boss_without_line_is_hint() -> None:
    import cv2 as _cv2
    import numpy as _np

    from schemacraft_assistant.model.enums import NodeState
    from schemacraft_assistant.perception.darknodes import drop_boss_hints
    from schemacraft_assistant.perception.mapscan import MapNode

    img = _canvas(_cv2, _np)
    node = MapNode(id=0, x=300.0, y=300.0, size=150, state=NodeState.KNOWN, icon="boss", confidence=0.9)
    kept = drop_boss_hints(_np, _cv2, img, [node], step=200.0)
    assert kept == []


def test_boss_with_line_is_kept() -> None:
    import cv2 as _cv2
    import numpy as _np

    from schemacraft_assistant.model.enums import NodeState
    from schemacraft_assistant.perception.darknodes import drop_boss_hints
    from schemacraft_assistant.perception.mapscan import MapNode

    img = _canvas(_cv2, _np)
    _cv2.line(img, (300, 300), (500, 300), (255, 80, 60), 8)
    node = MapNode(id=0, x=300.0, y=300.0, size=150, state=NodeState.KNOWN, icon="boss", confidence=0.9)
    kept = drop_boss_hints(_np, _cv2, img, [node], step=200.0)
    assert kept == [node]
