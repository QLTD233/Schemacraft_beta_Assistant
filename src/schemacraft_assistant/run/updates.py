"""按最终决策一次写入，存档变化时停止执行。"""

from __future__ import annotations

import json
from collections.abc import Callable
from copy import deepcopy
from typing import Any

from ..capture.recovery import progress_lock
from ..flow.formation import TeamState
from . import state as storage
from .roster import base_ego, catalog
from .state import RARITIES, RunState, RunStateError, _now, default_dir


def current() -> RunState | None:
    return RunState.load() if storage.default_path().is_file() else None


def formation_members(state: RunState) -> list[Any]:
    from ..flow.elite import identity_scores, load_elite_weights
    from ..flow.formation import Member

    scores, _ = identity_scores(load_elite_weights(acquisition=False).ranked(state.priority_identity_id))
    return [
        Member(
            int(m.sinner),
            m.identity.cost or 0,
            scores.get(m.identity.identity_id or "", 0),
            m.identity.identity or m.name,
        )
        for m in state.enlisted
    ]


def recorded_team(state: RunState) -> TeamState:
    """人格变动只刷新成员。前排顺序以本局最后一次成功编队为准，兼容旧版清空的缓存。"""
    team = TeamState(plane=state.plane, members=formation_members(state))
    for event in reversed(state.events):
        if event.get("source") != "formation":
            continue
        for change in event.get("changes", []):
            if change.get("front"):
                team.order = [int(n) for n in change["front"]]
                team.formed_front = len(team.order)
                team.formed_plane = int(event["plane"])
                team.formed = True
                return team
    path = default_dir() / "team_state.json"
    if path.is_file():
        data = json.loads(path.read_text(encoding="utf8"))
        if data.get("run_id") == state.run_id and data.get("formed"):
            saved = TeamState.from_dict(data)
            saved.plane, saved.members = team.plane, team.members
            return saved
    return team


def reset_formation(state: RunState) -> None:
    data = recorded_team(state).to_dict()
    data["run_id"] = state.run_id
    path = default_dir() / "team_state.json"
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf8")
    tmp.replace(path)


class Update:
    def __init__(self, state: RunState, source: str):
        self.before = state.to_dict()
        self.state = deepcopy(state)
        self.source = source
        self.changes: list[dict[str, Any]] = []
        self.refresh = False

    def growth(self, code: str, cid: str, *, spend: bool = False) -> None:
        slot = self.state.sinner(code).identity
        if not cid or slot.identity_id != cid or slot.sync is None or slot.sync >= slot.sync_cap:
            raise RunStateError("成长目标与记录不符或等级未知")
        slot.sync += 1
        if spend or slot.sync == 4:
            slot.shards = 0
        self.changes.append({"sinner": code, "id": cid, "sync": slot.sync, "shards": slot.shards})

    def shards(self, code: str, amount: int) -> None:
        self.state.add_shards(code, amount)
        slot = self.state.sinner(code).identity
        self.changes.append({"sinner": code, "added": amount, "sync": slot.sync, "shards": slot.shards})

    def identity(self, cid: str, level: int | None, *, old: str = "", exchange: bool = False) -> None:
        item = catalog().get(cid)
        if not item or not cid.startswith("1"):
            raise RunStateError("人格编号未知")
        code = item["sinner"]
        slot = self.state.sinner(code).identity
        refund = 0
        if old:
            if not slot.enlisted or slot.identity_id != old or cid == old:
                raise RunStateError("替换前人格与本局记录不符")
            if exchange:
                # 精锐第一项继承原同步等级，但仍按换下人格的费用和等级返还。
                level = slot.sync
            returned = slot.replacement_shards
            if level is None or returned is None:
                raise RunStateError("未核对替换等级")
            refund = returned
            slot.shards += refund
            slot.enrol(item["name_zh"], identity_id=cid, cost=item["cost"], sync=level)
            if level == 4:
                slot.shards = 0
            slot.add_shards(0)
        else:
            if slot.enlisted or exchange:
                raise RunStateError("已有人格或无法确认替换对象")
            base = base_ego(code)
            self.state.enrol(
                code,
                item["name_zh"],
                identity_id=cid,
                sync=level,
                cost=item["cost"],
                base_ego=base[0] if base else None,
            )
            if level == 4:
                slot.shards = 0
        self.refresh = True
        self.changes.append({"sinner": code, "id": cid, "old": old, "refund": refund,
                             "sync": slot.sync, "shards": slot.shards})

    def elite_replacement(self, cid: str, old: str, old_level: int | None, new_level: int) -> None:
        """第二项同罪人替换。仅在预写副本校正左卡，用右卡等级结算普通替换。"""
        if not old or not cid or old[1:3] != cid[1:3]:
            raise RunStateError("精锐替换对象不符")
        slot = self.state.sinner(cid[1:3]).identity
        if slot.identity_id != old or cid == old:
            raise RunStateError("精锐替换前人格与本局记录不符")
        recorded = slot.sync
        observed = old_level if old_level is not None else recorded
        if observed not in (1, 2, 3, 4) or new_level not in (1, 2, 3, 4):
            raise RunStateError("精锐替换同步等级未确认")
        slot.sync = observed
        self.identity(cid, new_level, old=old)
        self.changes[-1].update(action="replace", recorded_sync=recorded, old_sync=observed,
                                initial_sync=new_level)

    def ego(self, eid: str) -> None:
        item = catalog().get(eid)
        if not item or not eid.startswith("2"):
            raise RunStateError("E.G.O 编号未知")
        code, rarity = item["sinner"], item["rarity"]
        index = RARITIES.index(rarity) + 1
        self.state.set_ego(code, index, item["name_zh"], rarity, 1)
        self.changes.append({"sinner": code, "ego_id": eid, "slot": index})

    def formation(self, order: list[int]) -> None:
        codes = {f"{n:02d}" for n in order}
        if len(codes) != len(order) or not codes or any(not self.state.sinner(c).identity.enlisted for c in codes):
            raise RunStateError("编队名单无法与本局对应")
        for m in self.state.enlisted:
            m.identity.active = m.sinner in codes
        self.changes.append({"front": order})

    @progress_lock()
    def commit(self, log: Callable[[str], None] = print, *, pending: bool = False) -> bool:
        latest = current()
        if not self.changes or not latest or latest.to_dict() != self.before:
            log(f"{self.source} 未写入，记录已变化或没有有效变动")
            return False
        self.state.updated_at = _now()
        self.state.events.append(
            {"source": self.source, "plane": self.state.plane, "time": self.state.updated_at, "changes": self.changes}
        )
        if pending:
            from .journal import prepare
            prepare(self.state, self.source)
        self.state.save()
        if self.refresh:
            reset_formation(self.state)
        log(f"已记录 {self.source} {self.changes}")
        return True


def battle(result: str, remaining: int, kind: str, log: Callable[[str], None]) -> None:
    state = current()
    if not state:
        return
    detail = {
        "outcome": result,
        "remaining": remaining,
        "encounter": kind,
        "roster": [m.identity.identity_id for m in state.enlisted],
    }
    update = Update(state, "battle")
    update.changes.append(detail)
    update.commit(log)
