"""卡包选内容的权重策略：人格权重（0-9）+ 同权重优先级、E.G.O 优先级。

JSON 格式（``schemacraft.pack-weights/1``）::

    {
      "schema": "schemacraft.pack-weights/1",
      "name": "default",
      "identities": [{"id": "10315", "weight": 6}, ...],
      "egos": [{"id": "20101"}, ...]
    }

- ``identities`` 按优先级排列（权重高的在前；同权重按列表顺序）。
- ``egos`` 按优先级排列。
- ``ego_priority``：高级设置里勾选“优先选取”的 E.G.O id（可选字段，旧文件没有也能读）。
  同一罪人同一稀有度最多只能勾选一个。
- 旧文件缺少的条目在读取时用默认值补齐（人格权重 = cost 并追加到对应权重组末尾、
  E.G.O 追加到末尾），所以新版本新增人格/E.G.O 后旧策略文件仍可使用，保存时补全。
- 随脚本分发的默认模板 ``data/strategy/base/default.json`` 更新规则不同：新增人格
  按顺序插到对应 cost 组最前面，新增 E.G.O 插到对应稀有度组最前面。
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from ..run.state import SINNERS

STATUS_PACKS = ("烧伤", "流血", "震颤", "破裂", "沉沦", "呼吸法", "充能")
FACTION_PACKS = (
    "H公司", "LCB", "L公司", "蜘蛛巢", "西西弗", "N公司", "W公司", "剑契组", "六协会",
    "Cinq协会", "Zwei协会", "黑云会", "LCE", "R公司", "拉·曼却领", "Seven协会", "技术解放联盟",
    "Dieci协会", "し协会", "环指", "臼齿事务所", "中指", "T公司", "黎明事务所", "楔子事务所",
    "埃德加家族", "呼啸山庄", "玫瑰扳手工坊", "裴廓德号", "拇指", "食指",
)
PACK_NAMES = STATUS_PACKS + FACTION_PACKS + tuple(name for _, name in SINNERS)


def pack_order(names: list[str]) -> list[str]:
    return list(dict.fromkeys([x for x in names if x in PACK_NAMES] + list(PACK_NAMES)))


SCHEMA = "schemacraft.pack-weights/1"
WEIGHT_MIN = 0
WEIGHT_MAX = 9
STANDARD = "【默认】通用"
BLACK_DON = "【默认】黑堂挂机"


def is_builtin(name: str) -> bool:
    return name.startswith("【默认】")



def upgrade_value(plane: int, gain: int, new_weight: int) -> float:
    """人格权重提升折为个人残片。独立工具未传层数时保持原来的 1:1。"""
    if plane < 1:
        return float(gain)
    stage = (0.5, 0.75, 1.0, 2.0, 3.0)[min(plane, 5) - 1]
    tier = 0.75 if new_weight <= 4 else 1.0 if new_weight <= 6 else 1.25 if new_weight == 7 else 1.5
    return gain * stage * tier


class StrategyError(ValueError):
    """策略文件不合法。"""


@dataclass
class IdentityWeight:
    identity_id: str
    weight: int


@dataclass
class PackWeights:
    name: str = "default"
    identities: list[IdentityWeight] = field(default_factory=list)
    egos: list[str] = field(default_factory=list)
    ego_priority: list[str] = field(default_factory=list)

    packs: list[str] = field(default_factory=list)
    reserve_shards: bool = False
    # 本局尚未领取专属包的目标，仅运行时填入。
    pending_targets: frozenset[str] = frozenset()
    # 实际出战顺序不受专属包暂缓策略影响，不写入配置。
    formation_order: tuple[str, ...] = ()

    # ---------- 序列化 ----------
    def to_dict(self) -> dict[str, Any]:
        return {
            "schema": SCHEMA,
            "name": self.name,
            "packs": self.packs,
            "reserve_shards": self.reserve_shards,
            "identities": [
                {"id": item.identity_id, "weight": int(item.weight)}
                for item in self.identities
            ],
            "egos": [{"id": ego_id} for ego_id in self.egos],
            "ego_priority": [{"id": ego_id} for ego_id in self.ego_priority],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> PackWeights:
        if not isinstance(data, dict):
            raise StrategyError("策略文件内容不是对象")
        schema = data.get("schema")
        if schema not in (None, "", SCHEMA):
            raise StrategyError(f"策略文件版本不认识：{schema!r}")
        weights = cls(name=str(data.get("name") or "default"))
        for raw in data.get("identities") or []:
            if not isinstance(raw, dict):
                continue
            ident = str(raw.get("id") or "").strip()
            if not ident:
                continue
            try:
                weight = int(raw.get("weight", 0))
            except (TypeError, ValueError):
                weight = 0
            weights.identities.append(IdentityWeight(ident, _clamp(weight)))
        for raw in data.get("egos") or []:
            ident = str(raw.get("id") if isinstance(raw, dict) else raw or "").strip()
            if ident:
                weights.egos.append(ident)
        for raw in data.get("ego_priority") or []:
            ident = str(raw.get("id") if isinstance(raw, dict) else raw or "").strip()
            if ident:
                weights.ego_priority.append(ident)
        names = data.get("packs")
        if isinstance(names, list) and any(name in PACK_NAMES for name in names):
            weights.packs = pack_order(names)
        weights.reserve_shards = data.get("reserve_shards") is True
        weights.normalize()
        return weights

    # ---------- 规范化 ----------
    def normalize(self) -> None:
        """去重、夹紧权重、按权重降序稳定排序。"""
        seen: set[str] = set()
        items: list[IdentityWeight] = []
        for item in self.identities:
            if item.identity_id in seen:
                continue
            seen.add(item.identity_id)
            items.append(IdentityWeight(item.identity_id, _clamp(item.weight)))
        items.sort(key=lambda item: -item.weight)
        self.identities = items
        egos: list[str] = []
        seen_ego: set[str] = set()
        for ego_id in self.egos:
            if ego_id not in seen_ego:
                seen_ego.add(ego_id)
                egos.append(ego_id)
        self.egos = egos
        priority: list[str] = []
        seen_priority: set[str] = set()
        for ego_id in self.ego_priority:
            if ego_id in seen_ego and ego_id not in seen_priority:
                seen_priority.add(ego_id)
                priority.append(ego_id)
        self.ego_priority = priority

    def merge_roster(
        self,
        roster: list[tuple[str, int]],
        egos: list[str],
    ) -> None:
        """补全名册里有、策略里没有的条目（旧文件适配新版本）。

        ``roster`` 是 ``(id, cost)`` 列表（默认权重 = cost），``egos`` 是 ego id 列表。
        """
        known = {item.identity_id for item in self.identities}
        for ident, cost in roster:
            if ident and ident not in known:
                self.identities.append(IdentityWeight(ident, _clamp(cost)))
        known_ego = set(self.egos)
        for ego_id in egos:
            if ego_id and ego_id not in known_ego:
                self.egos.append(ego_id)
        self.normalize()

    def ranked(self, priority_id: str, deferred: frozenset[str] = frozenset()) -> PackWeights:
        """生成生效顺序。置顶及同档暂缓不写回用户的原始排序。"""
        items = [IdentityWeight(i.identity_id, WEIGHT_MAX if i.identity_id == priority_id else i.weight)
                 for i in self.identities]
        items.sort(key=lambda i: (-i.weight, i.identity_id != priority_id))
        order = tuple(i.identity_id for i in items)
        items.sort(key=lambda i: (-i.weight, i.identity_id != priority_id, i.identity_id in deferred))
        return replace(self, identities=items, pending_targets=deferred, formation_order=order)

    def distinct_targets(self, priority_id: str, sinners: dict[str, str]) -> list[IdentityWeight]:
        """从原始权重顺序取三名不同罪人的首选人格，排除开局优先罪人。"""
        seen = {sinners.get(priority_id)}
        result = []
        for item in self.identities:
            code = sinners.get(item.identity_id)
            if not code or code in seen:
                continue
            seen.add(code)
            result.append(item)
            if len(result) == 3:
                break
        return result

    # ---------- 编辑 ----------
    def weight_of(self, identity_id: str) -> int | None:
        for item in self.identities:
            if item.identity_id == identity_id:
                return item.weight
        return None

    def set_weight(self, identity_id: str, weight: int) -> None:
        weight = _clamp(weight)
        target: IdentityWeight | None = None
        rest: list[IdentityWeight] = []
        for item in self.identities:
            if item.identity_id == identity_id and target is None:
                item.weight = weight
                target = item
            else:
                rest.append(item)
        if target is None:
            self.identities.append(IdentityWeight(identity_id, weight))
        else:
            rest.append(target)
        self.identities = rest
        self.normalize()

    def move_identity(self, identity_id: str, target_index: int) -> None:
        """在同一权重分组内移动；跨权重会被夹到目标权重组的边界。"""
        index = self.index_of(identity_id)
        if index is None:
            return
        item = self.identities[index]
        start, end = self.weight_group(index)
        target_index = max(start, min(end - 1, target_index))
        if target_index == index:
            return
        self.identities.pop(index)
        self.identities.insert(target_index, item)
        self.normalize()

    def move_ego(self, ego_id: str, target_index: int) -> None:
        if ego_id not in self.egos:
            return
        index = self.egos.index(ego_id)
        target_index = max(0, min(len(self.egos) - 1, target_index))
        if target_index == index:
            return
        self.egos.pop(index)
        self.egos.insert(target_index, ego_id)

    def is_ego_priority(self, ego_id: str) -> bool:
        return ego_id in self.ego_priority

    def set_ego_priority(
        self,
        ego_id: str,
        enabled: bool,
        exclusive: tuple[str, ...] = (),
    ) -> None:
        """勾选/取消“优先选取”；``exclusive`` 是同罪人同稀有度的其他 E.G.O（互斥）。"""

        if enabled:
            self.ego_priority = [
                item
                for item in self.ego_priority
                if item not in exclusive and item != ego_id
            ]
            if ego_id in self.egos:
                self.ego_priority.append(ego_id)
        else:
            self.ego_priority = [item for item in self.ego_priority if item != ego_id]
        self.normalize()

    # ---------- 查询 ----------
    def index_of(self, identity_id: str) -> int | None:
        for index, item in enumerate(self.identities):
            if item.identity_id == identity_id:
                return index
        return None

    def weight_group(self, index: int) -> tuple[int, int]:
        """返回 index 所在权重分组的 ``[start, end)``。"""
        if not (0 <= index < len(self.identities)):
            return 0, 0
        weight = self.identities[index].weight
        start = index
        while start > 0 and self.identities[start - 1].weight == weight:
            start -= 1
        end = index + 1
        while end < len(self.identities) and self.identities[end].weight == weight:
            end += 1
        return start, end


def _clamp(weight: int) -> int:
    return max(WEIGHT_MIN, min(WEIGHT_MAX, int(weight)))


# ---------- 读写 ----------
PARTS = {"identities": ("identities",), "egos": ("egos", "ego_priority"), "packs": ("packs", "reserve_shards")}


def strategy_dir(root: Path, kind: str = "identities") -> Path:
    if kind not in PARTS:
        raise StrategyError("未知策略类型")
    return root / "data" / "strategy" / "weights" / kind


def base_dir(root: Path) -> Path:
    """随脚本分发的“基础配置”目录（与用户权重目录分开，避免 default 互相串）。"""

    return root / "data" / "strategy" / "base"


def base_weights_path(root: Path, name: str = "default") -> Path:
    return base_dir(root) / f"{name}.json"


def load_base_weights(
    root: Path,
    name: str,
    roster: list[tuple[str, int]],
    egos: list[str],
) -> PackWeights:
    """新建/首次打开时拉取基础配置：优先读 base/default.json，没有则按名册生成。"""

    path = base_dir(root) / "default.json"
    if path.exists():
        weights = load_weights(path, roster, egos)
        weights.name = name
    else:
        weights = default_weights(name, roster, egos)
    weights.packs = pack_order([])
    weights.reserve_shards = True
    return weights


def default_weights(
    name: str,
    roster: list[tuple[str, int]],
    egos: list[str],
) -> PackWeights:
    weights = PackWeights(name=name)
    weights.merge_roster(roster, egos)
    return weights


def load_weights(
    path: str | Path,
    roster: list[tuple[str, int]],
    egos: list[str],
) -> PackWeights:
    file = Path(path)
    try:
        data = json.loads(file.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise StrategyError(f"读取策略失败：{exc}") from exc
    weights = PackWeights.from_dict(data)
    weights.merge_roster(roster, egos)
    return weights


def save_weights(weights: PackWeights, path: str | Path) -> None:
    weights.normalize()
    file = Path(path)
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(
        json.dumps(weights.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8"
    )


def list_strategies(root: Path, kind: str = "identities") -> list[Path]:
    directory = strategy_dir(root, kind)
    return sorted(directory.glob("*.json"))


def apply_part(target: PackWeights, source: PackWeights, kind: str) -> None:
    for key in PARTS[kind]:
        setattr(target, key, getattr(source, key))
    if kind == "identities":
        target.name = source.name


def save_part(weights: PackWeights, kind: str, path: Path) -> None:
    if is_builtin(path.stem):
        raise StrategyError("默认策略只读，请新建策略后再修改。")
    weights.normalize()
    full = weights.to_dict()
    data = {"schema": SCHEMA, "kind": kind, "name": path.stem, **{k: full[k] for k in PARTS[kind]}}
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".json.tmp")
    temp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf8")
    temp.replace(path)


def read_part(path: Path, kind: str, roster: list[tuple[str, int]], egos: list[str]) -> PackWeights:
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        if (not isinstance(data, dict) or data.get("kind", kind) != kind
                or not isinstance(data.get(kind), list)):
            raise StrategyError("文件中缺少对应类型的权重")
        part = PackWeights.from_dict({k: data[k] for k in ("schema", *PARTS[kind]) if k in data})
        part.name = path.stem
        part.merge_roster(roster, egos)
        return part
    except (OSError, ValueError, TypeError, AttributeError) as exc:
        raise StrategyError(f"读取策略失败，{exc}") from exc


def load_profiles(root: Path, names: dict[str, str], roster: list[tuple[str, int]], egos: list[str]) -> PackWeights:
    result = load_base_weights(root, names["identities"], roster, egos)
    for kind, name in names.items():
        if not name or Path(name).name != name or ":" in name:
            raise StrategyError("策略名称无效")
        path = strategy_dir(root, kind) / f"{name}.json"
        if path.is_file():
            apply_part(result, read_part(path, kind, roster, egos), kind)
    result.name = names["identities"]
    return result
