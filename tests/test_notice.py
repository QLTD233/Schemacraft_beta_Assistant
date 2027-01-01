import tkinter as tk
from tkinter import ttk

import pytest

from schemacraft_assistant.tools import app_gui as gui


def test_notice_and_resolution(tmp_path, monkeypatch):
    monkeypatch.setattr(tk, "_default_root", None)
    try:
        app = gui.AppWindow(config_path=tmp_path / "cfg.json", scenario_root=tmp_path, window_title="", class_name="")
    except tk.TclError as exc:
        pytest.skip(str(exc))
    monkeypatch.setattr(gui, "ROOT", tmp_path)

    def find(widget, kind):
        for child in widget.winfo_children():
            if isinstance(child, kind):
                yield child
            yield from find(child, kind)

    try:
        app.update()
        app._show_notice(automatic=True)
        dialog = next(find(app, tk.Toplevel))
        next(find(dialog, ttk.Checkbutton)).invoke()
        next(find(dialog, ttk.Button)).invoke()
        app._show_notice(automatic=True)
        assert not list(find(app, tk.Toplevel))
        monkeypatch.setattr(gui, "NOTICE_ID", "next")
        app._show_notice(automatic=True)
        dialog = next(find(app, tk.Toplevel))
        assert not next(find(dialog, ttk.Checkbutton)).instate(["selected"])
        next(find(dialog, ttk.Button)).invoke()
        for size, label in gui.RESOLUTION_LABELS.items():
            assert ("未测试" in label) == (size != "2560×1440")
            app._resolution.set(label)
            assert app._collect().resolution == size
    finally:
        app.destroy()
