"""包内逐个刷新人格，每次按完整卡面重算保留名单。"""
from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from ..app.strategy import PackWeights
from ..run import journal
from ..run.state import RunState, RunStateError
from ..waiting import polls
from . import pack, pickstrategy, rewardplan, rewardprobe, sinnerpack
from . import rewardpick as rp


@dataclass(frozen=True)
class Decision:
    keep: tuple[int, ...]
    slot: int | None


def choose(header: sinnerpack.Header, screen: rp.RewardScreen, weights: PackWeights,
           state: RunState, plan: rewardplan.Plan, used: set[int], *, boss: bool = False) -> Decision:
    level = header.level
    n = header.layout.required_identity
    if (not n or header.picked_identity or header.picked_ego or not screen.page_ok or screen.confirm_blue
            or screen.pack_level != level or screen.layout != header.layout.name
            or not pack.can_refresh(state.plane, level, screen.refresh_left, screen.refresh_total, boss=boss)):
        return Decision((), None)
    if screen.sinner_code:
        best = pickstrategy.top_identity(screen.sinner_code, weights, state.priority_identity_id)
        owned = state.sinner(screen.sinner_code).identity.identity_id
        if best and (owned == best or any(c.chosen and c.chosen.identity_id == best for c in screen.identities)):
            return Decision(tuple(c.slot for c in screen.identities if c.chosen and c.chosen.identity_id == best), None)
    values = {w.identity_id: w.weight for w in weights.identities}
    ranks = {w.identity_id: i for i, w in enumerate(weights.identities)}
    selected = {c["card"]: c for c in plan.update.changes if "card_id" in c and c["card_id"].startswith("1")}
    scored: dict[int, tuple[int, ...]] = {}
    eligible = set()
    satisfied = set()
    for card in screen.identities:
        item = card.chosen
        if (not item or item.identity_id not in values or card.cost is None or card.cost != item.cost
                or not card.shard_verified or not card.level or card.shard != card.level):
            continue
        cid = item.identity_id
        old = state.sinner(item.sinner).identity
        action = selected.get(card.slot, {}).get("action")
        target = cid == state.priority_identity_id or cid in weights.pending_targets or values[cid] >= 8
        complete = (old.sync in (1, 2, 3) and old.needed > 0 and card.generic is False
                    and old.shards + card.level >= old.needed and old.identity_id in values
                    and (values[old.identity_id] >= 5 or old.identity_id == state.priority_identity_id))
        useful = action != "generic_shards" and not (card.generic and cid == old.identity_id)
        if useful and (target or complete or card.cost >= level):
            eligible.add(card.slot)
        if useful and (target or complete or (card.cost >= 4 and values[cid] >= 4)):
            satisfied.add(card.slot)
        # 已经能领取的高收益组合与关键升级优先。其余按权重、费用、同档顺序比较。
        scored[card.slot] = (int(useful), int(bool(action)), int(target or complete),
                             values[cid], card.cost, -ranks[cid], -card.slot)
    # 专属包保护准备领取的人格和同步阶段最高的残片卡。
    keep = (tuple(selected) if screen.sinner_code
            else tuple(sorted(eligible, key=scored.__getitem__, reverse=True)[:n]))
    if level == 4 and len(keep) == n and all(i in satisfied for i in keep):
        return Decision(keep, None)
    available = [i for i in scored if i not in used and i not in keep]
    if level == 4:
        available = [i for i in available if (screen.identities[i-1].cost or 0) < 4]
    slot = min(available, key=scored.__getitem__) if available else None
    return Decision(keep, slot)


def refresh_box(layout: rp.RewardLayout, slot: int, scale: float) -> tuple[int, int, int, int]:
    rect = rp._sub_rect(layout.identity_rects[slot-1], rp.IDENTITY_REL["refresh"], rp.IDENTITY_REF)
    return rp._scale_rect(rect, scale)


def run(frame: Any, header: sinnerpack.Header, screen: rp.RewardScreen, weights: PackWeights,
        state: RunState, plan: rewardplan.Plan, grab: Callable[[], Any], click: Callable[[int, int], None],
        log: Callable[[str], None], *, boss: bool = False) -> tuple[Any, rp.RewardScreen, rewardplan.Plan]:
    used: set[int] = set()
    layout = header.layout
    while True:
        step = choose(header, screen, weights, state, plan, used, boss=boss)
        if step.slot is None:
            return frame, screen, plan
        slot = step.slot
        x, y, w, h = refresh_box(layout, slot, frame.shape[1]/2560)
        used.add(slot)
        text = rp._compact(rp._ocr_any(rp._crop(frame, (x, y, w, h))))
        if "完成" in text or "已刷" in text:
            continue
        if journal.pending().exists() or RunState.load().to_dict() != plan.update.before:
            raise RunStateError("本局状态变化，停止刷新")
        log(f"{header.level} 级包，剩余 {screen.refresh_left}，保留 {step.keep}，刷新人格 {slot}")
        click(x+w//2, y+h//2)
        time.sleep(1.0)
        for _ in polls():
            after = grab()
            if after is None or after.shape != frame.shape or sinnerpack.read_header(after, header) != header:
                continue
            fresh = rp.read_reward_screen(after, layout=layout, read_selection=False,
                                          cached=screen, changed=frozenset({slot}))
            if fresh.refresh_left != screen.refresh_left:
                break
        else:
            raise RunStateError("刷新后页面或领取名额改变，停止")
        after, fresh, ok = rp.recheck_conflicts(after, fresh, layout, grab, sleep=time.sleep,
                                                 log=log, read_selection=False)
        if (not ok or fresh.refresh_left != (screen.refresh_left or 0) - 1
                or fresh.refresh_total != screen.refresh_total or sinnerpack.read_header(after, header) != header):
            raise RunStateError("未确认包内刷新次数减少 1 或名额异常，停止")
        after = rewardprobe.resolve(after, header, fresh, grab, click, log)
        plan = rewardplan.decide(header, fresh, weights, state)
        frame, screen = after, fresh
