import numpy as np

from schemacraft_assistant.app.options import load_egos
from schemacraft_assistant.app.strategy import PackWeights
from schemacraft_assistant.flow import rewardpick as rp
from schemacraft_assistant.flow import rewardplan, sinnerpack
from schemacraft_assistant.run import journal
from schemacraft_assistant.run.roster import catalog
from schemacraft_assistant.run.state import RunState


def screen(*cards):
    items = {e.ego_id: e for e in load_egos()}
    return rp.RewardScreen("2ego", True, pack_level=3, egos=[
        rp.EgoCard(i, (0, 0, 1, 1), candidates=[items[eid]], has_buttons=buttons)
        for i, (eid, buttons) in enumerate(cards, 1)
    ])


def test_temptation_unknown_and_empty():
    run = RunState.create(plane=3)
    run.sinner("11").ego(2).mark_unknown()
    run.sinner("07").ego(2).mark_unknown()
    run.sinner("07").ego(3).mark_unknown()
    cards = screen(("20709", False), ("21104", True))
    weights = PackWeights(egos=["21104", "20709"])
    assert sinnerpack.ego_options(cards, weights, 1, run) == [(1, "equip")]
    assert run.sinner("07").ego(2).name is None
    assert run.sinner("07").ego(3).unknown
    assert run.sinner("11").ego(2).unknown
    weights.ego_priority.append("21104")
    assert sinnerpack.ego_options(cards, weights, 1, run) == [(2, "replace_ego")]


def test_known_upgrade_order():
    run = RunState.create(plane=3)
    run.set_ego("11", 2, catalog()["21103"]["name_zh"], "teth", 1)
    run.set_ego("11", 3, catalog()["21105"]["name_zh"], "he", 1)
    cards = screen(("21104", True), ("21102", True), ("20709", False))
    weights = PackWeights(egos=["21102", "21104", "21103", "21105", "20709"])
    assert sinnerpack.ego_options(cards, weights, 2, run) == [(3, "equip"), (2, "replace_ego")]
    weights.ego_priority.append("21105")
    assert sinnerpack.ego_options(cards, weights, 2, run) == [(3, "equip"), (1, "replace_ego")]


def test_shards_by_rarity_and_draft_only():
    run = RunState.create(plane=3)
    run.sinner("11").ego(4).mark_unknown()
    cards = screen(("21104", True), ("21106", True), ("21102", True))
    weights = PackWeights(egos=["21104", "21102", "21106"])
    layout = rp.LAYOUTS["2ego"]
    plan = rewardplan.decide(sinnerpack.Header(3, layout, 0, 0), cards, weights, run)
    assert [(p.slot, p.action) for p in plan.picks] == [(2, "ego_shards"), (3, "ego_shards")]
    assert plan.picks[0].point == rp.ego_shard_center(2, layout=layout)
    assert plan.update.state.sinner("11").ego(4).unknown
    assert plan.update.state.sinner("11").ego(3).unknown
    assert run.sinner("11").ego(3).name is None


def test_priority_replacement_and_unselected_empty_are_reversible(tmp_path, monkeypatch):
    monkeypatch.setenv("SCHEMACRAFT_RUN_DIR", str(tmp_path))
    run = RunState.create(plane=3)
    for slot in (2, 3, 4):
        run.sinner("11").ego(slot).mark_unknown()
    run.save()
    cards = screen(("21104", True), ("21106", False), ("21102", False))
    weights = PackWeights(egos=["21104", "21102", "21106"], ego_priority=["21104"])
    plan = rewardplan.decide(sinnerpack.Header(3, rp.LAYOUTS["2ego"], 0, 0), cards, weights, run)
    assert [p.action for p in plan.picks] == ["replace_ego", "equip"]
    assert plan.update.commit(pending=True)
    assert journal.replacements(journal.record()) == {"21104": ("ego", "11")}
    assert RunState.load().sinner("11").ego(4).name is None
    journal.finish(False)
    assert RunState.load().to_dict() == run.to_dict()


def test_button_fallback():
    blank = np.zeros((30, 80, 3), np.uint8)
    letters = blank.copy()
    letters[:, ::5] = 255

    def noise(*args, **kwargs):
        return "E.G，0"

    assert not rp.read_ego_top_labels(blank, blank, reader=noise)[2]
    assert rp.read_ego_top_labels(letters, letters, reader=noise)[2]
