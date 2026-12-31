from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

cv2 = pytest.importorskip("cv2")

from schemacraft_assistant.capture.frame import Frame  # noqa: E402
from schemacraft_assistant.flow import runner as runner_mod  # noqa: E402
from schemacraft_assistant.flow.runner import (  # noqa: E402
    FlowRunner,
    FlowTimeout,
    StepRule,
    load_rules,
    text_matches,
)
from schemacraft_assistant.flow.screens import load_book  # noqa: E402
from schemacraft_assistant.tools.roi import Region, RoiSet  # noqa: E402
from schemacraft_assistant.tools.roi_tree import rect_points  # noqa: E402


class FakeWindow:
    def __init__(self, pixels: bytes) -> None:
        self._pixels = pixels
        self.clicks: list[tuple[int, int]] = []

    def grab(self) -> Frame:
        return Frame(width=1280, height=720, pixels=self._pixels, backend="fake")

    def click(self, x: int, y: int) -> None:  # pragma: no cover - not used
        self.clicks.append((x, y))


def _make_screen(root: Path) -> tuple[Path, bytes]:
    folder = root / "demo" / "1"
    folder.mkdir(parents=True)
    img = np.full((720, 1280, 3), 40, np.uint8)
    cv2.rectangle(img, (100, 100), (200, 160), (210, 210, 210), -1)
    cv2.circle(img, (900, 500), 50, (220, 220, 220), -1)
    rgb = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
    pixels = rgb.tobytes()
    png = folder / "1.png"
    cv2.imencode(".png", img)[1].tofile(str(png))
    roiset = RoiSet(
        image=str(png),
        width=1280,
        height=720,
        regions=[
            Region(name="sign_a", points=tuple(rect_points((100, 100, 100, 60)))),
            Region(name="sign_b", points=tuple(rect_points((850, 450, 100, 100)))),
            Region(name="sign_ocr_a", points=tuple(rect_points((400, 300, 300, 60)))),
            Region(name="sign_ocr_b", points=tuple(rect_points((400, 400, 300, 60)))),
        ],
    )
    roiset.save(folder / "1.png.roi.json")
    (root / "demo" / "rules.json").write_text(
        json.dumps(
            {
                "steps": {
                    "1": {
                        "min_matches": 2,
                        "texts": {"sign_ocr_a": "进入", "sign_ocr_b": "通行证"},
                        "click": "sign_a",
                    }
                }
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    return png, pixels


def test_text_matches_tolerates_spacing_and_punctuation() -> None:
    assert text_matches("图式构筑通行证", "图 式 构 筑 通 行 证")
    assert text_matches("进入", "进 入。")
    assert text_matches("E.G.O", "EGO")
    assert not text_matches("奖励", "成就")
    assert not text_matches("连接", "")


def test_load_rules(tmp_path: Path) -> None:
    assert load_rules(tmp_path) == {}
    (tmp_path / "rules.json").write_text(
        json.dumps({"steps": {"2": {"min_matches": 1, "texts": {"a": "x"}}}}), encoding="utf-8"
    )
    rules = load_rules(tmp_path)
    assert rules["2"].min_matches == 1
    assert rules["2"].texts == {"a": "x"}


def test_locate_uses_min_matches_without_ocr(tmp_path: Path) -> None:
    root = tmp_path / "flow"
    _png, pixels = _make_screen(root)
    book = load_book(root)
    spec = book.spec("demo/1")
    rule = StepRule(key="demo/1", min_matches=2)
    window = FakeWindow(pixels)
    runner = FlowRunner(book, window, ocr=False, attempts=2, interval=0.0)
    frame, ev = runner.locate(spec, rule)
    assert frame.ok
    assert ev.hits == 2  # 两个图标通过，OCR 关闭时文字项不计通过
    assert ev.passed(rule)


def test_locate_timeout(tmp_path: Path) -> None:
    root = tmp_path / "flow"
    _png, _pixels = _make_screen(root)
    book = load_book(root)
    spec = book.spec("demo/1")
    rule = StepRule(key="demo/1", min_matches=4)
    other = np.full((720, 1280, 3), 10, np.uint8)
    window = FakeWindow(cv2.cvtColor(other, cv2.COLOR_BGR2RGB).tobytes())
    runner = FlowRunner(book, window, ocr=False, attempts=2, interval=0.0)
    with pytest.raises(FlowTimeout):
        runner.locate(spec, rule)


def test_click_roi_scales_to_frame(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = tmp_path / "flow"
    _png, pixels = _make_screen(root)
    book = load_book(root)
    spec = book.spec("demo/1")
    window = FakeWindow(pixels)
    runner = FlowRunner(book, window, ocr=False)
    calls: list[tuple[object, int, int]] = []
    monkeypatch.setattr(runner_mod, "click", lambda win, x, y: calls.append((win, x, y)))
    frame = window.grab()
    x, y = runner.click_roi(spec, frame, "sign_a")
    assert calls == [(window, 150, 130)]
    assert (x, y) == (150, 130)


def test_click_unknown_roi_raises(tmp_path: Path) -> None:
    root = tmp_path / "flow"
    _png, pixels = _make_screen(root)
    book = load_book(root)
    spec = book.spec("demo/1")
    runner = FlowRunner(book, FakeWindow(pixels), ocr=False)
    from schemacraft_assistant.flow.screens import FlowError

    with pytest.raises(FlowError):
        runner.click_roi(spec, FakeWindow(pixels).grab(), "nope")


def test_park_only_script_cursor(monkeypatch: pytest.MonkeyPatch) -> None:
    from unittest.mock import Mock

    from schemacraft_assistant.capture import input as mouse

    window = Mock()
    window.info.client_size = (2560, 1440)
    window.info.hwnd = 17
    api = Mock()
    api.WindowFromPoint.return_value = 17
    monkeypatch.setattr(mouse, "_user32", lambda: api)
    monkeypatch.setattr(mouse, "_post", Mock())
    monkeypatch.setattr(mouse, "to_screen", lambda w, x, y: (x, y))
    monkeypatch.setattr(mouse, "_cursor", lambda: (100, 200))
    mouse._park(window, (500, 400), (100, 200))
    api.SetCursorPos.assert_called_once_with(2304, 144)
    api.SetCursorPos.reset_mock()
    mouse._park(window, (-10, 300), (100, 200))
    api.SetCursorPos.assert_called_once_with(-10, 300)
    api.SetCursorPos.reset_mock()
    mouse._park(window, (500, 400), (101, 200))
    api.SetCursorPos.assert_not_called()
