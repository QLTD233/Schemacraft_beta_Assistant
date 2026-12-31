from types import SimpleNamespace
from unittest.mock import Mock, patch

from schemacraft_assistant import cli
from schemacraft_assistant.capture import input as mouse
from schemacraft_assistant.capture import windows
from schemacraft_assistant.flow import elitegrowth
from schemacraft_assistant.run import journal
from schemacraft_assistant.run.state import RunState


def test_elite_unlit_attempts_confirm_then_rolls_back_on_stalled_page(monkeypatch, tmp_path):
    monkeypatch.setattr("time.sleep", lambda _: None)
    monkeypatch.setenv("SCHEMACRAFT_RUN_DIR", str(tmp_path))
    run = RunState.create()
    run.enrol("04", "蜘蛛巢之刃", identity_id="10415", cost=5)
    run.save()
    card = elitegrowth.Card(1, (235, 514), "良秀", "04", False, 0, "04", "10415", 0, 1)
    blank = SimpleNamespace(width=2560, height=1440, pixels=bytes(2560 * 1440 * 3))
    args = cli.build_parser().parse_args(["flow-elite", "--apply"])
    with (
        patch.object(windows.Window, "find", return_value=Mock(grab=Mock(return_value=blank))),
        patch.object(windows, "enable_dpi_awareness"),
        patch.object(mouse, "click") as click,
        patch.object(elitegrowth, "on_page", return_value=True),
        patch.object(elitegrowth, "read_cards", return_value=[card]),
        patch.object(elitegrowth, "choose", return_value=card),
    ):
        code = cli.cmd_flow_elite(args)
    assert code == 1
    assert click.call_count == 2
    assert not journal.pending().exists()
    assert run.to_dict() == RunState.load().to_dict()
