from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import cv2
import numpy as np
import pytest

from schemacraft_assistant.app.config import AppConfig
from schemacraft_assistant.capture import input as mouse
from schemacraft_assistant.capture import recovery
from schemacraft_assistant.capture.frame import Frame
from schemacraft_assistant.flow import defense, rewardpick, session, sinnerpack
from schemacraft_assistant.flow.mapscan2 import load_bgr
from schemacraft_assistant.run.state import RunState

SHOTS = Path(".agent_work/tools/shots")
FORM = "流程/战斗流程/2编队/"


def shot(name):
    p = SHOTS / name
    if not p.is_file():
        pytest.skip("无本地截图")
    return load_bgr(p)


def frame(img):
    return Frame(width=2560, height=1440, pixels=cv2.cvtColor(img, cv2.COLOR_BGR2RGB).tobytes())


def test_devyat_name_without_portrait():
    im = shot("卡包选择/战斗奖励_卡包选择/shot_latest2.png")
    x, y, w, h = rewardpick.LAYOUTS["1sinner1ego"].identity_rects[1]
    card = im[y:y+h, x:x+w].copy()
    assert rewardpick.devyat_name(card)
    card[95:405] = 0
    assert rewardpick.devyat_name(card)
    card[405:521] = 0
    assert not rewardpick.devyat_name(card)
    from schemacraft_assistant.tools.windows_ocr import available
    if available():
        header = sinnerpack.read_header(im)
        assert header.level == 2 and header.layout.name == "1sinner1ego"
        screen = rewardpick.read_reward_screen(im, layout=header.layout, read_selection=False)
        assert screen.identities[1].chosen is None
        assert [c.identity_id for c in screen.identities[1].candidates] == ["10910", "11011"]


def test_position_and_toggle():
    assert not AppConfig.from_dict({}).guard_ryoshu
    assert AppConfig.from_dict(AppConfig(guard_ryoshu=True).to_dict()).guard_ryoshu
    state = RunState.create()
    state.enrol("04", "蜘蛛巢之刃", identity_id="10415")
    assert defense.target(state, [4]) == (235, 514)
    state.enrol("03", "LCB 罪人", identity_id="10301")
    state.enrol("01", "LCB 罪人", identity_id="10101")
    assert defense.target(state, [3, 4, 1]) == (509, 514)
    assert defense.target(state, [1, 2, 3, 5, 6, 7, 4]) == (235, 921)
    state.events.append({"source": defense.SOURCE})
    assert defense.target(state, [4]) is None


def test_defense_sequence(tmp_path, monkeypatch):
    from schemacraft_assistant.tools.windows_ocr import available
    if not available():
        pytest.skip("需 Windows OCR")
    monkeypatch.setenv("SCHEMACRAFT_RUN_DIR", str(tmp_path))
    state = RunState.create()
    state.enrol("04", "蜘蛛巢之刃", identity_id="10415", cost=5)
    state.save()
    one, two, three = [shot(FORM + str(i) + ".png") for i in (1, 2, 3)]
    # 存档截图来自新增 E.G.O 页签前，将防御策略标签对齐到 1231 的位置。
    one[1278:1351, 1449:1637] = one[1278:1351, 1577:1765].copy()
    assert not defense.selected(two)
    assert defense.selected(three)
    assert not defense.disabled(three)
    # 模拟改选后的蓝色边框，实际截图只有默认选中行。
    changed = three.copy()
    cv2.rectangle(changed, (1815, 306), (2440, 397), (230, 120, 90), 5)
    frames = iter([one, two, three, changed, one])
    monkeypatch.setattr(defense, "runtime_config", lambda _: AppConfig(guard_ryoshu=True))
    monkeypatch.setattr(session, "grab_game", lambda _: next(frames))
    monkeypatch.setattr("time.sleep", lambda _: None)
    clicks = []
    monkeypatch.setattr(defense, "click", lambda w, x, y: clicks.append((x, y)))
    assert defense.ensure(None, state, print, [4])
    assert defense.ensure(None, RunState.load(), print, [4])
    assert clicks == [(1543, 1314), (235, 514), (2128, 352), (1339, 1313)]


def test_error_detector():
    assert recovery.server_error(frame(shot("流程/防卡死/1.png")))
    for i in (1, 2, 3):
        assert not recovery.server_error(frame(shot(FORM + str(i) + ".png")))


@pytest.mark.parametrize("effect", ["same", "changed", "counter", "expired"])
def test_retry_then_resume(monkeypatch, effect):
    before = np.full((1440, 2560, 3), 40, np.uint8)
    before[:550] = 130
    orig = frame(before)
    if effect == "changed":
        before[80:160, 10:130] = 220
    if effect == "counter":
        before[1304:1320, 2416:2432] = 200
    after = frame(before)
    error = object()
    frames = iter([error] * 10 + [after] * 3)
    window = SimpleNamespace(_grab_raw=lambda: next(frames))
    clock = [30.0]
    clicks = []
    guard = recovery.Recovery(print)
    guard.previous = recovery.Previous(orig, 70, 120, 0 if effect == "expired" else 29)
    monkeypatch.setattr(recovery.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(guard.stop, "wait", lambda seconds: clock.__setitem__(0, clock[0]+seconds))
    monkeypatch.setattr(recovery, "server_error", lambda f: f is error)
    monkeypatch.setattr(mouse, "_raw_click", lambda w, x, y: clicks.append((x, y, clock[0])))
    assert guard.clean(window) is after
    assert clicks[:2] == [(1476, 934, 30), (1476, 934, 32)]
    assert len(clicks) == (3 if effect == "same" else 2)
    if effect == "same":
        assert clicks[-1][:2] == (70, 120)
    assert guard.previous is None


def test_nested_monitor_and_input(monkeypatch):
    w = SimpleNamespace(info=SimpleNamespace(hwnd=11), _grab_raw=Mock(return_value="frame"))
    monkeypatch.setattr(recovery, "server_error", lambda _: False)
    monkeypatch.setattr(mouse, "_raw_click", Mock())
    with recovery.monitoring(print):
        recovery.capture(w)
        guard = recovery._active
        with recovery.monitoring(print):
            mouse.click(w, 40, 70)
            assert recovery._active is guard
            assert guard.previous.x == 40
        assert guard.thread.is_alive()
    assert not guard.thread.is_alive()
    assert recovery._active is None


def test_monitor_handles_popup_while_script_idle(monkeypatch):
    import threading

    done = threading.Event()
    frames = iter(["ok", "error", "ok", "ok"])
    w = SimpleNamespace(info=SimpleNamespace(hwnd=11), _grab_raw=lambda: next(frames, "ok"))
    monkeypatch.setattr(recovery, "server_error", lambda f: f == "error")
    monkeypatch.setattr(mouse, "_raw_click", lambda window, x, y: done.set() if (x, y) == (1476, 934) else None)
    with recovery.monitoring(print):
        assert recovery.capture(w) == "ok"
        assert done.wait(3)
        assert recovery.capture(w) == "ok"
        assert recovery._active.paused >= 1
