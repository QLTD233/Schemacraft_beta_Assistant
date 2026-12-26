"""选人界面（4_1）的选队计划与页面模拟。

游戏里观察到的行为：

* 人格列表按 ``cost`` 从高到低排，页面默认停在最上方，往下滚能看低 cost；
* 点掉一张卡后，剩下的列表重新排序，最贵的可选项回到最上面（滚动归位）；
* 经费初始 6，选人扣 ``cost``；「构筑开始 N/4」的 N 是已选人数；
* 一个人格只算一张卡，同一罪人可以换别的卡，但槽位是罪人级的。

这个模块只做「计划 + 模拟」：给一份名册和队伍，算出每一步点哪张卡、
滚几行、经费怎么变，并落成一份单次脚本的 session JSON。
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from ..app import paths

SCHEMA = "schemacraft.selection/1"

ROOT = paths.root()
ROSTER_DIR = ROOT / "data" / "roster" / "identities"

ROWS = 2  # 一屏能看到的卡片行数
COLS = 4  # 一行的卡片数
DEFAULT_BUDGET = 6
DEFAULT_CAPACITY = 4


class SelectionError(ValueError):
    """名册/队伍/经费不满足条件。"""


@dataclass(frozen=True)
class Card:
    identity_id: str
    sinner: str
    name: str
    cost: int
    aliases: tuple[str, ...] = field(default=(), compare=False)

    def to_dict(self) -> dict[str, Any]:
        return {"id": self.identity_id, "sinner": self.sinner, "name": self.name, "cost": self.cost}


@dataclass
class Pick:
    card: Card
    scroll_rows: int = 0
    budget_before: int = 0
    budget_after: int = 0
    slot_after: int = 0

    def to_dict(self) -> dict[str, Any]:
        data = self.card.to_dict()
        data.update(
            scroll_rows=self.scroll_rows,
            budget_before=self.budget_before,
            budget_after=self.budget_after,
            slot_after=self.slot_after,
        )
        return data


@dataclass
class TeamPlan:
    required: Card | None
    picks: list[Pick] = field(default_factory=list)
    start_budget: int = DEFAULT_BUDGET
    budget_left: int = DEFAULT_BUDGET
    capacity: int = DEFAULT_CAPACITY
    team: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return len(self.picks) == self.capacity and self.budget_left >= 0

    def describe(self) -> str:
        lines = [f"经费 {self.start_budget} → {self.budget_left}，队伍 {len(self.picks)}/{self.capacity}"]
        for index, pick in enumerate(self.picks, start=1):
            card = pick.card
            lines.append(
                f"  {index}. [{card.sinner}] {card.name}（cost {card.cost}）"
                f" 滚动 {pick.scroll_rows} 行  经费 {pick.budget_before}→{pick.budget_after}"
            )
        return "\n".join(lines)


def load_catalog(root: Path | None = None) -> dict[str, list[Card]]:
    """读取 ``data/roster/identities``，按罪人分组、按 cost 降序。"""

    from .roster import names

    directory = root or ROSTER_DIR
    files = sorted(directory.glob("*.json"))
    if not files:
        raise SelectionError(f"名册为空：{directory}")
    catalog: dict[str, list[Card]] = {}
    for path in files:
        data: Any = json.loads(path.read_text(encoding="utf-8"))
        sinner = str(data.get("sinner_index") or path.stem.split("_")[0])
        cards = [
            Card(
                identity_id=str(item.get("id") or ""),
                sinner=sinner,
                name=str(item.get("name_zh") or "").strip(),
                cost=int(item.get("cost") or 0),
                aliases=names(item),
            )
            for item in data.get("items") or []
            if str(item.get("name_zh") or "").strip()
        ]
        catalog[sinner] = sorted(cards, key=lambda card: (-card.cost, card.identity_id))
    return catalog


def sinner_names(root: Path | None = None) -> dict[str, str]:
    """03 → 堂吉诃德。"""

    directory = root or ROSTER_DIR
    names: dict[str, str] = {}
    for path in sorted(directory.glob("*.json")):
        data: Any = json.loads(path.read_text(encoding="utf-8"))
        names[str(data.get("sinner_index") or path.stem.split("_")[0])] = str(data.get("sinner_zh") or "")
    return names


def find_card(
    catalog: dict[str, list[Card]], sinner: str, name: str, *, required: bool = True
) -> Card:
    cards = catalog.get(sinner)
    if not cards:
        raise SelectionError(f"名册里没有罪人 {sinner}")
    needle = "".join(name.split()).lower()
    exact = [card for card in cards if any("".join(n.split()).lower() == needle
                                      for n in (card.name, *card.aliases))]
    if exact:
        return exact[0]
    partial = [card for card in cards if needle and needle in "".join(card.name.split()).lower()]
    if len(partial) == 1:
        return partial[0]
    if partial:
        names = "、".join(card.name for card in partial[:6])
        raise SelectionError(f"「{name}」在罪人 {sinner} 下匹配到多张：{names}")
    if required:
        raise SelectionError(f"罪人 {sinner} 没有名字含「{name}」的人格")
    return cards[0]


def choose_next(cards: list[Card], budget: int) -> Card | None:
    """在 ``cost <= budget`` 里挑最贵的；正好等于经费的优先。"""

    affordable = [card for card in cards if card.cost <= budget]
    if not affordable:
        return None
    exact = [card for card in affordable if card.cost == budget]
    pool = exact or affordable
    return sorted(pool, key=lambda card: (-card.cost, card.identity_id))[0]


def parse_team(items: list[str]) -> list[tuple[str, str | None]]:
    """把 ``["03", "02:LCB 罪人"]`` 解析成 ``[(sinner, name|None), ...]``，保留顺序。"""

    parsed: list[tuple[str, str | None]] = []
    for item in items:
        text = item.strip()
        if not text:
            continue
        sinner, _, name = text.partition(":")
        parsed.append((sinner.strip(), name.strip() or None))
    return parsed


def plan_team(
    catalog: dict[str, list[Card]],
    *,
    team: list[str],
    required_sinner: str | None = None,
    required_name: str | None = None,
    priority_sinner: str | None = None,
    priority_name: str | None = None,
    budget: int = DEFAULT_BUDGET,
    capacity: int = DEFAULT_CAPACITY,
) -> TeamPlan:
    """先选优先人格，再按队伍顺序选其余人格。

    游戏里先点先占位，所以「优先人格」必须第一个点（占 slot 1），
    保证它一定拿得到；剩下的按 ``team`` 里的相对顺序接着点，
    这样预算优先留给“下一个该拿的高 cost 人格”。
    ``required`` 是旧参数，等价于“必须拿下的那张卡”，也会被第一个选中。
    """

    if budget < 0 or capacity <= 0:
        raise SelectionError("经费/容量不合法")
    slots = parse_team(team)
    if len(slots) != capacity:
        raise SelectionError(f"队伍需要 {capacity} 个罪人，实际给了 {len(slots)} 个：{team}")
    sinners = [sinner for sinner, _ in slots]
    if len(set(sinners)) != len(sinners):
        raise SelectionError(f"队伍里有重复罪人：{sinners}")
    for label, sinner in (("优先", priority_sinner), ("必须", required_sinner)):
        if sinner and sinner not in sinners:
            raise SelectionError(f"{label}的罪人 {sinner} 不在队伍里：{sinners}")

    wish: dict[str, str] = {sinner: name for sinner, name in slots if name}
    if required_sinner and required_name:
        wish[required_sinner] = required_name
    if priority_sinner and priority_name:
        wish[priority_sinner] = priority_name

    first_sinner = priority_sinner or required_sinner
    plan = TeamPlan(required=None, start_budget=budget, budget_left=budget, capacity=capacity, team=sinners)
    order: list[str] = []
    if first_sinner:
        order.append(first_sinner)
    order.extend(sinner for sinner in sinners if sinner != first_sinner)

    for sinner in order:
        name = wish.get(sinner)
        card = find_card(catalog, sinner, name) if name else choose_next(catalog.get(sinner, []), plan.budget_left)
        if card is None:
            raise SelectionError(f"罪人 {sinner} 没有 cost≤{plan.budget_left} 的卡")
        if card.cost > plan.budget_left:
            raise SelectionError(f"「{card.name}」要 {card.cost}，经费只剩 {plan.budget_left}")
        _take(plan, catalog, card)
        if sinner == first_sinner:
            plan.required = card
    if len(plan.picks) < capacity:  # pragma: no cover - 循环按容量给满
        raise SelectionError(f"只凑到 {len(plan.picks)}/{capacity} 人")
    return plan


def _take(plan: TeamPlan, catalog: dict[str, list[Card]], card: Card) -> None:
    index = len(plan.picks)
    before = plan.budget_left
    scroll = scroll_for(catalog.get(card.sinner, [card]), card, before)
    plan.budget_left = before - card.cost
    plan.picks.append(
        Pick(
            card=card,
            scroll_rows=scroll,
            budget_before=before,
            budget_after=plan.budget_left,
            slot_after=index + 1,
        )
    )


def scroll_for(cards: list[Card], card: Card, budget: int) -> int:
    """卡片在「可选列表」里的位置 → 需要向下滚几行才能让它出现在最后一屏。

    游戏会把当前经费买得起的人格排在前面（点完一张后最贵的可选项回到最上面），
    所以位置按 ``cost <= budget`` 的子集算；买不起的卡不算进滚动。
    """

    selectable = [item for item in cards if item.cost <= budget]
    order = sorted(selectable, key=lambda item: (-item.cost, item.identity_id))
    try:
        index = order.index(card)
    except ValueError:
        return 0
    return max(0, index // COLS - (ROWS - 1))


def session(plan: TeamPlan, *, scenario: str = "", plane: int = 1, run_id: str = "", notes: str = "") -> dict[str, Any]:
    """单次脚本的基础信息（选队阶段）。"""

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    return {
        "schema": SCHEMA,
        "run_id": run_id or f"run_{stamp}",
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "scenario": scenario,
        "plane": plane,
        "screens": {"select": "4_1"},
        "capacity": plan.capacity,
        "budget": {"start": plan.start_budget, "left": plan.budget_left},
        "required": plan.required.to_dict() if plan.required else None,
        "team": list(plan.team),
        "picks": [pick.to_dict() for pick in plan.picks],
        "result": {
            "team_size": len(plan.picks),
            "budget_left": plan.budget_left,
            "ok": plan.ok,
        },
        "notes": notes,
    }


def save_initial_run(data: dict[str, Any], *, pending: bool = False) -> Path:
    """选人完成后，在点击构筑开始前初始化 current.json。"""
    from .roster import base_ego
    from .state import RunState

    picks = data["picks"]
    if not data["result"]["ok"] or not picks or len({p["sinner"] for p in picks}) != data["capacity"]:
        raise SelectionError("选人记录不完整或有重复罪人")
    state = RunState.create(plane=data["plane"], run_id=data["run_id"])
    state.priority_sinner = data.get("priority_sinner")
    for pick in picks:
        if pick["sinner"] == state.priority_sinner:
            state.priority_identity_id = pick["id"]
        base = base_ego(pick["sinner"])
        state.enrol(
            pick["sinner"], pick["name"], identity_id=pick["id"], cost=pick["cost"],
            base_ego=base[0] if base else None,
        )
    from .updates import reset_formation

    state.events.append({"source": "entry", "plane": state.plane, "time": state.created_at,
                         "changes": [{"sinner": p["sinner"], "id": p["id"]} for p in picks]})
    if pending:
        from .journal import prepare
        prepare(state, "entry")
    result = state.save()
    reset_formation(state)
    return result


def write_session(data: dict[str, Any], path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


__all__ = [
    "SCHEMA",
    "Card",
    "Pick",
    "SelectionError",
    "TeamPlan",
    "choose_next",
    "find_card",
    "load_catalog",
    "plan_team",
    "save_initial_run",
    "scroll_for",
    "session",
    "sinner_names",
    "write_session",
]
