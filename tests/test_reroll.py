"""分层换算、追包与包内逐次刷新。"""
from pathlib import Path

import cv2
import numpy as np
import pytest

from schemacraft_assistant.app.options import load_choices
from schemacraft_assistant.app.strategy import IdentityWeight, PackWeights, upgrade_value
from schemacraft_assistant.flow import pack, reroll, rewardplan, sinnerpack
from schemacraft_assistant.flow import rewardpick as rp
from schemacraft_assistant.run.state import RunState, RunStateError


def test_weights_and_conversion():
    raw = PackWeights.from_dict({"identities": [{"id": "a", "weight": 7}, {"id": "b", "weight": 9}]})
    assert raw.ranked("a").identities[0] == IdentityWeight("a", 9)
    assert raw.weight_of("a") == 7
    assert [upgrade_value(p, 2, 8) for p in range(1, 6)] == [1.5, 2.25, 3, 6, 9]
    assert [upgrade_value(3, 1, w) for w in (4, 5, 6, 7, 8, 9)] == [.75, 1, 1, 1.25, 1.5, 1.5]


@pytest.mark.parametrize("plane,level,left,boss,expected", [
    (1, 4, 1, False, False), (3, 5, 8, False, False), (3, 5, 1, True, True),
    (4, 4, 6, False, True), (4, 5, 5, False, False), (4, 6, 1, False, True),
    (4, 5, 1, True, True), (5, 4, 1, False, True), (5, 6, 0, False, False),
    (5, 3, 10, False, False), (5, 6, None, False, False),
])
def test_budget(plane, level, left, boss, expected):
    assert pack.can_refresh(plane, level, left, 10, boss=boss) is expected


def test_outer_same_level_no_ego_priority():
    a = pack.Pack(1, False, 4, "烧伤", 0, 2)
    b = pack.Pack(2, False, 4, "流血", 1, 1)
    c = pack.Pack(3, False, 2, "震颤", 1, 1)
    screen = pack.PackScreen([a, b, c], [pack.Pack(1, True, 5, "充能", 2)], 5, 7)
    assert screen.best(["烧伤", "流血"]) == b
    assert not pack.refresh_plan(screen, 4, set())
    assert pack.refresh_plan(screen, 4, set(), boss=True)[0] == 1
    screen.backs[0].level = 6
    assert pack.refresh_plan(screen, 4, set())[0] == 1
    screen.backs[0].level = 4
    assert pack.refresh_plan(screen, 5, set(), ["充能", "流血"])[0] == 1


def sample(costs, values, level=5, left=7):
    layout = rp.LAYOUTS["2sinner"]
    screen = rp.RewardScreen(layout.name, True, refresh_left=left, refresh_total=10, pack_level=level)
    roster = load_choices()
    weights = PackWeights()
    for i, (cost, weight) in enumerate(zip(costs, values, strict=True), 1):
        c = next(x for x in roster if x.cost == cost and x.sinner not in
                 {k.chosen.sinner for k in screen.identities})
        weights.identities.append(IdentityWeight(c.identity_id, weight))
        screen.identities.append(rp.IdentityCard(i, layout.identity_rects[i-1], candidates=[c],
                                                 cost=cost, level=1, shard=1, shard_verified=True))
    weights.normalize()
    return sinnerpack.Header(level, layout, 0, 0), screen, weights


def test_keep_changes_after_one_roll():
    state = RunState.create(plane=4)
    h, screen, weights = sample([5, 4, 5, 3, 4], [8, 5, 6, 2, 4])
    plan = rewardplan.decide(h, screen, weights, state)
    first = reroll.choose(h, screen, weights, state, plan, set())
    assert first.keep == (1, 3) and first.slot == 4
    h, screen, weights = sample([5, 4, 5, 6, 4], [8, 5, 6, 9, 4], left=6)
    plan = rewardplan.decide(h, screen, weights, state)
    second = reroll.choose(h, screen, weights, state, plan, {4})
    assert second.keep == (4, 1) and second.slot == 5
    assert reroll.choose(h, screen, weights, state, plan, {4, 5, 2}).slot == 3


def test_refresh_low_cost_even_when_enough_good_cards():
    state = RunState.create(plane=5)
    h, screen, weights = sample([4, 4, 2, 1, 1], [6, 5, 3, 2, 1], level=4)
    plan = rewardplan.decide(h, screen, weights, state)
    assert reroll.choose(h, screen, weights, state, plan, set()).slot == 5
    h, screen, weights = sample([5, 6, 4, 2, 1], [9, 6, 4, 3, 1], level=6)
    plan = rewardplan.decide(h, screen, weights, state)
    assert reroll.choose(h, screen, weights, state, plan, set()).keep == (2,)


@pytest.mark.parametrize("balance", [5, 6])
def test_one_refresh_then_stop_at_reserve(monkeypatch, tmp_path, balance):
    monkeypatch.setenv("SCHEMACRAFT_RUN_DIR", str(tmp_path))
    run = RunState.create(plane=4)
    run.save()
    h, screen, weights = sample([5, 4, 5, 3, 4], [8, 5, 6, 2, 4], left=6)
    plan = rewardplan.decide(h, screen, weights, run)
    frame = np.zeros((1440, 2560, 3), np.uint8)
    clicks = []
    from copy import deepcopy
    fresh = deepcopy(screen)
    fresh.refresh_left = balance
    monkeypatch.setattr(reroll.time, "sleep", lambda *_: None)
    monkeypatch.setattr(sinnerpack, "read_header", lambda *_: h)
    monkeypatch.setattr(rp, "_ocr_any", lambda *_: "刷新")
    monkeypatch.setattr(rp, "read_reward_screen", lambda *a, **kw: fresh)

    def execute():
        return reroll.run(frame, h, screen, weights, run, plan, lambda: frame,
                          lambda *p: clicks.append(p), print)

    if balance == 5:
        assert execute()[1].refresh_left == 5
    else:
        with pytest.raises(RunStateError):
            execute()
    assert len(clicks) == 1
    assert not RunState.load().events


def test_selected_pack_glow():
    path = Path(".agent_work/tools/shots/卡包选择/卡包信息选择/3.png")
    if not path.exists():
        pytest.skip("缺少选中卡包截图")
    frame = cv2.imdecode(np.fromfile(path, np.uint8), 1)
    screen = pack.read_pack_screen(frame)
    assert [c.level for c in screen.fronts] == [4, 3, 2]
    assert screen.best().slot == 1


@pytest.mark.parametrize("owned", [False, True])
def test_named_pick_once_and_keep_highest_shards(owned):
    run = RunState.create(plane=4)
    roster = [c for c in load_choices() if c.sinner == "06" and c.cost > 0][:6]
    top = roster[0]
    if owned:
        run.enrol("06", top.name, identity_id=top.identity_id, cost=top.cost, sync=1)
    layout = rp.LAYOUTS["2sinner"]
    h = sinnerpack.Header(5, layout, 0, 0)
    screen = rp.RewardScreen(layout.name, True, pack_level=5, refresh_left=12, refresh_total=12, sinner_code="06")
    weights = PackWeights(identities=[IdentityWeight(c.identity_id, 8-i) for i, c in enumerate(roster)])
    for i, level in enumerate([1, 1, 3, 2, 1], 1):
        c = roster[i-1+int(owned)]
        screen.identities.append(rp.IdentityCard(i, layout.identity_rects[i-1], candidates=[c], cost=c.cost,
                                                  level=level, shard=level, shard_verified=True))
    plan = rewardplan.decide(h, screen, weights, run)
    assert [(p.slot, p.action) for p in plan.picks] == (
        [(3, "shards"), (4, "shards")] if owned else [(1, "enlist"), (3, "shards")])
    assert reroll.choose(h, screen, weights, run, plan, set()).slot is None


def test_refresh_reuses_unmodified_cards(monkeypatch):
    path = Path(".agent_work/tools/shots/流程/奖励获取相关/卡包内容/1sinner1ego/1/c1.png")
    if not path.exists():
        pytest.skip("缺少卡包截图")
    frame = cv2.imdecode(np.fromfile(path, np.uint8), 1)
    layout = rp.LAYOUTS["1sinner1ego"]
    before = rp.read_reward_screen(frame, layout=layout, read_selection=False)
    before.sinner_code = "06"
    monkeypatch.setattr(rp, "read_ego_top_labels", lambda *a, **kw: pytest.fail("重复读取 E.G.O"))
    after = rp.read_reward_screen(frame, layout=layout, read_selection=False, cached=before, changed=frozenset({2}))
    assert after.sinner_code == "06" and after.page_ok
    assert [a is b for a, b in zip(before.identities, after.identities, strict=True)] == [True, False, True]
    assert all(a is b for a, b in zip(before.egos, after.egos, strict=True))


def test_three_excess_only_for_low_weight_one_shard():
    state = RunState.create(plane=3)
    h, screen, weights = sample([1, 2, 3, 2, 2], [1, 3, 0, 4, 2], level=3, left=16)
    screen.refresh_total = 20
    screen.identities[0].level = screen.identities[0].shard = 2
    plan = rewardplan.decide(h, screen, weights, state)
    assert reroll.choose(h, screen, weights, state, plan, set()).slot == 5
    assert reroll.choose(h, screen, weights, state, plan, {5}).slot == 2
    assert reroll.choose(h, screen, weights, state, plan, {5, 2}).slot is None
    screen.refresh_left = 15
    assert reroll.choose(h, screen, weights, state, plan, set()).slot is None


@pytest.mark.parametrize("level", [5, 6])
def test_under_cost_top_loses_protection(level):
    state = RunState.create(plane=5)
    h, screen, weights = sample([level-1, level, 2, 1, 3], [9, 7, 2, 1, 3], level=level)
    plan = rewardplan.decide(h, screen, weights, state)
    assert reroll.choose(h, screen, weights, state, plan, set()) == reroll.Decision((2,), 4)
    assert reroll.choose(h, screen, weights, state, plan, {3, 4, 5}).slot == 1


def test_ego_discount_and_bigger_back_pack():
    a = pack.Pack(1, False, 6, "烧伤", 0, 2)
    b = pack.Pack(2, False, 5, "流血", 1, 1)
    screen = pack.PackScreen([a, b], [pack.Pack(1, True, 5, "充能", 2)], 7, 7)
    assert a.score()[0] == 4 and a.level == 6
    assert screen.best(["烧伤"]) == b
    assert pack.refresh_plan(screen, 5, set()) == [1]
