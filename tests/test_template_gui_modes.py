"""Selection-mode geometry and hand-painted mask saving (GUI)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from schemacraft_assistant.capture.frame import Frame
from schemacraft_assistant.tools.template_gui import _normalize_rect, square_rect


def test_square_rect_uses_the_shorter_side() -> None:
    assert square_rect(10, 10, 40, 25, 100, 100) == (10, 10, 25, 25)


def test_square_rect_handles_dragging_up_left() -> None:
    assert square_rect(40, 40, 10, 20, 100, 100) == (20, 20, 40, 40)


def test_square_rect_clamps_to_the_image() -> None:
    assert square_rect(0, 0, 500, 500, 100, 80) == (0, 0, 100, 80)


def test_normalize_rect_sorts_and_clamps() -> None:
    assert _normalize_rect(38, 28, -5, 4, 40, 30) == (0, 4, 38, 28)


def _frame() -> Frame:
    width, height = 24, 18
    return Frame(width, height, bytes([30, 30, 30] * (width * height)))


def test_manual_mask_save_records_the_source(tmp_path: Path, tk_window, monkeypatch) -> None:
    pytest.importorskip("PIL")
    import tkinter.messagebox as mb

    from schemacraft_assistant.tools import template_gui
    from schemacraft_assistant.tools.mask_compose import filled_mask

    seen: list[str] = []
    monkeypatch.setattr(mb, "showinfo", lambda *a, **k: seen.append("info"))
    monkeypatch.setattr(mb, "showwarning", lambda *a, **k: seen.append("warn"))
    monkeypatch.setattr(mb, "showerror", lambda *a, **k: seen.append("error"))

    app = template_gui.TemplateApp(tk_window, _frame(), directory=tmp_path, prefix="blue_battle")
    app.rect = (2, 2, 18, 14)
    app.manual_mask = filled_mask(app.frame.width, app.frame.height)
    app.manual_var.set(True)
    app.name_var.set("blue_battle")
    app._save()

    assert seen == ["info"]
    meta = json.loads((tmp_path / "blue_battle.json").read_text(encoding="utf-8"))
    assert meta["masked"] is True
    assert meta["mask_source"] == "manual"
    assert (tmp_path / "blue_battle.mask.png").exists()


def test_import_uses_the_file_dialog(tmp_path: Path, tk_window, monkeypatch) -> None:
    pytest.importorskip("PIL")
    from PIL import Image

    from schemacraft_assistant.tools import template_gui

    source = tmp_path / "shot.png"
    Image.new("RGB", (32, 24), (10, 120, 200)).save(source)
    app = template_gui.TemplateApp(tk_window, _frame(), directory=tmp_path)
    monkeypatch.setattr(
        template_gui.filedialog, "askopenfilename", lambda **kwargs: str(source)
    )
    app._import_image()
    assert (app.frame.width, app.frame.height) == (32, 24)
    assert app.rect is None


def test_save_trims_a_loose_selection_to_the_icon(
    tmp_path: Path, tk_window, monkeypatch
) -> None:
    pytest.importorskip("cv2")
    np = pytest.importorskip("numpy")
    cv2 = pytest.importorskip("cv2")
    import tkinter.messagebox as mb

    from schemacraft_assistant.tools import template_gui

    monkeypatch.setattr(mb, "showinfo", lambda *a, **k: None)
    monkeypatch.setattr(mb, "showwarning", lambda *a, **k: None)
    monkeypatch.setattr(mb, "showerror", lambda *a, **k: None)

    size = 160
    image = np.zeros((size, size, 3), dtype=np.uint8)
    image[:] = (215, 120, 45)  # blue splash
    cv2.line(image, (80, 45), (80, 115), (250, 250, 250), 5)
    cv2.line(image, (45, 80), (115, 80), (250, 250, 250), 5)
    frame = Frame(size, size, image.tobytes())

    app = template_gui.TemplateApp(tk_window, frame, directory=tmp_path, prefix="blue_battle")
    app.rect = (10, 10, size - 10, size - 10)
    app.name_var.set("blue_battle")
    app._save()

    meta = json.loads((tmp_path / "blue_battle.json").read_text(encoding="utf-8"))
    left, top, right, bottom = meta["box"]
    assert right - left < size - 20
    assert bottom - top < size - 20


def test_polygon_save_keeps_only_the_outline(tmp_path: Path, tk_window, monkeypatch) -> None:
    pytest.importorskip("PIL")
    import tkinter.messagebox as mb

    from schemacraft_assistant.tools import template_gui

    monkeypatch.setattr(mb, "showinfo", lambda *a, **k: None)
    monkeypatch.setattr(mb, "showwarning", lambda *a, **k: None)
    monkeypatch.setattr(mb, "showerror", lambda *a, **k: None)

    width, height = 80, 70
    pixels = bytes([40, 40, 40] * (width * height))
    frame = Frame(width, height, pixels)
    app = template_gui.TemplateApp(tk_window, frame, directory=tmp_path, prefix="blue_battle")
    app.mode_var.set("poly")
    app.points = [(40, 20), (60, 40), (40, 60), (20, 40)]
    app.rect = (20, 20, 60, 60)
    app.trim_var.set(True)
    app.name_var.set("blue_poly")
    app._save()

    meta = json.loads((tmp_path / "blue_poly.json").read_text(encoding="utf-8"))
    assert meta["shape"]["kind"] == "polygon"
    assert meta["shape"]["points"][0] == [40, 20]
    assert meta["mask_source"] == "polygon"
    assert meta["size"] == [40, 40]
    from PIL import Image

    saved = Image.open(tmp_path / "blue_poly.png")
    assert saved.mode == "RGBA"
    assert saved.getpixel((0, 0))[3] == 0       # the corner is outside the diamond
    assert saved.getpixel((20, 20))[3] == 255   # the middle of the diamond stays
    assert saved.getpixel((39, 0))[3] == 0
