"""首领战后的「图式通关奖励」界面读取与选择。

- 页面判定：OCR sign_ocr_1 含「图式通关奖励」且 sign_ocr_2 含「确认」。
- 两个奖励选项：card_1（左）/ card_2（右）。选择规则：第 1、4 图式选第二项，
  第 2、3 图式选第一项。
- 点选后右下角「确认」按钮变蓝，再点确认进入下一页面。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np

from . import rewardpick as rp
from .labels import ui_matches

# 2560x1440 基准坐标
TITLE_BOX = (60, 60, 560, 130)
CONFIRM_BOX = (2165, 1276, 255, 85)
CARD_BOXES: dict[int, tuple[int, int, int, int]] = {
    1: (81, 383, 585, 748),
    2: (693, 383, 585, 748),
}
# 图式 → 选的卡（1=左，2=右）
PLANE_CARD: dict[int, int] = {1: 2, 2: 1, 3: 1, 4: 2}


@dataclass
class ClearanceScreen:
    page_ok: bool
    title: str
    confirm_text: str
    confirm_blue: bool
    blue_depth: float
    blue_frac: float


def _scale_rect(rect: tuple[int, int, int, int], scale: float) -> tuple[int, int, int, int]:
    return rp._scale_rect(rect, scale)


def read_confirm_blue(bgr: np.ndarray[Any, Any], scale: float) -> tuple[bool, float, float]:
    """右下角「确认」按钮是否蓝底：返回 (is_blue, mean_depth, frac)。"""

    return blue_state(rp._crop(bgr, _scale_rect(CONFIRM_BOX, scale)))


def blue_state(crop: Any) -> tuple[bool, float, float]:
    if crop.size == 0:
        return False, 0.0, 0.0
    b, g, r = (crop[:, :, i].astype(np.int32) for i in range(3))
    depth = b - np.maximum(g, r)
    mean = float(depth.mean())
    frac = float((depth > 30).mean())
    return (mean >= 30.0 or frac >= 0.2), mean, frac


def read_button(crop: Any, expected: str, reader: Any = None) -> str:
    text = rp._compact(rp._ocr_any(crop, expected=expected, reader=reader))
    if ui_matches(expected, text) or not crop.size:
        return text
    # 蓝底降低白字灰度对比度，红通道可保留白字并压暗背景。
    gray = np.repeat(crop[:, :, 2:3], 3, axis=2)
    return rp._compact(rp._ocr_any(gray, expected=expected, reader=reader)) or text


def read_clearance_screen(bgr: np.ndarray[Any, Any], reader: Any = None) -> ClearanceScreen:
    if bgr is None or bgr.size == 0:
        return ClearanceScreen(False, "", "", False, 0.0, 0.0)
    scale = bgr.shape[1] / 2560.0
    title_crop = rp._crop(bgr, _scale_rect(TITLE_BOX, scale))
    title = rp._compact(rp._ocr_any(title_crop, expected="图式通关奖励", reader=reader))
    confirm_crop = rp._crop(bgr, _scale_rect(CONFIRM_BOX, scale))
    confirm = read_button(confirm_crop, "确认", reader)
    blue, depth, frac = read_confirm_blue(bgr, scale)
    return ClearanceScreen(
        page_ok=(ui_matches("图式通关奖励", title) and ui_matches("确认", confirm)),
        title=title,
        confirm_text=confirm,
        confirm_blue=blue,
        blue_depth=depth,
        blue_frac=frac,
    )


def choice_card_for_plane(plane: int) -> int | None:
    return PLANE_CARD.get(plane)


def card_center(card: int, scale: float = 1.0) -> tuple[int, int]:
    x, y, w, h = _scale_rect(CARD_BOXES[card], scale)
    return (x + w // 2, y + h // 2)


def confirm_center(scale: float = 1.0) -> tuple[int, int]:
    x, y, w, h = _scale_rect(CONFIRM_BOX, scale)
    return (x + w // 2, y + h // 2)


__all__ = [
    "CARD_BOXES",
    "CONFIRM_BOX",
    "PLANE_CARD",
    "TITLE_BOX",
    "ClearanceScreen",
    "card_center",
    "choice_card_for_plane",
    "confirm_center",
    "read_button",
    "read_clearance_screen",
    "read_confirm_blue",
]
