"""图式结算。构筑结果与自动退出流程是否完成分别记录。"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import cv2

from ..app.diagnostics import settlement_frame
from ..capture.recovery import active_time
from ..waiting import PAGE_TIMEOUT, polls
from . import clearance, entry
from . import rewardpick as rp
from .labels import ui_matches

TITLE = (51, 58, 359, 80)
STATUS = (51, 142, 178, 56)  # 仅取四字状态，避开右侧的失败关卡说明
RESULT_OK = (2063, 1286, 356, 61)
XP_TITLE = (1137, 529, 288, 71)
XP_OK = (1180, 995, 218, 56)
RESULTS = {"放弃构筑": False, "构筑失败": False, "构筑成功": True}
Box = tuple[int, int, int, int]


@dataclass(frozen=True)
class Reading:
    page: str = "unknown"
    status: str = ""
    success: bool | None = None
    point: tuple[int, int] | None = None


def read(frame: Any) -> Reading:
    if frame is None or not frame.size:
        return Reading()
    scale = frame.shape[1] / 2560

    def crop(box: Box) -> Any:
        return rp._crop(frame, rp._scale_rect(box, scale))

    def confirm(box: Box) -> tuple[int, int] | None:
        if not ui_matches("确认", clearance.read_button(crop(box), "确认")):
            return None
        x, y, w, h = rp._scale_rect(box, scale)
        return x + w // 2, y + h // 2

    # 经验弹窗后方仍能看到上一页的标题与按钮。
    title = rp._compact(rp._ocr_any(crop(XP_TITLE)))
    if ui_matches("通行证等级提升", title) or (title.startswith("通") and title.endswith("等级提升")):
        return Reading("experience", point=confirm(XP_OK))
    if not ui_matches("最终战斗结果", rp._compact(rp._ocr_any(crop(TITLE)))):
        return Reading()
    point = confirm(RESULT_OK)
    if not point:
        return Reading()
    area = crop(STATUS)
    if not area.size:
        return Reading("result")
    # 蓝色字在灰度图上容易丢笔画。只接受完整的状态词。
    blue = cv2.cvtColor(area[:, :, 0], cv2.COLOR_GRAY2BGR)
    for region in (blue, area):
        text = rp._ocr_any(cv2.resize(region, (356, 112)))
        status = "".join(ch for ch in text if ch.isalnum())
        if status in RESULTS:
            return Reading("result", status, RESULTS[status], point)
    return Reading("result")


def describe(state: Reading) -> str:
    if state.success is not None:
        return f"最终战斗结果 {state.status}，本局{'成功' if state.success else '失败'}"
    if state.page == "experience":
        return "通行证等级提升，未从弹窗推断构筑结果"
    return "未核对结算状态或确认按钮，停止"


def at_home(frame: Any) -> bool:
    rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
    reading = entry.read_entry_button(rgb)
    return reading.text == "进入" and not reading.restart


def run(
    state: Reading, grab: Callable[[], Any], click: Callable[[int, int], None], log: Callable[[str], None],
) -> bool:
    """只在仍能确认同一结算页和按钮时补点，经验弹窗独立计时。"""
    from .session import connecting

    while state.page in ("result", "experience") and state.point:
        result = state.page == "result"
        label = "最终战斗结果" if result else "通行证等级提升"
        log(f"确认{label}")
        click(*state.point)
        start = active_time()
        retry_at = start + 5
        for i in polls(0.5):
            frame = grab()
            if result and i in (0, 1, 2, 3, 5, 8, 12):
                settlement_frame(frame, f"after_result_{i:02d}")
            if connecting(frame):
                continue
            observed = read(frame)
            if observed.page == "unknown" and at_home(frame):
                log("已直接返回图式构筑首页" if result else "已返回图式构筑首页")
                return True
            if result and observed.page == "experience" and observed.point:
                settlement_frame(frame, "experience")
                state = observed
                break
            now = active_time()
            if retry_at <= now < start + PAGE_TIMEOUT and observed == state and observed.point:
                log(f"{label}仍在原页，重新点击确认")
                click(*observed.point)
                retry_at = active_time() + 5
        else:
            log(f"{label}确认后未检测到下一页，停止")
            return False
    return False
