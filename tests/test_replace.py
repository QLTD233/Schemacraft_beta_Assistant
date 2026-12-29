"""替换确认弹窗 / 替换人格详情页候选卡检测的离线测试。"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import cv2
import numpy as np
import pytest

from schemacraft_assistant.flow import elite
from schemacraft_assistant.flow import replace as rp


def _img(path: Path) -> np.ndarray[Any, Any]:
    if not path.exists():
        pytest.skip(f"缺少截图 {path}")
    return cv2.imdecode(np.fromfile(str(path), np.uint8), cv2.IMREAD_COLOR)


def test_replace_dialog_persona_and_ego() -> None:
    base = Path(".agent_work/tools/shots/流程/奖励获取相关/卡包内容/人格ego替换")
    persona = rp.read_replace_dialog(_img(base / "人格1.png"))
    assert persona is not None
    assert persona.kind == "identity"
    assert "替换" in persona.button_text
    x, y, w, h = persona.button_rect
    assert x < persona.center[0] < x + w
    assert y < persona.center[1] < y + h
    assert persona.center == (1452, 1096)

    ego = rp.read_replace_dialog(_img(base / "ego1.png"))
    assert ego is not None
    assert ego.kind == "ego" and ego.old_level is None and ego.new_level is None
    assert "替换" in ego.button_text
    x, y, w, h = ego.button_rect
    assert x < ego.center[0] < x + w
    assert y < ego.center[1] < y + h
    assert ego.center == (1469, 1052)

    blank = rp.read_replace_dialog(np.zeros((1440, 2560, 3), np.uint8))
    assert blank is None


@pytest.mark.parametrize(
    ("name", "count"),
    [
        ("1/1_2.png", 2),
        ("2/2_2.png", 3),
        ("3/3_2.png", 3),
    ],
)
def test_replace_detail_candidates_dynamic(name: str, count: int) -> None:
    base = Path(".agent_work/tools/shots/流程/奖励获取相关/精锐奖励选择")
    bgr = _img(base / name)
    assert elite.is_replace_detail(bgr)
    cards = elite.replace_detail_candidates(bgr)
    assert len(cards) == count
    for i in range(1, count + 1):
        pt = elite.replace_detail_center(bgr, i)
        assert pt is not None
        cx, cy = pt
        x, y, w, h = cards[i - 1]
        assert x < cx < x + w
        assert y < cy < y + h
    assert elite.replace_detail_center(bgr, count + 1) is None


def test_replace_dialog_levels_and_cancel() -> None:
    base = Path(".agent_work/tools/shots/流程/奖励获取相关/卡包内容/人格ego替换")
    persona = rp.read_replace_dialog(_img(base / "人格1.png"))
    assert persona is not None
    assert persona.old_level == 1 and persona.new_level == 1
    assert persona.cancel_center is not None

    elite_base = Path(".agent_work/tools/shots/流程/奖励获取相关/精锐奖励选择/4")
    dlg = rp.read_replace_dialog(_img(elite_base / "2.png"))
    assert dlg is not None
    assert dlg.old_level == 1 and dlg.new_level == 3
    assert dlg.cancel_center is not None
    assert rp.read_replace_levels(_img(elite_base / "2.png")) == (1, 3)


@pytest.mark.parametrize(("file", "kind"), [("人格1", "identity"), ("ego1", "ego")])
def test_reward_recognizes_dialog(tmp_path, file, kind):
    import json

    from schemacraft_assistant.cli import main

    path = Path(".agent_work/tools/shots/流程/奖励获取相关/卡包内容/人格ego替换") / f"{file}.png"
    if not path.exists():
        pytest.skip("缺少弹窗截图")
    dest = tmp_path / "dialog.json"
    assert main(["flow-reward", "--image", str(path), "--json", str(dest)]) == 0
    data = json.loads(dest.read_text(encoding="utf8"))
    assert not data["page_ok"] and data["replace_dialog"]["kind"] == kind


@pytest.mark.parametrize("source", ["pack_1sinner1ego", "elite_enlist"])
def test_submitted_replacements_once_per_target(tmp_path, monkeypatch, source):
    from schemacraft_assistant.run import journal
    from schemacraft_assistant.run.state import RunState
    from schemacraft_assistant.run.updates import Update

    monkeypatch.setenv("SCHEMACRAFT_RUN_DIR", str(tmp_path))
    monkeypatch.setattr("time.sleep", lambda _: None)
    run = RunState.create()
    run.save()
    update = Update(run, source)
    base = Path(".agent_work/tools/shots/流程/奖励获取相关")
    if source == "elite_enlist":
        update.changes = [{"old": "11201", "id": "11207", "sinner": "12"}]
        cards = [_img(base / "精锐奖励选择/4/2.png")]
        expected = [(1452, 1096)]
    else:
        update.changes = [{"action": "replace", "sinner": "11", "id": "11105"},
                          {"action": "replace_ego", "sinner": "08", "ego_id": "20802"}]
        cards = [_img(base / "卡包内容/人格ego替换" / name) for name in ("ego1.png", "人格1.png")]
        expected = [(1469, 1052), (1452, 1096)]
    assert update.commit(pending=True)
    journal.sent()
    done = np.zeros_like(cards[0])
    monkeypatch.setattr(journal, "evidence", lambda _, img: "after" if img is done else "before")
    frames = iter([img for img in cards for _ in range(2)] + [done, done])
    clicks = []
    assert journal.verify(frames.__next__, print, lambda *point: clicks.append(point))
    assert clicks == expected
    assert not journal.pending().exists()


def test_resume_does_not_confirm_wrong_or_repeated_target(tmp_path, monkeypatch):
    from schemacraft_assistant.run import journal
    from schemacraft_assistant.run.state import RunState
    from schemacraft_assistant.run.updates import Update

    monkeypatch.setenv("SCHEMACRAFT_RUN_DIR", str(tmp_path))
    run = RunState.create()
    run.save()
    update = Update(run, "pack_2ego")
    update.changes = [{"action": "replace_ego", "sinner": "08", "ego_id": cid}
                      for cid in ("20802", "20807")]
    assert update.commit(pending=True)
    journal.sent()
    clicks = []

    def click(x, y):
        clicks.append((x, y))

    dialog = rp.ReplaceDialog("替换人格", "替换", (10, 11), (0, 0, 1, 1), kind="identity")
    assert not journal.confirm_replacement(dialog, click, print)
    dialog.kind = "ego"
    dialog.title = "替换E.G.O"
    dialog.signature = (10, 15, 20)
    assert journal.confirm_replacement(dialog, click, print)
    dialog.signature = (11, 16, 19)
    assert journal.confirm_replacement(dialog, click, print)
    assert clicks == [(10, 11)]
    now = journal.record()["replacement_at"]
    monkeypatch.setattr(journal.time, "time", lambda: now + 5)
    assert journal.confirm_replacement(dialog, click, print)
    assert clicks.pop() == (10, 11)
    assert journal.record()["replacement_clicks"] == ["20802"]
    dialog.signature = (70, 55, 100)
    assert journal.confirm_replacement(dialog, click, print)
    assert clicks == [(10, 11), (10, 11)]
    assert journal.record()["replacement_clicks"] == ["20802", "20807"]


@pytest.mark.parametrize("title", ["替换E·G·0", "替换"])
def test_ego_dialog_noisy_title(title):
    labels = iter([title, "", "替换", "", "取消"])
    dialog = rp.read_replace_dialog(np.zeros((1440, 2560, 3), np.uint8), reader=lambda *_a, **_kw: next(labels))
    assert dialog and dialog.kind == "ego" and dialog.center == (1469, 1052)
