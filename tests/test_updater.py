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
