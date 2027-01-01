from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from schemacraft_assistant.capture import input as mouse
from schemacraft_assistant.capture import recovery
from schemacraft_assistant.capture.frame import Frame
from schemacraft_assistant.flow import elite, session


@pytest.mark.parametrize("w,h", [(2560, 1440), (1920, 1080), (1600, 900), (1280, 720)])
def test_one_coordinate_conversion(monkeypatch, w, h):
    raw = Frame(w, h, bytes(w*h*3))
    win = SimpleNamespace(info=SimpleNamespace(client_size=(w, h)), _grab_raw=lambda: raw)
    gesture = Mock()
    monkeypatch.setattr(mouse, "_gesture", gesture)
    with recovery.monitoring(print):
        guard = recovery.current_guard()
        monkeypatch.setattr(guard, "attach", lambda _: None)
        assert recovery.capture(win).size == (2560, 1440)
        session._click_scaled(win, 1280, 720)
        gesture.assert_called_once_with(win, w/2, h/2, hold=.04)
        assert (guard.previous.x, guard.previous.y) == (1280, 720)
        mouse.drag(win, 640, 360, 1920, 1080)
        gesture.assert_called_with(win, w/4, h/4, end=(w*.75, h*.75), steps=14, delay=.012)
    assert recovery.capture(win).size == (w, h)


def test_elite_repeat_pair(monkeypatch):
    now = [0.]
    page = ["main"]
    monkeypatch.setattr(recovery, "active_time", lambda: now[0])
    monkeypatch.setattr("time.sleep", lambda _: None)
    monkeypatch.setattr("schemacraft_assistant.flow.replace.read_replace_dialog", lambda _: None)
    calls = []
    def click(x, y):
        calls.append((x, y))
        if now[0] == 20:
            page[0] = "next"
    read = elite.retry_pair(lambda: page[0], lambda f: f == "main", click, (1, 2), (3, 4), print)
    for now[0] in (0, 5, 9, 10, 14, 15, 20, 25):
        read()
    assert calls == [(1, 2), (3, 4)] * 2 + [(1, 2)]
