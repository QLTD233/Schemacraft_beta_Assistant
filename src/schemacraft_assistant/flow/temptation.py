"""诱惑：只比较免费替换与拒绝。"""
from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from difflib import SequenceMatcher
from typing import Any

import cv2

from ..app.options import IdentityChoice, load_choices
from ..run import journal
from ..run.state import RunState, default_path
from ..waiting import polls, wait_frame
from . import clearance, japanese, mapread
from . import rewardpick as rp
from .labels import ui_matches

TITLE = (87, 230, 164, 93)
BUTTON = (2075, 1164, 330, 75)
BEFORE = (1397, 664, 303, 83)
AFTER = (1396, 931, 303, 83)
CARDS = {3: (1308, 358, 468, 708), 4: (1804, 358, 468, 708)}
Box = tuple[int, int, int, int]


def crop(frame: Any, box: Box) -> Any:
    return rp._crop(frame, rp._scale_rect(box, frame.shape[1] / 2560))


def center(frame: Any, box: Box) -> tuple[int, int]:
    x, y, w, h = rp._scale_rect(box, frame.shape[1] / 2560)
    return x + w // 2, y + h // 2


def on_page(frame: Any) -> bool:
    if frame is None or not frame.size:
        return False
    x, y, w, h = TITLE
    return (any(ui_matches("诱惑", rp._compact(rp._ocr_any(crop(frame, (x, y - shift, w, h)))))
                for shift in (0, 144))
            and ui_matches("选择", clearance.read_button(crop(frame, BUTTON), "选择")))


@dataclass(frozen=True)
class Decision:
    card: int
    old: IdentityChoice | None
    new: IdentityChoice | None
    old_weight: int | None
    new_weight: int | None
    sync: int | None


def identify(text: str, roster: list[IdentityChoice]) -> IdentityChoice | None:
    # 同一框中还包含罪人姓名和「同步」一行，单独比对人格名以免短名称误匹配。
    line = rp._compact(text).split("同步")[0]
    sinner = rp._find_sinner(line)
    if not sinner or not line.endswith(sinner):
        return None
    name = rp.clean_name(line[:-len(sinner)]).lower()
    scores = [(SequenceMatcher(None, name, rp.clean_name(c.name).lower()).ratio(), c)
              for c in roster if c.sinner_zh == sinner]
    scores.sort(key=lambda pair: pair[0], reverse=True)
    if not scores or scores[0][0] < 0.80 or (len(scores) > 1 and scores[0][0] - scores[1][0] < 0.08):
        return None
    return scores[0][1]


def decide(frame: Any, weights: Mapping[str, int]) -> Decision:
    roster = load_choices()
    normalized = cv2.resize(frame, (2560, 1438))

    def read(box: Box) -> IdentityChoice | None:
        for img in (normalized, frame):
            area = crop(img, box)
            text = japanese.temptation(area) if japanese.enabled() else rp._ocr_any(cv2.resize(area, (606, 166)))
            result = identify(text, roster)
            if result:
                return result
        return None

    # 新增人格没有成对的名称。缺任一名称时拒绝，不读同步阶段、不预写。
    old = read(BEFORE)
    if old is None:
        return Decision(4, None, None, None, None, None)
    before = weights.get(old.identity_id)
    new = read(AFTER)
    if new is None:
        return Decision(4, old, None, before, None, None)
    after = weights.get(new.identity_id)
    replace = old.sinner == new.sinner and before is not None and after is not None and after > before
    # 标题显示此次换入的同步阶段，避免套用普通编入时的 I 级。
    title = rp._compact(rp._ocr_any(crop(frame, (1325, 372, 440, 138))))
    match = re.search(r"同步([1-4])阶段", title)
    return Decision(3 if replace else 4, old, new, before, after, int(match[1]) if match else None)


def matches(state: RunState, decision: Decision) -> bool:
    old = decision.old
    if old is None:
        return False
    slot = state.sinner(old.sinner).identity
    return slot.identity_id == old.identity_id if slot.identity_id else slot.identity == old.name


DECLINE_CONFIRM = (1308, 886, 337, 70)


def decline_dialog(frame: Any) -> bool:
    if frame is None or not frame.size:
        return False
    button = crop(frame, DECLINE_CONFIRM)
    return (bool(button.size) and clearance.blue_state(button)[0]
            and ui_matches("确认", clearance.read_button(button, "确认"))
            and ui_matches("未领取的奖励", rp._ocr_any(crop(frame, (1070, 472, 420, 85))))
            and ui_matches("直接跳过", rp._ocr_any(crop(frame, (867, 635, 825, 124)))))


def finish_decline(grab: Callable[[], Any], click: Callable[[int, int], None],
                   log: Callable[[str], None], dialog: Any = None) -> bool:
    confirmed = False
    for _ in polls(0.5):
        after = dialog if dialog is not None else grab()
        dialog = None
        if decline_dialog(after):
            if not confirmed:
                log("诱惑第 4 项，确认跳过未领取奖励")
                click(*center(after, DECLINE_CONFIRM))
                confirmed = True
            continue
        if not on_page(after) and mapread.read_map_state(after).dice is not None:
            return True
    log("未确认返回地图，停止")
    return False


@journal.guarded
def run(
    frame: Any, decision: Decision, weights: Mapping[str, int], grab: Callable[[], Any],
    click: Callable[[int, int], None], log: Callable[[str], None],
) -> bool:
    state = RunState.load() if decision.card == 3 and default_path().is_file() else None
    if state and not matches(state, decision):
        log("本局记录与替换前人格不符，停止")
        return False
    if decision.card == 3 and not state:
        log("没有本局记录，无法核对换入人格与等级，停止替换")
        return False
    if not on_page(frame) or clearance.blue_state(crop(frame, BUTTON))[0]:
        log("诱惑页面不符或已有选择，停止")
        return False
    if state and decision.new:
        from ..run.updates import Update

        new = decision.new
        update = Update(state, "temptation")
        update.state.replace_temptation(new.sinner, new.name, new.identity_id, decision.sync, new.cost)
        update.refresh = True
        update.changes.append({"sinner": new.sinner, "id": new.identity_id, "egos": "unknown",
                               "sync": decision.sync})
        if not update.commit(log, pending=True):
            return False
        log(f"{new.sinner_zh}计划替换为{new.name}，该罪人全部 E.G.O 槽位已标记为 unknown")
    click(*center(frame, CARDS[decision.card]))
    selected = wait_frame(grab, lambda img: img.shape == frame.shape and on_page(img)
                          and clearance.blue_state(crop(img, BUTTON))[0])
    if selected is None:
        log("未确认诱惑选择按钮变蓝，停止")
        return False
    if journal.pending().exists():
        journal.sent()
    click(*center(selected, BUTTON))
    if decision.card == 3:
        return journal.verify(grab, log, click)
    return finish_decline(grab, click, log)
