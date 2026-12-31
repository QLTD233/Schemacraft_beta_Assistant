"""一局状态（图式/人格/E.G.O.）的单元测试。"""

from __future__ import annotations

import json

import pytest

from schemacraft_assistant.cli import main
from schemacraft_assistant.run import PLANE_CAPACITY, RunState, RunStateError


def _enrolled(plane: int = 1, code: str = "01", sync: int | None = 1) -> RunState:
    state = RunState.create(plane)
    state.enrol(code, "LCB 罪人", identity_id="10101", sync=sync)
    return state


def test_capacity_table_and_plane_six() -> None:
    assert PLANE_CAPACITY[1] == (5, 5)
    assert PLANE_CAPACITY[2] == (6, 7)
    assert PLANE_CAPACITY[3] == (7, 9)
    assert PLANE_CAPACITY[4] == (8, 12)
    assert PLANE_CAPACITY[5] == (8, 12)
    assert PLANE_CAPACITY[6] == PLANE_CAPACITY[5]
    state = RunState.create(3)
    assert (state.squad_max, state.own_max) == (7, 9)


def test_create_is_empty_for_all_sinners() -> None:
    state = RunState.create()
    assert len(state.sinners) == 12
    assert state.held_count == 0
    assert state.universal_shards == 0
    assert "第 1 图式" in state.summary()
    for sinner in state.sinners.values():
        assert sinner.identity.identity is None
        assert len(sinner.egos) == 4


def test_enrol_respects_hold_limit() -> None:
    state = RunState.create(1)
    for index in range(5):
        state.enrol(f"{index + 1:02d}", f"测试人格{index}")
    assert state.held_count == 5
    with pytest.raises(RunStateError, match="最多持有"):
        state.enrol("06", "第六个")
    # 换到不允许 6 个持有的图式也一样；图式 2 允许 7 个
    state.set_plane(2)
    state.enrol("06", "第六个")
    assert state.held_count == 6


def test_active_squad_limit() -> None:
    state = RunState.create(2)
    for index in range(6):
        state.enrol(f"{index + 1:02d}", f"人格{index}")
    assert state.active_count == 6
    state.set_active("06", False)
    assert state.active_count == 5
    assert state.held_count == 6


def test_shards_stop_at_max_sync() -> None:
    state = _enrolled(sync=1)
    slot = state.sinner("01").identity
    assert state.add_shards("01", 1) == 0
    assert (slot.sync, slot.shards, slot.needed) == (2, 0, 1)
    assert not state.promote("01")
    assert state.add_shards("01", 7) == 0
    assert (slot.sync, slot.shards) == (4, 0)
    assert state.add_shards("01", 1) == 0
    assert slot.shards == 0
    assert state.universal_shards == 0


def test_collect_before_enrol(tmp_path) -> None:
    state = RunState.create()
    state.set_ego("03", 1, "已有EGO", "zayin", 3)
    state.set_ego("03", 2, "另一个", "teth", 2)
    for amount in (5, 7):
        assert state.add_shards("03", amount) == 0
    assert not state.promote("03")
    assert state.held_count == state.active_count == state.universal_shards == 0
    state = RunState.load(state.save(tmp_path / "current.json"))
    slot = state.sinner("03").identity
    assert (slot.sync, slot.shards, slot.active) == (None, 12, False)
    member = state.enrol("03", "人格", sync=2, base_ego="基础")
    assert (slot.sync, slot.shards, state.universal_shards) == (4, 0, 0)
    assert [e.name for e in member.egos[:2]] == ["已有EGO", "另一个"]
    assert member.ego(1).level == 3


def test_pending_balance_and_bench() -> None:
    state = RunState.create(2)
    for i in range(1, 7):
        state.enrol(f"{i:02}", "队内")
    state.add_shards("07", 4)
    slot = state.enrol("07", "待命").identity
    assert (slot.active, slot.sync, slot.shards) == (False, 2, 2)
    state.add_shards("07", 1)
    assert (slot.sync, slot.shards) == (3, 0)
    state.add_shards("08", 20)
    with pytest.raises(RunStateError):
        state.enrol("08", "超员")
    assert state.sinner("08").identity.shards == 20


def test_auto_selection_creates_current_run(tmp_path, monkeypatch) -> None:
    from schemacraft_assistant.run.selection import Card, Pick, TeamPlan, save_initial_run, session

    monkeypatch.setenv("SCHEMACRAFT_RUN_DIR", str(tmp_path))
    picks = [Pick(Card(f"1{i:02}01", f"{i:02}", "LCB 罪人", 0)) for i in range(1, 5)]
    data = session(TeamPlan(None, picks=picks), run_id="test")
    data["priority_sinner"] = "03"
    assert save_initial_run(data) == tmp_path / "current.json"
    state = RunState.load()
    assert state.priority_sinner == "03"
    assert state.run_id == "test" and state.held_count == 4
    assert state.sinner("01").identity.identity_id == "10101"
    assert state.sinner("01").ego(1).filled


def test_ego_slots_validate() -> None:
    state = _enrolled()
    state.set_ego("01", 2, "泪锋之剑", "he", 1)
    slot = state.sinner("01").ego(2)
    assert (slot.name, slot.rarity, slot.level) == ("泪锋之剑", "he", 1)
    state.clear_ego("01", 2)
    assert not state.sinner("01").ego(2).filled
    with pytest.raises(RunStateError, match="稀有度"):
        state.set_ego("01", 1, "X", "zayin?", 1)
    with pytest.raises(RunStateError, match="等级"):
        state.set_ego("01", 1, "X", "zayin", 9)
    with pytest.raises(RunStateError, match="槽位"):
        state.set_ego("01", 5, "X", "zayin", 1)


def test_cost_is_recorded_and_validated() -> None:
    state = RunState.create(1)
    state.enrol("01", "LCB 罪人", cost=3)
    assert state.sinner("01").identity.cost == 3
    assert "3费" in state.summary()
    state.set_cost("01", 6)
    assert state.sinner("01").identity.cost == 6
    state.set_cost("01", None)
    assert state.sinner("01").identity.cost is None
    with pytest.raises(RunStateError, match="cost"):
        state.set_cost("01", 7)
    with pytest.raises(RunStateError, match="cost"):
        state.enrol("02", "测试", cost=-1)


def test_replacing_identity_keeps_shards_and_refund() -> None:
    state = RunState.create(1)
    state.enrol("01", "旧人格", cost=5)
    state.add_shards("01", 7)
    state.set_ego("01", 2, "泪锋之剑", "he", 1)
    assert state.sinner("01").identity.shards == 2
    state.enrol("01", "新人格", cost=2, base_ego="乌瞰刀")
    slot = state.sinner("01").identity
    assert (slot.identity, slot.cost, slot.sync) == ("新人格", 2, 4)
    assert slot.shards == 0
    assert state.universal_shards == 0
    assert not state.sinner("01").ego(2).filled
    assert state.sinner("01").egos[0].name == "乌瞰刀"


def test_drop_clears_everything() -> None:
    state = RunState.create(1)
    state.enrol("01", "LCB 罪人", cost=4)
    state.set_ego("01", 1, "乌瞰刀", "zayin", 1)
    state.add_shards("01", 2)
    state.drop("01")
    slot = state.sinner("01").identity
    assert (slot.identity, slot.cost, slot.sync, slot.shards, slot.active) == (None, None, None, 0, False)
    assert not any(ego.filled for ego in state.sinner("01").egos)


def test_base_ego_attached_on_enrol() -> None:
    state = RunState.create(1)
    state.enrol("01", "LCB 罪人", base_ego="乌瞰刀")
    slot = state.sinner("01").egos[0]
    assert (slot.name, slot.rarity, slot.level) == ("乌瞰刀", "zayin", 1)


def test_save_load_roundtrip(tmp_path) -> None:
    state = _enrolled()
    state.set_ego("01", 1, "乌瞰刀", "zayin", 1)
    state.add_shards("01", 4)
    path = state.save(tmp_path / "run.json")
    loaded = RunState.load(path)
    assert loaded.to_dict() == state.to_dict()


def test_plane_validation() -> None:
    with pytest.raises(RunStateError, match="图式编号"):
        RunState.create(7)
    state = RunState.create(5)
    state.set_plane(6)
    assert (state.squad_max, state.own_max) == (8, 12)


def test_cli_run_new_enroll_show(tmp_path) -> None:
    path = tmp_path / "run.json"
    assert main(["run", "new", "--plane", "2", "--run", str(path)]) == 0
    assert path.exists()
    assert main(["run", "enroll", "--sinner", "03", "--identity", "黑云会 副组长", "--run", str(path)]) == 0
    assert main(["run", "shard", "--sinner", "03", "--add", "2", "--run", str(path)]) == 0
    payload = json.loads(path.read_text(encoding="utf-8"))
    assert payload["plane"] == 2
    sinner = next(item for item in payload["sinners"] if item["sinner"] == "03")
    assert sinner["identity"]["identity"] == "黑云会 副组长"
    assert sinner["identity"]["shards"] == 0
    assert sinner["identity"]["sync"] == 2
    assert len(sinner["egos"]) == 4


def test_max_sync_legacy_save(tmp_path) -> None:
    state = _enrolled(sync=3)
    state.universal_shards = 7
    state.sinner("01").identity.shards = 10
    assert state.promote("01")
    assert state.sinner("01").identity.shards == 0
    state.sinner("01").identity.shards = 5
    loaded = RunState.load(state.save(tmp_path / "legacy.json"))
    loaded.add_shards("01", 100)
    assert loaded.sinner("01").identity.shards == 0
    assert loaded.universal_shards == 7
    assert "通用残片" not in loaded.summary()


def test_replacement_refund_by_sync():
    from schemacraft_assistant.app.options import load_choices
    from schemacraft_assistant.run.state import LCB_IDS, IdentitySlot, replacement_refund

    assert {c.identity_id for c in load_choices() if c.name == "LCB 罪人" and c.cost == 0} == LCB_IDS
    for cid in LCB_IDS:
        assert replacement_refund(cid, 0, 1) == 0
        assert replacement_refund(cid, 1, 1) == 0
        for level in (2, 3, 4):
            assert replacement_refund(cid, 0, level) == (0, 1, 1, 1)[level-1]
    assert [replacement_refund("10214", 5, n) for n in (1, 2, 3, 4)] == [0, 1, 3, 4]
    assert IdentitySlot(identity="LCB罪人", cost=0, sync=1).replacement_shards == 0
    assert IdentitySlot(identity="LCB 罪人", cost=0).replacement_shards is None


def test_1231_cost_bands():
    from schemacraft_assistant.run.state import IdentitySlot

    for cost, costs, refunds in (
        (0, (1, 1, 1), (0, 1, 1, 1)),
        (1, (1, 1, 2), (0, 1, 1, 2)),
        (2, (1, 2, 2), (0, 1, 2, 2)),
        (3, (2, 2, 2), (0, 1, 2, 3)),
        *((c, (2, 3, 3), (0, 1, 3, 4)) for c in (4, 5, 6)),
    ):
        for level, refund in enumerate(refunds, 1):
            slot = IdentitySlot(identity="test", cost=cost, sync=level)
            assert slot.replacement_shards == refund
            assert slot.needed == (costs[level-1] if level < 4 else 0)
            slot.add_shards(sum(costs[level-1:]) + 1)
            assert (slot.sync, slot.shards) == (4, 0)
