"""入口页按钮读取：正常、宽框兜底、未完成提示、重试。"""

from __future__ import annotations

from typing import Any

import numpy as np

from schemacraft_assistant.flow.entry import (
    read_entry_button,
    wait_entry_button,
)


def _frame() -> np.ndarray[Any, Any]:
    return np.zeros((1440, 2560, 3), dtype=np.uint8)


def _sequence(texts: list[str]) -> Any:
    """按调用顺序返回假 OCR 文本（用尽后返回空串）。"""

    calls = {"n": 0}

    def read(_crop: np.ndarray[Any, Any]) -> str:
        index = calls["n"]
        calls["n"] += 1
        return texts[index] if index < len(texts) else ""

    return read


def test_enter_is_allowed() -> None:
    reading = read_entry_button(_frame(), read=_sequence(["进入"]))
    assert reading.allowed
    assert not reading.restart
    assert reading.text == "进入"


def test_continue_with_restart_blocks() -> None:
    reading = read_entry_button(_frame(), read=_sequence(["继续", "重新开始"]))
    assert reading.allowed
    assert reading.restart


def test_wide_box_fallback() -> None:
    reading = read_entry_button(_frame(), read=_sequence(["续", "继续", ""]))
    assert reading.text == "继续"


def test_wait_stops_on_restart() -> None:
    calls = {"n": 0}

    def grab() -> tuple[np.ndarray[Any, Any], int]:
        calls["n"] += 1
        return _frame(), 2560

    reading = wait_entry_button(
        grab, attempts=3, interval=0.0, read=_sequence(["继续", "重新开始"])
    )
    assert reading.restart
    assert calls["n"] == 1
