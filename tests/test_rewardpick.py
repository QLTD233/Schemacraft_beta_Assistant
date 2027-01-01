"""拆包后奖励选择页（flow/rewardpick.py）的离线单测。"""

from __future__ import annotations

from typing import Any

import numpy as np

from schemacraft_assistant.flow import rewardpick as rp


def _bars(count: int, wide_iv: bool = False) -> np.ndarray:
    img = np.zeros((41, 58, 3), np.uint8)
    if wide_iv:
        img[5:36, 8:12] = (0, 200, 255)
        img[5:36, 16:28] = (0, 200, 255)
        return img
    for i in range(count):
        x = 10 + i * 12
        img[4:38, x : x + 4] = (0, 200, 255)
    return img


def test_layout_lookup() -> None:
    assert rp.layout_for(1, 1) is rp.LAYOUTS["1sinner1ego"]
    assert rp.layout_for(1, 2) is rp.LAYOUTS["1sinner2ego"]
    assert rp.layout_for(0, 2) is rp.LAYOUTS["2ego"]
    assert rp.layout_for(2, 0) is rp.LAYOUTS["2sinner"]
    assert rp.layout_for(2, 1) is rp.LAYOUTS["2sinner1ego"]
    assert rp.layout_for(3, 0) is rp.LAYOUTS["3sinner"]
    assert rp.layout_for(0, 3) is None  # 3ego 不取
    assert rp.layout_for(1, 0) is None
    counts = {
        "1sinner1ego": (3, 2),
        "1sinner2ego": (2, 5),
        "2ego": (0, 5),
        "2sinner": (5, 0),
        "2sinner1ego": (5, 2),
        "3sinner": (7, 0),
    }
    for name, (ni, ne) in counts.items():
        lay = rp.LAYOUTS[name]
        assert len(lay.identity_rects) == ni
        assert len(lay.ego_rects) == ne
        assert rp.layout_for(lay.required_identity, lay.required_ego) is lay


def test_sync_level_bars() -> None:
    for n in (1, 2, 3):
        level, areas = rp.read_sync_level(_bars(n))
        assert level == n
        assert len(areas) == n
    level_iv, areas_iv = rp.read_sync_level(_bars(0, wide_iv=True))
    assert level_iv == 4
    assert areas_iv
    empty, _ = rp.read_sync_level(np.zeros((41, 58, 3), np.uint8))
    assert empty is None


def test_parse_selected_text_last_action() -> None:
    assert rp.parse_selected_text("替换堂吉诃德的人格，装备鸿璐的E.G.O") == ("equip_ego", "鸿璐")
    assert rp.parse_selected_text("堂吉诃德的残片+1(1/2)，编入罗佳") == ("enlist", "罗佳")
    assert rp.parse_selected_text("替换以实玛利的E.G.O.E.G.O泛用残片+2") == ("replace_ego", "以实玛利")
    assert rp.parse_selected_text("替换良秀的人格") == ("replace_persona", "良秀")
    assert rp.parse_selected_text("未选择人格/E.G.O.")[0] == "unknown"
    assert rp.parse_selected_text("未选择人格/E.G.O.※人格同步所需残片（1/2/3阶段同步）")[0] == "shard"
    # 卡面名称识别/ 四张图（编入人格、替换人格、装备 EGO、替换 EGO）
    assert rp.parse_selected_text("编入李箱") == ("enlist", "李箱")
    assert rp.parse_selected_text("替换良秀的人格") == ("replace_persona", "良秀")
    assert rp.parse_selected_text("装备鸿璐的E.G℃") == ("equip_ego", "鸿璐")
    assert rp.parse_selected_text("替换以实玛利的E.G.O•E.G℃泛用歹") == ("replace_ego", "以实玛利")


def test_confirm_blue_detection() -> None:
    # BGR: 灰色按钮
    x, y, w, h = rp.SIGN_BOXES["confirm"]
    canvas = np.zeros((1440, 2560, 3), np.uint8)
    canvas[y : y + h, x : x + w] = (80, 80, 80)
    is_blue, depth, frac = rp.read_confirm_blue(canvas, 1.0)
    assert not is_blue
    assert depth < 5
    canvas[y : y + h, x : x + w] = (220, 70, 40)
    is_blue, depth, frac = rp.read_confirm_blue(canvas, 1.0)
    assert is_blue or frac > 0.5
    assert depth > 30


def test_click_centers_inside_rects() -> None:
    lay = rp.LAYOUTS["1sinner1ego"]
    for slot in (1, 2, 3):
        x, y = rp.identity_center(slot, layout=lay)
        rx, ry, rw, rh = lay.identity_rects[slot - 1]
        assert rx < x < rx + rw and ry < y < ry + rh
        sx, sy = rp.identity_shard_center(slot, layout=lay)
        assert rx < sx < rx + rw and ry < sy < ry + rh
    for slot in (1, 2):
        x, y = rp.ego_center(slot, layout=lay)
        rx, ry, rw, rh = lay.ego_rects[slot - 1]
        assert rx < x < rx + rw and ry < y < ry + rh
        sx, sy = rp.ego_shard_center(slot, layout=lay)
        assert rx < sx < rx + rw and ry < sy < ry + rh
    cx, cy = rp.confirm_center()
    assert 2100 < cx < 2400 and 1280 < cy < 1400


def test_ego_top_labels_ocr() -> None:
    def fake(empty_text: str) -> Any:
        calls = {"n": 0}

        def reader(rgb: np.ndarray[Any, Any], **kwargs: Any) -> str:
            calls["n"] += 1
            return empty_text

        return reader

    empty = np.zeros((37, 117, 3), np.uint8)
    _r, _s, has = rp.read_ego_top_labels(empty, empty, reader=fake(""))
    assert not has
    label = rp._compact(rp.read_ego_top_labels(empty, empty, reader=fake("替换E.G.O"))[0])
    assert "替换" in label
    shard = rp.read_ego_top_labels(empty, empty, reader=fake("E.G.O残片+2"))[1]
    assert shard


def test_matching_helpers() -> None:
    assert rp._similarity("中指 幼妹", "中指幼妹") > 0.99
    assert rp._similarity("し协会 东部3科", "L协会 东部3科") >= 0.5
    assert rp.clean_name("纟定放E.G.O:: 山茶花").startswith("绽放")


def test_selected_text_fuzzy_sinners() -> None:
    assert rp.parse_selected_text("编入里箱") == ("enlist", "李箱")
    assert rp.parse_selected_text("替换堂吉河德的人格") == ("replace_persona", "堂吉诃德")
    assert rp.parse_selected_text("装备以实马力的E.G℃") == ("equip_ego", "以实玛利")
    assert rp.parse_selected_text("替换奥提丝的人格") == ("replace_persona", "奥提斯")
    assert rp.parse_selected_text("编入 希斯克里夫") == ("enlist", "希斯克利夫")
    assert rp.parse_selected_text("装备格里高儿的E.G℃") == ("equip_ego", "格里高尔")
    assert rp.parse_selected_text("编入堂吉诃德，替换以实玛利的E.G.O") == ("replace_ego", "以实玛利")


def test_clean_name_and_lexicon_choose() -> None:
    assert rp.clean_name("SEASON 1 流浪乐队老大") == "流浪乐队老大"
    assert rp.clean_name("C协会 南部5科").startswith("し协会")
    assert rp.clean_name("脑叶公司E.G．0：悔恨") == "脑叶公司EGO悔恨"
    assert rp.clean_name("纟定放E.G℃ 山茶花").startswith("绽放")
    lexicon = ["流浪乐队 老大", "中指 幼妹"]
    picked = rp._choose_name_candidate(["右浪于队老大", "流浪乐队老大"], lexicon)
    assert picked == "流浪乐队老大"
    # 无词典时按最长有效文本挑
    assert rp._choose_name_candidate(["右浪于队老", "流浪乐队老大"]) == "流浪乐队老大"


def test_ocr_name_waits_for_lexicon_best() -> None:
    texts = iter(["右 浪 于 队 老 大", "流 浪 乐 队 老 大", "流 浪 乐 队 老 大", "", "", "", ""])

    def reader(rgb: np.ndarray[Any, Any], **kwargs: Any) -> str:
        try:
            return next(texts)
        except StopIteration:
            return ""

    crop = np.zeros((60, 120, 3), np.uint8)
    name = rp._ocr_name(crop, reader=reader, lexicon=["流浪乐队 老大", "中指 幼妹"])
    assert name == "流浪乐队老大"


def _real_image(rel: str):
    from pathlib import Path

    import cv2
    import pytest

    p = Path(".agent_work/tools/shots/流程/奖励获取相关/卡包内容") / rel
    if not p.exists():
        pytest.skip(f"缺少截图 {p}")
    return cv2.imdecode(np.fromfile(str(p), np.uint8), cv2.IMREAD_COLOR)


def test_cost_digits_on_real_screens() -> None:
    """压暗/被切边的 cost 数字都要能读对（旧版这里读成 0/3 或 None）。"""
    bgr = _real_image("2sinner/1/s1.png")
    lay = rp.LAYOUTS["2sinner"]
    costs = []
    for rect in lay.identity_rects:
        cost_rect = rp._expand_rect(
            rp._sub_rect(rect, rp.IDENTITY_REL["cost"], rp.IDENTITY_REF), 10
        )
        digit, _ = rp.read_cost_digit(rp._crop(bgr, cost_rect))
        costs.append(digit)
    assert costs == [1, 2, 1, 0, 2]

    bgr2 = _real_image("1sinner2ego/1.png")
    rect = rp.LAYOUTS["1sinner2ego"].identity_rects[0]
    cost_rect = rp._expand_rect(
        rp._sub_rect(rect, rp.IDENTITY_REL["cost"], rp.IDENTITY_REF), 10
    )
    digit, score = rp.read_cost_digit(rp._crop(bgr2, cost_rect))
    assert digit == 3
    assert score > 0.8


def test_name_padding_recovers_text_touching_bottom():
    def reader(rgb, **kwargs):
        return "裴廓德号船长" if rgb.shape[:2] == (110, 305) else "0广"

    crop = np.zeros((80, 265, 3), np.uint8)
    crop[-28:, 20:245] = 220
    assert rp._ocr_name(crop, reader=reader, lexicon=["裴廓德号 船长"]) == "裴廓德号船长"


def test_he_label_on_dimmed_card():
    tpl = rp._card_template("rarity_he")
    assert tpl is not None
    crop = np.zeros((42, 124, 3), np.uint8)
    crop[2:39, 35:80] = tpl[:, :, None] // 2
    assert rp.read_rarity(crop) == "he"


def test_retry_card_name_vertical_margin(monkeypatch):
    monkeypatch.delenv("SCHEMACRAFT_LANGUAGE", raising=False)
    image = np.zeros((140, 200, 3), np.uint8)
    image[15:105, 12:132] = 255
    shapes = []

    def read(crop, **kwargs):
        shapes.append(crop.shape[:2])
        return "裴廓德号船长" if crop.shape[0] == 90 else ""

    monkeypatch.setattr(rp, "_ocr_name", read)
    lexicon = ["裴廓德号 船长"]
    assert rp.read_card_name(image, (12, 20, 120, 80), lexicon=lexicon) == "裴廓德号船长"
    assert shapes == [(80, 120), (90, 120)]
    shapes.clear()
    assert rp.read_card_name(image, (12, 15, 120, 90), lexicon=lexicon) == "裴廓德号船长"
    assert shapes == [(90, 120)]
