"""普通、特殊事件识别及确认前复核。"""
from pathlib import Path
from unittest.mock import Mock

import cv2
import numpy as np
import pytest

from schemacraft_assistant.flow import event
from schemacraft_assistant.flow.route import Graph, State, choose_balanced


def image(name, width=2560):
    path = Path(".agent_work/tools/shots/流程/事件") / (name + ".png")
    if not path.exists():
        pytest.skip(f"缺少截图 {path}")
    frame = cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_COLOR)
    return cv2.resize(frame, (width, width * 9 // 16))


@pytest.mark.parametrize("width", [1920, 2560])
@pytest.mark.parametrize("name,action,row,label", [
    ("普通/1", "select", 3, "拒绝"), ("普通/2", "select", 4, "拒绝"),
    ("普通/2_1", "confirm", 4, "拒绝"), ("特殊/1", "drag", 0, ""),
    ("特殊/2", "select", 4, "头目无变化"), ("特殊/3", "confirm", 4, "头目无变化"),
])
def test_screen(name, action, row, label, width):
    state = event.read(image(name, width))
    assert (state.action, state.row, state.label) == (action, row, label)


@pytest.mark.parametrize("special", [True, False])
def test_event_sequence(monkeypatch, special):
    from schemacraft_assistant.capture.frame import Frame
    from schemacraft_assistant.cli import main

    def frame(img):
        return Frame(width=2560, height=1440, pixels=cv2.cvtColor(img, cv2.COLOR_BGR2RGB).tobytes())

    names = ["特殊/1", "特殊/2", "特殊/3"] if special else ["普通/2", "普通/2_1"]
    frames = [frame(image(name)) for name in names]
    frames.append(frame(np.zeros((1440, 2560, 3), np.uint8)))
    window = Mock()
    window.grab.side_effect = frames
    actions = []
    monkeypatch.setattr("schemacraft_assistant.capture.windows.Window.find", Mock(return_value=window))
    monkeypatch.setattr("schemacraft_assistant.capture.windows.enable_dpi_awareness", Mock())
    monkeypatch.setattr("schemacraft_assistant.capture.input.click", lambda w, *p: actions.append(p))
    monkeypatch.setattr("schemacraft_assistant.capture.input.drag", lambda w, *p: actions.append(p))
    monkeypatch.setattr("time.sleep", Mock())
    assert main(["flow-event", "--apply"]) == 0
    expected = [(2030, 1060, 2030, 695)] if special else []
    assert actions == [*expected, (1780, 981), (2310, 1108)]


def test_wrong_selection_and_missing_confirmation():
    img = image("普通/2_1")
    img[1018:1061, 2260:2360] = 0
    assert event.read(img).action == "stop"
    img = image("普通/2_1")
    img[1018:1061, 1625:1725] = 0
    assert event.read(img).action == "stop"
    assert event.read(np.zeros_like(img)).action == "stop"


def test_bounded_drag(monkeypatch):
    state = event.Event("drag", "事件", point=(50, 100), drag_to=(50, 20))
    monkeypatch.setattr(event, "read", lambda _: state)
    monkeypatch.setattr("time.sleep", Mock())
    click, drag = Mock(), Mock()
    assert not event.run(state, Mock(), click, drag, Mock())
    assert drag.call_count == 2
    click.assert_not_called()


@pytest.mark.parametrize("kind", ["event", "special", "temptation"])
def test_skip_event_when_budget_allows(kind):
    graph = Graph(kinds={0: "current", 1: "battle", 2: kind, 3: kind, 4: "battle", 5: "boss"}, boss=5)
    for i in range(5):
        graph.link(i, i + 1)
    assert choose_balanced(State(graph, 0, throws_left=5), 3) == 1
    assert choose_balanced(State(graph, 0, throws_left=2), 3) == 3


def test_scroll_if_refusal_is_not_visible():
    img = image("普通/2")
    img[1018:1061, 1720:1820] = 0
    assert event.read(img).action == "drag"


def test_selected_third_row():
    # 三选一没有选中截图，将四选一已选中的末行上移一个行距验证相对坐标。
    img = image("普通/1")
    img[645:900, 1480:] = image("普通/2_1")[927:1182, 1480:]
    state = event.read(img)
    assert (state.action, state.point) == ("confirm", (2310, 826))


@pytest.mark.parametrize("name,expected", [
    ("普通/1", [(1780, 699), (2310, 826)]),
    ("普通/2", [(1780, 981), (2310, 1108)]),
    ("特殊/2", [(1780, 981), (2310, 1108)]),
    ("普通/2_1", [(2310, 1108)]),
])
@pytest.mark.parametrize("width", [1920, 2560])
def test_direct_confirmation_without_reading_again(monkeypatch, name, expected, width):
    initial = event.read(image(name, width))
    monkeypatch.setattr("time.sleep", Mock())
    actions = []
    grab = Mock(side_effect=AssertionError("选中后不能再次读取页面"))
    assert event.run(initial, grab, lambda *pt: actions.append(pt), Mock(), Mock())
    assert actions == [(round(x * width / 2560), round(y * width / 2560)) for x, y in expected]
    grab.assert_not_called()


@pytest.mark.parametrize("kind,still_here", [("special", True), ("event", True), ("event", False)])
def test_unreadable_exit_positions(monkeypatch, kind, still_here):
    frame = np.zeros((1440, 2560, 3), np.uint8)
    state = event.Event("drag", "破布之丘", point=(2030, 1060), drag_to=(2030, 695))
    monkeypatch.setattr(event, "read", Mock(side_effect=[state, state, state if still_here else event.Event()]))
    monkeypatch.setattr("time.sleep", Mock())
    clicks = []
    drag = Mock()
    assert event.run(state, lambda: frame, lambda *p: clicks.append(p), drag, print, kind=kind)
    assert drag.call_count == 2
    expected = [(1780, 981), (2310, 1108)]
    if kind == "event" and still_here:
        expected += [(1780, 699), (2310, 826)]
    assert clicks == expected


def test_hover_first_option_does_not_hide_refusal():
    img = image("普通/2")
    img[105:165, 1510:2100, 0] = 255
    state = event.read(img, "event")
    assert (state.action, state.row, state.label) == ("select", 4, "拒绝")
