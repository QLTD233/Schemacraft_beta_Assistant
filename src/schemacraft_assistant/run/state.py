"""一局自动脚本的运行状态（人格 / E.G.O. / 图式）。

对应游戏「图式构筑」的编队信息：每个罪人一个编入人格（可为空），
残片按罪人累计，取得人格后自动升同步；每个罪人最多 4 个 E.G.O. 槽位。

数据落在 JSON 临时文件里，路径见 :func:`default_path`。
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from ..app import paths
from .roster import catalog, resolve

RARITIES = ("zayin", "teth", "he", "waw")
COST_RANGE = (0, 6)
SYNC_LEVELS = (1, 2, 3, 4)
EGO_LEVELS = (1, 2, 3, 4, 5)
MAX_EGO_SLOTS = 4

# 1231 LimtoScenarioDials: cost 0、1、2、3、4+。旧记录缺 cost 时沿用原高费档。
_SYNC_COSTS = ((1, 1, 1), (1, 1, 2), (1, 2, 2), (2, 2, 2), (2, 3, 3))
_REFUNDS = ((0, 1, 1, 1), (0, 1, 1, 2), (0, 1, 2, 2), (0, 1, 2, 3), (0, 1, 3, 4))
SHARD_COST = dict(enumerate(_SYNC_COSTS[-1], 1))


def cost_band(cost: int | None) -> int:
    return min(4, max(0, cost)) if cost is not None else 4


def sync_costs(cost: int | None) -> tuple[int, int, int]:
    return _SYNC_COSTS[cost_band(cost)]


#: 每个图式的（最多出战, 最多持有）；第六图式同第五图式。
PLANE_CAPACITY: dict[int, tuple[int, int]] = {
    1: (5, 5),
    2: (6, 7),
    3: (7, 9),
    4: (8, 12),
    5: (8, 12),
    6: (8, 12),
}

SINNERS: tuple[tuple[str, str], ...] = (
    ("01", "李箱"),
    ("02", "浮士德"),
    ("03", "堂吉诃德"),
    ("04", "良秀"),
    ("05", "默尔索"),
    ("06", "鸿璐"),
    ("07", "希斯克利夫"),
    ("08", "以实玛利"),
    ("09", "罗佳"),
    ("10", "辛克莱"),
    ("11", "奥提斯"),
    ("12", "格里高尔"),
)

SINNER_NAMES: dict[str, str] = dict(SINNERS)


# 名册中 10101 至 11201 的十二张初始人格，不能仅凭 cost=0 判断。
LCB_IDS = frozenset(f"1{code}01" for code, _ in SINNERS)


def replacement_refund(
    identity_id: str | None, cost: int | None, sync: int, *, name: str | None = None
) -> int:
    """普通替换按换下人格的费用和同步等级返还。"""
    if sync not in SYNC_LEVELS:
        raise RunStateError("替换前同步等级必须是 1..4")
    return _REFUNDS[cost_band(cost)][sync - 1]


def check_cost(cost: int | None) -> None:
    if cost is None:
        return
    low, high = COST_RANGE
    if not isinstance(cost, int) or not low <= cost <= high:
        raise RunStateError(f"cost 必须是 {low}..{high} 或 null，收到 {cost!r}")

DEFAULT_DIR = paths.root() / "userdata" / "runs"
CURRENT_NAME = "current.json"


class RunStateError(ValueError):
    """运行状态不合法。"""


def default_dir() -> Path:
    """默认存放目录：环境变量 ``SCHEMACRAFT_RUN_DIR`` 优先。"""

    override = os.environ.get("SCHEMACRAFT_RUN_DIR")
    return Path(override) if override else DEFAULT_DIR


def default_path() -> Path:
    """当前一局的默认文件：``userdata/runs/current.json``。"""

    return default_dir() / CURRENT_NAME


def _now() -> str:
    return datetime.now().replace(microsecond=0).isoformat()


def _check_plane(plane: int) -> int:
    if plane not in PLANE_CAPACITY:
        raise RunStateError(f"图式编号必须是 1..6，收到 {plane!r}")
    return plane


@dataclass
class EgoSlot:
    """一个 E.G.O. 槽位。"""

    name: str | None = None
    rarity: str | None = None
    level: int | None = None

    @property
    def unknown(self) -> bool:
        return self.name == "unknown" and self.level is None

    @property
    def filled(self) -> bool:
        return self.name is not None and not self.unknown

    def mark_unknown(self) -> None:
        """诱惑可能增加或更换任意槽，不能断言该槽已持有或为空。"""
        self.name = "unknown"
        self.rarity = None
        self.level = None

    def set(self, name: str, rarity: str, level: int) -> None:
        name = name.strip()
        if not name:
            raise RunStateError("E.G.O. 名称不能为空")
        if rarity not in RARITIES:
            raise RunStateError(f"E.G.O. 稀有度必须是 {RARITIES}，收到 {rarity!r}")
        if level not in EGO_LEVELS:
            raise RunStateError(f"E.G.O. 等级必须是 1..5，收到 {level!r}")
        self.name, self.rarity, self.level = name, rarity, level

    def clear(self) -> None:
        self.name = self.rarity = self.level = None

    def to_dict(self) -> dict[str, Any]:
        return {"name": self.name, "rarity": self.rarity, "level": self.level}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> EgoSlot:
        slot = cls()
        if data.get("name") == "unknown" and data.get("rarity") is None and data.get("level") is None:
            slot.mark_unknown()
        elif data.get("name") is not None:
            slot.set(str(data["name"]), str(data["rarity"]), int(data["level"]))
        return slot


@dataclass
class IdentitySlot:
    """一个罪人编入的人格（可为空）。"""

    identity: str | None = None
    identity_id: str | None = None
    sync: int | None = None
    shards: int = 0
    active: bool = False
    cost: int | None = None
    sync_cap: int = 4

    def observe_generic(self) -> None:
        """确认现有人格只能收泛用残片，不能据此修改同步等级。"""
        if self.enlisted and self.sync == 3:
            self.sync_cap = 3
            self.shards = 0

    @property
    def enlisted(self) -> bool:
        return self.identity is not None

    @property
    def replacement_shards(self) -> int | None:
        """计算返还，不修改本局库存。"""
        if not self.enlisted or self.sync is None:
            return None
        return replacement_refund(self.identity_id, self.cost, self.sync, name=self.identity)

    @property
    def needed(self) -> int:
        """升到下一同步等级需要的残片；已满级返回 0。"""

        if self.sync is None or self.sync >= self.sync_cap:
            return 0
        return sync_costs(self.cost)[self.sync - 1]

    def enrol(
        self,
        identity: str,
        *,
        identity_id: str | None = None,
        sync: int | None = 1,
        cost: int | None = None,
    ) -> None:
        identity = identity.strip()
        if not identity:
            raise RunStateError("人格名称不能为空")
        if sync is not None and sync not in SYNC_LEVELS:
            raise RunStateError(f"同步等级必须是 1..4，收到 {sync!r}")
        check_cost(cost)
        self.sync_cap = 4
        self.identity, self.identity_id, self.sync = identity, identity_id, sync
        self.cost = cost

    def drop(self) -> None:
        self.sync_cap = 4
        self.identity = self.identity_id = self.sync = self.cost = None
        self.shards = 0
        self.active = False

    def set_cost(self, cost: int | None) -> None:
        check_cost(cost)
        self.cost = cost

    def add_shards(self, amount: int) -> int:
        """未持有人格或等级未知时累计。满级不再记账，兼容旧接口返回 0。"""

        if amount < 0:
            raise RunStateError("残片数量不能为负")
        if self.sync == self.sync_cap:
            return 0
        self.shards += amount
        if not self.enlisted or self.sync is None:
            return 0
        while self.promote():
            pass
        return 0

    def promote(self) -> bool:
        """消耗残片升同步；残片不够或已满级返回 False。"""

        if not self.enlisted or self.sync is None:
            return False
        if self.sync >= self.sync_cap:
            return False
        if self.shards < self.needed:
            return False
        self.shards -= self.needed
        self.sync += 1
        if self.sync == self.sync_cap:
            self.shards = 0
        return True

    def to_dict(self) -> dict[str, Any]:
        return {
            "identity": self.identity,
            "identity_id": self.identity_id,
            "sync": self.sync,
            "shards": self.shards,
            "active": self.active,
            "cost": self.cost,
            "needed": self.needed,
            "sync_cap": self.sync_cap,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> IdentitySlot:
        slot = cls(
            identity=data.get("identity"),
            identity_id=data.get("identity_id"),
            sync=data.get("sync"),
            shards=int(data.get("shards") or 0),
            active=bool(data.get("identity") and data.get("active", True)),
            cost=data.get("cost"),
            sync_cap=int(data.get("sync_cap", 4)),
        )
        if slot.sync is not None and slot.sync not in SYNC_LEVELS:
            raise RunStateError(f"同步等级必须是 1..4，收到 {slot.sync!r}")
        if slot.shards < 0:
            raise RunStateError("残片数量不能为负")
        if slot.sync_cap not in (3, 4) or (slot.sync_cap == 3 and slot.sync != 3):
            raise RunStateError("同步上限与本局记录不符")
        if slot.sync == slot.sync_cap:
            slot.shards = 0
        check_cost(slot.cost)
        return slot


@dataclass
class SinnerState:
    """一个罪人的全部状态。"""

    sinner: str
    name: str
    identity: IdentitySlot = field(default_factory=IdentitySlot)
    egos: list[EgoSlot] = field(default_factory=lambda: [EgoSlot() for _ in range(MAX_EGO_SLOTS)])

    def ego(self, slot: int) -> EgoSlot:
        if not 1 <= slot <= MAX_EGO_SLOTS:
            raise RunStateError(f"E.G.O. 槽位是 1..{MAX_EGO_SLOTS}，收到 {slot}")
        return self.egos[slot - 1]

    def set_ego(self, slot: int, name: str, rarity: str, level: int) -> None:
        key = resolve(self.sinner, name, rarity=rarity)
        self.ego(slot).set(catalog()[key]["name_zh"] if key else name, rarity, level)

    def clear_ego(self, slot: int) -> None:
        self.ego(slot).clear()

    def to_dict(self) -> dict[str, Any]:
        return {
            "sinner": self.sinner,
            "name": self.name,
            "identity": self.identity.to_dict(),
            "egos": [
                {**slot.to_dict(), "ego_id": resolve(self.sinner, slot.name, rarity=slot.rarity) or None}
                if slot.name and slot.rarity else slot.to_dict() for slot in self.egos
            ],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> SinnerState:
        state = cls(
            sinner=str(data["sinner"]),
            name=str(data.get("name") or SINNER_NAMES.get(str(data["sinner"]), "")),
            identity=IdentitySlot.from_dict(data.get("identity") or {}),
        )
        for index, raw in enumerate(data.get("egos") or []):
            if index < MAX_EGO_SLOTS:
                state.egos[index] = EgoSlot.from_dict(raw)
        return state


@dataclass
class RunState:
    """一局图式构筑的运行状态。"""

    plane: int
    sinners: dict[str, SinnerState]
    universal_shards: int = 0  # 仅保留旧存档字段，不参与结算
    run_id: str = ""
    priority_sinner: str | None = None
    priority_identity_id: str = ""
    events: list[dict[str, Any]] = field(default_factory=list)
    boss_pack_choices: dict[int, str] = field(default_factory=dict)
    created_at: str = field(default_factory=_now)
    updated_at: str = field(default_factory=_now)

    # ---- 构造 -------------------------------------------------------
    @classmethod
    def create(cls, plane: int = 1, *, run_id: str | None = None) -> RunState:
        plane = _check_plane(plane)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        state = cls(
            plane=plane,
            sinners={code: SinnerState(code, name) for code, name in SINNERS},
            run_id=run_id or f"run_{stamp}",
        )
        return state

    # ---- 查询 -------------------------------------------------------
    @property
    def capacity(self) -> tuple[int, int]:
        """(最多出战, 最多持有)。"""

        return PLANE_CAPACITY[self.plane]

    @property
    def squad_max(self) -> int:
        return self.capacity[0]

    @property
    def own_max(self) -> int:
        return self.capacity[1]

    @property
    def enlisted(self) -> list[SinnerState]:
        return [s for s in self.sinners.values() if s.identity.enlisted]

    @property
    def active(self) -> list[SinnerState]:
        return [s for s in self.sinners.values() if s.identity.enlisted and s.identity.active]

    def sinner(self, code: str) -> SinnerState:
        state = self.sinners.get(code)
        if state is None:
            raise RunStateError(f"没有这个罪人：{code!r}（应为 01..12）")
        return state

    @property
    def held_count(self) -> int:
        return len(self.enlisted)

    @property
    def active_count(self) -> int:
        return len(self.active)

    # ---- 修改 -------------------------------------------------------
    def set_plane(self, plane: int) -> None:
        self.plane = _check_plane(plane)
        self.validate()
        self.updated_at = _now()

    def enrol(
        self,
        code: str,
        identity: str,
        *,
        identity_id: str | None = None,
        sync: int | None = 1,
        active: bool = True,
        base_ego: str | None = None,
        cost: int | None = None,
    ) -> SinnerState:
        """编入人格；同一罪人已有别的 人格 时执行替换。

        首次领取保留提前获取的 E.G.O. 和残片，按入队等级结算。
        手动替换结算原人格返还，同步从 1 重新开始，
        旧人格的 E.G.O. 槽位全部清空。
        """

        target = self.sinner(code)
        slot = target.identity
        replacing = slot.enlisted
        if not replacing and self.held_count >= self.own_max:
            raise RunStateError(f"第 {self.plane} 图式最多持有 {self.own_max} 个人格")
        if active and not (replacing and slot.active) and self.active_count >= self.squad_max:
            if replacing:
                raise RunStateError(f"第 {self.plane} 图式最多出战 {self.squad_max} 个人格")
            active = False
        if not identity_id:
            identity_id = resolve(code, identity) or None
            if identity_id:
                identity = catalog()[identity_id]["name_zh"]
        if cost is None and identity_id and identity_id in catalog():
            cost = catalog()[identity_id]["cost"]
        refund = slot.replacement_shards if replacing else 0
        slot.enrol(identity, identity_id=identity_id, sync=1 if replacing else sync, cost=cost)
        slot.shards += refund or 0
        if replacing:
            for ego in target.egos:
                ego.clear()
        slot.add_shards(0)
        slot.active = active
        if base_ego and not target.egos[0].filled:
            target.set_ego(1, base_ego, "zayin", 1)
        self.validate()
        self.updated_at = _now()
        return target

    def replace_temptation(
        self, code: str, identity: str, identity_id: str, sync: int | None, cost: int,
    ) -> None:
        """诱惑替换后，该罪人的所有 E.G.O 槽位都需要重新确认。"""
        member = self.sinner(code)
        if not member.identity.enlisted:
            raise RunStateError("诱惑替换需要已编入的人格")
        member.identity.enrol(identity, identity_id=identity_id, sync=sync, cost=cost)
        if sync == 4:
            member.identity.shards = 0
        for ego in member.egos:
            ego.mark_unknown()
        self.validate()
        self.updated_at = _now()

    def set_cost(self, code: str, cost: int | None) -> None:
        target = self.sinner(code)
        if not target.identity.enlisted:
            raise RunStateError("还没有编入人格，无法设置 cost")
        target.identity.set_cost(cost)
        self.updated_at = _now()

    def drop(self, code: str) -> None:
        """删掉这个罪人的人格（同步、残片、E.G.O. 一并清空）。"""

        target = self.sinner(code)
        target.identity.drop()
        for ego in target.egos:
            ego.clear()
        self.updated_at = _now()

    def set_active(self, code: str, active: bool) -> None:
        target = self.sinner(code)
        if active and not target.identity.enlisted:
            raise RunStateError("还没有编入人格")
        target.identity.active = active
        self.validate()
        self.updated_at = _now()

    def add_shards(self, code: str, amount: int) -> int:
        """自动结算个人残片，兼容旧接口返回 0。"""

        self.sinner(code).identity.add_shards(amount)
        self.updated_at = _now()
        return 0

    def promote(self, code: str) -> bool:
        changed = self.sinner(code).identity.promote()
        if changed:
            self.updated_at = _now()
        return changed

    def set_ego(self, code: str, slot: int, name: str, rarity: str, level: int) -> None:
        self.sinner(code).set_ego(slot, name, rarity, level)
        self.updated_at = _now()

    def clear_ego(self, code: str, slot: int) -> None:
        self.sinner(code).clear_ego(slot)
        self.updated_at = _now()

    def validate(self) -> None:
        if self.active_count > self.squad_max:
            raise RunStateError(
                f"第 {self.plane} 图式最多出战 {self.squad_max} 个人格，当前 {self.active_count}"
            )
        if self.held_count > self.own_max:
            raise RunStateError(
                f"第 {self.plane} 图式最多持有 {self.own_max} 个人格，当前 {self.held_count}"
            )
        if self.universal_shards < 0:
            raise RunStateError("通用残片不能为负")

    # ---- 序列化 -----------------------------------------------------
    def to_dict(self) -> dict[str, Any]:
        return {
            "version": 1,
            "events": self.events,
            "run_id": self.run_id,
            "priority_sinner": self.priority_sinner,
            "priority_identity_id": self.priority_identity_id,
            "boss_pack_choices": {str(k): v for k, v in self.boss_pack_choices.items()},
            "plane": self.plane,
            "capacity": {"squad": self.squad_max, "owned": self.own_max},
            "universal_shards": self.universal_shards,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "sinners": [s.to_dict() for s in self.sinners.values()],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> RunState:
        sinners: dict[str, SinnerState] = {}
        for raw in data.get("sinners") or []:
            index = SinnerState.from_dict(raw)
            sinners[index.sinner] = index
        for code, name in SINNERS:
            sinners.setdefault(code, SinnerState(code, name))
        run = cls(
            plane=_check_plane(int(data.get("plane", 1))),
            sinners=sinners,
            universal_shards=int(data.get("universal_shards") or 0),
            run_id=str(data.get("run_id") or ""),
            priority_sinner=data.get("priority_sinner"),
            priority_identity_id=str(data.get("priority_identity_id") or ""),
            events=list(data.get("events") or []),
            boss_pack_choices={int(k): str(v) for k, v in (data.get("boss_pack_choices") or {}).items()},
            created_at=str(data.get("created_at") or _now()),
            updated_at=str(data.get("updated_at") or _now()),
        )
        run.validate()
        return run

    def save(self, path: Path | None = None) -> Path:
        target = Path(path) if path else default_path()
        target.parent.mkdir(parents=True, exist_ok=True)
        self.validate()
        tmp = target.with_suffix(target.suffix + ".tmp")
        tmp.write_text(json.dumps(self.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(target)
        return target

    @classmethod
    def load(cls, path: Path | None = None) -> RunState:
        source = Path(path) if path else default_path()
        if not source.exists():
            raise RunStateError(f"找不到运行状态文件：{source}（先运行 run new）")
        data = json.loads(source.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise RunStateError(f"运行状态文件格式不对：{source}")
        return cls.from_dict(data)

    # ---- 展示 -------------------------------------------------------
    def summary(self) -> str:
        lines = [
            f"本局 {self.run_id}｜第 {self.plane} 图式",
            f"出战 {self.active_count}/{self.squad_max}，持有 {self.held_count}/{self.own_max}",
        ]
        for code, name in SINNERS:
            state = self.sinners[code]
            ident = state.identity
            if ident.enlisted:
                flag = "出战" if ident.active else "待命"
                need = f"{ident.shards}/{ident.needed}" if ident.needed else f"{ident.shards}/满"
                if ident.sync is None:
                    need = f"{ident.shards}/待确认"
                cost = "?" if ident.cost is None else f"{ident.cost}费"
                body = f"{ident.identity}（{cost}，同步 {ident.sync}，残片 {need}，{flag}）"
            else:
                body = f"未编入（残片 {ident.shards}）" if ident.shards else "—"
            egos = [
                f"{index + 1}:unknown" if slot.unknown else f"{index + 1}:{slot.name}/{slot.rarity}/{slot.level}"
                for index, slot in enumerate(state.egos)
                if slot.filled or slot.unknown
            ]
            lines.append(f"  {code} {name}: {body}" + (f"  EGO[{'，'.join(egos)}]" if egos else ""))
        return "\n".join(lines)
