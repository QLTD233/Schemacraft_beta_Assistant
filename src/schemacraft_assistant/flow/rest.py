"""休整格第 1–5 层。先检查弹窗，避免识别到其背后的休息页。"""
from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any

import cv2
import numpy as np

from ..capture.recovery import active_time
from ..run.state import RunState
from ..waiting import polls, wait_frame
from . import clearance, growth, pack
from . import rewardpick as rp
from .labels import ui_matches

Box = tuple[int, int, int, int]
TITLE = (82, 230, 181, 98)
SELECT = (2100, 1167, 276, 74)
CARD1 = (586, 326, 424, 541)
CARD3 = (1920, 326, 424, 541)
CARD2 = (1252, 326, 424, 541)
WARNING = (1088, 479, 378, 68)
CONFIRM = (1321, 886, 308, 62)


EGO = (352, 902, 96, 95)
PERSONAL = (350, 1007, 96, 95)
EXCHANGE = (115, 745, 309, 72)
USE = (504, 1012, 253, 56)
SHARDS_BACK = (80, 168, 164, 76)
ALL_BLOCKED = 2
EXCHANGE_TITLE = (977, 395, 414, 87)
MAXIMUM = (1608, 700, 58, 70)
EXCHANGE_OK = (1304, 907, 335, 71)


def crop(frame: Any, box: Box) -> Any:
    return rp._crop(frame, rp._scale_rect(box, frame.shape[1] / 2560))


def center(frame: Any, box: Box) -> tuple[int, int]:
    x, y, w, h = rp._scale_rect(box, frame.shape[1] / 2560)
    return x + w // 2, y + h // 2


def _layout_shift(frame: Any) -> int | None:
    # 新版标题向上、左下残片区向下移动，中间卡面与选择键不变。
    x, y, w, h = TITLE
    for shift in (0, 144):
        if ui_matches("休息", rp._compact(rp._ocr_any(crop(frame, (x, y - shift, w, h))))):
            return shift
    return None


def _balance_box(frame: Any, box: Box) -> Box:
    x, y, w, h = box
    return x, y + (_layout_shift(frame) or 0), w, h


def page(frame: Any, *, fifth: bool = False) -> str:
    if fifth:
        if ui_matches("替换人格泛用残片", rp._compact(rp._ocr_any(crop(frame, EXCHANGE_TITLE)))):
            return "rest_exchange"
        if growth.on_page(frame, growth.SHARDS):
            return "rest_shards"
    if ui_matches("有未领取的奖励", rp._compact(rp._ocr_any(crop(frame, WARNING)))):
        button = crop(frame, CONFIRM)
        if ui_matches("确认", clearance.read_button(button, "确认")):
            return "rest_warning"
        return ""
    if growth.on_page(frame, growth.REST):
        return "rest_growth"
    if _layout_shift(frame) is None:
        return ""
    button = crop(frame, SELECT)
    if not ui_matches("选择", clearance.read_button(button, "选择")):
        return ""
    if overflow(frame) and clearance.blue_state(crop(frame, CARD3))[2] >= 0.12:
        return "rest_extra"
    if clearance.blue_state(crop(frame, CARD2))[2] >= 0.12:
        return "rest_selected"
    if any(clearance.blue_state(crop(frame, box))[2] >= 0.12 for box in (CARD1, CARD3)):
        return "rest_other"
    return "rest_start"


def overflow(frame: Any) -> bool:
    def bright(x: int) -> int:
        area = crop(frame, (x, 365, 350, 316))
        return int(np.count_nonzero(area.min(2) > 135))
    return bright(1290) < 500 and min(bright(650), bright(1960)) > 3000


def take_extra(frame: Any, stage: str, grab: Callable[[], Any], click: Callable[[int, int], None]) -> bool:
    from .mapread import visible_panel

    if stage == "rest_start":
        click(*center(frame, CARD3))
        frame = wait_frame(grab, lambda img: page(img) in ("rest_extra", "rest_start") and overflow(img))
        if frame is None:
            return False
    click(*center(frame, SELECT))
    warned = False
    for _ in polls(0.4):
        frame = grab()
        if visible_panel(frame):
            return True
        if not warned and page(frame) == "rest_warning":
            click(*center(frame, CONFIRM))
            warned = True
    return False


def advance(frame: Any, stage: str, grab: Callable[[], Any], click: Callable[[int, int], None]) -> Any:
    """原阶段持续未变时补点，允许无弹窗直接进入成长。"""
    actions = {
        "rest_start": (CARD2, ("rest_selected",)),
        "rest_selected": (SELECT, ("rest_warning", "rest_growth")),
        "rest_warning": (CONFIRM, ("rest_growth",)),
    }
    while stage in actions:
        box, expected = actions[stage]
        source = stage
        click(*center(frame, box))
        retry_at = active_time() + 5
        for _ in polls(0.4):
            frame = grab()
            stage = page(frame)
            if stage in expected:
                break
            if stage == source == "rest_start" and not overflow(frame):
                # 选卡后即使高亮被悬停遮住，也先尝试提交。
                stage = "rest_selected"
                break
            if source == "rest_selected" and stage == "rest_start" and not overflow(frame):
                if active_time() >= retry_at:
                    click(*center(frame, CARD2))
                    retry_at = active_time() + 5
                    time.sleep(0.4)
                    frame = grab()
                    if page(frame) in ("rest_start", "rest_selected"):
                        click(*center(frame, SELECT))
                continue
            if stage != source:
                retry_at = active_time() + 5
            elif active_time() >= retry_at:
                if source == "rest_start":
                    return None
                click(*center(frame, box))
                retry_at = active_time() + 5
        else:
            return None
    return frame if stage == "rest_growth" else None


def balance(frame: Any, box: Box) -> int | None:
    """绿色 E.G.O 或黄色人格数字。忽略灰色菱形，拒绝弹窗遮暗、截断或低置信读数。"""
    img = crop(frame, _balance_box(frame, box))
    if not img.size:
        return None
    b, g, r = cv2.split(cv2.resize(img, box[2:]).astype(np.int16))
    if g.max() < 96:
        return None
    # 先使用原色差，低饱和画面才放宽。两次都要求完整字形和模板置信度。
    for delta in (55, 32):
        mask = (g - b > delta) & ((g - r > delta) if box == EGO else (r - b > delta + 10))
        result = _read_balance(mask, box)
        if result is not None:
            return result
    return None


def _read_balance(mask: Any, box: Box) -> int | None:
    n, labels, stats, _ = cv2.connectedComponentsWithStats(mask.astype(np.uint8))
    digits = []
    for i in sorted(range(1, n), key=lambda k: stats[k, 0]):
        x, y, w, h, area = stats[i]
        if area < 25:
            continue
        if x <= 0 or x + w >= box[2] or not (43 <= h <= 65 and 10 <= w <= 33):
            return None
        part = labels[y:y+h, x:x+w] == i
        glyph = cv2.resize(part.astype(np.uint8), (32, 48), interpolation=cv2.INTER_NEAREST)
        digit, score = pack.match_counter_digit(glyph > 0)
        if digit is None or score < 0.76:
            return None
        digits.append(str(digit))
    return int("".join(digits)) if digits else None


def affordable_upgrades(state: RunState, balance: int | None) -> dict[str, int]:
    """只计算本层已编入人格的下一阶。续跑已在选人页时由红叹号核对余额。"""
    costs: dict[str, int] = {}
    if state.plane != 5:
        return costs
    for member in state.enlisted:
        slot = member.identity
        if not slot.identity_id or slot.identity_id == "unknown" or slot.sync is None or slot.sync >= slot.sync_cap:
            continue
        cost = (slot.needed - slot.shards) * 2
        if cost > 0 and (balance is None or cost <= balance):
            costs[member.sinner] = cost
    return costs


def prepare_fifth(
    frame: Any, stage: str, grab: Callable[[], Any], click: Callable[[int, int], None],
    spend: Callable[[Any, int | None], int], log: Callable[[str], None],
) -> Any:
    """兑换一次，逐次用片。仅在实测余额下降后继续，返回可选择 card_2 的画面。"""
    def wait_for(expected: str, previous: int | None = None, remainder: int | None = None) -> Any:
        for _ in polls(0.4):
            img = grab()
            if page(img, fifth=True) != expected:
                continue
            if expected == "rest_start":
                amount = balance(img, PERSONAL)
                if amount is None or (previous is not None and amount >= previous):
                    continue
                if remainder is not None and balance(img, EGO) != remainder:
                    continue
            return img
        return None

    ego = None
    if stage == "rest_start":
        ego = balance(frame, EGO)
        if ego is None:
            log("无法读取 E.G.O 泛用残片")
            return None
        log(f"E.G.O 泛用残片 {ego}")
        if ego >= 3:
            click(*center(frame, _balance_box(frame, EXCHANGE)))
            frame = wait_for("rest_exchange")
            if frame is None:
                return None
            stage = "rest_exchange"
    if stage == "rest_exchange":
        click(*center(frame, MAXIMUM))
        time.sleep(0.5)
        frame = grab()
        button = crop(frame, EXCHANGE_OK)
        if page(frame, fifth=True) != "rest_exchange" or not ui_matches("确认", clearance.read_button(button, "确认")):
            return None
        click(*center(frame, EXCHANGE_OK))
        frame = wait_for("rest_start", remainder=ego % 3 if ego is not None else None)
        if frame is None:
            return None
        stage = "rest_start"

    while stage in ("rest_start", "rest_shards"):
        amount = None
        if stage == "rest_start":
            amount = balance(frame, PERSONAL)
            if amount is None:
                log("无法读取人格泛用残片")
                return None
            log(f"人格泛用残片 {amount}")
            # 每次返回休整都重新加载已确认的升级结果。
            from ..run.updates import current

            state = current()
            if state is None or state.plane != 5:
                log("无法核对第五层本局记录，停止用片")
                return None
            costs = affordable_upgrades(state, amount)
            if not costs:
                log("当前余额不足以升级任何已知可升级人格，结束用片")
                return frame
            log(f"按个人残片缺口计算可升级的罪人及花费 {costs}")
            click(*center(frame, _balance_box(frame, USE)))
            frame = wait_for("rest_shards")
            if frame is None:
                return None
        result = spend(frame, amount)
        if result == ALL_BLOCKED:
            log("余额内无可选卡面，返回休整并结束泛用残片使用")
            x, y, w, h = SHARDS_BACK
            shift = growth.title_shift(frame, growth.SHARDS) or 0
            click(*center(frame, (x, y - shift, w, h)))
            return wait_frame(grab, lambda img: page(img, fifth=True) == "rest_start")
        if result != 0:
            return None
        from ..run import journal

        frame = wait_for("rest_start", previous=amount)
        if journal.pending().exists() and journal.record()["source"] == "rest_shards":
            if frame is not None:
                journal.finish(True, log)
            else:
                journal.verify(grab, log)
        if frame is None:
            log("未确认返回休息页且余额下降，停止重复用片")
            return None
        stage = "rest_start"
    return None
