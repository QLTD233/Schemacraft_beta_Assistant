from unittest.mock import Mock

import pytest

from schemacraft_assistant.tools import app_gui as gui


@pytest.mark.parametrize("paused,pending,button", [
    (False, False, "启动"), (True, False, "继续"), (False, True, "恢复"), (True, True, "恢复"),
])
def test_clear_resume(tmp_path, monkeypatch, paused, pending, button):
    monkeypatch.setenv("SCHEMACRAFT_RUN_DIR", str(tmp_path))
    app = Mock(_process=None)
    app._refresh_resume.side_effect = lambda: gui.AppWindow._refresh_resume(app)
    confirm = Mock(return_value=False)
    monkeypatch.setattr(gui.messagebox, "askyesno", confirm)
    current = tmp_path / "current.json"
    current.write_bytes(b"unchanged")
    for path, exists in [(gui.checkpoint(), paused), (gui.journal.pending(), pending)]:
        if exists:
            path.write_bytes(b"record")
    app._refresh_resume()
    app._run_text.set.assert_called_with(button)
    assert app._discard.pack.called == (paused or pending)
    gui.AppWindow._discard_pause(app)
    assert gui.checkpoint().exists() == paused
    assert gui.journal.pending().exists() == pending
    confirm.return_value = True
    app._process = Mock()
    gui.AppWindow._discard_pause(app)
    assert gui.checkpoint().exists() == paused
    assert gui.journal.pending().exists() == pending
    app._process = None
    app._discard.reset_mock()
    gui.AppWindow._discard_pause(app)
    assert not gui.checkpoint().exists() and not gui.journal.pending().exists()
    assert current.read_bytes() == b"unchanged"
    app._run_text.set.assert_called_with("启动")
    app._discard.pack_forget.assert_called_once()
    app._discard.pack.assert_not_called()
