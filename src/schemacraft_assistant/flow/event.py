"""普通、特殊事件只选明确标为拒绝或头目无变化的末项。"""
from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import cv2
import numpy as np

from . import japanese, mapread
from . import rewardpick as rp
from .labels import ui_matches

ROWS = (135, 417, 699, 981)


@dataclass(frozen=True)
class Event:
    action: str = "stop"
    title: str = ""
    label: str = ""
    row: int = 0
    point: tuple[int, int] | None = None
    drag_to: tuple[int, int] | None = None
    confirm_point: tuple[int, int] | None = None


def read(frame: Any) -> Event:
    if frame is None or not frame.size:
        return Event()
    h, w = frame.shape[:2]
    if abs(w / h - 16 / 9) > 0.02 or mapread.visible_panel(frame):
        return Event()
    img = cv2.resize(frame, (2560, 1440)) if w != 2560 or h != 1440 else frame

    def point(x: int, y: int) -> tuple[int, int]:
        return round(x * w / 2560), round(y * h / 1440)

    def text(crop: Any) -> str:
        return rp._compact(rp._ocr_any(cv2.resize(crop, None, fx=2, fy=2)))

    # 末项可能在第三行或第四行。五选一时上拖后仍以可见的最后一行为准。
    rows = [y for y in ROWS if np.count_nonzero(img[y-29:y+29, 1640:1850].min(2) > 72) > 250]
    if len(rows) < 3 or rows != list(ROWS[:len(rows)]):
        return Event()
    title = rp._compact(rp._ocr_any(img[75:184, 90:650])).strip("／/ ")
    if not title:
        return Event()
    y = rows[-1]
    highlighted = []
    for line in rows:
        bar = img[line-30:line+30, 1510:2100].astype(np.int16)
        if np.count_nonzero(bar[:, :, 0] - bar[:, :, 2] > 55) > 5000:
            highlighted.append(line)
    # 选中后整行左移，拒绝说明和特殊事件结果也跟着移动。
    selected = highlighted == [y]
    if highlighted and not selected:
        return Event(title=title)
    x = 1625 if selected else 1720
    label = text(img[y+37:y+80, x:x+(204 if japanese.enabled() else 100)])
    if not ui_matches("拒绝", label):
        result = text(img[y+87:y+142, x-54:x+196])
        label = "头目无变化" if "无" in result and ui_matches("头目无变化", result) else ""

    # 有向下双箭头时尚未到底。未解锁、普通收益或代价文字均不能作为退出依据。
    down = bool(np.count_nonzero(img[1192:1224, 2066:2107].min(2) > 115) > 120)
    if not label and not down and not highlighted:
        # 双箭头闪烁时，以前几行的事件收益说明确认拖动区域。
        down = sum(ui_matches("获得", rp._compact(rp._ocr_any(img[line+32:line+153, 1660:1900])))
                   for line in rows[:-1]) >= 2
    if down and not highlighted:
        # 进入节点时骰子底色会短暂变黑，地图亮斑也可能落在下箭头框内。
        # 事件背景可能透出次数，只有骰面和次数同时清楚时才排除拖动。
        hud = mapread.read_map_state(frame)
        if hud.dice is not None and hud.throws is not None and hud.dice_score >= 0.78:
            return Event()
        return Event("drag", title, point=point(2030, 1060), drag_to=point(2030, 695))
    if not label or down:
        return Event(title=title)
    if not selected:
        return Event("select", title, label, len(rows), point(1780, y), confirm_point=point(2310, y+127))
    confirm = text(img[y+37:y+80, 2260:2360])
    diamond = img[y+89:y+159, 2270:2350]
    if not ui_matches("确认", confirm) or np.count_nonzero(diamond.min(2) > 85) < 180:
        return Event(title=title)
    return Event("confirm", title, label, len(rows), point(2310, y+127))


def _same_title(first: str, second: str) -> bool:
    # 标题右侧装饰有时被识别成一个 0。只容忍中文标题末尾的这一处差异。
    if not first or not second:
        return False
    if first == second:
        return True
    short, long = sorted((first, second), key=len)
    return len(short) >= 3 and "\u4e00" <= short[-1] <= "\u9fff" and long == short + "0"


def run(
    state: Event, grab: Callable[[], Any], click: Callable[[int, int], None],
    drag: Callable[[int, int, int, int], None], log: Callable[[str], None],
) -> bool:
    """拖动后重新识别。选中后直接点击同行确认，已选中的页面只点确认。"""
    for _ in range(2):
        if state.action != "drag" or not state.point or not state.drag_to:
            break
        log("向上拖动事件选项栏")
        drag(*state.point, *state.drag_to)
        time.sleep(0.7)
        after = read(grab())
        if not _same_title(state.title, after.title) or after.action not in ("select", "drag"):
            return False
        state = after
    if state.action == "select" and state.point and state.confirm_point:
        log(f"选择第 {state.row} 行 {state.label}")
        click(*state.point)
        time.sleep(0.8)
        confirm = state.confirm_point
    elif state.action == "confirm" and state.point:
        confirm = state.point
    else:
        return False
    log(f"点击第 {state.row} 行 {state.label} 旁的确认 {confirm}")
    click(*confirm)
    return True
