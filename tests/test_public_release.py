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


def test_preset_is_complete_and_never_overwrites_user(tmp_path, monkeypatch):
    source = Path("data/strategy/base/黑堂挂机.json")
    preset = tmp_path / source
    preset.parent.mkdir(parents=True)
    preset.write_bytes(source.read_bytes())
    ids = [i["id"] for i in json.loads(preset.read_bytes())["identities"]]
    assert sorted(ids) == sorted(c.identity_id for c in load_choices())
    monkeypatch.setenv("SCHEMACRAFT_ROOT", str(tmp_path))
    paths.install_defaults()
    dest = tmp_path / "data/strategy/weights/identities/黑堂挂机.json"
    assert dest.read_bytes() == preset.read_bytes()
    dest.write_bytes(b"custom")
    paths.install_defaults()
    assert dest.read_bytes() == b"custom"
