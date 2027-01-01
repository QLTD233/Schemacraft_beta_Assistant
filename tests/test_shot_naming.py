"""截图台命名规则与 ``--check`` 的单元测试。"""

from __future__ import annotations

import json
import subprocess
import sys
import tkinter

import pytest

from schemacraft_assistant.capture.png import write_rgb_png
from schemacraft_assistant.tools.shot_gui import _parse
from schemacraft_assistant.tools.shot_gui import main as shot_main
from schemacraft_assistant.tools.shot_naming import (
    NamingError,
    NamingRule,
    RuleStore,
    prepare_path,
)


def _png(path, width: int = 8, height: int = 6) -> None:
    pixels = bytes([30, 60, 90]) * (width * height)
    write_rgb_png(path, width, height, pixels)


def test_filename_and_regex() -> None:
    rule = NamingRule(prefix="map_", suffix="_2560", digits=3, start=1)
    assert rule.filename(7) == "map_007_2560.png"
    assert rule.regex().fullmatch("map_007_2560.png")
    assert not rule.regex().fullmatch("map_7_2560.png")
    assert not rule.regex().fullmatch("map_0007_2560.png")


def test_next_index_continues_from_existing_files(tmp_path) -> None:
    rule = NamingRule(prefix="shot_", digits=3)
    assert rule.next_index(tmp_path) == 1
    _png(tmp_path / "shot_001.png")
    _png(tmp_path / "shot_007.png")
    _png(tmp_path / "shot_12.png")  # 位数不符，忽略
    _png(tmp_path / "other_005.png")
    assert rule.next_index(tmp_path) == 8


def test_custom_suffix_and_digits(tmp_path) -> None:
    rule = NamingRule(prefix="battle_", suffix="_2560", digits=2, start=3)
    assert rule.filename(3) == "battle_03_2560.png"
    assert rule.next_index(tmp_path) == 3
    _png(tmp_path / "battle_03_2560.png")
    _png(tmp_path / "battle_09_2560.png")
    assert rule.next_index(tmp_path) == 10


def test_invalid_rule_rejected() -> None:
    with pytest.raises(NamingError):
        NamingRule(digits=0)
    with pytest.raises(NamingError):
        NamingRule(digits=7)
    with pytest.raises(NamingError):
        NamingRule(start=-1)


def test_rule_store_roundtrip(tmp_path) -> None:
    folders = tmp_path / "shots"
    folders.mkdir()
    store = RuleStore(tmp_path / "naming_rules.json")
    rule = NamingRule(prefix="event_", suffix="_raw", digits=4, start=10)
    store.set(folders, rule)
    store.save()
    store.set_window("LimbusCompany", "UnityWndClass", "LimbusCompany.exe")
    store.save()
    loaded = RuleStore(tmp_path / "naming_rules.json")
    assert loaded.get(folders) == rule
    assert loaded.get_window() == {
        "title": "LimbusCompany",
        "class_name": "UnityWndClass",
        "exe": "LimbusCompany.exe",
    }
    loaded.forget(folders)
    loaded.save()
    assert loaded.rules == {}
    # 没有记录时返回默认规则
    default = loaded.get(folders, default=NamingRule(prefix="x_"))
    assert default.prefix == "x_"


def test_prepare_path_uses_folder_rule(tmp_path) -> None:
    store = RuleStore(tmp_path / "rules.json")
    store.set(tmp_path, NamingRule(prefix="map_", digits=2))
    _png(tmp_path / "map_04.png")
    path, index = prepare_path(tmp_path, store)
    assert path.name == "map_05.png"
    assert index == 5


def test_gui_saves_and_continues(tmp_path) -> None:
    seed = tmp_path / "seed.png"
    _png(seed)
    folder = tmp_path / "shots"
    # 独立解释器运行真实截图窗口，避免与其他界面测试共用 Tcl 初始化状态。
    if sys.platform != "win32":
        try:
            root = tkinter.Tk()
            root.destroy()
        except tkinter.TclError:
            pytest.skip("no display for tkinter")
    script = """
import sys
from schemacraft_assistant.tools.shot_gui import ShotApp, _parse

app = ShotApp(_parse(sys.argv[1:]))
try:
    app.update()
    app._refresh()
    app._shoot()
    app._shoot()
finally:
    app.destroy()
"""
    subprocess.run([sys.executable, "-c", script, "--image", str(seed), "--folder", str(folder), "--no-auto"],
                   check=True, timeout=60)
    names = sorted(item.name for item in folder.iterdir())
    assert names == ["naming_rules.json", "shot_001.png", "shot_002.png"]
    payload = json.loads((folder / "naming_rules.json").read_text(encoding="utf-8"))
    assert payload["schema"] == "schemacraft.shot-naming/1"


def test_parse_defaults_to_game_window() -> None:
    args = _parse([])
    assert args.window == "LimbusCompany"
    assert args.class_name == "UnityWndClass"
    assert not args.any_window
    assert _parse(["--any-window"]).any_window


def test_check_cli_prints_next_path(tmp_path, capsys) -> None:
    folder = tmp_path / "shots"
    folder.mkdir()
    _png(folder / "shot_001.png")
    _png(folder / "shot_002.png")
    code = shot_main(["--check", "--folder", str(folder)])
    assert code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["index"] == 3
    assert payload["path"].endswith("shot_003.png")
