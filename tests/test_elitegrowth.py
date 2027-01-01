"""精锐残片成长页按持有人格紧凑排列。"""
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock

import cv2
import numpy as np
import pytest

from schemacraft_assistant.flow import elitegrowth as eg
from schemacraft_assistant.run import state

BASE = Path(".agent_work/tools/shots/流程/奖励获取相关/精锐奖励选择")
CODES = ("01", "02", "03", "05", "06", "07", "10", "11", "12")


def image(name="5/1.png"):
    path = BASE / name
    if not path.exists():
        pytest.skip(f"缺少本地截图 {path}")
    return cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_COLOR)


def roster():
    run = state.RunState.create(plane=5)
    for code in reversed(CODES):
        slot = run.sinner(code).identity
        slot.enrol("测试", identity_id=f"1{code}01", sync=4 if code in ("02", "06") else 2)
    return run


@pytest.mark.parametrize("width", [1920, 2560])
def test_compressed_slots(width):
    img = cv2.resize(image(), (width, width * 9 // 16))
    assert eg.on_page(img)
    assert not eg.on_page(image("3/3_1.png"))
    run = roster()
    cards = eg.read_cards(img, run)
    assert [c.recorded_code for c in cards] == list(CODES)
    assert [c.code for c in cards] == ["01", "", "03", "05", "", "07", "10", "11", "12"]
    assert [c.count for c in cards] == [1, None, 2, 0, None, 1, 0, 1, 1]
    assert [c.slot for c in cards if c.full] == [2, 5]
    assert [c.slot for c in cards if c.mismatch] == [1, 3, 6, 8, 9]
    scores = {c.identity_id: 1 for c in cards}
    scores.update({"10201": 900, "10601": 800, "10501": 700})
    assert eg.choose(cards, run, scores, scores) == cards[3]
    assert eg.choose(cards, None, scores, scores) is None
    assert eg.choose(cards[:-1], run, scores, scores) is None
    assert eg.choose([replace(cards[0], code="04"), *cards[1:]], run, scores, scores) is None
    assert eg.choose([replace(c, sync=4) for c in cards], run, scores, scores) is None


def test_elite_growth_clicks(tmp_path, monkeypatch, map_frame):
    from schemacraft_assistant.capture.frame import Frame
    from schemacraft_assistant.cli import main
    from schemacraft_assistant.flow import elite

    def shot(a):
        h, w = a.shape[:2]
        return Frame(width=w, height=h, pixels=cv2.cvtColor(a, cv2.COLOR_BGR2RGB).tobytes())

    path = tmp_path / "run.json"
    monkeypatch.setattr(state, "default_path", lambda: path)
    roster().save()
    scores = {f"1{code}01": 1 for code in CODES}
    scores.update({"10201": 100, "11001": 90})
    monkeypatch.setattr(elite, "identity_scores", lambda _: (scores, scores))
    window, click = Mock(), Mock()
    img = image()
    selected = img.copy()
    eg.button(selected)[:, :, 0] = 255
    window.grab.side_effect = [shot(img), shot(selected), shot(map_frame), shot(map_frame)]
    monkeypatch.setattr("schemacraft_assistant.capture.windows.Window.find", Mock(return_value=window))
    monkeypatch.setattr("schemacraft_assistant.capture.windows.enable_dpi_awareness", Mock())
    monkeypatch.setattr("schemacraft_assistant.capture.input.click", click)
    monkeypatch.setattr("time.sleep", Mock())
    def check_before_click(*_, managed=False):
        assert managed
        assert state.RunState.load().sinner("10").identity.sync == 3

    click.side_effect = check_before_click
    assert main(["flow-elite", "--apply"]) == 0
    assert [call.args[1:] for call in click.call_args_list] == [(340, 940), (2256, 1359)]
    saved = state.RunState.load()
    assert saved.sinner("10").identity.sync == 3
    assert saved.events[-1]["source"] == "elite_growth"


def test_growth_no_waste_only_breaks_weight_ties():
    run = roster()
    cards = [eg.Card(i, (0, 0), "", code, False, 0, code, code, 0, 3)
             for i, code in enumerate(CODES, 1)]
    scores = {code: 100 - i for i, code in enumerate(CODES)}
    weights = dict.fromkeys(CODES, 5)
    assert eg.choose(cards, run, scores, weights) == cards[0]
    for count in (1, 2):
        cards[0] = replace(cards[0], count=count)
        assert eg.choose(cards, run, scores, weights) == cards[1]
    assert eg.choose(cards, run, scores, {**weights, "01": 6}) == cards[0]
    cards[0] = replace(cards[0], count=None, recorded_count=1)
    assert eg.choose(cards, run, scores, weights) == cards[1]
    cards[0] = replace(cards[0], count=0, recorded_count=1)
    assert eg.choose(cards, run, scores, weights) == cards[0]
    cards = [replace(c, count=2) for c in cards]
    assert eg.choose(cards, run, scores, weights) == cards[0]
    cards[1] = replace(cards[1], sync=2)
    assert eg.choose(cards, run, scores, weights) == cards[1]
