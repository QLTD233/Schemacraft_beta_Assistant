"""同步成长的固定编号、禁选标记和升级排序。"""
from dataclasses import replace
from pathlib import Path

import cv2
import numpy as np
import pytest

from schemacraft_assistant.flow import growth as g

SHOTS = Path(".agent_work/tools/shots/流程")


def test_growth_priority_and_cost():
    first = g.Card("01", (0, 0), "ready", 1, 2, "a")
    second = g.Card("03", (1, 0), "ready", 2, 3, "b")
    third = g.Card("07", (2, 0), "ready", 3, 4, "c")
    cards = [first, second, third]
    weights = {"a": 4, "b": 4, "c": 4}
    scores = {"a": 400000, "b": 399998, "c": 399999}
    levels = {"a": 1, "b": 2, "c": 3}
    assert g.choose(cards, "01", weights, scores, levels=levels) == first
    assert g.choose(cards, "02", weights, scores, levels=levels) == third
    assert g.choose(cards, "07", weights, scores, levels=levels, limit=2) == second
    assert g.choose(cards, "", dict(weights, a=5), scores, levels=levels) == first
    assert g.choose([replace(first, status="blocked"), second], "01", weights, scores, levels=levels) == second
    assert g.choose([first, replace(second, identity_id="")], "", weights, scores, levels=levels) == first
    assert g.choose([], "", weights, scores, levels=levels) is None
    assert g.choose(cards, "", weights, scores, levels={}) == first
    assert g.choose(cards, "", weights, scores, levels={"a": 2, "b": 1, "c": 1}) == first
    assert not g.level_matches(first, 2)
    assert g.level_matches(first, 1)
    assert g.level_matches(replace(first, level=None, status="unknown"), 1)
    assert g.choose(cards, "01", weights, scores, levels=dict(levels, a=4)) == third


@pytest.mark.parametrize("width", [1920, 2560])
@pytest.mark.parametrize(("path", "blocked", "ready"), [
    ("首领流程/图式通关奖励/成长/1/1.png", [], [2, 3, 5, 6, 10, 11, 12]),
    ("休整/休息_成长/1.png", [], [2, 3, 5, 9, 10, 11, 12]),
    ("休整/休息_成长/2.png", [6], [2, 3, 5, 7, 8, 10]),
    ("休整/休息_成长/3.png", [3, 6, 8], [2, 4, 5, 7, 10]),
])
def test_fixed_positions(path, blocked, ready, width):
    f = SHOTS / path
    if not f.exists():
        pytest.skip(f"缺少本地截图 {f}")
    img = cv2.imdecode(np.fromfile(f, np.uint8), cv2.IMREAD_COLOR)
    frame = cv2.resize(img, (width, width * 9 // 16))
    layout = g.REST if path.startswith("休整") else g.BOSS
    assert g.on_page(frame, layout)
    cards = g.read_cards(frame, layout, names=False)
    assert [int(c.sinner) for c in cards] == list(range(1, 13))
    assert [int(c.sinner) for c in cards if c.status == "blocked"] == blocked
    assert [int(c.sinner) for c in cards if c.status == "ready"] == ready


def test_first_plane_click_sequence(monkeypatch, tmp_path, map_frame):
    from unittest.mock import Mock

    from schemacraft_assistant.capture.frame import Frame
    from schemacraft_assistant.cli import main
    from schemacraft_assistant.flow import plane_record

    def load(name):
        path = SHOTS / "首领流程/图式通关奖励" / name
        if not path.exists():
            pytest.skip(f"缺少截图 {path}")
        return cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_COLOR)

    def frame(img, blue=False):
        bgr = img.copy()
        if blue:
            bgr[1276:1361, 2165:2420, 0] = 255
        return Frame(width=2560, height=1440, pixels=cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB).tobytes())

    from schemacraft_assistant.run.state import RunState

    monkeypatch.setenv("SCHEMACRAFT_RUN_DIR", str(tmp_path))
    run = RunState.create(plane=2)
    run.enrol("03", "测试", identity_id="10315", sync=2)
    run.save()
    base, growth = load("基础/1.png"), load("成长/1/1.png")
    window = Mock()
    window.grab.side_effect = [
        frame(base), frame(base, True), frame(growth), frame(growth, True), frame(map_frame), frame(map_frame)
    ]
    click = Mock()
    monkeypatch.setattr("schemacraft_assistant.capture.windows.Window.find", Mock(return_value=window))
    monkeypatch.setattr("schemacraft_assistant.capture.windows.enable_dpi_awareness", Mock())
    monkeypatch.setattr("schemacraft_assistant.capture.input.click", click)
    monkeypatch.setattr(plane_record, "advance_plane_after_boss", Mock())
    monkeypatch.setattr("time.sleep", Mock())
    def check_before_click(_, x, y, **kwargs):
        if (x, y) == (1089, 554):
            assert RunState.load().sinner("03").identity.sync == 3

    click.side_effect = check_before_click
    assert main(["flow-clearance", "--plane", "1", "--apply", "--priority-sinner", "03"]) == 0
    assert RunState.load().sinner("03").identity.sync == 3
    assert [call.args[1:] for call in click.call_args_list] == [(985, 757), (2292, 1318), (1089, 554), (2292, 1318)]


def test_rest_growth_preview_ignores_priority_and_never_clicks(tmp_path, monkeypatch):
    import json
    from unittest.mock import Mock

    from schemacraft_assistant.capture.frame import Frame
    from schemacraft_assistant.cli import main
    from schemacraft_assistant.flow import elite

    path = SHOTS / "休整/休息_成长/1.png"
    if not path.exists():
        pytest.skip(f"缺少截图 {path}")
    img = cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_COLOR)
    window = Mock()
    window.grab.return_value = Frame(width=2560, height=1440, pixels=cv2.cvtColor(img, cv2.COLOR_BGR2RGB).tobytes())
    click = Mock()
    monkeypatch.setattr("schemacraft_assistant.capture.windows.Window.find", Mock(return_value=window))
    monkeypatch.setattr("schemacraft_assistant.capture.windows.enable_dpi_awareness", Mock())
    monkeypatch.setattr("schemacraft_assistant.capture.input.click", click)
    cards = [g.Card("03", (0, 0), "ready", 1, 2, "a"), g.Card("11", (1, 0), "ready", 2, 3, "b")]
    monkeypatch.setattr(g, "read_cards", lambda *_, **kw: cards)
    monkeypatch.setattr(elite, "identity_scores", lambda _: ({"a": 400000, "b": 399999}, {"a": 4, "b": 4}))
    from schemacraft_assistant.run import state

    run = state.RunState.create()
    run.sinner("03").identity.enrol("A", identity_id="a", sync=1)
    run.sinner("11").identity.enrol("B", identity_id="b", sync=2)
    monkeypatch.setattr(state, "default_path", lambda: tmp_path / "current.json")
    run.save()
    dest = tmp_path / "rest.json"
    assert main(["flow-clearance", "--plane", "1", "--priority-sinner", "03", "--json", str(dest)]) == 0
    data = json.loads(dest.read_text(encoding="utf8"))
    assert data["page"] == "rest_growth" and data["priority_sinner"] == "" and data["chosen"] == "11"
    click.assert_not_called()


@pytest.mark.parametrize(("plane", "warning"), [(1, True), (4, False)])
def test_rest_sequence(monkeypatch, plane, warning, tmp_path, map_frame):
    from unittest.mock import Mock

    from schemacraft_assistant.capture.frame import Frame
    from schemacraft_assistant.cli import main
    from schemacraft_assistant.flow import elite, rest

    def load(name):
        path = SHOTS / "休整" / name
        if not path.exists():
            pytest.skip(f"缺少截图 {path}")
        return cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_COLOR)

    def frame(img):
        return Frame(width=2560, height=1440, pixels=cv2.cvtColor(img, cv2.COLOR_BGR2RGB).tobytes())

    from schemacraft_assistant.run.state import RunState

    monkeypatch.setenv("SCHEMACRAFT_RUN_DIR", str(tmp_path))
    run = RunState.create(plane=plane)
    run.enrol("04", "测试", identity_id="10415", sync=2)
    run.save()
    start, selected = load("初始/1.png"), load("初始/第4层.png")
    popup, growth = load("初始/2.png"), load("休息_成长/3.png")
    other = start.copy()
    rest.crop(other, rest.CARD1)[:] = rest.crop(selected, rest.CARD2)
    assert rest.page(other) == "rest_other"
    outline = selected.copy()
    rest.crop(outline, rest.SELECT)[:] = rest.crop(start, rest.SELECT)
    assert rest.page(outline) == "rest_selected"
    for y in (1150, 1250):
        outline[y:y+10, 2100:2376] = (200, 30, 15)
    assert rest.page(outline) == "rest_selected"
    blue = growth.copy()
    blue[1171:1244, 2081:2390, 0] = 255
    frames = [start, selected] if plane == 1 else [selected]
    if warning:
        frames.append(popup)
    frames.extend([growth, blue, map_frame, map_frame])
    window, click = Mock(), Mock()
    window.grab.side_effect = [frame(img) for img in frames]
    monkeypatch.setattr("schemacraft_assistant.capture.windows.Window.find", Mock(return_value=window))
    monkeypatch.setattr("schemacraft_assistant.capture.windows.enable_dpi_awareness", Mock())
    monkeypatch.setattr("schemacraft_assistant.capture.input.click", click)
    monkeypatch.setattr("time.sleep", Mock())
    cards = g.read_cards(growth, g.REST)
    weights = {c.identity_id: (6 if c.sinner == "04" else 1) for c in cards if c.status == "ready"}
    monkeypatch.setattr(elite, "identity_scores", lambda _: (weights, weights))
    def check_before_click(_, x, y, **kwargs):
        if (x, y) == (1472, 462):
            assert RunState.load().sinner("04").identity.sync == 3

    click.side_effect = check_before_click
    assert main(["flow-rest", "--plane", str(plane), "--apply"]) == 0
    assert RunState.load().sinner("04").identity.sync == 3
    expected = [(1464, 596)] if plane == 1 else []
    expected.append((2238, 1204))
    if warning:
        expected.append((1475, 917))
    expected.extend([(1472, 462), (2235, 1207)])
    assert [call.args[1:] for call in click.call_args_list] == expected


def test_rest_unlit_tries_confirm_once_before_retry_delay():
    from unittest.mock import Mock, patch

    from schemacraft_assistant.flow import rest

    click = Mock()
    img = np.zeros((720, 1280, 3), np.uint8)
    with patch.object(rest, "page", return_value="rest_start"), patch("time.sleep"):
        assert rest.advance(img, "rest_start", lambda: img, click) is None
    assert [c.args for c in click.call_args_list] == [(732, 298), rest.center(img, rest.SELECT)]


def test_frontline_only_with_eligible_cards():
    from dataclasses import replace

    first = g.Card("01", (0, 0), "ready", 1, 2, "10101")
    second = g.Card("02", (0, 0), "ready", 2, 3, "10201")
    reserve = g.Card("09", (0, 0), "ready", 3, 4, "10901")
    weights = {"10101": 3, "10201": 3, "10901": 9}
    scores = {"10101": 2, "10201": 1, "10901": 3}
    levels = {"10101": 1, "10201": 2, "10901": 3}
    front = frozenset({"01", "02"})

    def choose(cards, active=front):
        return g.choose(cards, "", weights, scores, levels=levels, frontline=active)

    cards = [first, second, reserve]
    assert choose(cards) == second
    assert choose(cards, frozenset()) == reserve
    weights["10101"] = 4
    assert choose(cards) == first
    assert choose([replace(first, status="blocked"), second, reserve]) == second
    levels["10201"] = 4
    assert choose([replace(first, status="blocked"), second, reserve]) == reserve


def test_rest_retry_selected_only(monkeypatch):
    from schemacraft_assistant.flow import rest

    img = np.zeros((720, 1280, 3), np.uint8)
    stages = iter(["rest_selected", "rest_selected", "rest_growth"])
    clock = iter([0, 4, 5, 5])
    monkeypatch.setattr(rest, "active_time", lambda: next(clock))
    monkeypatch.setattr(rest, "polls", lambda _: range(3))
    monkeypatch.setattr(rest, "page", lambda _: next(stages))
    clicks = []
    assert rest.advance(img, "rest_selected", lambda: img, lambda x, y: clicks.append((x, y))) is img
    assert clicks == [rest.center(img, rest.SELECT)] * 2


def test_growth_dim_and_desaturated():
    path = SHOTS / "休整/休息_成长/3.png"
    if not path.exists():
        pytest.skip(f"缺少本地截图 {path}")
    frame = cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_COLOR)
    gray = cv2.cvtColor(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY), cv2.COLOR_GRAY2BGR)
    dim = cv2.addWeighted(frame, .65, gray, .27, 0)
    cards = g.read_cards(dim, g.REST, names=False)
    assert [int(c.sinner) for c in cards if c.status == "blocked"] == [3, 6, 8]
    assert [int(c.sinner) for c in cards if c.status == "ready"] == [2, 4, 5, 7, 10]
