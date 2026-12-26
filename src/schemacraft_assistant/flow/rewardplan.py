"""卡包决策和点击使用同一份动作列表。只有完整方案能进入执行阶段。"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import Any

from ..app.strategy import PackWeights
from ..run import journal
from ..run.state import RunState, RunStateError
from ..run.updates import Update
from ..waiting import polls, wait_frame
from . import pickstrategy, sinnerpack
from . import rewardpick as rp
from .replace import read_replace_dialog


@dataclass(frozen=True)
class Pick:
    action: str
    slot: int
    cid: str
    point: tuple[int, int]


@dataclass
class Plan:
    update: Update
    picks: list[Pick]
    header: sinnerpack.Header | None = None

    def report(self) -> dict[str, Any]:
        return {
            "identity_slots": [p.slot for p in self.picks if p.cid.startswith("1")],
            "ego_slots": [p.slot for p in self.picks if p.cid.startswith("2")],
            "actions": self.update.changes,
        }


def decide(header: sinnerpack.Header, screen: rp.RewardScreen, weights: PackWeights, state: RunState) -> Plan:
    layout = header.layout
    if (
        not screen.page_ok
        or screen.confirm_blue
        or screen.pack_level != header.level
        or header.picked_identity
        or header.picked_ego
        or screen.layout != layout.name
    ):
        raise RunStateError("卡包信息不符或已有预选")
    update = pickstrategy.choose(Update(state, "pack_" + layout.name), screen, weights, layout.required_identity)
    picks: list[Pick] = []
    for change in update.changes:
        slot = change["card"]
        action = change["action"]
        center = rp.identity_shard_center if action in ("shards", "generic_shards") else rp.identity_center
        picks.append(Pick(action, slot, change["card_id"], center(slot, layout=layout)))

    options = sinnerpack.ego_options(screen, weights, layout.required_ego, update.state)
    if len(options) != layout.required_ego:
        raise RunStateError("无法形成完整选卡方案")
    for slot, action in options:
        ego = screen.egos[slot - 1]
        item = ego.chosen
        if not item or ego.slot != slot:
            raise RunStateError("无法核对 E.G.O")
        eid = item.ego_id
        if action == "ego_shards":
            point = rp.ego_shard_center(slot, layout=layout)
            # 不计 E.G.O 泛用残片，保留原槽。
            update.changes.append({"sinner": item.sinner})
        else:
            point = rp.ego_center(slot, layout=layout)
            update.ego(eid)
        update.changes[-1].update(action=action, card=slot, card_id=eid)
        picks.append(Pick(action, slot, eid, point))
    return Plan(update, picks, header)


def shard_active(frame: Any, point: tuple[int, int], scale: float) -> bool:
    """蓝色高亮位于所选模式的文字背后。排除白字、灰色按钮和卡面边缘。"""
    x, y = point
    area = rp._crop(frame, rp._scale_rect((x - 44, y - 12, 88, 24), scale))
    if not area.size:
        return False
    return bool(((area[:, :, 0].astype("int16") - area[:, :, 2]) > 40).mean() >= 0.18)


@journal.guarded
def execute(
    plan: Plan, scale: float, grab: Callable[[], Any], click: Callable[[int, int], None], log: Callable[[str], None]
) -> bool:
    header = plan.header
    if not header or not plan.picks or not plan.update.commit(log, pending=True):
        return False

    def press(point: tuple[int, int]) -> None:
        click(round(point[0] * scale), round(point[1] * scale))
        time.sleep(0.2)

    for pick in plan.picks:
        ego = pick.action in ("equip", "replace_ego", "ego_shards")
        label = f"{'E.G.O' if ego else '人格'} {pick.slot}"
        expected = (replace(header, picked_ego=header.picked_ego + 1) if ego
                    else replace(header, picked_identity=header.picked_identity + 1))
        center = rp.ego_center if ego else rp.identity_center
        if pick.action in ("shards", "generic_shards", "ego_shards"):
            log(f"{label} 切换残片模式")
            press(pick.point)
            unchanged = 0
            retried = False
            for _ in polls():
                frame = grab()
                now = sinnerpack.read_header(frame, header)
                if now == expected:
                    break
                if now == header and shard_active(frame, pick.point, scale):
                    log(f"{label} 残片模式已生效，点击卡面选取")
                    press(center(pick.slot, layout=header.layout))
                    break
                # 刚选完上一张时游戏偶尔会吞掉切换。只重试模式键，不重复点击卡面。
                if not ego and not retried:
                    x, _, w, _ = header.layout.identity_rects[pick.slot - 1]
                    left = (x + w // 4, pick.point[1])
                    unchanged = unchanged + 1 if now == header and shard_active(frame, left, scale) else 0
                    if unchanged >= 5:
                        log(f"{label} 仍为人格模式，重试一次切换")
                        press(pick.point)
                        retried = True
            else:
                log(f"{label} 未核实残片模式，停止")
                return False
        else:
            log(f"{label} 点击卡面选取")
            press(pick.point)
        handled = False
        for _ in polls():
            frame = grab()
            dialog = read_replace_dialog(frame)
            if dialog:
                if (pick.action, dialog.kind) not in (("replace", "identity"), ("replace_ego", "ego")):
                    log("替换弹窗与计划不符，停止")
                    return False
                if not handled:
                    if not journal.confirm_replacement(dialog, click, log):
                        log("卡面替换目标未核实，停止")
                        return False
                    handled = True
                continue
            if sinnerpack.read_header(frame, header) == expected:
                break
        else:
            log(f"{label} 未确认领取名额增加，停止")
            return False
        header = expected
        log(f"{label} 已选中，人格 {header.picked_identity}/{header.layout.required_identity}，"
            f"E.G.O {header.picked_ego}/{header.layout.required_ego}")

    def ready(frame: Any) -> bool:
        return (rp.read_confirm_blue(frame, scale)[0] and not read_replace_dialog(frame)
                and sinnerpack.read_header(frame, header) == header
                and "确定" in rp._ocr_any(rp._crop(frame, rp._scale_rect(rp.SIGN_BOXES["confirm"], scale))))

    if (header.picked_identity != header.layout.required_identity or header.picked_ego != header.layout.required_ego
            or wait_frame(grab, ready) is None):
        log("卡包名额未满或确定按钮不可用，停止")
        return False
    journal.sent()
    press(rp.confirm_center())
    return journal.verify(grab, log, click)
