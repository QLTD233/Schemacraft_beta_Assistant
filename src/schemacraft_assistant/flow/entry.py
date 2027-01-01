"""首页以齿轮、通行证标题或入口按钮任一项确认。发现重新开始时停止。"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import numpy as np

from .labels import label_key, ui_matches
from .ocr import OcrUnavailable, read_region

# 入口页右下角按钮（2560x1440 坐标系；1.png 与 1_1.png 同一位置）
ENTER_BOX = (2098, 1175, 150, 85)
# 1_1（「继续」）的按钮文字比 1（「进入」）更靠左，宽框兜底
ENTER_WIDE = (2060, 1155, 240, 115)
# 「重新开始」在按钮上方；没有未完成构筑时不出现
RESTART_BOX = (2100, 1010, 150, 70)
RESTART_WIDE = (2060, 995, 240, 90)

ALLOWED = ("进入", "继续")
RESTART = "重新开始"
UNFINISHED_MESSAGE = "前一次图式构筑未完成，请结束后再开启脚本"


@dataclass
class EntryReading:
    """一次入口按钮的读取结果。"""

    text: str = ""
    restart: bool = False
    error: str = ""

    @property
    def allowed(self) -> bool:
        return self.text in ALLOWED

    def describe(self) -> str:
        if self.error:
            return f"读取失败：{self.error}"
        return f"按钮「{self.text}」{'，且出现「重新开始」' if self.restart else ''}"


def _scale_box(box: tuple[int, int, int, int], scale: float) -> tuple[int, int, int, int]:
    x, y, w, h = box
    return (int(x * scale), int(y * scale), int(w * scale), int(h * scale))


def _crop(rgb: np.ndarray[Any, Any], box: tuple[int, int, int, int], scale: float) -> np.ndarray[Any, Any]:
    x, y, w, h = _scale_box(box, scale)
    return rgb[y : y + h, x : x + w]


def _compact(text: str) -> str:
    """只保留汉字和字母数字：OCR 常带「．」「·」等噪声。"""

    return "".join(ch for ch in text if ("\u4e00" <= ch <= "\u9fff") or ch.isalnum())


def read_entry_button(
    rgb: np.ndarray[Any, Any],
    *,
    width: int | None = None,
    read: Callable[[np.ndarray[Any, Any]], str] | None = None,
) -> EntryReading:
    """读入口页按钮文字 + 是否出现「重新开始」（单帧）。"""

    frame_width = width or rgb.shape[1]
    scale = frame_width / 2560.0
    reader = read or (lambda crop: read_region(crop))

    def first(boxes: tuple[tuple[int, int, int, int], ...], accept: Callable[[str], bool]) -> str:
        seen = ""
        for box in boxes:
            try:
                text = label_key(reader(_crop(rgb, box, scale)))
            except OcrUnavailable:
                continue
            if text not in ALLOWED and len(text) <= 4 and not any(c in text for c in "不未无"):
                text = next((word for word in ALLOWED if ui_matches(word, text)), text)
            if accept(text):
                return text
            if len(text) > len(seen):
                seen = text
        return seen

    try:
        text = first((ENTER_BOX, ENTER_WIDE), lambda value: value in ALLOWED)
        restart_text = first((RESTART_BOX, RESTART_WIDE), lambda value: ui_matches(RESTART, value))
    except OcrUnavailable as exc:
        return EntryReading(error=str(exc))
    restart = ui_matches(RESTART, restart_text)
    if restart and text in {"继", "续"}:
        text = "继续"
    return EntryReading(text=text, restart=restart)


def wait_entry_button(
    grab: Callable[[], tuple[np.ndarray[Any, Any], int]],
    *,
    attempts: int = 120,
    interval: float = 0.5,
    log: Callable[[str], None] | None = None,
    sleep: Callable[[float], None] | None = None,
    read: Callable[[np.ndarray[Any, Any]], str] | None = None,
) -> EntryReading:
    """反复读按钮文字，直到「进入/继续」或出现「重新开始」；次数用尽返回最后一次。"""

    import time

    from ..capture.recovery import active_time
    from ..waiting import PAGE_TIMEOUT

    deadline = active_time() + PAGE_TIMEOUT
    emit = log or (lambda _message: None)
    delay = sleep or time.sleep
    reading = EntryReading(error="未开始")
    for attempt in range(1, attempts + 1):
        rgb, width = grab()
        reading = read_entry_button(rgb, width=width, read=read)
        if reading.error:
            emit(f"第 {attempt}/{attempts} 次读取入口按钮失败：{reading.error}")
        elif reading.restart:
            return reading
        elif reading.allowed:
            emit(f"第 {attempt}/{attempts} 次读到 {reading.describe()}")
            return reading
        else:
            emit(f"第 {attempt}/{attempts} 次未读到「进入/继续」（读到「{reading.text}」）")
        if active_time() >= deadline:
            break
        if attempt < attempts:
            delay(interval)
    return reading
