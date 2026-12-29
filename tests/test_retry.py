"""失败重试回编队；第二次重试后走最终结算。"""
from pathlib import Path
from unittest.mock import Mock

import cv2
import numpy as np
import pytest

from schemacraft_assistant.capture.frame import Frame
from schemacraft_assistant.cli import main
from schemacraft_assistant.flow import report

SHOTS = Path(".agent_work/tools/shots/流程")


def load(name):
    path = SHOTS / (name + ".png")
    if not path.is_file():
        pytest.skip(f"缺少截图 {path}")
    return cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_COLOR)


def failure():
    return load("战斗流程/特殊-战斗失败/1")


def mock_flow(monkeypatch, images):
    def frame(img):
        return Frame(width=img.shape[1], height=img.shape[0], pixels=cv2.cvtColor(img, cv2.COLOR_BGR2RGB).tobytes())

    window, click = Mock(), Mock()
    window.grab.side_effect = [frame(img) for img in images]
    monkeypatch.setattr("schemacraft_assistant.capture.windows.Window.find", Mock(return_value=window))
    monkeypatch.setattr("schemacraft_assistant.capture.windows.enable_dpi_awareness", Mock())
    monkeypatch.setattr("schemacraft_assistant.capture.input.click", click)
    monkeypatch.setattr("time.sleep", Mock())
    return click


@pytest.mark.parametrize("width", [2560, 1920, 1280])
def test_outcomes(width):
    size = (width, width * 9 // 16)
    assert report.read_outcome(cv2.resize(failure(), size)) == report.Outcome("retry", 2)
    win = load("战斗流程/3战斗报告/1")
    assert report.read_outcome(cv2.resize(win, size)).action == "victory"


def test_retry_ocr_unclear(monkeypatch):
    assert report.parse_retry("重试 （ 剩余 １ 次 ）") == 1
    assert report.parse_retry("重试（剩余0次）") is None
    monkeypatch.setattr(report.rp, "_ocr_any", Mock(return_value=""))
    assert report.read_outcome(failure()).action == "unclear"


def test_three_failures(monkeypatch, tmp_path):
    loss = failure()
    team = load("战斗流程/2编队/1")
    end = loss.copy()
    x, y, w, h = report.RETRY_BOX
    end[y:y+h, x:x+w] = 0
    # 只有剩余 2 次的原图，替代第二次按钮文字，保留真实 OCR 判页。
    ocr = report.rp._ocr_any
    retries = iter(["重试（剩余2次）", "重试（剩余1次）"])

    def reader(region, **kwargs):
        if region.shape[:2] == (h, w):
            return next(retries)
        if region.shape[:2] == (112, 620):
            return "构筑失败"
        return ocr(region, **kwargs)

    monkeypatch.setattr(report.rp, "_ocr_any", reader)
    click = mock_flow(monkeypatch, [loss, team, loss, team, end, load("结算/s1"),
                                    load("结算/e1"), load("入口+初始/1/1")])
    assert main(["flow-report", "--state", str(tmp_path / "team.json")]) == 0
    assert [c.args[1:] for c in click.call_args_list] == [
        (1860, 1314), (2283, 1297), (1860, 1314), (2283, 1297),
        (2275, 1300), (2241, 1316), (1289, 1023),
    ]


def test_repeat_count_does_not_confirm(monkeypatch, tmp_path):
    click = mock_flow(monkeypatch, [failure(), load("战斗流程/2编队/1"), failure()])
    assert main(["flow-report", "--state", str(tmp_path / "team.json")]) == 1
    assert [c.args[1:] for c in click.call_args_list] == [(1860, 1314), (2283, 1297)]


def test_retry_then_victory(monkeypatch, tmp_path):
    frames = [failure(), load("战斗流程/2编队/1"), load("战斗流程/3战斗报告/1")]
    click = mock_flow(monkeypatch, [*frames, *[np.zeros_like(frames[0])] * 3])
    assert main(["flow-report", "--state", str(tmp_path / "team.json")]) == 0
    assert [c.args[1:] for c in click.call_args_list] == [(1860, 1314), (2283, 1297), (2275, 1300)]


def test_no_click(monkeypatch):
    click = mock_flow(monkeypatch, [failure()])
    assert main(["flow-report", "--no-click"]) == 0
    click.assert_not_called()


@pytest.mark.parametrize("team", ["3:2,2:5", "3:2"])
def test_rebuild_empty_team_after_retry(tmp_path, monkeypatch, team):
    from schemacraft_assistant.flow import digits, formation

    def team_frame(selected):
        form = load("战斗流程/2编队/1")
        form[60:174, 1310:1500] = 0
        for x, value in ((1340, selected), (1375, None), (1410, 2)):
            glyph = digits._load_slash() if value is None else formation._counter_templates().templates[value]
            height = 80 if value is None else 71
            form[79:79+height, x:x+30, 0] = cv2.resize(glyph, (30, height))
        return form

    win = load("战斗流程/3战斗报告/1")
    # 逐位验证人数，选满后还会复核一次总人数。
    frames = [failure(), team_frame(0), team_frame(1), team_frame(2), team_frame(2), win, *[np.zeros_like(win)] * 3]
    click = mock_flow(monkeypatch, frames)
    result = main(["flow-report", "--team", team, "--state", str(tmp_path / "team.json")])
    actual = [c.args[1:] for c in click.call_args_list]
    if team == "3:2":
        assert result == 1
        assert actual == [(1860, 1314)]
    else:
        assert result == 0
        assert actual == [(1860, 1314), (865, 486), (1135, 486), (2283, 1297), (2275, 1300)]
