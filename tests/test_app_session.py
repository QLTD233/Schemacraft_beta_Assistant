from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pytest

from schemacraft_assistant.flow import actions, session


@pytest.mark.parametrize("mode,floor,stop", [
    ("single", 5, True), ("single", 4, False), ("weekly", 5, False), ("continuous", 5, False),
])
def test_manual_boss_entry(monkeypatch, tmp_path, mode, floor, stop):
    monkeypatch.setenv("SCHEMACRAFT_RUN_DIR", str(tmp_path))
    frames = iter(["boss", "result"])
    monkeypatch.setattr(session, "grab_game", lambda _: next(frames))
    monkeypatch.setattr(session.time, "sleep", lambda _: None)
    monkeypatch.setattr(session, "observe", lambda page, **kw: (page, 0))
    result = session.settlement.Reading("result", "构筑成功", True, (20, 30))
    monkeypatch.setattr(session.settlement, "read",
                        lambda frame: result if frame == "result" else session.settlement.Reading())
    monkeypatch.setattr(session.settlement, "run", Mock(return_value=True))
    click = Mock()
    monkeypatch.setattr(session, "_click_scaled", click)
    assert session.monitor(None, session.Progress(floor), mode, {4, 5}, print, Mock()) == 0
    assert click.call_count == int(not stop)


def test_ordinary_battle():
    floor = 5
    p = session.Progress(floor)
    session.decide(p, ("ordinary", floor), print)
    assert session.decide(p, ("formation", 8), print) == (2283, 1297)
    assert session.decide(p, ("retry", 2), print) == (1860, 1314)
    assert session.decide(p, ("retry", 2), print) is None
    assert session.decide(p, ("exhausted", 0), print) == (2275, 1300)


def test_checkpoint_across_restart(tmp_path, monkeypatch):
    monkeypatch.setenv("SCHEMACRAFT_RUN_DIR", str(tmp_path))
    state = SimpleNamespace(run_id="one", plane=4)
    monkeypatch.setattr(session.RunState, "load", lambda: state)
    img = np.zeros((90, 160, 3), np.uint8)
    progress = session.Progress(4, "boss")
    session.save_pause(img, progress, "weekly", {4})
    with pytest.raises(ValueError, match="画面"):
        session.restore(255 - img, "weekly", {4})
    state.run_id = "two"
    with pytest.raises(ValueError, match="局次"):
        session.restore(img, "weekly", {4})
    state.run_id = "one"
    assert session.restore(img, "weekly", {4}) == progress
    assert not session.checkpoint().exists()


@pytest.mark.parametrize(("mode", "count"), [("single", 1), ("continuous", 2), ("weekly", 2)])
def test_supervise_modes(mode, count, tmp_path, monkeypatch):
    monkeypatch.setenv("SCHEMACRAFT_RUN_DIR", str(tmp_path))
    monkeypatch.setattr(session, "grab_game", Mock())
    monitor = Mock(return_value=0)
    monkeypatch.setattr(session, "monitor", monitor)
    start = Mock(side_effect=[0, 0, actions.WEEKLY_DONE if mode == "weekly" else 1])
    assert session.supervise(None, start, mode, set(), print) == int(mode == "continuous")
    assert monitor.call_count == count


@pytest.mark.parametrize(("weekly", "xp", "code"), [
    (True, "36/1000", 0), (True, "1000/1000", actions.WEEKLY_DONE), (True, "", 9), (False, "", 0),
])
def test_weekly_gate(weekly, xp, code, monkeypatch):
    a = Mock()
    a.runner.grab.return_value = None
    a.rule_for.return_value.attempts = 1
    a.locate.return_value = (None, SimpleNamespace(texts={"sign_ocr_3": xp}))
    a.entry_button.return_value = SimpleNamespace(restart=False, allowed=True, describe=lambda: "进入")
    monkeypatch.setattr(actions, "ScenarioActions", lambda *args, **kwargs: a)
    assert actions.run_start(None, None, "入口+初始", weekly=weekly) == code
    a.locate.assert_called_once_with("2" if weekly else "1", **({"attempts": 1} if weekly else {}))
    assert a.click.called == (code == 0)


@pytest.mark.parametrize("page", ["formation", "retry"])
def test_manual_boss_resume(monkeypatch, tmp_path, page):
    monkeypatch.setenv("SCHEMACRAFT_RUN_DIR", str(tmp_path))
    monkeypatch.setattr(session, "grab_game", lambda _: page)
    monkeypatch.setattr(session, "observe", lambda page, **kw: (page, 2))
    monkeypatch.setattr(session.settlement, "read", lambda _: session.settlement.Reading())
    click = Mock()
    monkeypatch.setattr(session, "_click_scaled", click)
    assert session.monitor(None, session.Progress(5, "boss"), "single", {5}, print, Mock()) == 0
    click.assert_not_called()


def test_reward_dispatch_once_per_page(monkeypatch, tmp_path):
    monkeypatch.setenv("SCHEMACRAFT_RUN_DIR", str(tmp_path))
    frames = iter(["reward", "reward", "elite", "rest", "result"])
    monkeypatch.setattr(session, "grab_game", lambda _: next(frames))
    monkeypatch.setattr(session.time, "sleep", lambda _: None)
    monkeypatch.setattr(session, "observe", lambda page, **kw: (page, 0))
    result = session.settlement.Reading("result", "构筑成功", True, (20, 30))
    monkeypatch.setattr(session.settlement, "read",
                        lambda frame: result if frame == "result" else session.settlement.Reading())
    monkeypatch.setattr(session.settlement, "run", Mock(return_value=True))
    commands = []
    assert session.monitor(None, session.Progress(3), "single", set(), print,
                           lambda args: commands.append(args) or 0) == 0
    assert commands == [["flow-reward"], ["flow-elite"], ["flow-rest", "--plane", "3"]]


def test_pack_and_boss_budget_dispatch(monkeypatch, tmp_path):
    monkeypatch.setenv("SCHEMACRAFT_RUN_DIR", str(tmp_path))
    frames = iter(["pack", "reward", "clearance", "reward", "result"])
    monkeypatch.setattr(session, "grab_game", lambda _: next(frames))
    monkeypatch.setattr(session.time, "sleep", lambda _: None)
    monkeypatch.setattr(session, "observe", lambda page, **kw: (page, 0))
    result = session.settlement.Reading("result", "构筑成功", True, (20, 30))
    monkeypatch.setattr(session.settlement, "read",
                        lambda frame: result if frame == "result" else session.settlement.Reading())
    monkeypatch.setattr(session.settlement, "run", Mock(return_value=True))
    commands = []
    p = session.Progress(4, waiting_clearance=True)
    assert session.monitor(None, p, "single", set(), print, lambda args: commands.append(args) or 0) == 0
    assert commands == [["flow-pack", "--plane", "4"], ["flow-reward"],
                        ["flow-clearance", "--plane", "4"], ["flow-reward", "--boss-reward"]]
    assert not p.boss_reward and p.plane == 5


@pytest.mark.parametrize(("kind", "pages", "expected"), [
    ("ordinary", ["pack", "reward"], [["flow-pack", "--plane", "2"], ["flow-reward"]]),
    ("ordinary", ["pack", "reward", "elite"],
     [["flow-pack", "--plane", "2"], ["flow-reward"], ["flow-elite"]]),
    ("boss", ["clearance", "reward"],
     [["flow-clearance", "--plane", "2"], ["flow-reward", "--boss-reward"]]),
])
def test_battle_chain(monkeypatch, tmp_path, kind, pages, expected):
    monkeypatch.setenv("SCHEMACRAFT_RUN_DIR", str(tmp_path))
    frames = iter(["formation"] * 2 + ["victory"] * 2 + [""] +
                  [item for page in pages for item in (page, "", page)] + ["map", "map"])
    monkeypatch.setattr(session, "grab_game", lambda _: next(frames))
    monkeypatch.setattr(session, "observe", lambda page, **kw: (page, 0))
    monkeypatch.setattr(session.time, "sleep", lambda _: None)
    monkeypatch.setattr(session.settlement, "read", lambda _: session.settlement.Reading())
    monkeypatch.setattr(session, "battle", Mock())
    monkeypatch.setattr(session, "click", Mock())
    advance = Mock(return_value=SimpleNamespace(message="next"))
    monkeypatch.setattr(session.plane_record, "advance_plane_after_boss", advance)
    commands = []
    p = session.Progress(2, kind)
    assert session.monitor(None, p, "single", set(), print, lambda args: commands.append(args) or 0,
                           until_map=True) == 0
    assert commands == [["flow-form", "--plane", "2", "--force"], *expected]
    assert advance.call_count == int(kind == "boss")
    session.click.assert_called_once_with(None, 2275, 1300, managed=True)


def test_stalled_reward_stops_without_reclick(monkeypatch, tmp_path):
    monkeypatch.setenv("SCHEMACRAFT_RUN_DIR", str(tmp_path))
    clock = iter([0, 6, 61, 61, 181, 181])
    monkeypatch.setattr(session, "active_time", lambda: next(clock))
    monkeypatch.setattr(session, "grab_game", lambda _: None)
    monkeypatch.setattr(session, "observe", lambda _, **kw: ("", 0))
    monkeypatch.setattr(session.time, "sleep", lambda _: None)
    monkeypatch.setattr(session.settlement, "read", lambda _: session.settlement.Reading())
    dispatch, messages = Mock(), []
    assert session.monitor(None, session.Progress(1, waiting_clearance=True), "single", set(),
                           messages.append, dispatch) == 1
    dispatch.assert_not_called()
    assert "超过 180 秒" in messages[-1]


@pytest.mark.parametrize("source", ["boss_growth", "boss_pack"])
def test_resume_boss_reward_after_confirm(monkeypatch, tmp_path, source):
    monkeypatch.setenv("SCHEMACRAFT_RUN_DIR", str(tmp_path))
    pending = session.journal.pending()
    pending.touch()
    monkeypatch.setattr(session.journal, "record", lambda: {"source": source})
    monkeypatch.setattr(session.journal, "verify", lambda *_: pending.unlink() or True)
    monkeypatch.setattr(session, "grab_game", lambda _: None)
    monkeypatch.setattr(session.RunState, "load", lambda: SimpleNamespace(plane=2))
    monitor = Mock(return_value=0)
    monkeypatch.setattr(session, "monitor", monitor)
    start = Mock()
    assert session.supervise(None, start, "single", set(), print) == 0
    start.assert_not_called()
    progress = monitor.call_args.args[1]
    assert progress.plane == 2 and progress.boss_reward and not progress.waiting_clearance


@pytest.mark.parametrize("size,shown,swapped,reform", [
    (6, 6, False, False), (7, 7, False, False), (7, 7, True, True), (6, 0, False, True),
])
def test_monitor_only_rebuilds_when_required(monkeypatch, tmp_path, size, shown, swapped, reform):
    from schemacraft_assistant.run import updates

    monkeypatch.setenv("SCHEMACRAFT_RUN_DIR", str(tmp_path))
    run = session.RunState.create(plane=2)
    for i in range(1, size + 1):
        run.enrol(f"{i:02d}", "LCB 罪人", identity_id=f"1{i:02d}01", cost=0)
    if size == 6:
        run.sinner("06").identity.active = False
    else:
        run.events.append({"source": "formation", "plane": 2, "changes": [{"front": [1, 2, 3, 4, 5, 6]}]})
    run.save()
    members = [session.formation.Member(i) for i in range(1, size + 1)]
    if swapped:
        members[-1].priority = 10
    monkeypatch.setattr(updates, "formation_members", lambda _: members)
    monkeypatch.setattr(session.defense, "ensure", lambda *_: True)
    monkeypatch.setattr(session, "grab_game", Mock(side_effect=[1, 1, 2]))
    monkeypatch.setattr(session, "observe", lambda _, **kw: ("formation", shown))
    monkeypatch.setattr(session.settlement, "read", lambda n: session.settlement.Reading(
        point=(1, 1) if n == 2 else None))
    monkeypatch.setattr(session.time, "sleep", Mock())
    click = Mock()
    monkeypatch.setattr(session, "click", click)
    execute = Mock(return_value=0)
    assert session.monitor(None, session.Progress(2), "single", set(), print, execute, until_map=True) == 0
    assert execute.called == reform
    assert click.called != reform
    if not reform:
        assert session.RunState.load().active_count == 6
