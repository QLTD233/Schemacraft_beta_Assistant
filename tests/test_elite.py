"""精锐奖励选择页（flow/elite.py）离线单测。"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import pytest

from schemacraft_assistant.app.options import IdentityChoice
from schemacraft_assistant.flow import elite


def _choice(identity_id: str, sinner: str, name: str, cost: int) -> IdentityChoice:
    return IdentityChoice(
        identity_id=identity_id,
        sinner="0",
        sinner_zh=sinner,
        name=name,
        cost=cost,
        rarity=3,
    )


def _card(slot: int, *choices: IdentityChoice, cost: int | None = None, valid: bool = True) -> elite.EliteCard:
    return elite.EliteCard(
        slot=slot,
        rect=(0, 0, 100, 100),
        cost=cost if cost is not None else (choices[0].cost if choices else None),
        name=choices[0].name if choices else "",
        candidates=list(choices),
        valid=valid,
    )


def _screen(current, replacements, enlist, limit=False) -> elite.EliteScreen:
    return elite.EliteScreen(
        page_ok=True,
        current=current,
        replacements=replacements,
        enlist=enlist,
        enlist_limit=limit,
    )


def test_identity_scores_order_within_weight() -> None:
    @dataclass
    class _W:
        identity_id: str
        weight: int

    @dataclass
    class _PW:
        identities: list[_W] = field(default_factory=list)

    w = _PW([_W("a", 6), _W("b", 5), _W("c", 5)])
    scores, wmap = elite.identity_scores(w)
    assert scores["a"] > scores["b"] > scores["c"]
    assert wmap["b"] == 5


def test_decide_replace_higher_priority() -> None:
    cur = _card(0, _choice("10615", "鸿璐", "S公司 推奴人", 5))
    g2 = _card(2, _choice("10617", "鸿璐", "高级定制:: 黑派 3F 广播室", 6))
    g1 = _card(1, _choice("10614", "鸿璐", "蜘蛛巢 环指 父辈", 5))
    enlist = _card(2, _choice("10108", "李箱", "Dieci协会 南部4科", 1), valid=False)
    ctx = elite.EliteContext(
        scores={"10615": 499980, "10614": 499990, "10617": 599992, "10108": 99996},
        costs={},
        team_ids=["10615"],
    )
    d = elite.decide_elite(_screen(cur, [g1, g2], enlist, limit=True), ctx)
    assert d.option == "replace"
    assert d.target_slot == 2
    assert d.replace_id == "10617"
    assert d.replace_gain == 100012
    assert not d.enlist_gain


def test_decide_growth_when_no_gain() -> None:
    cur = _card(0, _choice("10711", "希斯克利夫", "句点事务所 收尾人", 4))
    alts = [
        _card(1, _choice("10713", "希斯克利夫", "W公司 4级 清扫人员 - CCA", 4)),
        _card(2, _choice("10714", "希斯克利夫", "黑兽 - 酉 魁首", 4)),
        _card(3, _choice("10712", "希斯克利夫", "黑云会 若众", 4)),
    ]
    enlist = _card(2, _choice("11012", "辛克莱", "中指 幼弟", 3))
    ctx = elite.EliteContext(
        scores={"10711": 399954, "10713": 399938, "10714": 399931, "10712": 399946, "11012": 299964},
        costs={},
        team_ids=["10711"],
    )
    d = elite.decide_elite(_screen(cur, alts, enlist), ctx)
    assert d.option == "growth"
    assert d.blocked_replace
    assert d.blocked_enlist


def test_decide_enlist_when_better() -> None:
    cur = _card(0, _choice("10108", "李箱", "Dieci协会 南部4科", 1))
    g1 = _card(1, _choice("10108", "李箱", "Dieci协会 南部4科", 1))
    enlist = _card(2, _choice("11213", "格里高尔", "夜帷组 队长", 4))
    ctx = elite.EliteContext(
        scores={"10108": 99996, "11213": 399968, "10213": 99994},
        costs={},
        team_ids=["10108", "10213"],
    )
    d = elite.decide_elite(_screen(cur, [g1], enlist), ctx)
    assert d.option == "enlist"
    assert d.enlist_id == "11213"
    assert d.enlist_gain > 0


def test_lcb_current_cannot_replace() -> None:
    cur = _card(0, _choice("10101", "李箱", "LCB 罪人", 0))
    g1 = _card(1, _choice("10102", "李箱", "剑契组 杀手", 2))
    enlist = _card(2, _choice("10102", "李箱", "剑契组 杀手", 2))
    ctx = elite.EliteContext(scores={"10101": 5, "10102": 200000}, costs={}, team_ids=["10101"])
    d = elite.decide_elite(_screen(cur, [g1], enlist), ctx)
    assert d.option != "replace" or "LCB" in d.blocked_replace
    assert "LCB" in d.blocked_replace


def test_enlist_replaces_weakest_when_full() -> None:
    cur = _card(0, _choice("10101", "李箱", "LCB 罪人", 0))
    g1 = _card(1, _choice("10101", "李箱", "LCB 罪人", 0))
    enlist = _card(2, _choice("11213", "格里高尔", "夜帷组 队长", 4))
    ctx = elite.EliteContext(
        scores={"10101": 0, "10201": 100000, "11213": 400000},
        costs={"10101": 0, "10201": 1, "11213": 4},
        team_ids=["10101", "10201"],
        capacity=2,
        team_levels={"10101": 1, "10201": 1},
    )
    d = elite.decide_elite(_screen(cur, [g1], enlist, limit=True), ctx, enlist_old_level=1, enlist_new_level=1)
    assert d.option == "enlist"
    assert d.enlist_remove_id == "10101"
    assert d.enlist_needs_dialog
    # 零费 I 级 LCB 不返还，权重 +4 扣除成长机会成本 3，净 +1。
    assert d.enlist_refund == 0
    assert d.enlist_shard_delta == -3


def test_enlist_blocked_when_shard_loss_outweighs_weight_gain() -> None:
    cur = _card(0, _choice("10101", "李箱", "LCB 罪人", 0))
    g1 = _card(1, _choice("10101", "李箱", "LCB 罪人", 0))
    enlist = _card(2, _choice("11214", "格里高尔", "脑叶公司E.G.O:: 目灯", 5))
    ctx = elite.EliteContext(
        scores={"10101": 5, "10212": 400000, "11214": 200000},
        costs={"10101": 0, "10212": 4, "11214": 2},
        team_ids=["10212"],
        capacity=1,
        team_levels={"10212": 1},
    )
    # 显示 cost 5 覆盖默认权重 2 → 权重 +1；旧1新1：残片相对成长 -3 → 净 -2
    d = elite.decide_elite(_screen(cur, [g1], enlist, limit=True), ctx, enlist_old_level=1, enlist_new_level=1)
    assert d.option == "growth"
    assert d.blocked_enlist and "收益不足" in d.blocked_enlist


def _legacy_cost_fixture(ctx):
    # 固定旧截图的图鉴与默认权重，避免把本机自定义权重当作图鉴默认值。
    ctx.costs["11214"] = ctx.weights["11214"] = 2
    ctx.scores["11214"] = 200000


def test_decide_elite_4_1_enlist_with_levels() -> None:
    bgr = _img("4/1.png")
    sc = elite.read_elite_screen(bgr)
    assert sc.page_ok
    assert sc.enlist.candidates and sc.enlist.candidates[0].identity_id == "11214"
    assert sc.enlist.cost == 5
    assert [c.candidates[0].identity_id for c in sc.replacements] == ["10204", "10212", "10208"]
    ctx = elite.build_context(
        team_ids=["11213", "10207", "10204", "10212"],
        capacity=6,
        team_levels={"11213": 1, "10207": 1, "10204": 1, "10212": 1},
    )
    _legacy_cost_fixture(ctx)
    d = elite.decide_elite(sc, ctx, enlist_old_level=1, enlist_new_level=3)
    assert d.option == "enlist"
    assert d.enlist_id == "11214"
    assert d.enlist_remove_id == "11213"
    assert d.enlist_refund == 0 and d.enlist_shard_delta == 2
    assert ctx.weights["11214"] == 5  # 实战显示 cost 覆盖默认权重(图鉴 2)
    assert ctx.weights["10208"] == 3  # 剑契组杀手实战与名册均为 3 费


def test_decide_elite_4_1_probe_when_levels_unknown() -> None:
    sc = elite.read_elite_screen(_img("4/1.png"))
    ctx = elite.build_context(team_ids=["11213", "10207", "10204", "10212"], capacity=6)
    _legacy_cost_fixture(ctx)
    d = elite.decide_elite(sc, ctx)
    assert d.option == "enlist"
    assert d.enlist_needs_dialog
    assert d.enlist_old_level is None and d.enlist_new_level is None


def _img(name: str):
    import cv2
    import numpy as np

    p = Path(".agent_work/tools/shots/流程/奖励获取相关/精锐奖励选择") / name
    if not p.exists():
        pytest.skip(f"缺少截图 {p}")
    return cv2.imdecode(np.fromfile(str(p), np.uint8), cv2.IMREAD_COLOR)


@pytest.mark.parametrize(
    ("name", "sinner", "option", "slot"),
    [
        ("1/1_1.png", "鸿璐", "replace", 2),
        ("2/2_1.png", "良秀", "replace", 3),
        ("3/3_1.png", "希斯克利夫", "growth", 0),
        ("4/1.png", "浮士德", "replace", 2),
    ],
)
def test_read_elite_screens(name: str, sinner: str, option: str, slot: int) -> None:
    bgr = _img(name)
    sc = elite.read_elite_screen(bgr)
    assert sc.page_ok
    assert sc.common_sinner == sinner
    ctx = elite.build_context()
    d = elite.decide_elite(sc, ctx)
    assert d.option == option
    assert d.target_slot == slot


def test_lcb_refund_changes_enlist_decision():
    old = _card(0, _choice("10301", "堂吉诃德", "LCB 罪人", 0))
    new = _card(2, _choice("10302", "堂吉诃德", "新人格", 2))
    ctx = elite.EliteContext(
        scores={"10301": 0, "10302": 200000}, costs={"10301": 0, "10302": 2},
        sinners={"10301": "堂吉诃德", "10302": "堂吉诃德"}, team_ids=["10301"],
    )
    d = elite.decide_elite(_screen(old, [], new), ctx, enlist_old_level=1, enlist_new_level=1)
    assert d.enlist_refund == 0 and d.enlist_shard_delta == -3
    assert d.option == "growth"


def test_detail_target_falls_back_to_position_when_name_unmatched() -> None:
    """详情页某张卡名 OCR 坏了：报读取错误，但按主页面同一位置兜底，不返回 None。"""

    a, b, c = _choice("10511", "默尔索", "Cinq协会 西部3科", 4), _choice(
        "10515", "默尔索", "环指 野兽派 学徒", 5
    ), _choice("10514", "默尔索", "脑叶公司E.G.O:: 黄蜂【变调】", 5)
    rects = [(900, 500, 300, 500), (1300, 500, 300, 500), (1700, 500, 300, 500)]
    before = [
        elite.EliteCard(slot=i + 1, rect=rects[i], cost=ch.cost, valid=True, candidates=[ch])
        for i, ch in enumerate((a, b, c))
    ]
    screen = elite.EliteScreen(common_sinner="默尔索", replacements=before)
    decision = elite.EliteDecision(option="replace", target_slot=3, replace_id="10514")
    detail = [
        elite.EliteCard(slot=1, rect=rects[0], cost=4, valid=True, candidates=[a]),
        elite.EliteCard(slot=2, rect=rects[1], cost=5, valid=True, candidates=[b]),
        elite.EliteCard(
            slot=3, rect=rects[2], cost=5, name="囟叶公司E.G，0：黄蜂〖变调〗", valid=False, candidates=[]
        ),
    ]
    assert elite.verified_detail_target(screen, decision, detail) is None
    point, errors = elite.detail_target_with_fallback(screen, decision, detail)
    assert point == (rects[2][0] + rects[2][2] // 2, rects[2][1] + rects[2][3] // 2)
    assert errors and "按位置" in errors[0] and "10514" in errors[0]


def test_detail_target_falls_back_when_detail_name_disagrees() -> None:
    a, b, c = _choice("10511", "默尔索", "Cinq协会 西部3科", 4), _choice(
        "10515", "默尔索", "环指 野兽派 学徒", 5
    ), _choice("10514", "默尔索", "脑叶公司E.G.O:: 黄蜂【变调】", 5)
    rects = [(900, 500, 300, 500), (1300, 500, 300, 500), (1700, 500, 300, 500)]
    before = [
        elite.EliteCard(slot=i + 1, rect=rects[i], cost=ch.cost, valid=True, candidates=[ch])
        for i, ch in enumerate((a, b, c))
    ]
    screen = elite.EliteScreen(common_sinner="默尔索", replacements=before)
    decision = elite.EliteDecision(option="replace", target_slot=3, replace_id="10514")
    detail = [
        elite.EliteCard(slot=1, rect=rects[0], cost=4, valid=True, candidates=[a]),
        elite.EliteCard(slot=2, rect=rects[1], cost=5, valid=True, candidates=[b]),
        elite.EliteCard(slot=3, rect=rects[2], cost=5, valid=True, candidates=[a]),
    ]
    point, errors = elite.detail_target_with_fallback(screen, decision, detail)
    assert point == (rects[2][0] + rects[2][2] // 2, rects[2][1] + rects[2][3] // 2)
    assert any("不一致" in e for e in errors)


def test_read_detail_cards_fuzzy_on_real_failure_screenshot() -> None:
    import cv2
    import numpy as np

    p = Path("dist/用户端/failures/20261224_001030_084087_51880/screen.png")
    if not p.exists():
        pytest.skip("缺少 2026-12-24 00:10 精锐详情失败截图")
    bgr = cv2.imdecode(np.fromfile(str(p), np.uint8), cv2.IMREAD_COLOR)
    cards = elite.read_detail_cards(bgr, "默尔索")
    assert len(cards) == 3
    assert all(card.valid for card in cards)
    assert [c.candidates[0].identity_id for c in cards] == ["10511", "10515", "10514"]
    assert cards[2].cost == 5


def test_main_page_match_by_name_is_fuzzy_like_reward_page() -> None:
    roster = [_choice("10514", "默尔索", "脑叶公司E.G.O:: 黄蜂【变调】", 5)]
    matches = elite._match_by_name("囟叶公司E.G，0：黄蜂〖变调〗", roster, 5)
    assert matches and matches[0][0].identity_id == "10514"
    assert matches[0][1] >= 0.55


@pytest.mark.parametrize("replace,enlist,option", [(9, 7, "replace"), (8, 9, "enlist")])
def test_target_weight_before_gain(replace, enlist, option):
    cur = _card(0, _choice("10615", "鸿璐", "原人格", 5))
    alt = _card(1, _choice("10617", "鸿璐", "替换", 6))
    new = _card(2, _choice("10108", "李箱", "编入", 4))
    weights = {"10615": 7, "10617": replace, "10108": enlist, "10201": 0}
    ctx = elite.EliteContext(weights=weights, scores={k: v*100000 for k, v in weights.items()},
                             costs=dict.fromkeys(weights, 1), team_ids=["10615", "10201"])
    assert elite.decide_elite(_screen(cur, [alt], new), ctx).option == option


@pytest.mark.parametrize("plane,option", [(3, "growth"), (4, "enlist"), (5, "enlist")])
def test_late_elite_replacement_before_shards(plane, option):
    cur = _card(0, _choice("10615", "鸿璐", "原人格", 5))
    new = _card(2, _choice("10108", "李箱", "编入", 4))
    weights = {"10615": 7, "10108": 8, "10102": 7}
    ctx = elite.EliteContext(weights=weights, scores={k: v*100000 for k, v in weights.items()},
                             sinners={"10102": "李箱", "10108": "李箱", "10615": "鸿璐"},
                             costs=dict.fromkeys(weights, 4), team_ids=["10615", "10102"], plane=plane)
    decision = elite.decide_elite(_screen(cur, [], new), ctx, enlist_old_level=4, enlist_new_level=1)
    assert decision.option == option
    if plane >= 4:
        assert not decision.blocked_enlist
