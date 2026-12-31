"""对比卡包选卡的实际收益、上限和替换状态。"""
import pytest

from schemacraft_assistant.app.options import load_choices
from schemacraft_assistant.app.strategy import IdentityWeight, PackWeights
from schemacraft_assistant.flow import pickstrategy, rewardpick
from schemacraft_assistant.run.state import RunState, RunStateError
from schemacraft_assistant.run.updates import Update


def card(cid, level, generic=False):
    item = next(c for c in load_choices() if c.identity_id == cid)
    return rewardpick.IdentityCard(
        1, (0, 0, 1, 1), level=level, cost=item.cost, candidates=[item], shard=level,
        shard_verified=True, generic=generic,
    )


def choose(run, cards, weights, count=1):
    screen = rewardpick.RewardScreen(identities=cards)
    for i, c in enumerate(cards, 1):
        c.slot = i
    table = PackWeights(identities=[IdentityWeight(k, v) for k, v in weights.items()])
    return pickstrategy.choose(Update(run, "pack"), screen, table, count)


@pytest.fixture
def run(tmp_path, monkeypatch):
    monkeypatch.setenv("SCHEMACRAFT_RUN_DIR", str(tmp_path))
    return RunState.create(plane=3)


def test_generic_cap_is_per_identity(run):
    run.enrol("03", "主力", identity_id="10315", sync=3)
    run.add_shards("03", 1)
    run.save()
    plan = choose(run, [card("10302", 2, True)], {"10315": 7, "10302": 2})
    assert plan.changes[0]["action"] == "generic_shards"
    assert run.sinner("03").identity.shards == 1
    assert plan.commit()
    saved = RunState.load()
    saved.add_shards("03", 20)
    slot = saved.sinner("03").identity
    assert (slot.sync, slot.shards, slot.needed, slot.sync_cap) == (3, 0, 0, 3)
    with pytest.raises(RunStateError):
        Update(saved, "growth").growth("03", "10315")
    update = Update(saved, "swap")
    update.identity("10307", 2, old="10315")
    new = update.state.sinner("03").identity
    assert (new.sync, new.shards, new.sync_cap) == (3, 1, 4)


def test_generic_does_not_determine_level_or_consume_personal_shards(run):
    run.enrol("03", "已有", identity_id="10315", sync=2)
    run.add_shards("03", 1)
    plan = choose(run, [card("10302", 3, True)], {"10315": 7, "10302": 2})
    slot = plan.state.sinner("03").identity
    assert (slot.sync, slot.shards, slot.sync_cap) == (2, 1, 4)


def test_generic_low_priority_even_if_card_high_weight(run):
    run.enrol("03", "主力", identity_id="10315", sync=3)
    plan = choose(run, [card("10315", 3, True), card("10102", 1)], {"10315": 7, "10102": 2})
    assert plan.changes[0]["card"] == 2
    assert plan.state.sinner("03").identity.sync_cap == 3


def test_low_card_can_finish_priority_unit(run):
    run.enrol("03", "主力", identity_id="10315", sync=2)
    run.add_shards("03", 2)
    plan = choose(run, [card("10117", 2), card("10302", 1)], {"10315": 7, "10117": 6, "10302": 1})
    assert plan.changes[0]["action"] == "shards"
    assert plan.state.sinner("03").identity.sync == 3


def test_no_expensive_downgrade_but_priority_can_override(run):
    run.enrol("03", "过渡", identity_id="10313", sync=3)
    choices = [card("10315", 1)]
    weights = {"10315": 6, "10313": 5}
    plan = choose(run, choices, weights)
    assert plan.changes[0]["action"] == "shards"
    run.priority_identity_id = "10315"
    plan = choose(run, choices, weights)
    assert plan.changes[0]["action"] == "replace"
    assert plan.changes[0]["refund"] == 3
    assert plan.state.sinner("03").identity.sync == 2


def test_same_sinner_picks_count_each_upgrade_once(run):
    run.enrol("03", "主力", identity_id="10315", sync=2)
    run.add_shards("03", 2)
    plan = choose(run, [card("10301", 1), card("10302", 1)], {"10315": 7, "10301": 1, "10302": 1}, 2)
    assert [c["action"] for c in plan.changes] == ["shards", "shards"]
    slot = plan.state.sinner("03").identity
    assert (slot.sync, slot.shards) == (3, 1)


def test_normal_three_can_reach_four(run):
    run.enrol("03", "主力", identity_id="10315", sync=3)
    plan = choose(run, [card("10301", 3)], {"10315": 7, "10301": 1})
    assert plan.state.sinner("03").identity.sync == 4


def test_second_stage_replacement_refund(run):
    run.enrol("03", "过渡", identity_id="10301", sync=2)
    update = Update(run, "pack")
    update.identity("10315", 1, old="10301")
    assert update.changes[-1]["refund"] == 1
    slot = update.state.sinner("03").identity
    assert (slot.sync, slot.shards) == (1, 1)


def test_missing_label_cannot_promote_three(run):
    run.enrol("03", "主力", identity_id="10315", sync=3)
    plan = choose(run, [card("10302", 3, None), card("10101", 1)], {"10315": 7, "10302": 2, "10101": 1})
    assert plan.changes[0]["card"] == 2
    assert plan.state.sinner("03").identity.sync == 3


@pytest.mark.parametrize("plane,action", [(1, "shards"), (4, "replace")])
def test_same_offer_changes_with_progress(run, plane, action):
    run.set_plane(plane)
    run.enrol("03", "前期主力", identity_id="10313", sync=3)
    plan = choose(run, [card("10315", 2)], {"10315": 8, "10313": 6})
    assert plan.changes[0]["action"] == action
    if action == "replace":
        assert plan.changes[0]["weight_benefit"] == 6
        assert plan.changes[0]["sync_loss"] == 2
        assert plan.changes[0]["refund"] == 3


def test_reserving_shards_drops_one_weight_without_editing_config(run):
    cards = [card("10301", 2), card("10201", 1)]
    cards[1].slot = 2
    table = PackWeights(identities=[IdentityWeight("10315", 9), IdentityWeight("10201", 8),
                                    IdentityWeight("10301", 0)], reserve_shards=True,
                        pending_targets=frozenset({"10315"}))
    screen = rewardpick.RewardScreen(identities=cards)
    decision = pickstrategy.choose(Update(run, "pack"), screen, table, 1)
    assert decision.changes[-1]["card_id"] == "10201"
    assert decision.changes[-1]["action"] == "enlist"
    assert table.weight_of("10315") == 9
    table.identities[1].weight = 7
    decision = pickstrategy.choose(Update(run, "pack"), screen, table, 1)
    assert decision.changes[-1]["card_id"] == "10301"
    assert decision.changes[-1]["action"] == "shards"


@pytest.mark.parametrize("stored,chosen", [(7, "10302"), (8, "10117"), (10, "10117")])
def test_reserve_ceiling_is_a_decision_threshold(run, stored, chosen):
    run.add_shards("03", stored)
    cards = [card("10302", 3), card("10117", 1)]
    cards[1].slot = 2
    weights = PackWeights(identities=[IdentityWeight("10315", 9), IdentityWeight("10117", 6),
                                      IdentityWeight("10302", 1)], reserve_shards=True,
                          pending_targets=frozenset({"10315"}))
    plan = pickstrategy.choose(Update(run, "pack"), rewardpick.RewardScreen(identities=cards), weights, 1)
    assert plan.changes[0]["card_id"] == chosen
    assert plan.state.sinner("03").identity.shards == (10 if stored == 7 else stored)
    assert run.sinner("03").identity.shards == stored


def test_third_boss_changes_decision_immediately(run, tmp_path):
    from schemacraft_assistant.flow.plane_record import advance_plane_after_boss

    run.enrol("03", "主力", identity_id="10315", sync=2)
    run.add_shards("03", 2)
    run.save()
    cards = [card("10302", 1), card("10117", 1)]
    weights = {"10315": 9, "10117": 5, "10302": 1}
    assert choose(run, cards, weights).changes[0]["action"] == "shards"
    advance_plane_after_boss(3, team_path=tmp_path / "no_team.json")
    after = RunState.load()
    assert after.plane == 4
    assert choose(after, cards, weights).changes[0]["action"] == "enlist"


@pytest.mark.parametrize("plane", [4, 5])
def test_late_absolute_weight_beats_gain(run, plane):
    run.set_plane(plane)
    run.enrol("03", "过渡", identity_id="10313", sync=3)
    result = choose(run, [card("10117", 3), card("10315", 1)], {"10315": 8, "10117": 5, "10313": 4})
    assert result.changes[0]["action"] == "replace"
    assert result.changes[0]["card_id"] == "10315"


def test_late_multiple_picks_keep_one_per_sinner(run):
    run.set_plane(4)
    run.enrol("03", "过渡", identity_id="10313", sync=4)
    result = choose(run, [card("10315", 1), card("10302", 3), card("10117", 1)],
                    {"10315": 9, "10302": 8, "10313": 7, "10117": 5}, 2)
    assert {c["card_id"] for c in result.changes} == {"10315", "10117"}


def test_frontline_breaks_weight_tie_before_card_level(run):
    run.set_plane(4)
    ids = [f"1{n:02d}01" for n in range(4, 12)]
    for cid in ids:
        run.enrol(cid[1:3], "队员", identity_id=cid, sync=2)
    weights = {**dict.fromkeys(ids[:7], 9), "10117": 6, ids[-1]: 6, "10315": 6}
    result = choose(run, [card("10315", 3), card("10117", 1)], weights)
    assert result.changes[0]["card_id"] == "10117"
