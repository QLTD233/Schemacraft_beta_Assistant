"""结算识别、战斗报告衔接和返回首页。"""
import json
from pathlib import Path
from unittest.mock import Mock

import cv2
import numpy as np
import pytest

from schemacraft_assistant.capture.frame import Frame
from schemacraft_assistant.cli import main
from schemacraft_assistant.flow import settlement as st

SHOTS = Path(".agent_work/tools/shots/流程")


def image(name):
    path = SHOTS / (name + ".png")
    if not path.exists():
        pytest.skip(f"缺少本地截图 {path}")
    return cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_COLOR)


@pytest.mark.parametrize("width", [2560, 1920, 1280])
@pytest.mark.parametrize("name,page,status,success", [
    ("s1", "result", "放弃构筑", False),
    ("s3", "result", "构筑失败", False),
    ("s2", "result", "构筑成功", True),
    ("e1", "experience", "", None),
])
def test_settlement_images(width, name, page, status, success):
    img = image("结算/" + name)
    frame = img if width == 2560 else cv2.resize(img, (width, width * 9 // 16))
    result = st.read(frame)
    assert (result.page, result.status, result.success) == (page, status, success)
    assert result.point


@pytest.mark.parametrize("text,expected", [("构筑失败", False), ("构筑", None), ("构筑未成功", None)])
def test_status_must_be_complete(monkeypatch, text, expected):
    monkeypatch.setattr(st.rp, "_ocr_any", Mock(side_effect=["", "最终战斗结果", text, text]))
    monkeypatch.setattr(st.clearance, "read_button", Mock(return_value="确认"))
    result = st.read(np.zeros((1440, 2560, 3), np.uint8))
    assert result.success is expected
    assert bool(result.point) == (expected is not None)


def mock_window(monkeypatch, frames):
    def shot(a):
        h, w = a.shape[:2]
        return Frame(width=w, height=h, pixels=cv2.cvtColor(a, cv2.COLOR_BGR2RGB).tobytes())

    window, click = Mock(), Mock()
    window.grab.side_effect = [shot(a) for a in frames]
    monkeypatch.setattr("schemacraft_assistant.capture.windows.Window.find", Mock(return_value=window))
    monkeypatch.setattr("schemacraft_assistant.capture.windows.enable_dpi_awareness", Mock())
    monkeypatch.setattr("schemacraft_assistant.capture.input.click", click)
    monkeypatch.setattr("time.sleep", Mock())
    return click


def test_failed_run_still_exits(monkeypatch, tmp_path):
    abandoned = image("结算/s1")
    xp = image("结算/e1")
    home = image("入口+初始/1/1")
    click = mock_window(monkeypatch, [abandoned, abandoned, xp, xp, home])
    report = tmp_path / "result.json"
    assert main(["flow-settlement", "--apply", "--json", str(report)]) == 0
    result = json.loads(report.read_text("utf8"))
    assert result["success"] is False and result["returned_home"] is True
    assert [c.args[1:] for c in click.call_args_list] == [(2241, 1316), (1289, 1023)]


def test_report_to_home(monkeypatch):
    frames = [image(n) for n in ("战斗流程/3战斗报告/1", "结算/s2", "结算/e1", "入口+初始/1/1")]
    click = mock_window(monkeypatch, frames)
    assert main(["flow-report", "--timeout", "3"]) == 0
    assert click.call_count == 3
    assert [c.args[1:] for c in click.call_args_list[1:]] == [(2241, 1316), (1289, 1023)]


def test_no_repeat_when_page_unconfirmed(monkeypatch):
    monkeypatch.setattr(st, "read", lambda _: st.Reading())
    click = Mock()
    monkeypatch.setattr("time.sleep", Mock())
    monkeypatch.setattr(st, "at_home", Mock(return_value=False))
    state = st.Reading("experience", point=(1289, 1023))
    assert not st.run(state, Mock(), click, Mock())
    click.assert_called_once_with(1289, 1023)


def test_retry_each_confirm_until_home(monkeypatch):
    result = st.Reading("result", "构筑成功", True, (2241, 1316))
    xp = st.Reading("experience", point=(1289, 1023))
    frames = iter([(4, result), (5, result), (6, xp), (10, xp), (11, xp), (12, st.Reading())])
    now = 0

    def grab():
        nonlocal now
        now, frame = next(frames)
        return frame

    monkeypatch.setattr(st, "polls", lambda _: range(12))
    monkeypatch.setattr(st, "active_time", lambda: now)
    monkeypatch.setattr(st, "read", lambda frame: frame)
    monkeypatch.setattr(st, "at_home", lambda frame: frame.page == "unknown")
    clicks = []
    assert st.run(result, grab, lambda *point: clicks.append((now, point)), print)
    assert clicks == [(0, result.point), (5, result.point), (6, xp.point), (11, xp.point)]


def test_no_settlement_retry_on_connecting_or_changed_page(monkeypatch):
    from schemacraft_assistant.flow import session

    result = st.Reading("result", "构筑成功", True, (2241, 1316))
    monkeypatch.setattr(st, "polls", lambda _: range(4))
    monkeypatch.setattr(st, "active_time", iter([0, 6, 12, 60]).__next__)
    monkeypatch.setattr(session, "connecting", lambda f: f == "busy")
    monkeypatch.setattr(st, "read", lambda frame: frame)
    frames = iter(["busy", st.Reading("experience"), st.Reading("result"), result])
    click = Mock()
    assert not st.run(result, frames.__next__, click, print)
    click.assert_called_once_with(*result.point)
