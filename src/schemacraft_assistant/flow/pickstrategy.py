"""在本局副本上比较卡包内人格的用途，按实际受益人格评估各领取组合。"""
from __future__ import annotations

from copy import copy, deepcopy
from dataclasses import dataclass

from ..app.strategy import PackWeights, upgrade_value
from ..run.state import RunStateError
from ..run.updates import Update
from . import rewardpick as rp
from .elite import identity_scores, late_identity_key, sync_asset_value

Score = tuple[int, ...]
RESERVE_LIMIT = 8


@dataclass(frozen=True)
class Option:
    card: rp.IdentityCard
    cid: str
    code: str
    level: int


def _branch(base: Update, code: str) -> Update:
    """每一步只改变一名罪人。分支共享只读历史，复制将要操作的罪人和动作列表。"""
    draft = copy(base)
    draft.state = copy(base.state)
    draft.state.sinners = base.state.sinners.copy()
    draft.state.sinners[code] = deepcopy(base.state.sinner(code))
    draft.changes = base.changes.copy()
    return draft


def top_identity(code: str, weights: PackWeights, priority: str) -> str:
    return next((w.identity_id for w in weights.identities if w.identity_id == priority
                 and w.identity_id[1:3] == code),
                next((w.identity_id for w in weights.identities if w.identity_id[1:3] == code), ""))


def _named(update: Update, code: str, options: list[Option], weights: PackWeights, count: int) -> Update:
    """专属包按生效获取优先级只编入一次，其余名额按卡面残片数取。"""
    ranks = {w.identity_id: i for i, w in enumerate(weights.identities)}
    available = [opt for opt in options if opt.code == code]
    if len(available) < count:
        raise RunStateError("专属包可核对的同罪人人格数量不足")
    best = min(available, key=lambda opt: (ranks[opt.cid], -opt.level))
    old = update.state.sinner(code).identity
    old_id = old.identity_id or ""
    if ((old.enlisted and ranks[best.cid] < ranks[old_id] and old.sync is not None)
            or (not old.enlisted and update.state.held_count < update.state.own_max)):
        update.identity(best.cid, best.level, old=old_id)
        update.changes[-1].update(action="replace" if old_id else "enlist", card=best.card.slot,
                                  card_id=best.cid, reason="专属包最高优先人格")
        available.remove(best)
        count -= 1
    for opt in sorted(available, key=lambda opt: -opt.level)[:count]:
        current = update.state.sinner(code).identity
        if opt.card.generic is None and current.sync == 3 and current.sync_cap == 4:
            raise RunStateError("无法核对专属包残片类型")
        if opt.card.generic or (current.enlisted and current.sync == current.sync_cap):
            update.changes.append({"sinner": code, "added": 0})
            action = "generic_shards"
        else:
            update.shards(code, opt.level)
            action = "shards"
        update.changes[-1].update(action=action, card=opt.card.slot, card_id=opt.cid,
                                  reason="专属包按同步阶段取残片")
    return update


def choose(update: Update, screen: rp.RewardScreen, weights: PackWeights, count: int) -> Update:
    if count == 0:
        return update
    ranks = {item.identity_id: i for i, item in enumerate(weights.identities)}
    values = {item.identity_id: item.weight for item in weights.identities}
    pending = {cid[1:3]: cid for cid in weights.pending_targets}
    late = update.state.plane >= 4
    formation_scores, _ = identity_scores(weights)
    positions = {cid: i for i, cid in enumerate(weights.formation_order)}
    options = []
    for pos, card in enumerate(screen.identities, 1):
        c = card.chosen
        if (not c or c.identity_id not in ranks or card.slot != pos or not card.shard_verified
                or card.level is None or card.shard != card.level or card.cost != c.cost):
            continue
        old = update.state.sinner(c.sinner).identity
        if (card.replace and not old.enlisted) or ("编入" in card.label and old.enlisted):
            continue
        if old.enlisted and old.identity_id not in ranks:
            continue
        if card.generic:
            old.observe_generic()
        options.append(Option(card, c.identity_id, c.sinner, card.level))
    if len(options) < count:
        raise RunStateError("跳过 unknown 和费用、同步或残片未核对的卡后，可选人格不足")

    if screen.sinner_code and count:
        return _named(update, screen.sinner_code, options, weights, count)

    def alternatives(base: Update, opt: Option, taken: set[str]) -> list[tuple[Score, Update]]:
        code, cid, level = opt.code, opt.cid, opt.level
        old = base.state.sinner(code).identity
        old_id = old.identity_id or ""
        target = pending.get(code)
        saved = old.shards + (old.replacement_shards or 0)
        reserve = (weights.reserve_shards and saved < RESERVE_LIMIT
                   and (not old.enlisted or (old.cost is not None and old.cost < 4 and old_id != target))
                   and (opt.card.cost or 0) < 4
                   and target is not None and target != cid)
        priority = base.state.priority_identity_id
        results: list[tuple[Score, Update]] = []

        def add(candidate: Update, action: str, reason: str, score: Score) -> None:
            candidate.changes[-1].update(action=action, card=opt.card.slot, card_id=cid, reason=reason)
            results.append((score, candidate))

        # 同一罪人最多取一个人格。换人后不再把原画面的泛用标签当作新人格的上限。
        # 只看到 +N 时仍可核对罗马数字，但不能据此给 III 级写入个人残片。
        if opt.card.generic is None and old.sync == 3 and old.sync_cap == 4:
            return results
        generic = opt.card.generic or (old.enlisted and old.sync == old.sync_cap)
        draft = _branch(base, code)
        if generic:
            draft.changes.append({"sinner": code, "added": 0})
            add(draft, "generic_shards", "已满级，仅取泛用残片", (-1, 0, 0, 0, level, -ranks[cid]))
        else:
            draft.shards(code, level)
            after = draft.state.sinner(code).identity
            promoted = (after.sync or 0) > (old.sync or 0)
            effective = level
            if old.sync == 3 and promoted:
                effective = old.needed - old.shards
            if reserve and old.enlisted:
                reserve = after.shards + (after.replacement_shards or 0) > saved
            beneficiary = target if reserve and target in values else (old_id or cid)
            reason = ("保留目标罪人名额" if reserve else "预存个人残片" if not old.enlisted
                      else "立即升至 III" if promoted and after.sync == 3
                      else "立即提升同步" if promoted else "积攒个人残片")
            # 同权重先看能否到 III，其次补人和即时升级，最后看实际入账量和原排序。
            # 未编入时只能预存。仅在本次比较中降一档，不改变实际人格权重或残片数。
            score = (values[beneficiary] - int(reserve or not old.enlisted), int(promoted and after.sync == 3), 0,
                     int(promoted), effective, -ranks[beneficiary])
            if not old.enlisted:
                useful = max(0, min(level, RESERVE_LIMIT - old.shards))
                if not useful:
                    # 多选包可能只能分解，保留真实入账量，但绝不为超额预存挤掉其他选择。
                    score = (-2, 0, 0, 0, 0, -ranks[cid])
                    reason = "预存已满，仅补足领取名额"
                else:
                    score = (*score[:4], useful, score[-1])
            add(draft, "shards", reason, score)

        if code in taken or (reserve and not old.enlisted):
            return results
        if old.enlisted:
            if old.sync is None or ranks[old_id] <= ranks[cid] or old_id == priority:
                return results
        elif base.state.held_count >= base.state.own_max:
            return results
        draft = _branch(base, code)
        draft.identity(cid, level, old=old_id)
        new = draft.state.sinner(code).identity
        assert new.sync is not None
        if old.enlisted:
            # 比较同一张卡分解和替换的结果，避免用小幅权重提升换掉已成型主力。
            kept = results[0][1].state.sinner(code).identity
            loss = (sync_asset_value(kept.sync, kept.cost) + kept.shards
                    - sync_asset_value(new.sync, new.cost) - new.shards)
            benefit = upgrade_value(base.state.plane, values[cid] - values[old_id], values[cid])
            draft.changes[-1].update(weight_benefit=benefit, sync_loss=loss)
            if cid != priority and loss > benefit and not (late and values[cid] > values[old_id]):
                return results
        fills = not old.enlisted and base.state.held_count < base.state.squad_max
        reason = ("获得开局优先人格" if cid == priority else "替换收益覆盖同步损失" if old.enlisted
                  else "补足出战人数" if fills else "编入候选人格")
        score = (values[cid], int(new.sync >= 3), int(fills), 1, new.sync, -ranks[cid])
        if late:
            reason = f"后期优先编入权重 {values[cid]} 的人格"
        add(draft, "replace" if old.enlisted else "enlist", reason, score)
        return results

    best: Update | None = None
    best_score: tuple[Score, ...] = ()

    def search(base: Update, remaining: list[Option], taken: set[str], scores: tuple[Score, ...]) -> None:
        nonlocal best, best_score
        if len(scores) == count:
            if late:
                # 按完整方案计算前排，避免后选的卡把先选的卡挤出前排后仍重复计分。
                team = [m.identity.identity_id or "" for m in base.state.enlisted]
                merits: list[Score] = []
                for change, merit in zip(base.changes[-count:], scores, strict=True):
                    if change["action"] in ("enlist", "replace"):
                        cid = change["card_id"]
                        key = late_identity_key(cid, team, formation_scores, values[cid],
                                                base.state.plane, positions)
                        merits.append((1, *key, *merit[1:]))
                    else:
                        merits.append((0, *merit))
                score = tuple(sorted(merits, reverse=True))
            else:
                score = tuple(sorted(scores, reverse=True))
            if best is None or score > best_score:
                best, best_score = base, score
            return
        for i, opt in enumerate(remaining):
            for merit, draft in alternatives(base, opt, taken):
                added = draft.changes[-1]["action"] in ("enlist", "replace")
                search(draft, remaining[:i] + remaining[i+1:], taken | {opt.code} if added else taken,
                       (*scores, merit))

    search(update, options, set(), ())
    if best is None:
        raise RunStateError("无法形成完整选卡方案")
    return best
