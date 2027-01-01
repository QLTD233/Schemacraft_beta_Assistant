from hashlib import sha256
from io import BytesIO

import pytest

from schemacraft_assistant.app import updater as u


def metadata(full, delta=None):
    return {"tag_name": "v0.1.1", "assets": [
        {"name": k, "size": len(v), "digest": "sha256:" + sha256(v).hexdigest()}
        for k, v in [(u.EXE, full), *(delta or [])]
    ]}


def test_versions_and_full(tmp_path, monkeypatch):
    old = tmp_path / u.EXE
    old.write_bytes(b"old")
    new = b"new"
    assert not u.select_release(metadata(new), old, "0.1.1.7")
    assert not u.select_release(metadata(new), old, "0.1.10.0")
    r = u.select_release(metadata(new), old, "0.1.0.9")
    assert r and not r.delta
    monkeypatch.setattr(u, "_open", lambda _: BytesIO(b"bad"))
    with pytest.raises(ValueError, match="下载校验失败"):
        u.stage(old, r)
    assert old.read_bytes() == b"old"
    monkeypatch.setattr(u, "_open", lambda _: BytesIO(new))
    ready = u.stage(old, r)
    assert ready.read_bytes() == new
    monkeypatch.setattr(u, "launch", lambda *_: None)
    u.install(ready, r.base)
    assert old.read_bytes() == new
    assert (tmp_path / (u.EXE + ".bak")).read_bytes() == b"old"


def test_delta_and_rollback(tmp_path, monkeypatch):
    old = tmp_path / u.EXE
    original = b"a" * 100
    old.write_bytes(original)
    name = f"update-{u.digest(old)}.scd"
    delta = u.MAGIC + u.BLOCK.pack(b"C", 0, 100) + u.BLOCK.pack(b"D", 0, 1) + b"x"
    monkeypatch.setattr(u, "_open", lambda _: BytesIO(delta))
    r = u.select_release(metadata(original + b"y", [(name, delta)]), old, "0.1.0")
    with pytest.raises(ValueError, match="增量合成结果校验失败"):
        u.stage(old, r)
    r = u.select_release(metadata(original + b"x", [(name, delta)]), old, "0.1.0")
    assert r.delta
    ready = u.stage(old, r)
    assert ready.read_bytes() == original + b"x"

    def fail(*args):
        raise OSError()

    monkeypatch.setattr(u, "launch", fail)
    with pytest.raises(OSError):
        u.install(ready, r.base)
    assert old.read_bytes() == original


def test_no_digest_rejected(tmp_path):
    old = tmp_path / u.EXE
    old.write_bytes(b"old")
    data = metadata(b"new")
    del data["assets"][0]["digest"]
    with pytest.raises(ValueError, match="校验值"):
        u.select_release(data, old, "0.1.0")


def test_update_deferred_until_idle(monkeypatch, tmp_path):
    from unittest.mock import Mock

    from schemacraft_assistant.tools import app_gui as gui

    app = Mock()
    app._process = Mock(pid=123)
    app._stopped = False
    app._release = Mock(tag="v0.1.2")
    app._end_update.side_effect = lambda text: gui.AppWindow._end_update(app, text)
    app._restart_updated.side_effect = lambda: gui.AppWindow._restart_updated(app)
    monkeypatch.setenv("SCHEMACRAFT_RUN_DIR", str(tmp_path))
    monkeypatch.setattr(gui, "pause_request", lambda pid: tmp_path / str(pid))
    monkeypatch.setattr(gui.sys, "frozen", True, raising=False)
    monkeypatch.setattr(gui.sys, "executable", str(tmp_path / u.EXE))
    confirm = Mock(return_value=False)
    monkeypatch.setattr(gui.messagebox, "askyesno", confirm)
    release = u.Release("v0.1.2", u.Asset(u.EXE, 123, "a"), None, "b")
    gui.AppWindow._offer_update(app, release)
    app._update_button.configure.assert_called_with(state="normal", text="更新")
    assert "v0.1.2" in app._log.call_args.args[0]
    gui.AppWindow._downloaded(app, tmp_path / "ready.exe")
    confirm.assert_not_called()
    app._process.terminate.assert_not_called()
    gui.AppWindow._script_finished(app, gui.PAUSED)
    confirm.assert_called_once()
    app._update_button.configure.assert_called_with(text="重启更新", state="normal")
    app.destroy.assert_not_called()


def test_cross_version_download_and_progress(tmp_path, monkeypatch):
    exe = tmp_path / u.EXE
    original = b"a" * 200
    exe.write_bytes(original)
    blobs = {}
    history = []
    data = original
    for n in (2, 3):
        patch = u.MAGIC + u.BLOCK.pack(b"C", 0, len(data)) + u.BLOCK.pack(b"D", 0, 1) + bytes([n])
        name = f"update-{sha256(data).hexdigest()}.scd"
        blobs[name] = patch
        data += bytes([n])
        history.append(dict(metadata(data, [(name, patch)]), tag_name=f"v0.1.{n}"))
    latest = u.select_release(history[-1], exe, "0.1.1")
    assert not latest.delta
    assert u.with_history(latest, history[1:], "0.1.1") == latest
    plan = u.with_history(latest, history[::-1], "0.1.1")
    assert len(plan.previous) == 1
    assert plan.download_size == sum(map(len, blobs.values())) < len(data)
    monkeypatch.setattr(u, "_open", lambda url: BytesIO(blobs[url.rsplit("/", 1)[1]]))
    events = []
    ready = u.stage(exe, plan, lambda *args: events.append(args))
    assert ready.read_bytes() == data
    assert exe.read_bytes() == original
    assert events[-1][:2] == (plan.download_size, plan.download_size)
    assert [e[0] for e in events] == sorted(e[0] for e in events)
    ready.unlink()
    blobs[name] = b"!" * len(patch)
    with pytest.raises(ValueError, match="下载校验失败"):
        u.stage(exe, plan)
    assert exe.read_bytes() == original and not ready.exists()
