"""首领罪人卡包的权重、归属、跨层顺序及离线点击验证。"""
import json
from pathlib import Path
from unittest.mock import Mock

import cv2
import numpy as np
import pytest

from schemacraft_assistant.app.config import AppConfig, TeamSlot
from schemacraft_assistant.app.strategy import IdentityWeight, PackWeights
from schemacraft_assistant.capture.frame import Frame
from schemacraft_assistant.cli import main
from schemacraft_assistant.flow import elite, sinnerpack
from schemacraft_assistant.run.state import RunState

SHOTS = Path(".agent_work/tools/shots/流程")
BOSS = SHOTS / "首领流程/图式通关奖励"


def sample():
    weights = PackWeights(identities=[
        IdentityWeight("10315", 6), IdentityWeight("10316", 6),
        IdentityWeight("10516", 6), IdentityWeight("10501", 6),
        IdentityWeight("11018", 6), IdentityWeight("10416", 5), IdentityWeight("10816", 5),
        IdentityWeight("10301", 0),
    ])
    cfg = AppConfig(priority=TeamSlot("03", "LCB 罪人", 0, "10301"))
    return weights, cfg


@pytest.mark.parametrize(("owned", "expected"), [
    ([], ("10", "04")), (["11018"], ("04", "04")), (["10416"], ("10", "10")),
    (["11018", "10416"], ("04", "04")), (["11001"], ("10", "04")),
])
def test_targets_and_ownership(owned, expected):
    weights, cfg = sample()
    state = RunState.create()
    for cid in owned:
        state.enrol(cid[1:3], "测试", identity_id=cid)
    plan = sinnerpack.make_plan(weights, cfg, state)
    assert [i.identity_id for i in plan.targets] == ["10516", "11018", "10416"]
    assert plan.choose(4) == "05"
    assert (plan.choose(2), plan.choose(3)) == expected
    if len(owned) == 2:
        weights.set_weight("10416", 6)
        assert sinnerpack.make_plan(weights, cfg, state).choose(3) == "10"


def test_runtime_rank_and_release(tmp_path):
    weights, cfg = sample()
    before = weights.to_dict()
    state = RunState.create()
    effective = sinnerpack.make_plan(weights, cfg, state).effective(weights)
    assert effective.identities[0] == IdentityWeight("10301", 9)
    assert effective.index_of("10501") < effective.index_of("10516") < effective.index_of("10816")
    assert effective.index_of("10816") < effective.index_of("10416")
    state.boss_pack_choices[2] = "10"
    state = RunState.load(state.save(tmp_path / "state.json"))
    plan = sinnerpack.make_plan(weights, cfg, state)
    assert plan.choose(3) == "04"
    assert plan.effective(weights).index_of("11018") < plan.effective(weights).index_of("10516")
    state.boss_pack_choices.update({3: "04", 4: "05"})
    assert sinnerpack.make_plan(weights, cfg, state).effective(weights) == weights.ranked("10301")
    assert weights.to_dict() == before


def image(path):
    if not path.exists():
        pytest.skip(f"缺少截图 {path}")
    return cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_COLOR)


@pytest.mark.parametrize("width", [1920, 2560])
def test_page_is_distinct(width):
    for file in ("罪人卡包/1.png", "基础/1.png", "基础/第4层.png", "成长/1/1.png"):
        frame = cv2.resize(image(BOSS / file), (width, width * 9 // 16))
        assert sinnerpack.on_page(frame) == file.startswith("罪人卡包")


@pytest.mark.parametrize(("plane", "code"), [(2, "10"), (3, "04"), (4, "05")])
def test_pack_click_sequence(tmp_path, monkeypatch, plane, code):
    def frame(img, blue=False):
        bgr = img.copy()
        if blue:
            bgr[1276:1361, 2165:2420, 0] = 255
        return Frame(width=2560, height=1440, pixels=cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB).tobytes())

    base = image(BOSS / ("基础/第4层.png" if plane == 4 else "基础/1.png"))
    packs = image(BOSS / "罪人卡包/1.png")
    rewards = image(SHOTS / "奖励获取相关/卡包内容/1sinner1ego/1/c1.png")
    monkeypatch.setenv("SCHEMACRAFT_RUN_DIR", str(tmp_path))
    monkeypatch.setenv("SCHEMACRAFT_ROOT", str(tmp_path))
    state = RunState.create(plane)
    state.priority_identity_id = "10301"
    state.save()
    monkeypatch.setattr(elite, "load_elite_weights", lambda **kw: sample()[0])
    window = Mock()
    window.grab.side_effect = [frame(base), frame(base, True), frame(packs), frame(packs, True), frame(rewards)]
    click = Mock()
    monkeypatch.setattr("schemacraft_assistant.capture.windows.Window.find", Mock(return_value=window))
    monkeypatch.setattr("schemacraft_assistant.capture.windows.enable_dpi_awareness", Mock())
    monkeypatch.setattr("schemacraft_assistant.capture.input.click", click)
    monkeypatch.setattr("time.sleep", Mock())
    out = tmp_path / "report.json"
    assert main(["flow-clearance", "--plane", str(plane), "--apply", "--json", str(out)]) == 0
    report = json.loads(out.read_text(encoding="utf8"))
    assert report["chosen"] == code
    assert report["boss_pack"]["pack_level"] == 3
    assert report["boss_pack"]["layout"] == "1sinner1ego"
    assert [call.args[1:] for call in click.call_args_list] == [
        (985 if plane == 4 else 373, 757), (2292, 1318),
        sinnerpack.center(sinnerpack.CARD_BOXES[code], 1), (2298, 1317),
    ]
    assert RunState.load().boss_pack_choices == {plane: code}


@pytest.mark.parametrize("width", [2560, 1920])
def test_boss_pack_headers(width):
    from schemacraft_assistant.flow import rewardpick

    base = SHOTS / "奖励获取相关/卡包内容"
    for name, layout in rewardpick.LAYOUTS.items():
        files = [f for f in (base / name).rglob("*.png") if "templates" not in f.parts]
        if not files:
            pytest.skip(f"缺少本地卡包截图 {name}")
        for file in files:
            img = cv2.resize(image(file), (width, width * 9 // 16))
            header = sinnerpack.read_boss_header(img)
            assert header is not None, file
            assert header.layout == layout, file
            assert header.level == {"1sinner2ego": 2, "2sinner": 1, "3sinner": 1}.get(name, 3)
            if file.name == "c1.png":
                assert header.picked_identity == header.picked_ego == 0


def test_boss_quota_guards():
    parse = sinnerpack.parse_quota
    result = parse("人格 1/2 E.G.O 0/1", 3, dual=True)
    assert result and result.layout.name == "2sinner1ego" and result.picked_identity == 1
    assert parse("人格 0/2", 1, dual=True) is None
    assert parse("E.G.0 0/2", 1, dual=False).layout.name == "2ego"
    assert parse("人格2/1 E.G.O0/1", 1, dual=True) is None
    assert parse("人格0/3 E.G.O0/1", 1, dual=True) is None
    assert parse("0/2", 1, dual=False) is None


def test_quota_uses_numbers_with_known_layout():
    from schemacraft_assistant.flow import rewardpick as rp

    parse = sinnerpack.parse_quota
    dual = parse("1人榕0/1 乱码1/1扌", 3, dual=True)
    assert dual == sinnerpack.Header(3, rp.LAYOUTS["1sinner1ego"], 0, 1)
    for name in ("2sinner", "2ego"):
        layout = rp.LAYOUTS[name]
        result = parse("错字1/2", 3, dual=False, layout=layout)
        assert result.layout == layout
        assert (result.picked_identity, result.picked_ego) == ((1, 0) if name == "2sinner" else (0, 1))
    assert parse("错字0/1", 3, dual=True) is None
    assert parse("2/1 0/1", 3, dual=True) is None


@pytest.mark.parametrize("source", ["boss_growth", "boss_pack"])
def test_boss_transition_accepts_random_contents_not_empty_cards(source):
    from schemacraft_assistant.run import journal

    frame = image(SHOTS / "奖励获取相关/卡包内容/1sinner1ego/1/c1.png")
    assert journal.evidence(source, frame) == "after"
    frame[350:1080, 400:2200] = 0
    assert sinnerpack.read_header(frame) is not None
    assert journal.evidence(source, frame) == ""


def test_level_five_on_blue_boss_badge():
    import numpy as np

    from schemacraft_assistant.flow import rewardpick as rp

    frame = np.zeros((160, 2560, 3), dtype=np.uint8)
    badge = rp._crop(frame, rp.SIGN_BOXES["pack_level"])
    badge[:] = (111, 71, 52)
    assert sinnerpack.pack.reward_level(frame)[1] < 0.70
    # 蓝色背景和数字都能通过原有蓝色阈值，亮度不同。
    five = badge[6:64, 13:39]
    for strip in (five[:9], five[22:31], five[-9:], five[:30, :9], five[23:, -9:], five[43:, :9]):
        strip[:] = (183, 155, 138)
    level, score = sinnerpack.pack.reward_level(frame)
    assert level == 5 and score >= 0.70
