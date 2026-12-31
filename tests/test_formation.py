from __future__ import annotations

import pytest

from schemacraft_assistant.flow.formation import (
    Member,
    TeamState,
    apply_formation,
    desired_order,
    parse_counter,
    parse_team,
    should_reform,
    split_team,
)


def test_frontline_and_team_limits() -> None:
    from schemacraft_assistant.flow.formation import frontline_count, team_limit

    assert [frontline_count(p) for p in range(1, 6)] == [5, 6, 7, 8, 8]
    assert [team_limit(p) for p in range(1, 6)] == [5, 7, 9, 12, 12]


def test_order_priority_then_cost_then_sinner() -> None:
    members = [Member(2, 0), Member(3, 6), Member(4, 4), Member(1, 4), Member(5, 1, priority=9)]
    order = [m.sinner for m in desired_order(members)]
    assert order == [5, 3, 1, 4, 2]


def test_split_team_uses_plane_frontline() -> None:
    members = [Member(i, cost=10 - i) for i in range(1, 11)]
    front, bench = split_team(members, 2)
    assert len(front) == 6
    assert len(bench) == 4


def test_first_exceeded_team_limit_triggers() -> None:
    members = parse_team("1:0,2:0,3:0,4:0,5:0,6:0,7:0")
    state = TeamState(formed=True, formed_plane=1, members=members[:5], order=[1, 2, 3, 4, 5], formed_front=5)
    need, reasons = should_reform(state, members, 2)
    assert need
    assert any("超出编队人数" in r for r in reasons)


def test_same_team_no_reform() -> None:
    members = parse_team("3:6,2:0")
    state = apply_formation(TeamState(), members, 1)
    need, _ = should_reform(state, members, 1)
    assert not need


def test_parse_counter() -> None:
    assert parse_counter("参 战 人 数 8/8") == (8, 8)
    assert parse_counter("0/8") == (0, 8)
    assert parse_counter("no digits") is None


def counter_frame(selected, total):
    import cv2
    import numpy as np

    from schemacraft_assistant.capture.frame import Frame
    from schemacraft_assistant.flow import digits, formation

    pixels = np.zeros((1440, 2560, 3), np.uint8)
    templates = formation._counter_templates().templates
    for i, char in enumerate(f"{selected}/{total}"):
        x = 1375 + (i - len(str(selected))) * 35
        h = 80 if char == "/" else 71
        glyph = digits._load_slash() if char == "/" else templates[int(char)]
        pixels[79:79+h, x:x+30, 2] = cv2.resize(glyph, (30, h))
    return Frame(width=2560, height=1440, pixels=pixels.tobytes())


def test_counter_glyphs_and_bad_ocr():
    from schemacraft_assistant.cli import _frame_rgb
    from schemacraft_assistant.flow.formation import read_counter

    for total in range(1, 13):
        for selected in range(total + 1):
            frame = _frame_rgb(counter_frame(selected, total))
            assert read_counter(frame, "参战人数3/3") == (selected, total)
    for pair in ((9, 3), (0, 0), (13, 13)):
        assert read_counter(_frame_rgb(counter_frame(*pair)), "3/3") is None
    frame = _frame_rgb(counter_frame(9, 9)).copy()
    frame[:, 1375:1405] = 0
    assert read_counter(frame, "3/3") is None
    assert parse_counter("8/4") is None
    assert parse_counter("0/0") is None


@pytest.mark.parametrize("miss", [False, True])
def test_formation_parks_after_each_click(tmp_path, monkeypatch, miss):
    from types import SimpleNamespace
    from unittest.mock import Mock

    from schemacraft_assistant import cli
    from schemacraft_assistant.capture import input as mouse
    from schemacraft_assistant.capture import windows
    from schemacraft_assistant.flow import screens

    monkeypatch.setenv("SCHEMACRAFT_RUN_DIR", str(tmp_path))
    full = counter_frame(4, 4)
    window = Mock(info=SimpleNamespace(hwnd=42, client_size=(2560, 1440), client_width=2560, client_height=1440))
    frames = [full, full, counter_frame(0, 4)]
    if miss:
        one = counter_frame(1, 4)
        # 第二张连续三次无响应，复核后重置，再按原顺序排满。
        frames += [one] * (1 + 33 + 2) + [counter_frame(0, 4)]
    window.grab.side_effect = frames + [counter_frame(i, 4) for i in range(1, 5)] + [full]
    monkeypatch.setattr(windows.Window, "find", Mock(return_value=window))
    monkeypatch.setattr(windows, "enable_dpi_awareness", Mock())
    monkeypatch.setattr(screens, "read_texts", Mock(return_value={
        "sign_ocr_1": "重置选择", "sign_ocr_2": "开始战斗", "sign_ocr_3": "参战人数", "sign_ocr_4": "叁战人数3/3",
    }))
    actions = []
    api = Mock()
    api.WindowFromPoint.return_value = 42
    monkeypatch.setattr(mouse, "_user32", lambda: api)
    monkeypatch.setattr(mouse, "_cursor", lambda: (0, 0))
    monkeypatch.setattr(mouse, "focus", Mock())
    monkeypatch.setattr(mouse, "_position", lambda *args: (0, 0))
    monkeypatch.setattr(mouse, "to_screen", lambda w, x, y: (x, y))
    def record(w, msg, flags, x, y):
        if msg in (0x200, 0x201):
            actions.append(("move" if msg == 0x200 else "click", x, y))

    monkeypatch.setattr(mouse, "_post", record)
    monkeypatch.setattr(mouse.time, "sleep", lambda _: None)
    args = cli.build_parser().parse_args(["flow-form", "--team", "2:0,3:6,5:0,11:0", "--force"])
    assert cli.cmd_flow_form(args) == 0
    if miss:
        assert actions[4] == actions[16]
        assert actions[6] == actions[8] == actions[10]
        assert actions[:4] == actions[12:16]
        actions = actions[12:]
    assert [a[0] for a in actions] == ["click", "move"] * 7
    assert actions[1::2] == [("move", 2304, 144)] * 7
    assert actions[4] == ("click", 1135, 486)


def test_skip_reordering_when_everyone_fits_even_without_cache():
    for plane, limit in enumerate((5, 6, 7, 8, 8), 1):
        members = [Member(i) for i in range(1, limit + 1)]
        assert should_reform(TeamState(), members, plane) == (False, [])
        old = apply_formation(TeamState(), members[:-1], plane)
        members[-1].priority = 10
        assert not should_reform(old, members, plane)[0]


def test_only_front_changes_trigger_reorder_after_overflow():
    members = [Member(i) for i in range(1, 10)]
    team = apply_formation(TeamState(), members, 4)
    members.append(Member(10))
    assert not should_reform(team, members, 5)[0]
    members[8].cost = 1
    assert should_reform(team, members, 5)[0]
    members[8].cost = 0
    members[2].priority = 1
    assert should_reform(team, members, 5)[0]


def test_touching_two_digit_counters():
    from schemacraft_assistant.cli import _frame_rgb
    from schemacraft_assistant.flow.formation import read_counter

    for selected, total in [(0, 10), (2, 10), (9, 10), (10, 10), (10, 11), (11, 11), (12, 12)]:
        frame = _frame_rgb(counter_frame(selected, total)).copy()
        # 用一条亮线模拟相邻数字被连成一个连通域。
        for x in ([1305, 1410] if selected >= 10 else [1410]):
            frame[91:93, x+20:x+45, 2] = 255
        assert read_counter(frame) == (selected, total)
        assert read_counter(frame[:, :, ::-1]) == (selected, total)


def test_page_detection_with_shifted_title(monkeypatch):
    from schemacraft_assistant.cli import _frame_rgb
    from schemacraft_assistant.flow import formation, rewardpick, session

    def read(crop, **kwargs):
        return "开始战斗" if crop.shape[:2] == (76, 238) else "尖战人数"

    monkeypatch.setattr(rewardpick, "_ocr_any", read)
    for current, total in ((0, 10), (2, 10), (10, 10), (11, 11), (12, 12)):
        frame = _frame_rgb(counter_frame(current, total))
        assert session.observe(frame) == ("formation", total if current == total else 0)
        assert formation.on_formation({"sign_ocr_2": "开始战斗", "sign_ocr_3": "尖战人数",
                                       "sign_ocr_4": f"{current}/{total}"})
    monkeypatch.setattr(rewardpick, "_ocr_any", lambda *a, **kw: "")
    assert session.observe(frame)[0] != "formation"


def test_full_twelve_live_capture():
    from pathlib import Path

    import pytest

    from schemacraft_assistant.flow import formation, session
    from schemacraft_assistant.flow.mapscan2 import load_bgr

    path = Path(".agent_work/formation_12_526.png")
    if not path.exists():
        pytest.skip("缺少 12 人编队实机截图")
    frame = load_bgr(path)
    assert formation.read_counter(frame) == (12, 12)
    assert session.observe(frame) == ("formation", 12)
