from __future__ import annotations

import math
from pathlib import Path

import pytest

from schemacraft_assistant.capture.frame import CANONICAL_HEIGHT, CANONICAL_WIDTH, Frame
from schemacraft_assistant.tools.roi import (
    NAME_PRESETS,
    Region,
    RoiSet,
    angle_of,
    bbox_of,
    clamp_point,
    export_template,
    export_templates,
    fit_scale,
    image_to_view,
    next_free_name,
    polygon_contains,
    rotations,
    sidecar_path,
    template_dir,
    view_to_image,
)

SQUARE = ((10, 10), (20, 10), (20, 20), (10, 20))


def test_polygon_contains_includes_the_boundary() -> None:
    assert polygon_contains(SQUARE, 15, 15)
    assert polygon_contains(SQUARE, 10, 15)  # exactly on the left edge
    assert polygon_contains(SQUARE, 20, 20)  # corner
    assert not polygon_contains(SQUARE, 25, 15)
    assert not polygon_contains(SQUARE, 15, 25)


def test_bbox_and_region_geometry() -> None:
    assert bbox_of(SQUARE) == (10, 10, 10, 10)
    region = Region("node_event_0", SQUARE)
    assert region.width == 10 and region.height == 10
    assert region.contains(15, 15)
    moved = region.translated(5, -5)
    assert moved.points[0] == (15, 5)
    assert region.to_dict()["points"][0] == [10, 10]


def test_region_rejects_too_few_points() -> None:
    with pytest.raises(ValueError):
        Region("bad", ((0, 0), (5, 5)))
    with pytest.raises(ValueError):
        Region("", SQUARE)


def test_roiset_roundtrip_and_sidecar(tmp_path: Path) -> None:
    roiset = RoiSet("shot.png", 2560, 1440, source={"kind": "test"})
    roiset.add(Region("node_event_0", SQUARE, note="事件格"))
    path = roiset.save(tmp_path / "shot.png.roi.json")

    loaded = RoiSet.load(path)
    assert loaded.image == "shot.png"
    assert (loaded.width, loaded.height) == (2560, 1440)
    assert loaded.names() == ["node_event_0"]
    assert loaded.get("node_event_0") is not None
    assert loaded.to_dict() == roiset.to_dict()

    assert sidecar_path("a/b.png") == Path("a/b.png.roi.json")
    assert template_dir("a/b.png.roi.json") == Path("a") / "templates"


def test_roiset_accepts_lcwa_shapes() -> None:
    payload = {
        "image": "old.png",
        "width": 1920,
        "height": 1080,
        "shapes": [{"name": "marker_0", "points": [[1, 1], [5, 1], [5, 5]]}],
    }
    roiset = RoiSet.from_dict(payload)
    assert roiset.names() == ["marker_0"]
    assert roiset.canonical == (CANONICAL_WIDTH, CANONICAL_HEIGHT)


def test_roiset_management() -> None:
    roiset = RoiSet("shot.png", 100, 100)
    roiset.add(Region("a", SQUARE))
    with pytest.raises(ValueError):
        roiset.add(Region("a", SQUARE))
    assert roiset.next_name("node_event") == "node_event_1"
    roiset.rename("a", "b")
    assert roiset.names() == ["b"]
    assert roiset.remove("b")
    assert not roiset.remove("b")
    with pytest.raises(KeyError):
        roiset.rename("missing", "x")


def test_next_free_name() -> None:
    assert next_free_name([], "node_event") == "node_event_1"
    assert next_free_name(["node_event_1", "node_event_3"], "node_event") == "node_event_2"


def test_clamp_and_view_transform() -> None:
    assert clamp_point(-4, 3000, 100, 200) == (0, 199)
    assert clamp_point(50.4, 60.6, 100, 100) == (50, 61)

    scale = fit_scale(2560, 1440, 1280, 720, margin=1.0)
    assert scale == pytest.approx(0.5)
    offset = (10.0, 20.0)
    view = image_to_view(100, 200, scale, offset)
    assert view_to_image(view[0], view[1], scale, offset) == pytest.approx((100, 200))


def test_name_presets_have_labels() -> None:
    presets = dict(NAME_PRESETS)
    assert {"node_battle", "node_elite", "node_event", "node_rest", "hud_throws"} <= set(presets)
    assert all(label for label in presets.values())


def gradient_frame(width: int, height: int) -> Frame:
    pixels = bytearray()
    for y in range(height):
        for x in range(width):
            pixels += bytes((x * 6 % 256, y * 6 % 256, (x * y) % 256))
    return Frame(width, height, bytes(pixels))


def test_export_template_crops_and_records_path(tmp_path: Path) -> None:
    frame = gradient_frame(40, 40)
    region = Region("node_event_0", SQUARE)
    directory = tmp_path / "templates"
    directory.mkdir()

    path = export_template(frame, region, directory, sidecar=tmp_path / "shot.png.roi.json")
    assert path.exists()
    assert region.template == "templates/node_event_0.png"
    assert path.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"


def test_export_template_outside_frame_raises(tmp_path: Path) -> None:
    frame = gradient_frame(20, 20)
    region = Region("far", ((100, 100), (120, 100), (120, 120), (100, 120)))
    with pytest.raises(ValueError):
        export_template(frame, region, tmp_path)


def test_export_templates_all(tmp_path: Path) -> None:
    frame = gradient_frame(40, 40)
    roiset = RoiSet("shot.png", 40, 40)
    roiset.add(Region("one", ((2, 2), (10, 2), (10, 10))))
    roiset.add(Region("two", ((20, 20), (30, 20), (30, 30))))
    exported = export_templates(roiset, frame, sidecar=tmp_path / "shot.png.roi.json")
    assert len(exported) == 2
    assert all(path.exists() for path in exported)
    assert roiset.get("one").template == "templates/one.png"


def test_rotations_and_angle() -> None:
    square = rotations(((0, 0), (10, 0), (10, 10), (0, 10)), square=True)
    assert len(square) == 4
    assert angle_of(((0, 0), (10, 0), (10, 10), (0, 10))) == pytest.approx(45.0)
    assert angle_of(((0, 0), (20, 0), (20, 10), (0, 10))) == pytest.approx(
        math.degrees(math.atan2(10, 20))
    )


def test_slug_keeps_cjk() -> None:
    from schemacraft_assistant.tools.roi import _slug

    assert _slug("默尔索 LCB 罪人") == "默尔索_LCB_罪人"
    assert _slug("  card / slot  ") == "card_slot"


def test_roiset_accepts_string_source(tmp_path: Path) -> None:
    sidecar = tmp_path / "shot.png.roi.json"
    sidecar.write_text(
        '{"schema": "schemacraft.roi/1", "image": "shot.png", "width": 10, '
        '"height": 10, "source": "shots/shot.png", "regions": []}',
        encoding="utf-8",
    )
    roiset = RoiSet.load(sidecar)
    assert roiset.source == {"image": "shots/shot.png"}
