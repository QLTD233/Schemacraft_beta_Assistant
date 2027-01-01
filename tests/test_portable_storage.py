import sys

import pytest

from schemacraft_assistant.app import paths


@pytest.fixture
def install(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(tmp_path / "SchemacraftAssistant.exe"))
    monkeypatch.delenv("SCHEMACRAFT_ROOT", raising=False)
    return tmp_path


def test_foreign_data_untouched(install):
    foreign = install / "userdata"
    foreign.mkdir()
    (foreign / "default-hashes.json").write_text("{}")
    paths.prepare_storage()
    assert paths.root() == install / "SchemacraftAssistantData"
    paths.prepare_storage()
    assert (foreign / "default-hashes.json").read_text() == "{}"


def test_occupied_storage(install):
    occupied = install / "SchemacraftAssistantData"
    occupied.mkdir()
    with pytest.raises(FileExistsError):
        paths.prepare_storage()
    assert not list(occupied.iterdir())


def test_legacy_storage(install):
    (install / "userdata").mkdir()
    (install / "userdata/default-hashes.json").write_text('{"strategy/base/default.json":"old"}')
    (install / "data/strategy/base").mkdir(parents=True)
    (install / "data/strategy/base/default.json").write_text('{"schema":"schemacraft.pack-weights/1"}')
    paths.prepare_storage()
    assert paths.root() == install
    assert not (install / "SchemacraftAssistantData").exists()

    (install / "other").mkdir()
    paths._frozen_root.cache_clear()
    paths.prepare_storage()
    assert paths.root() == install / "SchemacraftAssistantData"
    assert (install / "data/strategy/base/default.json").is_file()
