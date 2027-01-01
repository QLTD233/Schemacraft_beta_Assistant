"""选人（4_1）控制器：名字匹配与点卡校验的离线测试。"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import cv2
import numpy as np
import pytest

from schemacraft_assistant.flow.select import (
    START_READY,
    CardCandidate,
    SelectError,
    Selector,
    match_name,
)

NAMES = [
    "高级定制:: 黑派 品牌经理",
    "LCB 罪人",
    "W公司 2级 清扫人员",
    "食指 代行者 绽放E.G.O:: 代行",
]


def test_match_name_exact_ignoring_space() -> None:
    assert match_name("高级定制::黑派品牌经理", NAMES) == ("高级定制:: 黑派 品牌经理", 1.0)


def test_match_name_fuzzy_above_threshold() -> None:
    name, ratio = match_name("高级定制：黑派 品牌经", NAMES)
    assert name == "高级定制:: 黑派 品牌经理"
    assert 0.7 <= ratio < 1.0


def test_match_name_below_threshold_returns_none() -> None:
    name, ratio = match_name("完全无关的名字", NAMES)
    assert name == ""
    assert ratio < 0.6


def test_card_center_is_name_box_shifted_up() -> None:
    card = CardCandidate(name="LCB 罪人", ratio=1.0, box=(2000, 700, 100, 20))
    assert card.center == (2050, 710)


class _StubSelector(Selector):
    """不碰窗口：只重写点击/读数/日志。"""

    def __init__(self, *, slots: int | None, budget: int | None, lit: bool = False) -> None:
        self.slots = slots
        self.budget = budget
        self.lit = lit
        self.clicked: list[tuple[int, int]] = []

    def _log(self, message: str) -> None:  # type: ignore[override]
        self.messages = [*getattr(self, "messages", []), message]

    def _click(self, x: int, y: int) -> None:  # type: ignore[override]
        self.clicked.append((x, y))

    def read_state(self) -> tuple[int | None, int | None]:  # type: ignore[override]
        return self.slots, self.budget

    def button_lit(self) -> bool:  # type: ignore[override]
        return self.lit


def test_pick_card_accepts_expected_slots_and_budget() -> None:
    selector = _StubSelector(slots=2, budget=0)
    card = CardCandidate(name="LCB 罪人", ratio=1.0, box=(2000, 700, 100, 20))
    selector.pick_card(card, expect_slots=2, expect_budget=0, cost=0)
    assert selector.clicked == [(2050, 710)]


def test_pick_card_stops_on_wrong_budget() -> None:
    selector = _StubSelector(slots=2, budget=3)
    card = CardCandidate(name="LCB 罪人", ratio=1.0, box=(2000, 700, 100, 20))
    with pytest.raises(SelectError, match="剩余经费"):
        selector.pick_card(card, expect_slots=2, expect_budget=0, cost=0)


def test_pick_card_falls_back_to_lit_button_at_full_team() -> None:
    selector = _StubSelector(slots=None, budget=0, lit=True)
    card = CardCandidate(name="LCB 罪人", ratio=1.0, box=(2000, 700, 100, 20))
    selector.pick_card(card, expect_slots=4, expect_budget=0, cost=0)
    assert any("蓝底" in message for message in selector.messages)


def test_pick_card_rejects_when_button_not_lit() -> None:
    selector = _StubSelector(slots=None, budget=0, lit=False)
    card = CardCandidate(name="LCB 罪人", ratio=1.0, box=(2000, 700, 100, 20))
    with pytest.raises(SelectError, match="构筑开始"):
        selector.pick_card(card, expect_slots=4, expect_budget=0, cost=0)


class _FrameStub(Selector):
    """只提供画面：用于 start_ready / enter 的离线测试。"""

    def __init__(self, rgb: np.ndarray[Any, Any]) -> None:
        self.rgb = rgb
        self.clicked: list[tuple[int, int]] = []

    def _log(self, message: str) -> None:  # type: ignore[override]
        pass

    def _click(self, x: int, y: int) -> None:  # type: ignore[override]
        self.clicked.append((x, y))

    def grab(self) -> tuple[np.ndarray[Any, Any], SimpleNamespace]:  # type: ignore[override]
        return self.rgb, SimpleNamespace(width=self.rgb.shape[1])

    def _numbers(self, rgb):
        return self.read_slots()

    def read_slots(self) -> tuple[int | None, int | None]:  # type: ignore[override]
        return (None, None)

    def read_panel(self, names: Any) -> list[CardCandidate]:  # type: ignore[override]
        return []


def test_start_ready_matches_blue_button() -> None:
    template = cv2.imread(str(START_READY), cv2.IMREAD_GRAYSCALE)
    assert template is not None
    canvas = np.zeros((1440, 2560, 3), dtype=np.uint8)
    canvas[1240 : 1240 + template.shape[0], 950 : 950 + template.shape[1]] = template[..., None]
    stub = _FrameStub(canvas)
    point = stub.start_ready()
    assert point is not None
    assert abs(point[0] - (950 + template.shape[1] // 2)) <= 2
    assert abs(point[1] - (1240 + template.shape[0] // 2)) <= 2


def test_start_ready_returns_none_on_plain_screen() -> None:
    stub = _FrameStub(np.zeros((1440, 2560, 3), dtype=np.uint8))
    assert stub.start_ready() is None


def test_enter_clicks_ready_button() -> None:
    stub = _FrameStub(np.zeros((1440, 2560, 3), dtype=np.uint8))
    stub.start_ready = lambda: (123, 456)  # type: ignore[method-assign]
    assert stub.enter(timeout=0.2) is True
    assert stub.clicked == [(123, 456)]


def test_find_card_without_scroll_raises() -> None:
    stub = _FrameStub(np.zeros((1440, 2560, 3), dtype=np.uint8))
    with pytest.raises(SelectError, match="找不到"):
        stub.find_card("LCB 罪人", ["LCB 罪人"])


def test_ready_count_without_button_highlight(monkeypatch):
    stub = _FrameStub(np.zeros((1440, 2560, 3), dtype=np.uint8))
    monkeypatch.setattr(stub, "read_slots", lambda: (4, 0))
    assert stub.start_ready() == (1168, 1308)
    monkeypatch.setattr(stub, "read_slots", lambda: (3, 0))
    assert stub.start_ready() is None


@pytest.mark.parametrize("width,height", [(2560, 1440), (1920, 1080), (1600, 900), (1280, 720)])
def test_initial_selection_coordinates(monkeypatch, width, height):
    from schemacraft_assistant.flow import select

    frame = SimpleNamespace(width=width, height=height, pixels=bytes(width * height * 3))
    window = SimpleNamespace(grab=lambda: frame)
    selector = Selector(SimpleNamespace(spec=lambda key: None), window)
    clicks = []
    monkeypatch.setattr(select, "click", lambda win, x, y, **kw: clicks.append((x, y)))
    assert selector.grab()[0].shape == (1440, 2560, 3)
    assert selector.read_slots() == (None, None)
    selector._click(1854, 1319)
    assert clicks == [(round(1854 * width / 2560), round(1319 * height / 1440))]


def test_pair_search_outside_image():
    from schemacraft_assistant.flow.digits import find_pairs

    assert find_pairs(np.zeros((1080, 1920, 3), np.uint8)) == []
