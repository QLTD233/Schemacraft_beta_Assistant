"""Nested ROI helpers: duplicate / snap / parent / tree."""

from __future__ import annotations

import pytest

from schemacraft_assistant.tools import roi_tree
from schemacraft_assistant.tools.roi import Region, RoiSet


def make_roi(width: int = 1000, height: int = 800) -> RoiSet:
    return RoiSet(image="shot.png", width=width, height=height)


def test_rect_points_and_inside() -> None:
    assert roi_tree.rect_points((10, 20, 30, 40)) == (
        (10, 20),
        (40, 20),
        (40, 60),
        (10, 60),
    )
    assert roi_tree.box_inside((20, 30, 10, 10), (10, 20, 100, 60))
    assert not roi_tree.box_inside((0, 30, 10, 10), (10, 20, 100, 60))


def test_duplicate_goes_right_then_below() -> None:
    roi = make_roi(width=300)
    source = roi.add(Region("card", roi_tree.rect_points((10, 20, 100, 60)), kind="rect"))
    copy = roi_tree.duplicate(roi, "card", gap=8)
    assert copy.bbox == (118, 20, 100, 60)
    assert copy.parent == source.parent
    assert copy.name == "card_1"

    roi.width = 200
    below = roi_tree.duplicate(roi, "card", gap=8)
    assert below.bbox[1] == 20 + 60 + 8


def test_duplicate_uses_prefix() -> None:
    roi = make_roi()
    roi.add(Region("card_a", roi_tree.rect_points((10, 20, 100, 60)), kind="rect"))
    copy = roi_tree.duplicate(roi, "card_a", prefix="persona")
    assert copy.name.startswith("persona")


def test_snap_pulls_edges() -> None:
    anchor = (100, 100, 120, 80)
    drawn = ((103, 105), (218, 105), (218, 182), (103, 182))
    snapped = roi_tree.snap(drawn, anchor, tolerance=12)
    x, y, w, h = roi_tree.bbox_of(snapped)
    assert (x, y) == (100, 100)
    assert (w, h) == (120, 80)


def test_parent_requires_containment() -> None:
    roi = make_roi()
    roi.add(Region("card", roi_tree.rect_points((50, 50, 200, 120)), kind="rect"))
    roi.add(Region("badge", roi_tree.rect_points((60, 60, 40, 30)), kind="rect"))
    roi.add(Region("label", roi_tree.rect_points((400, 400, 40, 30)), kind="rect"))

    roi_tree.set_parent(roi, "badge", "card")
    assert roi.get("badge").parent == "card"
    with pytest.raises(ValueError):
        roi_tree.set_parent(roi, "label", "card")
    with pytest.raises(ValueError):
        roi_tree.set_parent(roi, "card", "badge")


def test_tree_orders_children() -> None:
    roi = make_roi()
    roi.add(Region("card", roi_tree.rect_points((50, 50, 200, 120)), kind="rect"))
    roi.add(Region("badge", roi_tree.rect_points((60, 60, 40, 30)), kind="rect", parent="card"))
    roi.add(Region("label", roi_tree.rect_points((300, 300, 80, 20)), kind="rect"))

    order = [(level, region.name) for level, region in roi_tree.tree(roi)]
    assert order[0] == (0, "card")
    assert order[1] == (1, "badge")
    assert order[2] == (0, "label")
    assert roi_tree.depth(roi, "badge") == 1


def test_snap_translation_aligns_edges() -> None:
    from schemacraft_assistant.tools.roi_tree import snap_translation

    roi = RoiSet(image="x.png", width=400, height=400)
    roi.add(Region("a", ((0, 0), (40, 0), (40, 40), (0, 40)), kind="rect"))
    roi.add(Region("b", ((36, 60), (76, 60), (76, 100), (36, 100)), kind="rect"))
    dx, dy = snap_translation(roi, "b", 8, 0, tolerance=12)
    assert dx == 4  # b.left 36+8=44 -> snap to a.right 40
    assert dy == 0


def test_move_with_children_moves_subtree() -> None:
    from schemacraft_assistant.tools.roi_tree import move_with_children

    roi = RoiSet(image="x.png", width=400, height=400)
    roi.add(Region("card", ((10, 10), (110, 10), (110, 90), (10, 90)), kind="rect"))
    roi.add(Region("persona", ((20, 20), (60, 20), (60, 50), (20, 50)), kind="rect", parent="card"))
    roi.add(Region("slot", ((70, 20), (100, 20), (100, 50), (70, 50)), kind="rect", parent="card"))
    assert move_with_children(roi, "card", 15, -5) == ["card", "persona", "slot"]
    assert roi.get("card").bbox == (25, 5, 100, 80)
    assert roi.get("persona").bbox == (35, 15, 40, 30)


def test_snap_points_keeps_polygon_shape() -> None:
    from schemacraft_assistant.tools.roi_tree import snap_points

    polygon = ((0, 0), (20, 4), (40, 0), (44, 20), (0, 20), (0, 10))
    snapped = snap_points(polygon, (0, 0, 44, 20), tolerance=12)
    assert len(snapped) == 6
    assert snapped[0] == (0, 0)
    assert snapped[3] == (44, 20)
