"""同名卡的底栏核对不产生正式领取或写档。"""
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock

import numpy as np
import pytest

from schemacraft_assistant.flow import rewardpick as rp
from schemacraft_assistant.flow import rewardprobe as probe
from schemacraft_assistant.flow import sinnerpack
from schemacraft_assistant.flow.mapscan2 import load_bgr
from schemacraft_assistant.run.state import RunStateError

ROOT = Path(".agent_work/tools/shots/流程/奖励获取相关/卡包内容")


@pytest.fixture(autouse=True)
def isolated(monkeypatch, tmp_path):
    monkeypatch.setenv("SCHEMACRAFT_RUN_DIR", str(tmp_path))
    monkeypatch.setattr(probe.time, "sleep", lambda _: None)


@pytest.mark.parametrize("path,kind,action,sinner", [
    ("人格/编入", "identity", "enlist", "李箱"),
    ("人格/替换", "identity", "replace_persona", "良秀"),
    ("ego/保存", "ego", "save_ego", "辛克莱"),
    ("ego/装备", "ego", "equip_ego", "鸿璐"),
    ("ego/替换", "ego", "replace_ego", "以实玛利"),
])
def test_selected_feedback(path, kind, action, sinner, monkeypatch):
    from schemacraft_assistant.tools.windows_ocr import available

    file = ROOT / "卡面名称识别" / (path + ".png")
    if not file.exists() or not available():
        pytest.skip("缺少本地截图或 Windows OCR")
    selected = load_bgr(file)
    assert rp.read_selected_sinner(selected)[1:] == (action, sinner)
    h = sinnerpack.read_header(selected)
    assert h
    zero = replace(h, picked_identity=0, picked_ego=0)
    before = np.zeros_like(selected)
    monkeypatch.setattr(sinnerpack, "read_header", lambda img, *_: h if img is selected else zero)
    clicks = []
    _, result = probe.probe(zero, kind, 1, iter([before, selected, before]).__next__,
                            lambda *p: clicks.append(p), print)
    assert result == sinner and len(clicks) == 2 and clicks[0] == clicks[1]


def fake_page(monkeypatch, kind="identity"):
    header = sinnerpack.Header(2, rp.LAYOUTS["1sinner1ego"], 0, 0)
    chosen = replace(header, picked_identity=int(kind == "identity"), picked_ego=int(kind == "ego"))
    before, after = np.zeros((1, 2560)), np.ones((1, 2560))
    monkeypatch.setattr(sinnerpack, "read_header", lambda img, *_: header if img is before else chosen)
    monkeypatch.setattr(probe, "read_replace_dialog", lambda _: None)
    return header, before, after


@pytest.mark.parametrize("sinner,expected", [("罗佳", "10910"), ("辛克莱", "11011"), ("李箱", None), ("", None)])
def test_identity_choice_and_cancel(monkeypatch, tmp_path, sinner, expected):
    header, before, after = fake_page(monkeypatch)
    card = rp.IdentityCard(2, header.layout.identity_rects[1],
                           candidates=[c for c, _ in rp.match_identities("Девять协会 北部3科", cost=3)])
    screen = rp.RewardScreen(header.layout.name, True, pack_level=2, identities=[card])
    monkeypatch.setattr(rp, "read_selected_sinner",
                        lambda img: ("编入" + sinner if img is after else "", "enlist", sinner))
    clicks = []

    def run():
        probe.resolve(before, header, screen, iter([before, after, before]).__next__,
                      lambda *p: clicks.append(p), print)

    if expected:
        run()
        assert card.chosen.identity_id == expected
    else:
        run()
        assert not card.candidates and card.chosen is None
    assert clicks == [rp.identity_center(2)] * 2
    assert not list(tmp_path.glob("*.json"))


def test_ego_replacement_cancel_only(monkeypatch):
    from types import SimpleNamespace

    header, before, after = fake_page(monkeypatch, "ego")
    dialog = SimpleNamespace(kind="ego", cancel_center=(1110, 1059))
    monkeypatch.setattr(probe, "read_replace_dialog", lambda img: dialog if img is after else None)
    monkeypatch.setattr(rp, "read_selected_sinner", lambda _: ("替换鸿璐", "unknown", "鸿璐"))
    card = rp.EgoCard(1, header.layout.ego_rects[0],
                      candidates=[e for e, _ in rp.match_egos("次元撕裂者", rarity="he")])
    screen = rp.RewardScreen(header.layout.name, True, pack_level=2, egos=[card])
    clicks = []
    probe.resolve(before, header, screen, iter([before, after, before]).__next__, lambda *p: clicks.append(p), print)
    assert card.chosen.sinner_zh == "鸿璐"
    assert clicks == [rp.ego_center(1), dialog.cancel_center]


def test_preselected_or_failed_undo(monkeypatch):
    header, before, after = fake_page(monkeypatch)
    click = Mock()
    with pytest.raises(RunStateError):
        probe.probe(replace(header, picked_ego=1), "identity", 2, Mock(), click, print)
    click.assert_not_called()
    monkeypatch.setattr(rp, "read_selected_sinner", lambda _: ("编入罗佳", "enlist", "罗佳"))
    frames = iter([before])
    with pytest.raises(RunStateError):
        probe.probe(header, "identity", 2, lambda: next(frames, after), click, print)
    assert click.call_count == 4


@pytest.mark.parametrize("carry", [True, False])
def test_apply_probes_before_deciding(monkeypatch, carry):
    from types import SimpleNamespace

    from schemacraft_assistant import cli
    from schemacraft_assistant.capture import input as mouse
    from schemacraft_assistant.capture import windows
    from schemacraft_assistant.flow import elite, reroll, rewardplan
    from schemacraft_assistant.flow import replace as dialog
    from schemacraft_assistant.run.state import RunState

    RunState.create().save()
    h = sinnerpack.Header(2, rp.LAYOUTS["1sinner1ego"], 0, 0)
    candidates = [c for c, _ in rp.match_identities("Девять协会 北部3科", cost=3)]
    card = rp.IdentityCard(2, h.layout.identity_rects[1], candidates=candidates)
    screen = rp.RewardScreen(h.layout.name, True, pack_level=2, identities=[card])
    clicks = []
    monkeypatch.setattr(windows, "enable_dpi_awareness", lambda: None)
    frame = SimpleNamespace(width=2560, height=1, pixels=bytes(2560*3))
    monkeypatch.setattr(windows.Window, "find", lambda **kw: SimpleNamespace(grab=lambda: frame))
    monkeypatch.setattr(mouse, "click", lambda w, x, y, *, managed: clicks.append((x, y)))
    monkeypatch.setattr(rp, "read_reward_screen", lambda *a, **kw: screen)
    monkeypatch.setattr(rp, "read_selected_sinner",
                        lambda _: ("编入辛克莱" if len(clicks) == 1 else "", "enlist", "辛克莱"))
    def read_header(frame, expected=None):
        if not clicks:
            assert expected == (h if carry else None) or expected == h
        return replace(h, picked_identity=len(clicks) % 2)

    monkeypatch.setattr(sinnerpack, "read_header", read_header)
    monkeypatch.setattr(probe, "read_replace_dialog", lambda _: None)
    monkeypatch.setattr(dialog, "read_replace_dialog", lambda _: None)
    monkeypatch.setattr(elite, "load_elite_weights", lambda: SimpleNamespace(identities=[]))
    monkeypatch.setattr(reroll, "run", lambda img, h, sc, w, state, plan, *a, **kw: (img, sc, plan))
    monkeypatch.setattr(rewardplan, "execute", Mock(return_value=True))

    def decide(header, sc, weights, run):
        assert sc.identities[0].chosen.identity_id == "11011"
        assert clicks == [rp.identity_center(2)] * 2
        assert not run.events
        return SimpleNamespace(report=lambda: {"identity_slots": [2]})

    monkeypatch.setattr(rewardplan, "decide", decide)
    args = cli.build_parser().parse_args(["flow-reward", "--apply"])
    if carry:
        from schemacraft_assistant.flow.pack import Pack

        args.node_context = SimpleNamespace(selected_pack=Pack(1, False, level=2, personas=1, egos=1))
    assert cli.cmd_flow_reward(args) == 0
    if carry:
        assert args.node_context.selected_pack is None
    rewardplan.execute.assert_called_once()


def test_new_duplicate_after_refresh(monkeypatch):
    from schemacraft_assistant.app.strategy import PackWeights
    from schemacraft_assistant.flow import reroll, rewardplan
    from schemacraft_assistant.run.state import RunState
    from schemacraft_assistant.run.updates import Update

    run = RunState.create(plane=5)
    run.save()
    header = sinnerpack.Header(5, rp.LAYOUTS["1sinner1ego"], 0, 0)
    initial = rp.RewardScreen(header.layout.name, True, pack_level=5, refresh_left=3, refresh_total=6)
    card = rp.IdentityCard(2, header.layout.identity_rects[1],
                           candidates=[c for c, _ in rp.match_identities("Девять协会 北部3科", cost=3)])
    fresh = replace(initial, refresh_left=2, identities=[card])
    frame = np.zeros((1440, 2560, 3), np.uint8)
    plan = rewardplan.Plan(Update(run, "pack"), [])
    clicks = []
    monkeypatch.setattr(reroll, "choose", Mock(side_effect=[reroll.Decision((), 2), reroll.Decision((), None)]))
    monkeypatch.setattr(rp, "_ocr_any", lambda _: "刷新")
    monkeypatch.setattr(rp, "read_reward_screen", lambda *a, **kw: fresh)
    monkeypatch.setattr(rp, "read_selected_sinner",
                        lambda _: ("编入罗佳" if len(clicks) == 2 else "", "enlist", "罗佳"))
    monkeypatch.setattr(sinnerpack, "read_header", lambda *_: replace(header, picked_identity=int(len(clicks) == 2)))
    monkeypatch.setattr(probe, "read_replace_dialog", lambda _: None)

    def decide(h, screen, weights, state):
        assert screen.identities[0].chosen.identity_id == "10910"
        assert len(clicks) == 3 and clicks[1:] == [rp.identity_center(2)] * 2
        return plan

    monkeypatch.setattr(rewardplan, "decide", decide)
    assert reroll.run(frame, header, initial, PackWeights(), run, plan, lambda: frame,
                      lambda *point: clicks.append(point), print)[1] is fresh
    assert not RunState.load().events


def test_probe_waits_before_first_click(monkeypatch):
    header, before, after = fake_page(monkeypatch, "ego")
    unreadable = np.zeros_like(before)
    selected = replace(header, picked_ego=1)
    monkeypatch.setattr(sinnerpack, "read_header", lambda img, *_: (
        None if img is unreadable else selected if img is after else header))
    monkeypatch.setattr(rp, "read_selected_sinner",
                        lambda img: ("装备浮士德的E.G.O" if img is after else "", "equip_ego", "浮士德"))
    frames = iter([unreadable, unreadable, before, after, before])
    clicks = []
    probe.probe(header, "ego", 2, frames.__next__, lambda *pt: clicks.append(pt), print)
    assert clicks == [rp.ego_center(2)] * 2


def test_probe_rejects_changed_quota_and_timeout(monkeypatch):
    header, before, after = fake_page(monkeypatch)
    click = Mock()
    with pytest.raises(RunStateError, match="状态不符"):
        probe.probe(header, "identity", 1, lambda: after, click, print)
    monkeypatch.setattr(sinnerpack, "read_header", lambda *_: None)
    with pytest.raises(RunStateError, match="60 秒"):
        probe.probe(header, "identity", 1, lambda: before, click, print)
    click.assert_not_called()


def test_quota_border_artifact(monkeypatch):
    frame = np.zeros((1440, 2560, 3), np.uint8)
    x, y, w, _ = sinnerpack.QUOTA
    for row in (19, 67):
        frame[y+row:y+row+16, x:x+w, 0] = 200
    monkeypatch.setattr(sinnerpack.pack, "reward_level", lambda *_: (3, 0.96))
    monkeypatch.setattr(rp, "_ocr_any", lambda img: (
        "1人格0/1E.G.00/1" if img.shape[1] in (175, 350) else "人格0/1E.G.00/1"))
    assert sinnerpack.read_header(frame) == sinnerpack.Header(3, rp.LAYOUTS["1sinner1ego"], 0, 0)


@pytest.mark.parametrize("text", ["保存辛克莱的E·G℃", "保存辛克莱的e.g.o", "保存 辛克莱 的 E.G.O"])
def test_save_unowned_ego(text):
    assert rp.parse_selected_text(text) == ("save_ego", "辛克莱")
    assert rp.parse_selected_text("保存辛克莱的人格")[0] != "save_ego"
    assert rp.parse_selected_text("保存辛克莱的E.G.O残片")[0] == "shard"


@pytest.mark.parametrize("top,spacing", [(431, 0), (465, 3)])
def test_devyat_mixed_glyphs(top, spacing):
    tpl = rp._card_template("devyat_name")
    card = np.zeros((731, 339, 3), np.uint8)
    x = 38
    card[top:top+34, x:x+114] = tpl[:34, :114, None]
    # 仅俄文字样、仅同一科室后缀都不能覆盖普通 OCR 的结果。
    assert not rp.devyat_name(card)
    x += spacing
    card[top:top+34, x+114:x+tpl.shape[1]] = tpl[:34, 114:, None]
    assert not rp.devyat_name(card)
    card[top+35:top+tpl.shape[0], x+110:x+155] = tpl[35:, 110:155, None]
    assert rp.devyat_name(card)
    card[:, :38+114] = 0
    assert not rp.devyat_name(card)


@pytest.mark.parametrize("changed", ["", "无关内容", "编入辛克莱"])
def test_undo_retries_only_while_text_matches(monkeypatch, changed):
    header, before, after = fake_page(monkeypatch)
    clicks = []
    monkeypatch.setattr(sinnerpack, "read_header", lambda *_: header if not clicks else None)
    monkeypatch.setattr(rp, "read_selected_sinner",
                        lambda _: ("编入罗佳" if len(clicks) < 3 else changed, "enlist", "罗佳"))
    _, name = probe.probe(header, "identity", 1, lambda: after if clicks else before,
                          lambda *point: clicks.append(point), print)
    assert name == "罗佳"
    assert clicks == [rp.identity_center(1)] * 3


def test_first_miss_does_not_repeat_cancel(monkeypatch):
    header, before, after = fake_page(monkeypatch)
    clicks = []
    monkeypatch.setattr(rp, "read_selected_sinner", lambda frame: (
        ("编入罗佳", "enlist", "罗佳") if frame is after else ("", "unknown", "")))
    frame, name = probe.probe(header, "identity", 2, lambda: after if len(clicks) == 2 else before,
                              lambda *point: clicks.append(point), print)
    assert frame is before and name == "罗佳"
    assert clicks == [rp.identity_center(2)] * 3


def test_named_pack_skips_all_probes(monkeypatch):
    header, before, _ = fake_page(monkeypatch)
    choices = [c for c, _ in rp.match_identities("Девять协会 北部3科", cost=3)]
    card = rp.IdentityCard(2, header.layout.identity_rects[1], candidates=choices)
    egos = [next(e for e in rp.load_egos() if e.sinner == code) for code in ("09", "10")]
    ego = rp.EgoCard(1, header.layout.ego_rects[0], candidates=egos)
    screen = rp.RewardScreen(header.layout.name, True, pack_level=2, identities=[card], egos=[ego], sinner_code="09")
    grab, click = Mock(), Mock()
    assert probe.resolve(before, header, screen, grab, click, print) is before
    assert card.chosen and card.chosen.sinner == "09"
    assert ego.chosen and ego.chosen.sinner == "09"
    grab.assert_not_called()
    click.assert_not_called()


@pytest.mark.parametrize("gap", [35, 48, 65, 78])
def test_devyat_narrow_card_with_wider_spacing(gap):
    tpl = rp._card_template("devyat_name")
    card = np.zeros((729, 313, 3), np.uint8)
    card[451:485, 22:136] = tpl[:34, :114, None]
    card[451:485, 139:199] = tpl[:34, 114:174, None]
    card[451:485, 207:294] = tpl[:34, 178:, None]
    card[451+gap:483+gap, 135:180] = tpl[35:, 110:155, None]
    assert rp.devyat_name(card)
    card[451:485, 207:294] = 0
    assert not rp.devyat_name(card)


@pytest.mark.parametrize("factor", [.75, .85, 1., 1.1, 1.2])
def test_devyat_wrap_after_association(factor):
    import cv2

    tpl = rp._card_template("devyat_name")
    line = np.zeros((100, 270), np.uint8)
    line[5:39, 25:199] = tpl[:34, :174]
    line[49:83, 90:177] = tpl[:34, 178:]
    line[49:81, 178:223] = tpl[35:, 110:155]
    sample = cv2.resize(line, None, fx=factor, fy=factor)
    card = np.zeros((731, 339, 3), np.uint8)
    h, w = sample.shape
    card[414:414+h, :w] = sample[:, :, None]
    assert rp.devyat_name(card)
