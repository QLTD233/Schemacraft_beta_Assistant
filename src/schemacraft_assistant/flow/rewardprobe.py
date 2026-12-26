"""用奖励页临时选中后的说明区区分重名人格与 E.G.O。"""
from __future__ import annotations

import re
import time
from collections.abc import Callable
from dataclasses import replace
from typing import Any

from ..app.options import load_choices
from ..run import journal
from ..run.state import RunStateError
from ..waiting import polls
from . import rewardpick as rp
from . import sinnerpack
from .replace import read_replace_dialog

Grab = Callable[[], Any]
Click = Callable[[int, int], None]
Log = Callable[[str], None]


def probe(header: sinnerpack.Header, kind: str, slot: int, grab: Grab, click: Click, log: Log) -> tuple[Any, str]:
    """仅在零预选时试点一张。恢复名额后才能使用读数，绝不确认替换或领取。"""
    layout = header.layout
    if header.picked_identity or header.picked_ego or journal.pending().exists():
        raise RunStateError("已有预选或待核实的记录，停止试选")
    if kind == "identity" and 1 <= slot <= len(layout.identity_rects):
        center = rp.identity_center
        expected = replace(header, picked_identity=1)
        valid = {"enlist", "replace_persona"}
    elif kind == "ego" and 1 <= slot <= len(layout.ego_rects):
        center = rp.ego_center
        expected = replace(header, picked_ego=1)
        valid = {"equip_ego", "save_ego", "replace_ego"}
    else:
        raise RunStateError(f"无效的试选卡位 {kind} {slot}")

    label = f"{kind} {slot}"

    def verify_before(frame: Any) -> bool:
        if frame is None:
            return False
        if read_replace_dialog(frame):
            raise RunStateError(f"{label} 试选前出现替换弹窗，未点击")
        observed = sinnerpack.read_header(frame, header)
        if observed is None:
            return False
        if observed != header:
            raise RunStateError(f"{label} 试选前卡包状态不符，预期 {header.report()}，实际 {observed.report()}")
        return True

    before = grab()
    if not verify_before(before):
        log(f"{label} 试选前暂未读清卡包等级或名额，等待复核，不点击")
        for _ in polls():
            before = grab()
            if verify_before(before):
                break
        else:
            raise RunStateError(f"{label} 试选前 60 秒内未能核实等级与名额，未点击")
        log(f"{label} 试选前复核通过")

    scale = before.shape[1] / 2560
    point = tuple(round(v * scale) for v in center(slot, layout=layout))

    def capture() -> Any:
        frame = grab()
        if frame is None or frame.shape != before.shape:
            raise RunStateError("试选时截图失败或窗口大小变化")
        return frame

    def wait_header(want: sinnerpack.Header) -> Any:
        for _ in polls(0.35):
            frame = capture()
            if sinnerpack.read_header(frame, header) == want and not read_replace_dialog(frame):
                return frame
        raise RunStateError(f"{label} 未能核实试选后的领取数量，停止")

    log(f"试选 {label}，读取所选项目")
    click(*point)
    time.sleep(0.8)
    selected = capture()
    dialog = read_replace_dialog(selected)
    if dialog:
        if dialog.kind != kind or not dialog.cancel_center:
            raise RunStateError("替换弹窗类型或取消按钮不明确，未确认替换")
        # 弹窗背后仍有底栏。只取消弹窗，若保留了预选则再点原卡撤销。
        try:
            text, action, sinner = rp.read_selected_sinner(selected)
        finally:
            click(*dialog.cancel_center)
        # 遮罩和底栏宽度可能截断末尾的 E.G.O，弹窗已核对类型。
        if action == "unknown" and "替换" in re.split("[，,；;、]", text)[-1]:
            action = "replace_ego" if kind == "ego" else "replace_persona"
        time.sleep(0.6)
        restored = capture()
        if read_replace_dialog(restored):
            raise RunStateError("未能关闭试选替换弹窗")
        current = sinnerpack.read_header(restored, header)
        if current == expected:
            click(*point)
            restored = wait_header(header)
        elif current != header:
            raise RunStateError("关闭试选弹窗后未能核对领取数量")
    else:
        if sinnerpack.read_header(selected, header) != expected:
            selected = wait_header(expected)
        try:
            text, action, sinner = rp.read_selected_sinner(selected)
        finally:
            click(*point)
            restored = wait_header(header)
    log(f"{label} 所选项目 {text!r}，试选已取消")
    if action not in valid or not sinner:
        raise RunStateError(f"{label} 未读到对应的罪人和动作，停止选卡")
    return restored, sinner


def resolve(frame: Any, header: sinnerpack.Header, screen: rp.RewardScreen, grab: Grab,
            click: Click, log: Log) -> Any:
    """在选卡及刷新重算前收窄候选，不产生局内存档或领取操作。"""
    if (header.picked_identity or header.picked_ego or not screen.page_ok or screen.confirm_blue
            or screen.layout != header.layout.name
            or screen.pack_level != header.level):
        raise RunStateError("卡包页面或等级无法核对，停止试选")
    cards: list[rp.IdentityCard | rp.EgoCard] = [*screen.identities, *screen.egos]
    from ..run.updates import current
    state = current()
    for card in cards:
        if isinstance(card, rp.IdentityCard) and card.chosen and state:
            owned = state.sinner(card.chosen.sinner).identity.enlisted
            if (card.replace and not owned) or ("编入" in card.label and owned):
                log(f"人格 {card.slot} 顶栏与本局编队矛盾，试选核对罪人")
                frame, sinner = probe(header, "identity", card.slot, grab, click, log)
                roster = [c for c in load_choices() if c.sinner_zh == sinner]
                matches = rp.match_identities(card.name, roster=roster, cost=card.cost)
                card.candidates = [c for c, _ in matches if c.cost == card.cost]
                if not card.chosen or state.sinner(card.chosen.sinner).identity.enlisted != card.replace:
                    card.candidates.clear()
                    log(f"人格 {card.slot} 试选后仍不一致，跳过")
                continue
        if not card.ambiguous:
            continue
        kind = "identity" if isinstance(card, rp.IdentityCard) else "ego"
        frame, sinner = probe(header, kind, card.slot, grab, click, log)
        if isinstance(card, rp.IdentityCard):
            identities = [c for c in card.candidates if c.sinner_zh == sinner]
            if len(identities) != 1:
                raise RunStateError(f"人格 {card.slot} 底栏罪人 {sinner} 无法唯一匹配候选，停止")
            card.candidates = identities
        else:
            egos = [e for e in card.candidates if e.sinner_zh == sinner]
            if len(egos) != 1:
                raise RunStateError(f"E.G.O {card.slot} 底栏罪人 {sinner} 无法唯一匹配候选，停止")
            card.candidates = egos
        log(f"已确认 {kind} {card.slot} 为 {sinner} · {card.candidates[0].name}")
    return frame
