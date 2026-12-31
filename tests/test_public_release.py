"""公开版设置兼容性与内置方案检查。"""
import json
import tomllib
from pathlib import Path

from schemacraft_assistant import __version__
from schemacraft_assistant.app import paths
from schemacraft_assistant.app.config import AppConfig
from schemacraft_assistant.app.options import load_choices


def test_release_version_and_language():
    project = tomllib.loads(Path("pyproject.toml").read_text("utf8"))
    assert __version__ == project["project"]["version"]
    assert len(__version__.split(".")) == 4
    assert AppConfig.from_dict({}).to_dict()["game_language"] == "中文"


def test_preset_is_complete_and_refreshed(tmp_path, monkeypatch):
    source = Path("data/strategy/base/【默认】黑堂挂机.json")
    preset = tmp_path / source
    preset.parent.mkdir(parents=True)
    preset.write_bytes(source.read_bytes())
    ids = [i["id"] for i in json.loads(preset.read_bytes())["identities"]]
    assert sorted(ids) == sorted(c.identity_id for c in load_choices())
    monkeypatch.setenv("SCHEMACRAFT_ROOT", str(tmp_path))
    paths.install_defaults()
    dest = tmp_path / "data/strategy/weights/identities/【默认】黑堂挂机.json"
    assert dest.read_bytes() == preset.read_bytes()
    custom = dest.with_name("我的方案.json")
    custom.write_bytes(b"custom")
    dest.write_bytes(b"custom")
    paths.install_defaults()
    assert dest.read_bytes() == preset.read_bytes()
    assert custom.read_bytes() == b"custom"


def test_incremental_preserves_existing_weights_and_ego_order(tmp_path, monkeypatch):
    from schemacraft_assistant.app.strategy import STANDARD, strategy_dir

    monkeypatch.setenv("SCHEMACRAFT_ROOT", str(tmp_path))
    base = tmp_path / "data/strategy/base/default.json"
    base.parent.mkdir(parents=True)
    base.write_bytes(Path("data/strategy/base/default.json").read_bytes())
    paths.install_defaults()
    for kind in ("identities", "egos"):
        folder = strategy_dir(tmp_path, kind)
        src = folder / f"{STANDARD}.json"
        custom = folder / "mine.json"
        data = json.loads(src.read_bytes())
        total = len(data[kind])
        rows = data[kind] = data[kind][3:5][::-1]
        if kind == "identities":
            rows[0]["weight"] = 9
        else:
            data["ego_priority"] = rows[:1]
        custom.write_text(json.dumps(data), encoding="utf8")
        paths.install_defaults()
        merged = json.loads(custom.read_bytes())
        assert len(merged[kind]) == total
        assert merged[kind][:2] == rows
        if kind == "egos":
            assert merged["ego_priority"] == rows[:1]
        previous = custom.read_bytes()
        paths.install_defaults()
        assert custom.read_bytes() == previous


def test_clear_failure_files_only(tmp_path):
    from schemacraft_assistant.app.diagnostics import clear_failures

    folder = tmp_path / "failures"
    entry = folder / "20261231_123456_000000_123"
    entry.mkdir(parents=True)
    for name in ("run.log", "screen.png", "mine.png"):
        (entry / name).touch()
    assert clear_failures(folder) == 2
    assert (entry / "mine.png").exists()
    assert clear_failures(folder) == 0
