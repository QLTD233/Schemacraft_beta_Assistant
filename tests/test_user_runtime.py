from pathlib import Path

import pytest

from schemacraft_assistant import cli
from schemacraft_assistant.app import diagnostics, paths
from schemacraft_assistant.capture.frame import Frame, image_from_file
from schemacraft_assistant.capture.windows import Window
from schemacraft_assistant.flow.runner import load_rules
from schemacraft_assistant.flow.screens import load_book
from schemacraft_assistant.run.state import default_dir


def test_bundled_flow_resources(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    parser = cli.build_parser()
    book = load_book(paths.scenario_root())
    assert len(book.screens) >= 30
    assert len(load_rules(paths.scenario_root() / "入口+初始")) >= 6
    for command in ("flow-form", "flow-enter", "flow-report", "flow-pack", "flow-boss"):
        args = parser.parse_args([command])
        assert ".agent_work" not in str(args.root)
        assert load_book(args.root).spec(args.screen)
    assert ".agent_work" not in str(default_dir())


def test_live_failure_has_one_report(tmp_path, monkeypatch):
    monkeypatch.setenv("SCHEMACRAFT_ROOT", str(tmp_path))
    frame = Frame(width=2, height=2, pixels=bytes(range(12)))
    monkeypatch.setattr("schemacraft_assistant.capture.recovery.capture", lambda _: frame)

    def fail(_):
        Window.grab(object())
        cli._emit("识别失败")
        return diagnostics.run("child", lambda: 1, cli._emit)

    monkeypatch.setattr(cli, "cmd_flow_boot", fail)
    assert cli.main(["flow-boot"]) == 1
    folder, = (tmp_path / "failures").iterdir()
    assert image_from_file(folder / "screen.png").pixels == frame.pixels
    log = (folder / "run.log").read_text("utf8")
    assert "识别失败" in log and "child" in log and "flow-boot" in log


@pytest.mark.parametrize("code", [0, 20, 21])
def test_normal_exit_skips_diagnostics(code, tmp_path, monkeypatch):
    monkeypatch.setenv("SCHEMACRAFT_ROOT", str(tmp_path))
    assert diagnostics.run("test", lambda: code, print) == code
    assert not list(tmp_path.iterdir())


def test_exception_without_frame(tmp_path, monkeypatch):
    monkeypatch.setenv("SCHEMACRAFT_ROOT", str(tmp_path))
    assert diagnostics.run("test", lambda: 1 // 0, print) == 1
    log, = Path(tmp_path).rglob("run.log")
    text = log.read_text("utf8")
    assert "ZeroDivisionError" in text and "未取得游戏窗口" in text
    assert not (log.parent / "screen.png").exists()


def test_corrected_costs_and_default_weights():
    from schemacraft_assistant.app.options import load_choices
    from schemacraft_assistant.app.strategy import load_base_weights

    expected = {"10208": 3, "10305": 2, "10508": 3}
    roster = {choice.identity_id: choice for choice in load_choices()}
    weights = load_base_weights(paths.root(), "default", [], [])
    for identity, cost in expected.items():
        assert roster[identity].cost == cost
        assert weights.weight_of(identity) == cost


def test_upgrade_preserves_user_edits(tmp_path, monkeypatch):
    import hashlib

    key = "roster/identities/sample.json"
    old = b"old\n"
    monkeypatch.setitem(paths._PREVIOUS_DEFAULTS, key, hashlib.sha256(old).hexdigest())
    source = tmp_path / "new.json"
    source.write_bytes(b"updated")
    dest = tmp_path / "current.json"
    dest.write_bytes(b"old\r\n")
    paths._upgrade_default(source, dest, key)
    assert dest.read_bytes() == b"updated"
    dest.write_bytes(b"custom")
    paths._upgrade_default(source, dest, key)
    assert dest.read_bytes() == b"custom"
