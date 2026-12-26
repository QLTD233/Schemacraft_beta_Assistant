"""The recording GUI: auto-finds the game window and stops on the button."""

from __future__ import annotations

import sys
import time
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="windows only")

pytest.importorskip("cv2")
pytest.importorskip("PIL")


def _pump(root, seconds: float) -> None:
    end = time.perf_counter() + seconds
    while time.perf_counter() < end:
        root.update()
        time.sleep(0.01)


def test_start_and_stop_records_a_clip(tmp_path: Path, tk_window, monkeypatch) -> None:
    from schemacraft_assistant.capture.windows import WindowNotFound, find_window
    from schemacraft_assistant.tools.recorder_gui import RecorderApp

    try:
        find_window()
    except WindowNotFound:
        pytest.skip("LimbusCompany window is not open")

    import tkinter.messagebox as mb

    monkeypatch.setattr(mb, "showwarning", lambda *a, **k: None)
    monkeypatch.setattr(mb, "showerror", lambda *a, **k: None)
    app = RecorderApp(tk_window, output_dir=tmp_path / "recordings", fps=10)
    app._start()
    _pump(tk_window, 1.5)
    app._stop()
    deadline = time.perf_counter() + 30
    while time.perf_counter() < deadline and app.recording:
        tk_window.update()
        time.sleep(0.05)
    finished = app.finished

    assert finished is not None, f"recording did not finish: {app.status_var.get()}"
    assert Path(finished.path).exists()
    assert Path(finished.path).stat().st_size > 0
    assert Path(finished.path).parent.name == "recordings"
