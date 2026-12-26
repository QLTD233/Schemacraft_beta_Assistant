"""The frame-selection + mask template GUI (skipped without a display)."""

from __future__ import annotations

from pathlib import Path

import pytest

from schemacraft_assistant.capture.frame import Frame


def _frame() -> Frame:
    width, height = 60, 40
    pixels = bytearray()
    for y in range(height):
        for x in range(width):
            if 20 <= x < 40 and 10 <= y < 30:
                pixels.extend((200, 60, 30))
            else:
                pixels.extend((30, 30, 30))
    return Frame(width, height, bytes(pixels))


def test_save_selection_with_and_without_mask(tmp_path: Path, tk_window, monkeypatch) -> None:
    pytest.importorskip("PIL")
    import tkinter.messagebox as mb

    from schemacraft_assistant.tools import template_gui

    answers: list[str] = []
    monkeypatch.setattr(mb, "showinfo", lambda *a, **k: answers.append("info"))
    monkeypatch.setattr(mb, "showwarning", lambda *a, **k: answers.append("warn"))
    monkeypatch.setattr(mb, "showerror", lambda *a, **k: answers.append("error"))

    app = template_gui.TemplateApp(tk_window, _frame(), directory=tmp_path, prefix="node_event")
    app.rect = (20, 10, 40, 30)
    app.name_var.set("node_event_1")
    app._save()
    app.mask_var.set(True)
    app.name_var.set("node_event_2")
    app._save()

    assert answers == ["info", "info"]
    files = {path.name for path in tmp_path.iterdir()}
    assert {
        "node_event_1.png",
        "node_event_1.json",
        "node_event_2.png",
        "node_event_2.mask.png",
    } <= files


def test_save_without_selection_warns(tmp_path: Path, tk_window, monkeypatch) -> None:
    pytest.importorskip("PIL")
    import tkinter.messagebox as mb

    from schemacraft_assistant.tools import template_gui

    seen: list[str] = []
    monkeypatch.setattr(mb, "showwarning", lambda *a, **k: seen.append("warn"))
    app = template_gui.TemplateApp(tk_window, _frame(), directory=tmp_path)
    app.rect = None
    app._save()
    assert seen == ["warn"]
