"""用奖励页临时选中后的说明区区分重名人格与 E.G.O。"""
from __future__ import annotations

import re
import time
from collections.abc import Callable
from dataclasses import replace
from typing import Any

from ..app.options import load_choices
from ..capture.recovery import active_time
from ..run import journal
from ..run.state import RunStateError
from ..waiting import polls
from . import rewardpick as rp
from . import sinnerpack
from .labels import ui_matches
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

    def normalized(text: str) -> str:
        return re.sub(r"[^\w]", "", text).casefold()

    def undo(previous: str) -> Any:
        # 只比较前一条信息，不要求取消后读出指定文案或名额。
        log(f"{label} 取消试选，核对底栏变化")
        for attempt in range(3):
            if attempt:
                log(f"{label} 底栏未变化，重试取消（{attempt}/2）")
            click(*point)
            retry_at = active_time() + 5
            time.sleep(0.6)
            for _ in range(10):
                frame = capture()
                if read_replace_dialog(frame):
                    raise RunStateError("取消试选时出现替换弹窗，停止")
                current_text = rp.read_selected_sinner(frame)[0]
                if normalized(previous) and normalized(current_text) != normalized(previous):
                    return frame
                if not normalized(previous) and sinnerpack.read_header(frame, header) == header:
                    return frame
                if active_time() >= retry_at:
                    break
                time.sleep(0.45)
            observed = sinnerpack.read_header(frame, header)
            if observed == header:
                # 名额已恢复时不再补点，以免重新选中。
                return frame
            if observed not in (None, expected):
                raise RunStateError(f"{label} 取消时卡包状态变化")
        raise RunStateError(f"{label} 多次取消后底栏仍为原内容，停止")

    log(f"试选 {label}，读取所选项目")
    for attempt in range(3):
        if attempt:
            log(f"{label} 未看到试选反馈，补点（{attempt}/2）")
        click(*point)
        retry_at = active_time() + 5
        time.sleep(0.8)
        for _ in range(10):
            selected = capture()
            dialog = read_replace_dialog(selected)
            text, action, sinner = rp.read_selected_sinner(selected)
            feedback = dialog or (action in valid and sinner) or sinnerpack.read_header(selected, header) == expected
            if feedback:
                break
            time.sleep(0.45)
            if active_time() >= retry_at:
                break
        if feedback:
            break
        if not verify_before(selected):
            raise RunStateError(f"{label} 无法核对试选状态，停止")
    else:
        raise RunStateError(f"{label} 未读到试选反馈，停止")
    if dialog:
        if dialog.kind != kind or not dialog.cancel_center:
            raise RunStateError("替换弹窗类型或取消按钮不明确，未确认替换")
        click(*dialog.cancel_center)
        if action == "unknown" and ui_matches("替换", re.split("[，,；;、]", text)[-1]):
            action = "replace_ego" if kind == "ego" else "replace_persona"
        time.sleep(0.6)
        restored = capture()
        if read_replace_dialog(restored):
            raise RunStateError("未能关闭试选替换弹窗")
        current = sinnerpack.read_header(restored, header)
        if current == expected:
            restored = undo(text)
        elif current != header:
            raise RunStateError("关闭试选弹窗后未能核对领取数量")
    else:
        restored = undo(text)
    log(f"{label} 所选项目 {text!r}，试选已取消")
    if action not in valid or not sinner:
        if kind == "identity":
            return restored, ""
        raise RunStateError(f"{label} 未读到对应的罪人和动作，停止选卡")
    return restored, sinner


def resolve(frame: Any, header: sinnerpack.Header, screen: rp.RewardScreen, grab: Grab,
            click: Click, log: Log) -> Any:
    """在选卡及刷新重算前收窄候选，不产生局内存档或领取操作。"""
    if (header.picked_identity or header.picked_ego or not screen.page_ok
            or screen.layout != header.layout.name
            or screen.pack_level != header.level):
        raise RunStateError("卡包页面或等级无法核对，停止试选")
    if screen.sinner_code:
        # 专属包固定罪人。即使顶栏与本局记录不一致，也不试选猜测其他罪人。
        for identity in screen.identities:
            identity.candidates = [c for c in identity.candidates if c.sinner == screen.sinner_code]
            if identity.ambiguous:
                identity.candidates.clear()
        for ego in screen.egos:
            ego.candidates = [e for e in ego.candidates if e.sinner == screen.sinner_code]
            if ego.ambiguous:
                ego.candidates.clear()
        return frame
    cards: list[rp.IdentityCard | rp.EgoCard] = [*screen.identities, *screen.egos]
    from ..run.updates import current
    state = current()
    for card in cards:
        if isinstance(card, rp.IdentityCard) and card.chosen and state:
            owned = state.sinner(card.chosen.sinner).identity.enlisted
            if (card.replace and not owned) or (ui_matches("编入", card.label) and owned):
                log(f"人格 {card.slot} 顶栏与本局编队矛盾，试选核对罪人")
                frame, sinner = probe(header, "identity", card.slot, grab, click, log)
                if not sinner:
                    card.candidates.clear()
                    log(f"人格 {card.slot} 试选未读清罪人，记为 unknown，跳过")
                    continue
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
                card.candidates.clear()
                log(f"人格 {card.slot} 底栏罪人 {sinner or '未读清'} 无法唯一匹配候选，记为 unknown，跳过")
                continue
            card.candidates = identities
        else:
            egos = [e for e in card.candidates if e.sinner_zh == sinner]
            if len(egos) != 1:
                raise RunStateError(f"E.G.O {card.slot} 底栏罪人 {sinner} 无法唯一匹配候选，停止")
            card.candidates = egos
        log(f"已确认 {kind} {card.slot} 为 {sinner} · {card.candidates[0].name}")
    return frame
