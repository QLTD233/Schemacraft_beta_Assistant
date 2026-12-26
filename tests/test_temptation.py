"""诱惑免费替换、拒绝及本局记录保护。"""
from pathlib import Path
from unittest.mock import Mock

import cv2
import numpy as np
import pytest

from schemacraft_assistant.flow import temptation as t
from schemacraft_assistant.run.state import RunState, default_path


def image():
    path = Path(".agent_work/tools/shots/流程/诱惑/1.png")
    if not path.exists():
        pytest.skip("缺少诱惑截图")
    return cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_COLOR)


def setup_run(tmp_path, monkeypatch):
    monkeypatch.setenv("SCHEMACRAFT_RUN_DIR", str(tmp_path))
    run = RunState.create(4)
    member = run.enrol("07", "R公司 第四集团军 兔子队", identity_id="10703", cost=2, sync=2)
    member.identity.shards = 1
    member.set_ego(1, "原有一", "zayin", 2)
    member.set_ego(3, "原有三", "he", 4)
    run.sinner("01").set_ego(1, "其他罪人", "zayin", 3)
    run.save()
    return run


def check_saved(run):
    member = run.sinner("07")
    assert member.identity.identity_id == "10712"
    assert member.identity.identity == "黑云会 若众"
    assert (member.identity.sync, member.identity.cost, member.identity.shards) == (2, 4, 1)
    assert member.identity.active
    assert len(member.egos) == 4
    for slot in member.egos:
        assert slot.unknown and not slot.filled
        assert slot.to_dict() == {"name": "unknown", "rarity": None, "level": None}
    assert run.sinner("01").ego(1).name == "其他罪人"


def test_temptation_save(tmp_path, monkeypatch):
    run = setup_run(tmp_path, monkeypatch)
    run.replace_temptation("07", "黑云会 若众", "10712", 2, 4)
    run.save()
    saved = RunState.load()
    check_saved(saved)
    assert saved.summary().count(":unknown") == 4
    saved.sinner("07").set_ego(2, "重新识别", "teth", 2)
    saved.save()
    slots = RunState.load().sinner("07").egos
    assert slots[1].filled and not slots[1].unknown
    assert [slot.unknown for slot in slots] == [True, False, True, True]


@pytest.mark.parametrize("width", [1280, 1920, 2560])
def test_read_names(width):
    a = cv2.resize(image(), (width, width*9//16))
    assert t.on_page(a)
    dec = t.decide(a, {"10703": 2, "10712": 4})
    assert dec.card == 3 and dec.sync == 2
    assert dec.old.identity_id == "10703" and dec.new.identity_id == "10712"


@pytest.mark.parametrize("weight", [1, 2, None])
def test_decline(weight):
    weights = {"10703": 2}
    if weight is not None:
        weights["10712"] = weight
    assert t.decide(image(), weights).card == 4


@pytest.mark.parametrize("mode", ["swap", "decline", "gray", "no_map"])
def test_live_sequence(tmp_path, monkeypatch, mode):
    from schemacraft_assistant.capture.frame import Frame
    from schemacraft_assistant.cli import main
    from schemacraft_assistant.flow import elite

    def shot(a):
        h, w = a.shape[:2]
        return Frame(width=w, height=h, pixels=cv2.cvtColor(a, cv2.COLOR_BGR2RGB).tobytes())

    setup_run(tmp_path, monkeypatch)
    before = default_path().read_bytes()
    weights = {"10703": 2, "10712": 2 if mode == "decline" else 4}
    monkeypatch.setattr(elite, "identity_scores", lambda _: ({}, weights))
    window, click = Mock(), Mock()
    img = image()
    selected = img.copy()
    if mode != "gray":
        t.crop(selected, t.BUTTON)[:, :, 0] = 255
    blank = shot(np.zeros_like(img))
    window.grab.side_effect = [shot(img), shot(selected), *([blank] * 6)]
    monkeypatch.setattr("schemacraft_assistant.capture.windows.Window.find", Mock(return_value=window))
    monkeypatch.setattr("schemacraft_assistant.capture.windows.enable_dpi_awareness", Mock())
    monkeypatch.setattr("schemacraft_assistant.capture.input.click", click)
    monkeypatch.setattr(t.mapread, "read_map_state", Mock(return_value=Mock(dice=None if mode == "no_map" else "?")))
    from schemacraft_assistant.flow import replace
    from schemacraft_assistant.run import journal

    dialog = Mock(kind="identity", sinner="07", old_level=2, new_level=2, center=(1452, 1096), title="替换人格")
    monkeypatch.setattr(replace, "read_replace_dialog", Mock(side_effect=[dialog, dialog, None, None]))
    monkeypatch.setattr(journal, "polls", lambda *_: range(3))
    monkeypatch.setattr(t, "wait_frame", lambda grab, check: next((im for im in (grab(),) if check(im)), None))
    monkeypatch.setattr("time.sleep", Mock())
    result = main(["flow-event" if mode == "swap" else "flow-temptation", "--apply"])
    assert result == int(mode in ("gray", "no_map"))
    expected = [(2038 if mode == "decline" else 1542, 712)]
    if mode != "gray":
        expected.append((2240, 1201))
    if mode in ("swap", "no_map"):
        expected.append((1452, 1096))
    assert [c.args[1:] for c in click.call_args_list] == expected
    if mode not in ("decline", "gray"):
        check_saved(RunState.load())
    else:
        assert default_path().read_bytes() == before


@pytest.mark.parametrize("sync", [1, 2, 3, 4])
def test_resume_old_temptation_uses_dialog_level(tmp_path, monkeypatch, sync):
    from schemacraft_assistant.flow import replace
    from schemacraft_assistant.run import journal
    from schemacraft_assistant.run.updates import Update

    state = setup_run(tmp_path, monkeypatch)
    update = Update(state, "temptation")
    update.state.replace_temptation("07", "黑云会 若众", "10712", 4, 4)
    update.changes.append({"sinner": "07", "id": "10712", "egos": "unknown"})
    assert update.commit(pending=True)
    journal.sent()
    dialog = Mock(kind="identity", sinner="", old_level=2, new_level=sync, center=(1452, 1096),
                  title="替换人格")
    monkeypatch.setattr(journal, "polls", lambda *_: range(4))
    monkeypatch.setattr(journal, "evidence", lambda *_: "after")
    monkeypatch.setattr(replace, "read_replace_dialog", Mock(side_effect=[
        Mock(kind="identity", sinner="07", new_level=None), dialog, dialog, None, None]))
    clicks = []

    def click(*point):
        assert RunState.load().sinner("07").identity.sync == sync
        clicks.append(point)

    assert journal.verify(Mock(), print, click)
    assert clicks == [(1452, 1096)] and not journal.pending().exists()
    saved = RunState.load()
    assert saved.events[-1]["changes"][0]["sync"] == sync
    assert saved.sinner("07").identity.shards == (0 if sync == 4 else 1)
    assert all(ego.unknown for ego in saved.sinner("07").egos)


def test_missing_temptation_level_keeps_pending(tmp_path, monkeypatch):
    from schemacraft_assistant.flow import replace
    from schemacraft_assistant.run import journal
    from schemacraft_assistant.run.updates import Update

    state = setup_run(tmp_path, monkeypatch)
    update = Update(state, "temptation")
    update.state.replace_temptation("07", "黑云会 若众", "10712", 2, 4)
    update.changes.append({"sinner": "07", "id": "10712"})
    assert update.commit(pending=True)
    journal.sent()
    dialog = Mock(kind="identity", sinner="", new_level=None)
    monkeypatch.setattr(journal, "polls", lambda *_: range(2))
    monkeypatch.setattr(replace, "read_replace_dialog", lambda _: dialog)
    click = Mock()
    assert not journal.verify(Mock(), print, click)
    click.assert_not_called()
    assert journal.pending().exists()
    journal.finish(False)
    assert RunState.load().sinner("07").identity.identity_id == "10703"


def test_decline_dialog_single_confirmation(monkeypatch):
    from schemacraft_assistant.flow import session

    path = Path(".agent_work/tools/shots/流程/诱惑/3.png")
    if not path.exists():
        pytest.skip("缺少诱惑确认截图")
    dialog = cv2.imdecode(np.fromfile(path, np.uint8), 1)
    assert session.observe(dialog) == ("temptation", 0)
    assert not t.decline_dialog(image())
    click = Mock()
    frames = iter([dialog, dialog, np.zeros_like(dialog)])
    monkeypatch.setattr(t, "polls", lambda *_: range(3))
    monkeypatch.setattr(t.mapread, "read_map_state", Mock(return_value=Mock(dice="?")))
    assert t.finish_decline(lambda: next(frames), click, print)
    click.assert_called_once_with(1476, 921)


@pytest.mark.parametrize("missing", ["before", "after"])
def test_missing_name_declines_without_writing(tmp_path, monkeypatch, missing):
    setup_run(tmp_path, monkeypatch)
    snapshot = default_path().read_bytes()
    frame = np.zeros((720, 1280, 3), np.uint8)
    old = next(x for x in t.load_choices() if x.identity_id == "10703")
    identify = Mock(side_effect=[None, None] if missing == "before" else [old, None, None])
    monkeypatch.setattr(t, "identify", identify)
    monkeypatch.setattr(t.rp, "_ocr_any", Mock(return_value=""))
    decision = t.decide(frame, {"10703": 1, "10712": 9})
    assert decision.card == 4 and decision.sync is None
    monkeypatch.setattr(t, "on_page", lambda _: True)
    monkeypatch.setattr(t.clearance, "blue_state", lambda _: (False,))
    monkeypatch.setattr(t, "wait_frame", lambda *_: frame)
    done = Mock(return_value=True)
    monkeypatch.setattr(t, "finish_decline", done)
    click = Mock()
    assert t.run(frame, decision, {}, lambda: frame, click, lambda _: None)
    assert [x.args for x in click.call_args_list] == [t.center(frame, t.CARDS[4]), t.center(frame, t.BUTTON)]
    done.assert_called_once()
    assert default_path().read_bytes() == snapshot and not t.journal.pending().exists()
