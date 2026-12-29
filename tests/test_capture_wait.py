from unittest.mock import Mock

import pytest

from schemacraft_assistant.capture import recovery
from schemacraft_assistant.capture.frame import CaptureError, Frame


def test_regrab_then_wait(monkeypatch):
    guard = recovery.Recovery(Mock())
    window = Mock()
    good = Frame(1, 1, b"abc")
    window._grab_raw.side_effect = [CaptureError("empty"), Frame(0, 0), good]
    wait = Mock(return_value=False)
    monkeypatch.setattr(guard.stop, "wait", wait)
    assert guard.read_frame(window) is good
    window.restore_capture.assert_called_once()
    wait.assert_called_once_with(1.0)


def test_timeout_shared_by_watcher_and_main(monkeypatch):
    guard = recovery.Recovery(Mock())
    window = Mock()
    window._grab_raw.side_effect = CaptureError("empty")
    clock = [0.]
    monkeypatch.setattr(recovery.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(guard.stop, "wait", lambda s: clock.__setitem__(0, clock[0]+s))
    for _ in range(2):
        with pytest.raises(CaptureError, match="60 秒"):
            guard.read_frame(window)
    assert clock[0] == guard.paused == 60


def test_center_retry_only_while_dialog_visible(monkeypatch):
    clock = [0.]
    guard = recovery.Recovery(Mock())
    clicks = []
    monkeypatch.setattr(recovery.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(guard.stop, "wait", lambda s: clock.__setitem__(0, clock[0]+s))
    monkeypatch.setattr(recovery, "server_error", lambda _: clock[0] < 20.1)
    monkeypatch.setattr("schemacraft_assistant.capture.input._raw_click",
                        lambda w, x, y: clicks.append((clock[0], x, y)))
    window = Mock()
    window._grab_raw.return_value = Frame(1, 1, b"abc")
    guard.clean(window)
    assert [t for t, x, y in clicks if x == 1280 and y == 934] == [10., 20.]
    assert [t for t, x, y in clicks if x == 1476][:5] == [0., 2., 4., 6., 8.]
    assert clicks[-1] == (20., 1280, 934)


def test_transient_frame_failure_is_silent():
    log = Mock()
    guard = recovery.Recovery(log)
    window = Mock()
    good = Frame(1, 1, b"abc")
    window._grab_raw.side_effect = [CaptureError("empty"), good]
    assert guard.read_frame(window) is good
    log.assert_not_called()
