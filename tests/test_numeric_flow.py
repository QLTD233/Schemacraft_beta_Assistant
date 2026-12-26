"""Standalone recognition checks plus optional local screenshot regressions."""

from dataclasses import replace
from pathlib import Path

import cv2
import numpy as np
import pytest

from schemacraft_assistant.app.options import load_choices
from schemacraft_assistant.flow import elite, mapread, pack, rewardpick

SHOTS = Path(".agent_work/tools/shots/流程")
PACKS = SHOTS / "奖励获取相关/卡包内容"


def image(path):
    if not path.exists():
        pytest.skip(f"Missing local screenshot {path}")
    return cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_COLOR)


@pytest.mark.parametrize("back", [False, True])
def test_centered_ego_requires_both_label_and_number(back):
    frame = np.zeros((1440, 2560, 3), np.uint8)
    x, center, top, y, w, h = (108, 126, 1126, 1146, 12, 27) if back else (383, 262, 765, 821, 25, 56)
    template = pack._asset("back_ego" if back else "front_ego")
    left = x + center - template.shape[1] // 2
    frame[top:top+template.shape[0], left:left+template.shape[1], 0] = template
    assert pack.read_counts(frame, x, back=back) == (None, None)
    digit = cv2.resize(pack._load_digit_templates()[2][-1].astype(np.uint8), (w, h), interpolation=cv2.INTER_NEAREST)
    left = x + center + (0 if back else 23) - w // 2
    frame[y:y+h, left:left+w] = digit[:, :, None] * 255
    assert pack.read_counts(frame, x, back=back) == (0, 2)
    frame[:y] = 0
    assert pack.read_counts(frame, x, back=back) == (None, None)


def test_detail_requires_matching_ids_and_costs():
    roster = {c.identity_id: c for c in load_choices()}
    a, b = roster["10713"], roster["10714"]
    first = elite.EliteCard(1, (10, 20, 40, 80), cost=4, valid=True, candidates=[a])
    second = replace(first, slot=2, rect=(110, 20, 40, 80), candidates=[b])
    screen = elite.EliteScreen(common_sinner=a.sinner_zh, replacements=[first, second])
    decision = elite.EliteDecision(option="replace", replace_id=a.identity_id)
    left = replace(first, candidates=[b])
    right = replace(second, candidates=[a])
    assert elite.verified_detail_target(screen, decision, [left, right]) == (130, 60)
    for invalid in ([right], [left, left], [left, replace(right, cost=3)], [left, replace(right, candidates=[a, b])]):
        assert elite.verified_detail_target(screen, decision, invalid) is None


@pytest.mark.parametrize("width", [1920, 2560])
def test_six_pack_positions(width):
    frame = cv2.resize(image(PACKS / "卡包选择/1.png"), (width, width * 9 // 16))
    result = pack.read_pack_screen(frame, reader=lambda *a, **kw: "")
    assert (result.refresh_left, result.refresh_total) == (1, 1)
    assert [(p.personas, p.egos) for p in result.fronts + result.backs] == [
        (1, 1), (2, 0), (2, 0), (1, 1), (1, 1), (2, 0)
    ]


def test_reward_shards():
    frame = image(PACKS / "1sinner1ego/1/c1.png")
    for count in (1, 12):
        result = rewardpick.read_reward_screen(
            frame, layout=rewardpick.LAYOUTS["1sinner1ego"], skip_names=True,
            reader=lambda *a, count=count, **kw: f"残片+{count}",
        )
        assert (result.refresh_left, result.refresh_total) == (5, 5)
        assert all(e.shard is None for e in result.egos)
        for card in result.identities:
            assert card.level in (1, 2, 3, 4)
            assert card.shard_raw == count
            assert card.shard_verified is (card.level == count)
            assert card.shard == (count if count == card.level else None)


def test_map_extra():
    frame = image(SHOTS / "地图相关/寻路/布局/20261213162217_1.jpg")
    assert mapread.read_map_state(frame).extra == 1
    assert mapread.read_extra(np.zeros_like(frame))[0] is None


def test_route_uses_scan_and_allows_override(tmp_path, capsys):
    from schemacraft_assistant.cli import main

    path = tmp_path / "scan.json"
    path.write_text(
        '{"current":0,"nodes":[{"i":0}],"hud":{"dice":"2","throws":0,"extra":1}}',
        encoding="utf8",
    )
    args = ["route-plan", "--graph", str(path)]
    assert main(args) == 0
    # 本次骰子已经从 HUD 扣除，规划时计入本次。
    assert "骰子 2，剩余 1，额外 1" in capsys.readouterr().out
    assert main([*args, "--extra", "0"]) == 0
    assert "额外 0" in capsys.readouterr().out


def test_refresh_ocr_no_fixed_cap():
    frame = np.zeros((1440, 2560, 3), np.uint8)
    assert pack.read_counter(frame, pack.PACK_COUNTER, lambda *_: "53/100") == (53, 100)
    assert pack.read_counter(frame, pack.REWARD_COUNTER, lambda *_: "51/50") == (None, None)


def test_reward_costs():
    result = rewardpick.read_reward_screen(
        image(PACKS / "2sinner/1/c1.png"), layout=rewardpick.LAYOUTS["2sinner"], reader=lambda *a, **kw: ""
    )
    assert [card.cost for card in result.identities] == [1, 2, 1, 0, 2]


@pytest.mark.parametrize("width", [1920, 2560])
def test_reward_nine(width):
    bgr = image(SHOTS.parent / "卡包选择/9.png")
    frame = cv2.resize(bgr, (width, round(bgr.shape[0] * width / bgr.shape[1])))
    assert pack.read_counter(frame, pack.REWARD_COUNTER) == (9, 9)


@pytest.mark.parametrize("width", [1920, 2560])
@pytest.mark.parametrize("x,y", [(1825, 541), (2184, 906)])
def test_pack_iv_from_rest(width, x, y):
    """卡包 IV 暂用休整用片页的目标字形。残片文字为模拟输入。"""
    src = image(SHOTS / "休整/第5层_使用泛用残片/1.png")
    glyph = src[y-15:y+15, x+74:x+107]
    assert rewardpick.read_sync_level(glyph)[0] == 4
    glyph = cv2.resize(glyph, (45, 41))
    layout = rewardpick.LAYOUTS["1sinner1ego"]
    frame = image(PACKS / "1sinner1ego/1/c1.png")
    for index, box in enumerate(layout.identity_rects):
        rect = rewardpick._sub_rect(box, rewardpick.IDENTITY_REL["level"], rewardpick.IDENTITY_REF)
        crop = rewardpick._crop(frame, rect)
        crop[:] = 0
        crop[:, 6:51] = glyph if index == 0 else glyph * 0.47
    frame = cv2.resize(frame, (width, width * 9 // 16))
    for count in (4, 1):
        screen = rewardpick.read_reward_screen(
            frame, layout=layout, skip_names=True, reader=lambda *a, count=count, **kw: f"残片+{count}",
        )
        for card in screen.identities:
            assert card.level == 4
            assert card.shard_verified is (count == 4)
            assert card.shard == (4 if count == 4 else None)


@pytest.mark.parametrize(("raw", "retry", "expected", "grabs"), [
    (1, 1, True, 1), (None, 1, True, 1), (12, 1, True, 2),
    (12, 12, False, 2), (12, None, False, 2),
])
def test_live_reward_recheck(monkeypatch, raw, retry, expected, grabs):
    from unittest.mock import Mock

    layout = rewardpick.LAYOUTS["1sinner1ego"]
    frame = np.zeros((1440, 2560, 3), np.uint8)

    def screen(value):
        cards = [
            rewardpick.IdentityCard(i, box, level=1, shard_raw=value,
                                    shard_verified=None if value is None else value == 1,
                                    shard=1 if value == 1 else None)
            for i, box in enumerate(layout.identity_rects, 1)
        ]
        return rewardpick.RewardScreen(page_ok=True, identities=cards)

    grab = Mock(return_value=frame)
    plan = Mock(return_value=[])
    monkeypatch.setattr(rewardpick, "read_reward_screen", Mock(side_effect=[screen(raw), screen(retry)]))
    result = rewardpick.run_reward_flow(
        grab, Mock(), layout=layout, sleep=Mock(), log=Mock(), click_plan=None if expected else plan,
    )
    assert result["ok"] is expected
    assert grab.call_count == grabs
    assert result["screen"].identities[0].level == 1
    assert result["screen"].identities[0].shard == (1 if expected and raw is not None else None)
    plan.assert_not_called()


def test_recheck_rejects_changed_pack():
    from unittest.mock import Mock

    layout = rewardpick.LAYOUTS["1sinner1ego"]
    card = rewardpick.IdentityCard(1, layout.identity_rects[0], level=1, shard_raw=12, shard_verified=False)
    frame = np.zeros((1440, 2560, 3), np.uint8)
    screen = rewardpick.RewardScreen(page_ok=True, identities=[card])
    _, _, ok = rewardpick.recheck_conflicts(
        frame, screen, layout, lambda: 255 - frame, sleep=Mock(), log=Mock(),
    )
    assert not ok
