from __future__ import annotations

import numpy as np
import pytest

from schemacraft_assistant.flow import pack as pack_mod
from schemacraft_assistant.flow.pack import (
    Pack,
    PackScreen,
    clean_keyword,
    identify_drawn_back,
    parse_refresh_counter,
    refresh_plan,
    run_pack_flow,
)


def _screen(fronts: list[Pack], backs: list[Pack], left: int = 10, total: int = 10) -> PackScreen:
    return PackScreen(fronts=fronts, backs=backs, refresh_left=left, refresh_total=total)


def test_pack_order_is_level_then_persona_then_attribute() -> None:
    a = Pack(1, False, level=2, keyword="流血", personas=2, egos=None)
    b = Pack(2, False, level=2, keyword="流血", personas=1, egos=1)
    c = Pack(3, False, level=1, keyword="燃烧", personas=3, egos=1)
    d = Pack(1, False, level=2, keyword="烧伤", personas=2, egos=None)
    e = Pack(2, False, level=2, keyword="技术解放联盟", personas=2, egos=1)
    assert a.score() > b.score()  # more personas wins on same level
    assert a.score() > c.score()  # level wins
    assert d.score()[2] == 1 and e.score()[2] == 0  # 7 attribute keywords beat others
    assert e.score() > b.score()  # more personas wins before the keyword tiebreak


def test_refresh_plan_conditions() -> None:
    fronts = [
        Pack(1, False, level=4, keyword="流血", personas=2),
        Pack(2, False, level=3, keyword="沉沦", personas=2),
        Pack(3, False, level=5, keyword="烧伤", personas=1),
    ]
    backs = [
        Pack(1, True, level=6, keyword="烧伤", personas=1),
        Pack(2, True, level=1, keyword="LCB", personas=1),
        Pack(3, True, level=2, keyword="破裂", personas=1),
    ]
    base = _screen(fronts, backs, left=10, total=10)
    # 逐次重评，保留当前最好的一包。
    assert refresh_plan(base, 3, set()) == []
    assert refresh_plan(base, 4, set()) == [2, 1]  # lowest level first
    assert refresh_plan(base, 4, {2}) == [2, 1]  # same slot is still weakest
    assert refresh_plan(_screen(fronts, backs, left=10, total=5), 4, set()) == []
    no_back = _screen(fronts, [Pack(1, True, level=2, keyword="x", personas=1)], 10, 10)
    assert refresh_plan(no_back, 4, set()) == []
    low_front = _screen([Pack(1, False, level=3, keyword="x", personas=1)], backs, 10, 10)
    assert refresh_plan(low_front, 4, set()) == []


def test_clean_keyword_and_counter() -> None:
    assert clean_keyword(" 一 流 血 ") == "流血"
    assert clean_keyword("Seven协会") == "Seven协会"
    assert clean_keyword("seven协会") == "Seven协会"
    assert parse_refresh_counter("刷新次数 13/13") == (13, 13)
    assert parse_refresh_counter("刷新次数") is None


def test_identify_drawn_back() -> None:
    backs = [
        Pack(1, True, level=6, keyword="烧伤", personas=1),
        Pack(2, True, level=2, keyword="破裂", personas=1),
    ]
    assert identify_drawn_back(Pack(1, False, level=6, keyword="烧伤", personas=1), backs) == 1
    assert identify_drawn_back(Pack(1, False, level=2, keyword="破裂", personas=1), backs) == 2
    assert identify_drawn_back(Pack(1, False, level=3, keyword="未知", personas=1), backs) is None


def test_run_pack_flow_dry_run_reads_only(monkeypatch: pytest.MonkeyPatch) -> None:
    screen = _screen(
        [Pack(1, False, level=2, keyword="流血", personas=2), Pack(2, False, level=1, keyword="x", personas=1),
         Pack(3, False, level=1, keyword="y", personas=1)],
        [], 5, 5,
    )
    monkeypatch.setattr(pack_mod, "read_pack_screen", lambda _img: screen)
    logs: list[str] = []
    result = run_pack_flow(
        grab_bgr=lambda: np.zeros((4, 4, 3), np.uint8),
        click_xy=lambda *_a: (_ for _ in ()).throw(AssertionError("should not click")),
        plane=4, sleep=lambda _s: None, log=logs.append, dry_run=True,
    )
    assert result["ok"] and result["dry_run"]
    assert result["picked"].slot == 1
    assert any("选择前排第 1 个卡包" in line for line in logs)


def test_run_pack_flow_refreshes_and_unpacks(monkeypatch: pytest.MonkeyPatch) -> None:
    before = _screen(
        [
            Pack(1, False, level=4, keyword="流血", personas=2),
            Pack(2, False, level=3, keyword="沉沦", personas=2),
            Pack(3, False, level=5, keyword="烧伤", personas=1),
        ],
        [
            Pack(1, True, level=6, keyword="烧伤", personas=1),
            Pack(2, True, level=1, keyword="LCB", personas=1),
            Pack(3, True, level=2, keyword="破裂", personas=1),
        ],
        left=7, total=8,
    )
    after_refresh = _screen(
        [
            Pack(1, False, level=4, keyword="流血", personas=2),
            Pack(2, False, level=6, keyword="烧伤", personas=1),
            Pack(3, False, level=5, keyword="烧伤", personas=1),
        ],
        before.backs, left=5, total=8,
    )
    middle = _screen([before.fronts[0], Pack(2, False, level=1, keyword="LCB", personas=1),
                      before.fronts[2]], [before.backs[0], before.backs[2]], left=6, total=8)
    screens = iter([before, before, middle, after_refresh])
    ready = iter([False, False, False, True])
    monkeypatch.setattr(pack_mod, "reward_ready", lambda _img: next(ready))
    monkeypatch.setattr(pack_mod, "read_pack_screen", lambda _img: next(screens))
    clicks: list[tuple[int, int]] = []
    logs: list[str] = []
    result = run_pack_flow(
        grab_bgr=lambda: np.zeros((4, 4, 3), np.uint8),
        click_xy=lambda x, y: clicks.append((x, y)),
        plane=4, sleep=lambda _s: None, log=logs.append, still_on_page=lambda _img: len(clicks) <= 2,
    )
    assert result["ok"]
    assert result["refreshed"] == [2, 2]
    assert result["drawn"] == {2: 1}
    assert result["picked"].slot == 2
    assert clicks[0] == clicks[1] == pack_mod.refresh_center(2)
    assert len(clicks) == 4
    assert any("已刷出高等级卡包" in line for line in logs)


@pytest.mark.parametrize(("label", "button", "title", "ok"), [
    ("刷新次数", "拆开卡包", "", True),
    ("刷新次数", "", "战斗奖励：卡包选择", True),
    ("刷新次数", "", "卡包内容", False),
    ("", "拆开卡包", "卡包选择", False),
])
def test_pack_page_requires_two_marks(monkeypatch, label, button, title, ok):
    from schemacraft_assistant.flow import rewardpick

    def read(crop, **kwargs):
        return {(38, 110): label, (74, 212): button, (110, 650): title, (150, 700): title}[crop.shape[:2]]

    monkeypatch.setattr(rewardpick, "_ocr_any", read)
    assert pack_mod.on_pack_page(np.zeros((1440, 2560, 3), np.uint8)) is ok


def test_unpack_timeout_does_not_submit_twice(monkeypatch):
    screen = _screen([Pack(1, False, level=2, keyword="流血", personas=2)], [])
    monkeypatch.setattr(pack_mod, "read_pack_screen", lambda _: screen)
    monkeypatch.setattr(pack_mod, "reward_ready", lambda _: False)
    monkeypatch.setattr(pack_mod, "on_pack_page", lambda _: False)
    clock = iter([0, 0, 3, 3, 15, 15, 61, 61])
    monkeypatch.setattr("schemacraft_assistant.capture.recovery.active_time", lambda: next(clock))
    clicks, logs = [], []
    result = run_pack_flow(lambda: object(), lambda x, y: clicks.append((x, y)),
                           plane=1, max_refresh=0, sleep=lambda _: None, log=logs.append)
    assert not result["ok"]
    assert clicks == [pack_mod.pack_center(1), pack_mod.button_center()]
    assert "超时" in logs[-1]


@pytest.mark.parametrize("digit", [3, 5])
def test_pack_level_with_blue_glow(digit):
    glyph = pack_mod._load_digit_templates()[digit][-1]
    crop = np.full((64, 48, 3), (205, 110, 75), dtype=np.uint8)
    crop[8:56, 8:40][glyph] = (255, 215, 190)
    assert pack_mod._lit_level(crop)[0] == digit


def test_unpack_only_allows_level_change():
    from schemacraft_assistant.flow import rewardpick, sinnerpack

    layout = rewardpick.LAYOUTS["2sinner"]
    expected = sinnerpack.Header(3, layout, 0, 0)
    assert expected.same_selection(sinnerpack.Header(5, layout, 0, 0))
    assert not expected.same_selection(sinnerpack.Header(5, layout, 1, 0))
    assert not expected.same_selection(sinnerpack.Header(5, rewardpick.LAYOUTS["1sinner1ego"], 0, 0))
