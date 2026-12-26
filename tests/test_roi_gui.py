"""The full-image ROI annotator: constructs, exports, saves (skipped headless)."""

from __future__ import annotations

from pathlib import Path

import pytest

from schemacraft_assistant.capture.frame import Frame
from schemacraft_assistant.tools.roi import Region, RoiSet


def gradient_frame(width: int = 120, height: int = 80) -> Frame:
    pixels = bytearray()
    for y in range(height):
        for x in range(width):
            pixels += bytes((x * 2 % 256, y * 3 % 256, (x + y) % 256))
    return Frame(width, height, bytes(pixels))


def test_app_constructs_and_exports(tmp_path: Path, tk_window) -> None:
    pytest.importorskip("PIL.Image")
    from schemacraft_assistant.tools.roi_gui import RoiApp

    sidecar = tmp_path / "shot.png.roi.json"
    app = RoiApp(tk_window, gradient_frame(), sidecar=sidecar, source={"kind": "test"})
    region = Region("node_event_0", ((10, 10), (30, 10), (30, 30), (10, 30)))
    app.roiset.add(region)

    app.export_all()
    app.save()

    assert sidecar.exists()
    assert (tmp_path / "templates" / "node_event_0.png").exists()

    loaded = RoiSet.load(sidecar)
    assert loaded.names() == ["node_event_0"]
    assert loaded.get("node_event_0").template == "templates/node_event_0.png"


def test_image_mode_cannot_recapture(tmp_path: Path, tk_window) -> None:
    pytest.importorskip("PIL.Image")
    from schemacraft_assistant.tools.roi_gui import RoiApp

    app = RoiApp(tk_window, gradient_frame(), sidecar=tmp_path / "shot.png.roi.json", source={"kind": "test"})
    app.recapture()
    assert "图片模式" in app._status.get()  # type: ignore[attr-defined]


def test_duplicate_and_nest_regions(tmp_path: Path, tk_window) -> None:
    pytest.importorskip("PIL.Image")
    from schemacraft_assistant.tools.roi import Region
    from schemacraft_assistant.tools.roi_gui import RoiApp

    app = RoiApp(tk_window, gradient_frame(300, 200), sidecar=tmp_path / "shot.png.roi.json", source={"kind": "test"})
    app.roiset.add(Region("card", ((10, 10), (110, 10), (110, 70), (10, 70)), kind="rect"))
    app.roiset.add(Region("badge", ((20, 20), (60, 20), (60, 50), (20, 50)), kind="rect", parent="card"))
    app.selected = "card"
    app.duplicate_selected()

    copy = app.roiset.get("card_1")
    assert copy is not None
    assert copy.bbox == (118, 10, 100, 60)

    app.selected = "card"
    app.nest_selected()
    assert app.roiset.get("badge").parent == "card"

    app.selected = "badge"
    app.unnest_selected()
    assert app.roiset.get("badge").parent == ""


def test_save_writes_parent_boxes(tmp_path: Path, tk_window) -> None:
    pytest.importorskip("PIL.Image")
    import json

    from schemacraft_assistant.tools.roi import Region
    from schemacraft_assistant.tools.roi_gui import RoiApp

    app = RoiApp(tk_window, gradient_frame(300, 200), sidecar=tmp_path / "shot.png.roi.json", source={"kind": "test"})
    app.roiset.add(Region("card", ((10, 10), (110, 10), (110, 70), (10, 70)), kind="rect"))
    app.roiset.add(Region("badge", ((20, 20), (60, 20), (60, 50), (20, 50)), kind="rect", parent="card"))
    app.save()

    payload = json.loads((tmp_path / "parent_boxes.json").read_text("utf-8"))
    names = [box["name"] for box in payload["boxes"]]
    assert names == ["card"]
    assert payload["boxes"][0]["box"] == [10, 10, 100, 60]

    children = json.loads((tmp_path / "child_boxes.json").read_text("utf-8"))["children"]
    assert [child["name"] for child in children] == ["badge"]
    assert children[0]["box"] == [10, 10, 40, 30]


def test_import_image_switches_sidecar(tmp_path: Path, tk_window) -> None:
    pytest.importorskip("PIL.Image")
    from schemacraft_assistant.capture.frame import Frame
    from schemacraft_assistant.tools.roi_gui import RoiApp

    app = RoiApp(tk_window, gradient_frame(120, 80), sidecar=tmp_path / "a.png.roi.json", source={"kind": "test"})
    image = tmp_path / "b.png"
    Frame(64, 48, gradient_frame(64, 48).pixels or b"").save(image)
    app.import_image(image)

    assert app.image_path == image
    assert app.sidecar == tmp_path / "b" / "b.png.roi.json"
    assert (app.frame.width, app.frame.height) == (64, 48)
    assert app.roiset.width == 64


def test_rename_selected_updates_children_and_templates(tmp_path: Path, tk_window) -> None:
    pytest.importorskip("PIL.Image")
    from schemacraft_assistant.tools.roi_gui import RoiApp

    sidecar = tmp_path / "shot.png.roi.json"
    app = RoiApp(tk_window, gradient_frame(), sidecar=sidecar, source={"kind": "test"})
    parent = Region("card", ((10, 5), (110, 5), (110, 70), (10, 70)), kind="rect")
    child = Region(
        "persona", ((20, 15), (60, 15), (60, 45), (20, 45)), kind="rect", parent="card"
    )
    app.roiset.add(parent)
    app.roiset.add(child)
    app.export_all()
    app.save()
    assert (tmp_path / "templates" / "card.png").exists()

    app.selected = "card"
    app.name_var.set("默尔索 LCB 罪人")
    app.rename_selected()

    renamed = app.roiset.get("默尔索_LCB_罪人")
    assert renamed is not None
    assert app.selected == "默尔索_LCB_罪人"
    assert app.roiset.get("persona").parent == "默尔索_LCB_罪人"
    assert (tmp_path / "templates" / "默尔索_LCB_罪人.png").exists()
    assert not (tmp_path / "templates" / "card.png").exists()


def test_rename_selected_suffixes_duplicate_names(tmp_path: Path, tk_window) -> None:
    pytest.importorskip("PIL.Image")
    from schemacraft_assistant.tools.roi_gui import RoiApp

    sidecar = tmp_path / "shot.png.roi.json"
    app = RoiApp(tk_window, gradient_frame(), sidecar=sidecar, source={"kind": "test"})
    app.roiset.add(Region("card", ((10, 10), (60, 10), (60, 50), (10, 50)), kind="rect"))
    app.roiset.add(Region("other", ((70, 10), (110, 10), (110, 50), (70, 50)), kind="rect"))
    app.selected = "other"
    app.name_var.set("card")
    app.rename_selected()
    assert app.roiset.get("card_1") is not None
    assert app.selected == "card_1"


def test_border_drag_moves_region_and_children(tmp_path: Path, tk_window) -> None:
    pytest.importorskip("PIL.Image")
    from schemacraft_assistant.tools.roi_gui import RoiApp

    sidecar = tmp_path / "shot.png.roi.json"
    app = RoiApp(tk_window, gradient_frame(), sidecar=sidecar, source={"kind": "test"})
    card = Region("card", ((10, 5), (110, 5), (110, 70), (10, 70)), kind="rect")
    persona = Region(
        "persona", ((20, 15), (60, 15), (60, 45), (20, 45)), kind="rect", parent="card"
    )
    app.roiset.add(card)
    app.roiset.add(persona)
    app.export_all()

    assert app._border_hit(10, 30) is not None
    assert app._border_hit(30, 60) is None

    app.move_snap_var.set(False)
    app._begin_move(app.roiset.get("card"), 10, 30)
    app._move_by(30, 20)
    app._end_move()

    assert app.roiset.get("card").bbox == (40, 25, 100, 65)
    assert app.roiset.get("persona").bbox == (50, 35, 40, 30)
    assert (tmp_path / "templates" / "card.png").exists()


def test_escape_cancels_drag(tmp_path: Path, tk_window) -> None:
    pytest.importorskip("PIL.Image")
    from schemacraft_assistant.tools.roi_gui import RoiApp

    sidecar = tmp_path / "shot.png.roi.json"
    app = RoiApp(tk_window, gradient_frame(), sidecar=sidecar, source={"kind": "test"})
    app.roiset.add(Region("card", ((10, 5), (110, 5), (110, 70), (10, 70)), kind="rect"))
    app._begin_move(app.roiset.get("card"), 10, 30)
    app.move_snap_var.set(False)
    app._move_by(25, 10)
    app._cancel_move()
    assert app.roiset.get("card").bbox == (10, 5, 100, 65)


def test_polygon_child_keeps_all_points(tmp_path: Path, tk_window) -> None:
    pytest.importorskip("PIL.Image")
    from types import SimpleNamespace

    from schemacraft_assistant.tools.roi_gui import RoiApp

    sidecar = tmp_path / "shot.png.roi.json"
    app = RoiApp(tk_window, gradient_frame(), sidecar=sidecar, source={"kind": "test"})
    parent = Region("card", ((5, 5), (115, 5), (115, 75), (5, 75)), kind="rect")
    app.roiset.add(parent)
    app.selected = "card"
    app.name_var.set("persona")
    app.mode_var.set("polygon")
    app.mode = "polygon"

    points = [(20, 10), (40, 12), (60, 10), (58, 30), (30, 34)]
    for x, y in points:
        cx, cy = app._canvas_xy(x, y)[0], app._canvas_xy(x, y)[1]
        app._on_left_click(SimpleNamespace(x=cx, y=cy))
    assert len(app.draft) == 5
    app._finish_polygon()

    region = app.roiset.get("persona")
    assert region is not None
    assert len(region.points) == 5
    assert region.parent == "card"


def test_app_merges_string_source_sidecar(tmp_path: Path, tk_window) -> None:
    pytest.importorskip("PIL.Image")
    from schemacraft_assistant.tools.roi_gui import RoiApp

    sidecar = tmp_path / "shot.png.roi.json"
    sidecar.write_text(
        '{"schema": "schemacraft.roi/1", "image": "shot.png", "width": 120, '
        '"height": 80, "source": "shots/shot.png", "regions": []}',
        encoding="utf-8",
    )
    app = RoiApp(tk_window, gradient_frame(), sidecar=sidecar, source={"kind": "test"})
    assert app.roiset.source["kind"] == "test"
    assert app.roiset.source["image"] == "shots/shot.png"


def test_import_image_uses_workspace_sidecar(tmp_path: Path, tk_window) -> None:
    pytest.importorskip("PIL.Image")
    from PIL import Image

    from schemacraft_assistant.tools.roi_gui import RoiApp

    app = RoiApp(tk_window, gradient_frame(), sidecar=tmp_path / "shot.png.roi.json", source={"kind": "test"})
    image = tmp_path / "shots" / "3_2_1.png"
    image.parent.mkdir(parents=True)
    Image.new("RGB", (120, 80), (30, 30, 30)).save(image)
    app.import_image(image)
    assert app.sidecar == tmp_path / "shots" / "3_2_1" / "3_2_1.png.roi.json"
