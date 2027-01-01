import json

import numpy as np
import pytest

from schemacraft_assistant.app.options import load_choices, load_egos
from schemacraft_assistant.app.strategy import IdentityWeight, PackWeights
from schemacraft_assistant.flow import rewardpick as rp
from schemacraft_assistant.flow import rewardplan, sinnerpack
from schemacraft_assistant.run.roster import catalog, names, resolve
from schemacraft_assistant.run.state import RunState, RunStateError
from schemacraft_assistant.run.updates import Update


@pytest.fixture
def run(tmp_path, monkeypatch):
    monkeypatch.setenv("SCHEMACRAFT_RUN_DIR", str(tmp_path))
    state = RunState.create(plane=5, run_id="original")
    state.save()
    return state


def test_names_roundtrip():
    for key, item in catalog().items():
        assert all(item["name_" + lang] for lang in ("zh", "en", "kr", "jp"))
        for text in names(item):
            rarity = item["rarity"] if key.startswith("2") else ""
            assert resolve(item["sinner"], text, rarity=rarity) == key


def test_pack_and_replacement(run, tmp_path):
    change = Update(run, "pack")
    change.ego("20305")
    change.shards("03", 5)
    assert change.commit()
    assert not change.commit()
    run = RunState.load()
    assert not run.held_count
    change = Update(run, "pack")
    change.identity("10301", 1)
    assert change.commit()
    run = RunState.load()
    assert run.sinner("03").identity.sync == 4
    assert run.sinner("03").to_dict()["egos"][1]["ego_id"] == "20305"
    change = Update(run, "elite_replace")
    change.identity("10307", None, old="10301", exchange=True)
    assert change.commit()
    run = RunState.load()
    assert run.sinner("03").identity.sync == 4 and run.sinner("03").identity.shards == 0
    assert json.loads((tmp_path / "team_state.json").read_text(encoding="utf8"))["members"][0]["cost"] == 2
    change = Update(run, "pack")
    change.identity("10311", 2, old="10307")
    assert change.state.sinner("03").identity.sync == 3


def test_no_lcb_refund_or_stale_write(run):
    run.enrol("01", "LCB Sinner", cost=0)
    run.save()
    update = Update(run, "pack")
    update.identity("10117", 2, old="10101")
    assert update.state.sinner("01").identity.shards == 0
    run.add_shards("02", 1)
    run.save()
    assert not update.commit()
    assert RunState.load().sinner("01").identity.identity_id == "10101"


def test_growth_invalidated_by_new_run(run):
    run.enrol("01", "LCB 罪人")
    run.save()
    update = Update(run, "rest_growth")
    with pytest.raises(RunStateError):
        update.growth("01", "10102")
    update.growth("01", "10101")
    RunState.create(run_id="new").save()
    assert not update.commit()
    assert not RunState.load().held_count


def pack(run, *, reserve=False, target="", cid="10307"):
    person = next(c for c in load_choices() if c.identity_id == cid)
    ego = next(e for e in load_egos() if e.ego_id == "20509")
    identity = rp.IdentityCard(1, (0, 0, 1, 1), candidates=[person], cost=person.cost, level=2,
                               shard=2, shard_verified=True)
    card = rp.EgoCard(1, (0, 0, 1, 1), candidates=[ego], has_buttons=run.sinner("05").ego(3).filled)
    layout = rp.LAYOUTS["1sinner1ego"]
    screen = rp.RewardScreen(layout.name, True, pack_level=3, identities=[identity], egos=[card])
    header = sinnerpack.Header(3, layout, 0, 0)
    weights = PackWeights(identities=[IdentityWeight(cid, 5)], egos=["20509"], reserve_shards=reserve,
                          pending_targets=frozenset([target]) if target else frozenset())
    return rewardplan.decide(header, screen, weights, run)


@pytest.mark.parametrize("owned", [True, False])
def test_pack_written_before_any_click(run, monkeypatch, owned):
    if owned:
        run.enrol("03", "提灯", identity_id="10307")
        run.set_ego("05", 3, "着影挥刀", "he", 1)
        run.save()
    plan = pack(run)
    assert not RunState.load().events
    assert [p.action for p in plan.picks] == (["shards", "ego_shards"] if owned else ["enlist", "equip"])
    calls = []
    layout = plan.header.layout
    identity = rp.identity_center(1, layout=layout)
    ego = rp.ego_center(1, layout=layout)
    monkeypatch.setattr(rewardplan, "shard_active", lambda *_: True)
    monkeypatch.setattr(sinnerpack, "read_header", lambda *_: sinnerpack.Header(
        3, layout, int(identity in calls), int(ego in calls)
    ))

    def click(x, y):
        saved = RunState.load()
        assert len(saved.events) == 1
        assert saved.sinner("03").identity.sync == 2
        assert saved.sinner("05").ego(3).filled
        calls.append((x, y))

    monkeypatch.setattr(rewardplan.time, "sleep", lambda _: None)
    monkeypatch.setattr(rewardplan, "read_replace_dialog", lambda _: None)
    monkeypatch.setattr(rp, "read_confirm_blue", lambda *_: (True, 0, 0))
    monkeypatch.setattr(rp, "_ocr_any", lambda *_: "确定")
    monkeypatch.setattr(rewardplan.journal, "evidence", lambda *_: "after")
    assert rewardplan.execute(plan, 1, lambda: np.zeros((1440, 2560, 3), np.uint8), click, print)
    expected = [identity, ego]
    if owned:
        expected = [plan.picks[0].point, identity, plan.picks[1].point, ego]
    assert calls == [*expected, rp.confirm_center()]
    assert not rewardplan.execute(plan, 1, lambda: None, click, print)
    assert len(calls) == len(expected) + 1


def test_pack_no_write_when_decision_stale(run):
    plan = pack(run)
    run.add_shards("02", 1)
    run.save()
    assert not rewardplan.execute(plan, 1, lambda: pytest.fail(), lambda *_: pytest.fail(), print)
    assert RunState.load().sinner("02").identity.shards == 1


@pytest.mark.parametrize("folder", list(rp.LAYOUTS))
def test_real_unselected_pack_preview(run, folder, monkeypatch):
    from pathlib import Path

    import cv2

    from schemacraft_assistant.flow import elite

    path = Path(".agent_work/tools/shots/流程/奖励获取相关/卡包内容") / folder / "1/c1.png"
    if not path.is_file():
        path = next((f for f in path.parents[1].rglob("1.png") if "templates" not in f.parts), path)
    if not path.is_file():
        pytest.skip("未提供本地卡包截图")
    img = cv2.imdecode(np.fromfile(path, np.uint8), 1)
    header = sinnerpack.read_header(img)
    assert header and not header.picked_identity and not header.picked_ego
    monkeypatch.setattr(rp, "_ocr_selected_text", lambda *a, **kw: pytest.fail("unexpected selection OCR"))
    screen = rp.read_reward_screen(img, layout=header.layout, read_selection=False)
    generic_slots = {"1sinner2ego": [1], "2sinner1ego": [2]}
    assert [card.slot for card in screen.identities if card.generic] == generic_slots.get(folder, [])
    # 旧图含“替换人格”。补入对应的测试队员，避免空队校验把全部替换候选剔除。
    # 截图不展示原人格，使用 LCB 作为模拟原人格，不冒充历史编队记录。
    for code in {"1sinner2ego": ("03",), "2sinner": ("03",), "3sinner": ("06", "08", "10")}.get(folder, ()):
        run.enrol(code, "LCB 罪人", identity_id=f"1{code}01", sync=1)
    plan = rewardplan.decide(header, screen, elite.load_elite_weights(acquisition=False), run)
    assert len(plan.picks) == len(plan.update.changes) == header.layout.required_identity + header.layout.required_ego
    assert not RunState.load().events


@pytest.mark.parametrize("failure", ["button", "exception", "stuck"])
def test_restore_files_after_failed_pack(run, tmp_path, monkeypatch, failure):
    journal = rewardplan.journal
    team = tmp_path / "team_state.json"
    team.write_bytes(b'{"manual": true}\r\n')
    before = (tmp_path / "current.json").read_bytes()
    plan = pack(run)
    monkeypatch.setattr(rewardplan.time, "sleep", lambda *_: None)
    monkeypatch.setattr(rewardplan, "read_replace_dialog", lambda *_: None)
    monkeypatch.setattr(rp, "read_confirm_blue", lambda *_: (failure == "stuck", 0, 0))
    monkeypatch.setattr(rp, "_ocr_any", lambda *_: "确定")
    monkeypatch.setattr(journal, "evidence", lambda *_: "before")
    headers = iter([sinnerpack.Header(3, plan.header.layout, 1, 0)])
    full = sinnerpack.Header(3, plan.header.layout, 1, 1)
    monkeypatch.setattr(sinnerpack, "read_header", lambda *_: next(headers, full))

    def click(*args):
        assert (tmp_path / "current.before.json").read_bytes() == before
        if failure == "exception":
            raise OSError("模拟点击中断")

    def execute():
        return rewardplan.execute(plan, 1, lambda: np.zeros((10, 10, 3), np.uint8), click, print)

    if failure == "exception":
        with pytest.raises(OSError):
            execute()
    else:
        assert not execute()
    assert not journal.pending().exists()
    assert (tmp_path / "current.json").read_bytes() == before
    assert team.read_bytes() == b'{"manual": true}\r\n'


@pytest.mark.parametrize("case", ["prepared", "before", "after", "unknown", "new_run"])
def test_pending_restart(run, monkeypatch, case):
    journal = rewardplan.journal
    plan = pack(run)
    assert plan.update.commit(pending=True)
    if case != "prepared":
        journal.sent()
    monkeypatch.setattr("time.sleep", lambda *_: None)
    monkeypatch.setattr(journal, "evidence", lambda *_: case if case != "unknown" else "")
    if case == "new_run":
        other = RunState.create(plane=1, run_id="other")
        other.save()
        with pytest.raises(ValueError):
            journal.finish(False)
        assert RunState.load().run_id == "other"
        return
    assert journal.verify(lambda: None, print) == (case == "after")
    assert journal.pending().exists() == (case == "unknown")
    assert bool(RunState.load().events) == (case in ("unknown", "after"))


def test_optional_reserve_for_future_pack(run):
    plan = pack(run, reserve=True, target="10315", cid="10302")
    assert plan.picks[0].action == "shards"
    assert not plan.update.state.sinner("03").identity.enlisted
    assert plan.update.state.sinner("03").identity.shards == 2
    assert pack(run, reserve=True, target="10315", cid="10313").picks[0].action == "enlist"
    assert pack(run, reserve=False, target="10315", cid="10302").picks[0].action == "enlist"
    assert pack(run, reserve=True, cid="10302").picks[0].action == "enlist"


@pytest.mark.parametrize("applied", [True, False])
def test_explicit_recovery(run, applied):
    from schemacraft_assistant.cli import main

    assert pack(run).update.commit(pending=True)
    rewardplan.journal.sent()
    assert main(["run", "recover", "--result", "applied" if applied else "missed"]) == 0
    assert RunState.load().held_count == int(applied)
    assert not rewardplan.journal.pending().exists()


def test_supervise_recovers_before_new_entry(run, monkeypatch):
    from schemacraft_assistant.flow import session

    assert pack(run).update.commit(pending=True)
    monkeypatch.setattr(session, "grab_game", lambda *_: None)
    monkeypatch.setattr(
        session,
        "monitor",
        lambda _, progress, *_args, **_kwargs: 0 if progress.plane == run.plane else 1,
    )
    assert session.supervise(None, lambda: pytest.fail("不能重新开局"), "single", set(), print) == 0
    assert not rewardplan.journal.pending().exists()
    assert not RunState.load().held_count


@pytest.mark.parametrize("automatic", [False, True])
def test_shard_toggle_and_card_count(run, monkeypatch, automatic):
    from dataclasses import replace

    run.enrol("03", "提灯", identity_id="10307")
    run.save()
    plan = pack(run)
    header = plan.header
    assert plan.picks[0].action == "shards"
    one = replace(header, picked_identity=1)
    two = replace(one, picked_ego=1)
    frames = iter([one if automatic else header, header, one, one, two, two])
    monkeypatch.setattr("time.sleep", lambda _: None)
    monkeypatch.setattr(sinnerpack, "read_header", lambda *_: next(frames))
    monkeypatch.setattr(rewardplan, "shard_active", lambda *_: True)
    monkeypatch.setattr(rewardplan, "read_replace_dialog", lambda _: None)
    monkeypatch.setattr(rp, "read_confirm_blue", lambda *_: (True, 0, 0))
    monkeypatch.setattr(rp, "_ocr_any", lambda *_: "确定")
    monkeypatch.setattr(rewardplan.journal, "evidence", lambda *_: "after")
    calls = []
    assert rewardplan.execute(plan, 1, lambda: np.zeros((8, 8, 3)), lambda *pt: calls.append(pt), print)
    expected = [plan.picks[0].point]
    if not automatic:
        expected.append(rp.identity_center(1, layout=header.layout))
    assert calls == [*expected, plan.picks[1].point, rp.confirm_center()]


def test_identity_change_keeps_last_confirmed_front(run, tmp_path):
    from schemacraft_assistant.run.updates import recorded_team

    run.enrol("03", "LCB 罪人", identity_id="10301", cost=0)
    run.save()
    change = Update(run, "formation")
    change.formation([3])
    assert change.commit()
    change = Update(RunState.load(), "pack_2sinner")
    change.identity("10201", 1)
    assert change.commit()
    path = tmp_path / "team_state.json"
    data = json.loads(path.read_text("utf8"))
    assert data["formed"] and data["order"] == [3] and len(data["members"]) == 2
    data.update(formed=False, order=[])
    path.write_text(json.dumps(data), encoding="utf8")
    assert recorded_team(RunState.load()).order == [3]
    assert not recorded_team(RunState.create(plane=5, run_id="new")).formed


@pytest.mark.parametrize("left,right,refund,sync,shards", [
    (3, 3, 2, 4, 0), (3, 2, 2, 3, 0), (None, 3, 1, 3, 2), (1, 2, 0, 2, 1),
])
def test_elite_second_replacement(run, left, right, refund, sync, shards):
    run.enrol("04", "W公司 3级 清扫人员", identity_id="10405", cost=2, sync=2)
    run.add_shards("04", 1)
    update = Update(run, "elite_enlist")
    update.elite_replacement("10412", "10405", left, right)
    slot = update.state.sinner("04").identity
    assert (slot.identity_id, slot.sync, slot.shards) == ("10412", sync, shards)
    assert update.changes[-1]["refund"] == refund
    assert update.changes[-1]["initial_sync"] == right
    assert run.sinner("04").identity.sync == 2
    assert run.sinner("04").identity.shards == 1


def test_elite_second_wrong_old_identity(run):
    run.enrol("04", "W公司 3级 清扫人员", identity_id="10405", cost=2, sync=2)
    update = Update(run, "elite_enlist")
    with pytest.raises(RunStateError):
        update.elite_replacement("10412", "10403", 3, 3)
    assert not update.changes


@pytest.mark.parametrize("code,old,new,bank,sync,left", [
    ("04", "10403", "10405", 1, 3, 0),
    ("11", "11104", "11110", 0, 2, 1),
])
def test_elite_exchange_keeps_level_and_refunds(run, code, old, new, bank, sync, left):
    run.enrol(code, catalog()[old]["name_zh"], identity_id=old, cost=2, sync=2)
    run.add_shards(code, bank)
    change = Update(run, "elite_replace")
    change.identity(new, None, old=old, exchange=True)
    assert change.changes[-1]["refund"] == 1
    slot = change.state.sinner(code).identity
    assert (slot.sync, slot.shards) == (sync, left)
    if code == "04":
        second = Update(change.state, "elite_enlist")
        second.elite_replacement("10412", new, 3, 3)
        result = second.state.sinner(code).identity
        assert (result.sync, result.shards) == (3, 2)


@pytest.mark.parametrize("old,new,refund,sync,left", [
    ("10403", "10412", 2, 3, 2),
    ("10412", "10403", 3, 4, 0),
])
def test_elite_exchange_refunds_old_cost_then_levels_at_new_cost(run, old, new, refund, sync, left):
    item = catalog()[old]
    run.enrol("04", item["name_zh"], identity_id=old, cost=item["cost"], sync=3)
    update = Update(run, "elite_replace")
    update.identity(new, None, old=old, exchange=True)
    assert update.changes[-1]["refund"] == refund
    slot = update.state.sinner("04").identity
    assert (slot.sync, slot.shards) == (sync, left)
