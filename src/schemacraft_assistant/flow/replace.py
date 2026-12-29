"""识别人格和 E.G.O 替换确认弹窗；只有人格弹窗读取同步等级。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np

from . import japanese
from . import rewardpick as rp
from .labels import label_key, ui_matches

# 2560x1440 基准坐标
TITLE_BOX = (1050, 250, 620, 190)
# 两种弹窗的「替换」按钮文字位置（窄框互不干扰，避免串读到另一套按钮）
BUTTON_BOXES: tuple[tuple[int, int, int, int], ...] = (
    (1368, 1069, 169, 55),
    (1370, 1024, 199, 57),
)
CANCEL_BOXES: tuple[tuple[int, int, int, int], ...] = (
    (1010, 1060, 180, 70),
    (1010, 1024, 200, 70),
)
# 替换人格弹窗中左右两张卡的“同步”等级条（2560 基准）
OLD_LEVEL_BOX = (1070, 850, 60, 55)
NEW_LEVEL_BOX = (1535, 850, 55, 55)


@dataclass
class ReplaceDialog:
    title: str
    button_text: str
    center: tuple[int, int]
    button_rect: tuple[int, int, int, int]
    cancel_center: tuple[int, int] | None = None
    old_level: int | None = None
    new_level: int | None = None
    kind: str = "unknown"
    sinner: str = ""
    target: str = ""
    signature: tuple[int, ...] = ()

    def describe(self) -> str:
        level = ""
        if self.old_level is not None or self.new_level is not None:
            level = f" | 等级 {self.old_level}→{self.new_level}"
        return f"替换确认弹窗: {self.title} | 按钮={self.button_text} | 点 {self.center}{level}"


def _scale_rect(rect: tuple[int, int, int, int], scale: float) -> tuple[int, int, int, int]:
    return rp._scale_rect(rect, scale)


def read_replace_levels(
    bgr: np.ndarray[Any, Any],
) -> tuple[int | None, int | None]:
    """读取替换人格弹窗中左（旧）右（新）两张卡的同步等级（1-4）。"""

    if bgr is None or bgr.size == 0:
        return None, None
    scale = bgr.shape[1] / 2560.0
    old_level, _ = rp.read_sync_level(rp._crop(bgr, _scale_rect(OLD_LEVEL_BOX, scale)))
    new_level, _ = rp.read_sync_level(rp._crop(bgr, _scale_rect(NEW_LEVEL_BOX, scale)))
    return old_level, new_level


def read_replace_dialog(
    bgr: np.ndarray[Any, Any],
    reader: Any = None,
) -> ReplaceDialog | None:
    """OCR 标题区与按钮区，识别「替换」确认弹窗并返回「替换」按钮中心。"""

    if bgr is None or bgr.size == 0:
        return None
    scale = bgr.shape[1] / 2560.0
    title_raw = rp._ocr_any(rp._crop(bgr, _scale_rect(TITLE_BOX, scale)), expected="替换", reader=reader)
    if japanese.enabled() and reader is None:
        for region in ((1190, 300, 174, 67), (1160, 310, 230, 76)):
            label = japanese.read(rp._crop(bgr, region))
            if "替换人格" in label or "替换E.G.O" in label:
                title_raw = label
                break
    title = rp._compact(title_raw)
    if not ui_matches("替换", title):
        return None
    best: tuple[int, str, tuple[int, int, int, int]] | None = None
    for box in BUTTON_BOXES:
        rect = _scale_rect(box, scale)
        text = rp._compact(rp._ocr_any(rp._crop(bgr, rect), expected="替换", reader=reader))
        if not ui_matches("替换", text):
            continue
        # 优先完整读出「替换」的按钮框（另一个框常把按钮上半截一起读成杂字）
        score = 2 if text == "替换" else 1
        if best is None or score > best[0]:
            best = (score, text, rect)
    if best is None:
        return None
    _score, text, rect = best
    x, y, w, h = rect
    cancel_center: tuple[int, int] | None = None
    for box in CANCEL_BOXES:
        crect = _scale_rect(box, scale)
        ctext = rp._compact(rp._ocr_any(rp._crop(bgr, crect), expected="取消", reader=reader))
        if ui_matches("取消", ctext):
            cx, cy, cw, ch = crect
            cancel_center = (cx + cw // 2, cy + ch // 2)
            if ctext == "取消":
                break
    # 标题可能只读到「替换」或「替换E·G·0」，用按钮位置确定类型。
    kind = "unknown"
    ego_title = "EG" in "".join(c for c in label_key(title) if c.isalpha())
    if not ego_title and rect == _scale_rect(BUTTON_BOXES[0], scale):
        kind = "identity"
    elif not ui_matches("人格", title) and rect == _scale_rect(BUTTON_BOXES[1], scale):
        kind = "ego"
    old_level, new_level = read_replace_levels(bgr) if kind == "identity" else (None, None)
    # 只比较新卡区域是否变化，避免同一弹窗重复计数。
    import cv2
    card = rp._crop(bgr, _scale_rect((1375, 550, 240, 230), scale))
    signature = cv2.resize(card, (12, 12), interpolation=cv2.INTER_AREA)
    return ReplaceDialog(
        signature=tuple(map(int, signature.flatten().tolist())),
        title=title,
        kind=kind,
        button_text=text,
        center=(x + w // 2, y + h // 2),
        button_rect=rect,
        cancel_center=cancel_center,
        old_level=old_level,
        new_level=new_level,
    )


__all__ = [
    "BUTTON_BOXES",
    "CANCEL_BOXES",
    "NEW_LEVEL_BOX",
    "OLD_LEVEL_BOX",
    "TITLE_BOX",
    "ReplaceDialog",
    "read_replace_dialog",
    "read_replace_levels",
]
