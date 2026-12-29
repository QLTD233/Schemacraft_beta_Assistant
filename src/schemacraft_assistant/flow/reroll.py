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
from .labels import ui_matches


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
    # 只刷新已通过名称、费用及等级/残片交叉核对的人格。
    cards: dict[int, tuple[int, int, int, int]] = {}
    eligible: list[int] = []
    protected: dict[int, tuple[int, ...]] = {}
    for card in screen.identities:
        item = card.chosen
        if (not item or item.identity_id not in values or card.cost is None or card.cost != item.cost
                or not card.shard_verified or not card.level or card.shard != card.level):
            continue
        cid = item.identity_id
        old = state.sinner(item.sinner).identity
        action = selected.get(card.slot, {}).get("action")
        useful = action != "generic_shards" and not (card.generic and cid == old.identity_id)
        target = cid == state.priority_identity_id or cid in weights.pending_targets
        weight = values[cid]
        if level <= 4:
            if (weight >= 4 or target or card.cost >= level or (level == 3 and card.level != 1)):
                continue
        elif useful:
            if card.cost >= level:
                eligible.append(card.slot)
            # 最高权重卡达标时沿用原有的目标、关键升级和领取组合保护。
            complete = (old.sync in (1, 2, 3) and old.needed > 0 and card.generic is False
                        and old.shards + card.level >= old.needed and old.identity_id in values
                        and (values[old.identity_id] >= 5 or old.identity_id == state.priority_identity_id))
            valuable = target or weight >= 8 or complete
            if valuable or card.cost >= level:
                protected[card.slot] = (int(bool(action)), int(valuable), weight, card.cost, -ranks[cid], -card.slot)
        cards[card.slot] = (weight, -ranks[cid], card.cost, card.slot)

    if level <= 4:
        keep = tuple(i for i in selected if i not in cards)
    elif cards and cards[max(cards, key=cards.__getitem__)][2] < level:
        # 最高权重卡费用不足，取消原保护，只保留达标卡。低费高权重卡最后才刷。
        keep = tuple(sorted(eligible, key=cards.__getitem__, reverse=True)[:n])
    elif screen.sinner_code:
        keep = tuple(selected)
    else:
        keep = tuple(sorted(protected, key=protected.__getitem__, reverse=True)[:n])
    available = [i for i in cards if i not in used and i not in keep]
    slot = min(available, key=cards.__getitem__) if available else None
    return Decision(keep, slot)


def refresh_box(layout: rp.RewardLayout, slot: int, scale: float) -> tuple[int, int, int, int]:
    rect = rp._sub_rect(layout.identity_rects[slot-1], rp.IDENTITY_REL["refresh"], rp.IDENTITY_REF)
    return rp._scale_rect(rect, scale)


def run(frame: Any, header: sinnerpack.Header, screen: rp.RewardScreen, weights: PackWeights,
        state: RunState, plan: rewardplan.Plan, grab: Callable[[], Any], click: Callable[[int, int], None],
        log: Callable[[str], None], *, boss: bool = False,
        probe_click: Callable[[int, int], None] | None = None) -> tuple[Any, rp.RewardScreen, rewardplan.Plan]:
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
        if ui_matches("完成", text) or ui_matches("已刷", text):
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
        after = rewardprobe.resolve(after, header, fresh, grab, probe_click or click, log)
        plan = rewardplan.decide(header, fresh, weights, state)
        frame, screen = after, fresh
