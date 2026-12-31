"""第 5 层休整截图与模拟返回余额。"""
from pathlib import Path
from unittest.mock import Mock

import cv2
import numpy as np
import pytest

from schemacraft_assistant.flow import growth, pack, rest

SHOTS = Path(".agent_work/tools/shots/流程/休整")


def load(name, width=2560):
    path = SHOTS / name
    if not path.exists():
        pytest.skip(f"缺少截图 {path}")
    im = cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_COLOR)
    return cv2.resize(im, (width, width * 9 // 16))


def number(img, box, value):
    crop = rest.crop(img, box)
    crop[:] = 0
    text = str(value)
    for i, c in enumerate(text):
        if c in "01234" and (SHOTS / "初始/1.png").is_file():
            path, source = [
                ("初始/1.png", rest.EGO), ("初始/第4层.png", rest.EGO),
                ("初始/2.png", rest.EGO), ("初始/第4层.png", rest.PERSONAL),
                ("替换人格泛用残片/1.png", rest.EGO),
            ][int(c)]
            b, g, _ = cv2.split(rest.crop(load(path), source).astype(np.int16))
            glyph = (g - b > 30).astype(np.uint8)
            x, y, w, h = cv2.boundingRect(glyph)
            template = glyph[y:y+h, x:x+w]
        else:
            template = pack._load_digit_templates()[int(c)][-1] if int(c) < 7 else pack._asset(c)
        mask = cv2.resize(template.astype(np.uint8), (25, 56), interpolation=cv2.INTER_NEAREST) > 0
        x = 48 - 15 * len(text) + 30 * i
        crop[18:74, x:x+25][mask] = (0, 240, 0) if box == rest.EGO else (0, 194, 248)


def home(ego, shards):
    img = load("初始/1.png")
    number(img, rest.EGO, ego)
    number(img, rest.PERSONAL, shards)
    return img


def test_shifted_rest_header_and_balance():
    frame = home(3, 4)
    for box, dy in ((rest.TITLE, -144), (rest.PERSONAL, 144), (rest.EGO, 144)):
        x, y, w, h = box
        src = rest.crop(frame, box)
        rest.crop(frame, (x, y + dy, w, h))[:] = src
        src[:] = 0
    assert rest.page(frame, fifth=True) == "rest_start"
    assert rest.balance(frame, rest.EGO) == 3
    assert rest.balance(frame, rest.PERSONAL) == 4


@pytest.mark.parametrize("width", [1920, 2560])
def test_fifth_screens(width):
    for path, expected in [("初始/1.png", (0, 0)), ("初始/第4层.png", (1, 3))]:
        frame = load(path, width)
        assert (rest.balance(frame, rest.EGO), rest.balance(frame, rest.PERSONAL)) == expected
    exchange = load("替换人格泛用残片/1.png", width)
    assert rest.page(exchange, fifth=True) == "rest_exchange"
    assert rest.balance(exchange, rest.PERSONAL) is None
    img = load("第5层_使用泛用残片/1.png", width)
    assert rest.page(img, fifth=True) == "rest_shards"
    cards = growth.read_cards(img, growth.SHARDS, names=False)
    assert [(c.sinner, c.level, c.target) for c in cards if c.status == "ready"] == [
        ("01", 2, 3), ("05", 3, 4), ("07", 2, 3), ("12", 3, 4)]
    assert [c.sinner for c in cards if c.status == "blocked"] == ["02", "03", "04", "06", "08", "10"]


def test_numbers(monkeypatch):
    # 合成画面没有标题，单测数字模板时固定布局，无需调用系统 OCR。
    monkeypatch.setattr(rest, "_layout_shift", lambda _: 0)
    img = np.zeros((1440, 2560, 3), np.uint8)
    assert rest.balance(img, rest.EGO) is None
    for value in [*range(10), 10, 19, 27]:
        for box in (rest.EGO, rest.PERSONAL):
            number(img, box, value)
            assert rest.balance(img, box) == value


@pytest.mark.parametrize("remaining", [4, 2])
def test_exchange_and_spend_twice(monkeypatch, tmp_path, map_frame, remaining):
    from schemacraft_assistant.capture.frame import Frame
    from schemacraft_assistant.cli import main
    from schemacraft_assistant.flow import elite

    def frame(img, blue=False):
        img = img.copy()
        if blue:
            img[1171:1244, 2081:2390, 0] = 255
        return Frame(width=2560, height=1440, pixels=cv2.cvtColor(img, cv2.COLOR_BGR2RGB).tobytes())

    exchange = load("替换人格泛用残片/1.png")
    use = load("第5层_使用泛用残片/1.png")
    from schemacraft_assistant.run.state import RunState

    monkeypatch.setenv("SCHEMACRAFT_RUN_DIR", str(tmp_path))
    run = RunState.create(plane=5)
    for cid in ("10117", "10712", "10415"):
        run.enrol(cid[1:3], "测试", identity_id=cid, sync=2)
        run.add_shards(cid[1:3], 2 if remaining == 2 and cid == "10712" else 1)
    run.save()
    second = use.copy()
    second[285:642, 253:532] = use[285:642, 611:890]  # 升级后显示禁选，空白代表动画未完成
    upgrade = load("休息_成长/3.png")
    # 该原图 01 为空且 07 仍为 II。模拟前两次用片后的实际编队，两人都显示禁选。
    upgrade[285:642, 253:532] = upgrade[285:642, 970:1249]
    upgrade[650:1007, 253:532] = upgrade[285:642, 970:1249]
    window, click = Mock(), Mock()
    window.grab.side_effect = [
        frame(home(4, remaining+3)), frame(exchange), frame(exchange), frame(home(1, remaining+4)),
        frame(use), frame(use, True), frame(home(1, remaining)),
        frame(second), frame(second, True), frame(home(1, 0)),
        frame(load("初始/第4层.png")), frame(upgrade), frame(upgrade, True),
        frame(map_frame), frame(map_frame),
    ]
    monkeypatch.setattr("schemacraft_assistant.capture.windows.Window.find", Mock(return_value=window))
    monkeypatch.setattr("schemacraft_assistant.capture.windows.enable_dpi_awareness", Mock())
    monkeypatch.setattr("schemacraft_assistant.capture.input.click", click)
    monkeypatch.setattr("time.sleep", Mock())
    weights = {c.identity_id: 1 for img in (use, upgrade)
               for c in growth.read_cards(img, growth.REST) if c.status == "ready"}
    weights.update({"10117": 7, "10712": 6})
    weights[growth.read_cards(upgrade, growth.REST)[3].identity_id] = 5
    monkeypatch.setattr(elite, "identity_scores", lambda _: (weights, weights))
    def check_before_click(_, x, y, **kwargs):
        code = {(392, 462): "01", (391, 831): "07", (1472, 462): "04"}.get((x, y))
        if code:
            slot = RunState.load().sinner(code).identity
            assert (slot.sync, slot.shards) == (3, int(code == "04"))

    click.side_effect = check_before_click
    assert main(["flow-rest", "--plane", "5", "--apply"]) == 0
    saved = RunState.load()
    assert [event["source"] for event in saved.events] == ["rest_shards", "rest_shards", "rest_growth"]
    assert [e["changes"][0]["spent"] for e in saved.events[:2]] == [4, remaining]
    assert [(m.identity.sync, m.identity.shards) for m in saved.enlisted] == [(3, 0), (3, 1), (3, 0)]
    assert [c.args[1:] for c in click.call_args_list] == [
        (269, 781), (1637, 735), (1471, 942),
        (630, 1040), (392, 462), (2241, 1206),
        (630, 1040), (391, 831), (2241, 1206),
        (1464, 596), (2238, 1204), (1472, 462), (2235, 1207),
    ]


def test_thresholds_and_unchanged_balance(monkeypatch, tmp_path):
    from schemacraft_assistant.run.state import RunState

    monkeypatch.setenv("SCHEMACRAFT_RUN_DIR", str(tmp_path))
    run = RunState.create(plane=5)
    run.enrol("01", "测试", identity_id="10117", sync=1)
    run.save()
    click, spend = Mock(), Mock(return_value=0)
    # 用虚拟时钟模拟慢帧，验证等待完整一分钟也不会再次消费。
    now = [0.0]
    monkeypatch.setattr("schemacraft_assistant.waiting.active_time", lambda: now[0])
    monkeypatch.setattr("time.sleep", lambda _: now.__setitem__(0, now[0] + 10))
    low = home(2, 3)
    assert rest.prepare_fifth(low, "rest_start", Mock(), click, spend, print) is low
    click.assert_not_called()
    high = home(3, 3)
    assert rest.prepare_fifth(high, "rest_start", lambda: low, click, spend, print) is None
    assert now[0] == 60
    click.assert_called_once_with(269, 781)
    click.reset_mock()
    unchanged = home(0, 4)
    use = load("第5层_使用泛用残片/1.png")
    grab = Mock(side_effect=[use] + [unchanged] * 6)
    assert rest.prepare_fifth(unchanged, "rest_start", grab, click, spend, print) is None
    click.assert_called_once_with(630, 1040)
    spend.assert_called_once()


@pytest.mark.parametrize("amount,expected", [(4, "after"), (8, "before"), (10, "")])
def test_recovery_checks_remaining_balance(tmp_path, monkeypatch, amount, expected):
    from schemacraft_assistant.run import journal
    from schemacraft_assistant.run.state import RunState

    monkeypatch.setenv("SCHEMACRAFT_RUN_DIR", str(tmp_path))
    state = RunState.create(plane=5)
    journal.prepare(state, "rest_shards")
    state.save()
    journal.sent(balance=8)
    assert journal.evidence("rest_shards", home(0, amount)) == expected


def test_wait_for_cards_and_check_every_warning():
    frame = load("第5层_使用泛用残片/1.png")
    roster = {code: ("1"+code+"01", "测试") for code in ("01", "02", "07", "12")}
    animation = frame.copy()
    animation[650:1030] = 0
    assert growth.shard_cards(animation, roster) is None
    cards = growth.shard_cards(frame, roster)
    assert [(c.sinner, c.status) for c in cards] == [
        ("01", "ready"), ("02", "blocked"), ("07", "ready"), ("12", "ready")]


def test_all_blocked_back_then_growth(tmp_path, monkeypatch, map_frame):
    from schemacraft_assistant.capture.frame import Frame
    from schemacraft_assistant.cli import main
    from schemacraft_assistant.run.state import RunState

    monkeypatch.setenv("SCHEMACRAFT_RUN_DIR", str(tmp_path))
    monkeypatch.setattr("time.sleep", Mock())
    state = RunState.create(plane=5)
    state.enrol("04", "测试", identity_id="10415", sync=2)
    state.save()
    use = load("第5层_使用泛用残片/1.png")
    assert growth.shard_cards(use, {"04": ("10415", "测试")})[0].status == "blocked"
    upgrade = load("休息_成长/3.png")
    selected = upgrade.copy()
    selected[1171:1244, 2081:2390, 0] = 255
    window, click = Mock(), Mock()
    window.grab.side_effect = [Frame(width=2560, height=1440, pixels=img[:, :, ::-1].tobytes()) for img in
                               (use, home(0, 8), load("初始/第4层.png"), upgrade, selected, map_frame, map_frame)]
    monkeypatch.setattr("schemacraft_assistant.capture.windows.Window.find", Mock(return_value=window))
    monkeypatch.setattr("schemacraft_assistant.capture.windows.enable_dpi_awareness", Mock())
    monkeypatch.setattr("schemacraft_assistant.capture.input.click", click)
    from schemacraft_assistant.flow import elite

    scores = {c.identity_id: 1 for c in growth.read_cards(upgrade, growth.REST) if c.identity_id}
    scores["10415"] = 9
    monkeypatch.setattr(elite, "identity_scores", lambda _: (scores, scores))
    assert main(["flow-rest", "--plane", "5", "--apply"]) == 0
    assert [c.args[1:] for c in click.call_args_list] == [
        (162, 206), (1464, 596), (2238, 1204), (1472, 462), (2235, 1207)]
    assert [e["source"] for e in RunState.load().events] == ["rest_growth"]


def test_affordable_upgrades_respects_caps_and_partial_shards():
    from schemacraft_assistant.run.state import RunState

    state = RunState.create(plane=5)
    for code, level, shards in [("01", 1, 1), ("02", 2, 2), ("03", 3, 2), ("04", 4, 0),
                                ("05", 3, 0), ("06", 2, 0), ("07", 1, 0)]:
        state.enrol(code, "测试", identity_id=f"1{code}01", sync=level, cost=4)
        state.add_shards(code, shards)
    state.sinner("05").identity.observe_generic()
    state.add_shards("08", 1)
    assert not rest.affordable_upgrades(state, 1)
    for amount in (2, 3):
        assert rest.affordable_upgrades(state, amount) == {"01": 2, "02": 2, "03": 2}
    assert rest.affordable_upgrades(state, 4)["07"] == 4
    assert rest.affordable_upgrades(state, 6) == {"01": 2, "02": 2, "03": 2, "06": 6, "07": 4}


@pytest.mark.parametrize("amount", [2, 3])
def test_last_two_shards_trigger_and_recalculate(monkeypatch, tmp_path, amount):
    from schemacraft_assistant.run.state import RunState

    monkeypatch.setenv("SCHEMACRAFT_RUN_DIR", str(tmp_path))
    state = RunState.create(plane=5)
    state.enrol("01", "测试", identity_id="10117", sync=2)
    state.add_shards("01", 2)
    state.save()
    monkeypatch.setattr(rest, "balance", lambda img, box: 0 if box == rest.EGO else img)
    monkeypatch.setattr(rest, "page", lambda img, **kw: "rest_shards" if img == -1 else "rest_start")
    monkeypatch.setattr(rest, "_balance_box", lambda img, box: box)
    monkeypatch.setattr(rest, "center", lambda img, box: (630, 1040))
    monkeypatch.setattr("time.sleep", Mock())
    click = Mock()

    def spend(img, balance):
        assert balance == amount
        state.add_shards("01", 1)
        state.save()
        return 0

    assert rest.prepare_fifth(amount, "rest_start", iter([-1, amount-2]).__next__, click, spend, print) == amount-2
    click.assert_called_once_with(630, 1040)


def test_faint_balance_glyphs(monkeypatch):
    monkeypatch.setattr(rest, "_layout_shift", lambda _: 0)
    img = np.zeros((1440, 2560, 3), np.uint8)
    for box, color in [(rest.EGO, (90, 135, 90)), (rest.PERSONAL, (90, 135, 145))]:
        number(img, box, 12)
        area = rest.crop(img, box)
        area[area.max(axis=2) > 0] = color
        assert rest.balance(img, box) == 12
