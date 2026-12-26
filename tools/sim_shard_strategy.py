"""残片/人格选取策略的小型蒙特卡洛模拟（评估按层切换策略是否合理）。

规则（与游戏一致）：
- 人格突破等级 1~4；分解等级 L 得 L 片；升级 1→2、2→3、3→4 分别花 2、3、3 片；
- 每层可持有上限 cap = [5, 7, 9, 11, 12]，出战位 front = [5, 6, 7, 8, 8]；
- 模拟假设（可改）：
  * 每层基础残片收入：前 3 层 +2/层，后 2 层 +6/层（后期残片获取效率更高）；
  * 每层出现的人格卡数量：3、3、4、4、4；
  * 前期（1~3 层）权重分布偏低（0~4 为主），后期（4~5 层）权重偏高（4~7 为主）；
  * 新卡初始等级：前期多为 1 级，后期高阶卡略多。

用法：python tools/sim_shard_strategy.py [n]
"""

from __future__ import annotations

import random
import statistics
from dataclasses import dataclass, field

WEIGHTS = list(range(8))
EARLY_W = [0.30, 0.25, 0.20, 0.12, 0.07, 0.04, 0.015, 0.005]
LATE_W = [0.05, 0.05, 0.08, 0.12, 0.20, 0.25, 0.15, 0.10]
EARLY_L = [0.70, 0.20, 0.08, 0.02]
LATE_L = [0.35, 0.30, 0.22, 0.13]
CAP = [5, 7, 9, 11, 12]
FRONT = [5, 6, 7, 8, 8]
SHARD_INCOME = [2, 2, 2, 6, 6]
CARDS_PER_PLANE = [3, 3, 4, 4, 4]
UPGRADE_COST = {1: 2, 2: 3, 3: 3}


@dataclass
class Member:
    weight: int
    level: int


@dataclass
class State:
    members: list[Member] = field(default_factory=list)
    shards: int = 0
    replacements: int = 0
    decomposed_cards: int = 0
    upgrades: int = 0


@dataclass(frozen=True)
class Policy:
    """replace_gain(plane): 新卡权重要高出队内最低权重多少才替换（99=不换，只分解）。"""

    name: str
    replace_gain: tuple[int, ...]
    upgrade_from_plane: int  # 从第几层开始允许升级；99=不升级


POLICIES = [
    Policy("weight_first", (1, 1, 1, 1, 1), 99),
    Policy("weight_first_upgrade", (1, 1, 1, 1, 1), 1),
    Policy("resource_first", (99, 99, 99, 99, 99), 99),
    Policy("adaptive", (2, 2, 2, 1, 1), 4),
    Policy("early_resource_late_weight_no_up", (2, 2, 2, 1, 1), 99),
]


def _draw(rng: random.Random, plane: int) -> tuple[int, int]:
    late = plane >= 4
    w = rng.choices(WEIGHTS, weights=LATE_W if late else EARLY_W)[0]
    lv = rng.choices([1, 2, 3, 4], weights=LATE_L if late else EARLY_L)[0]
    return w, lv


def _upgrade_greedy(st: State, plane: int) -> None:
    front = FRONT[plane - 1]
    order = sorted(range(len(st.members)), key=lambda i: (-st.members[i].weight, st.members[i].level))[:front]
    for i in order:
        m = st.members[i]
        while m.level < 4 and st.shards >= UPGRADE_COST[m.level]:
            st.shards -= UPGRADE_COST[m.level]
            m.level += 1
            st.upgrades += 1


def _accept(st: State, plane: int, w: int, lv: int, policy: Policy) -> None:
    cap = CAP[plane - 1]
    if len(st.members) < cap:
        st.members.append(Member(w, lv))
    else:
        worst_i = min(range(len(st.members)), key=lambda i: (st.members[i].weight, st.members[i].level))
        worst = st.members[worst_i]
        if w >= worst.weight + policy.replace_gain[plane - 1]:
            st.members[worst_i] = Member(w, lv)
            st.replacements += 1
            st.shards += worst.level
        else:
            st.decomposed_cards += 1
            st.shards += lv
    if plane >= policy.upgrade_from_plane:
        _upgrade_greedy(st, plane)


def run_one(seed: int, policy: Policy) -> dict[str, float]:
    rng = random.Random(seed)
    st = State()
    plane_front: list[float] = []
    for plane in range(1, 6):
        st.shards += SHARD_INCOME[plane - 1]
        for _ in range(CARDS_PER_PLANE[plane - 1]):
            w, lv = _draw(rng, plane)
            _accept(st, plane, w, lv, policy)
        top = sorted((m.weight for m in st.members), reverse=True)[: FRONT[plane - 1]]
        plane_front.append(float(sum(top)))
    top_m = sorted(st.members, key=lambda m: (-m.weight, -m.level))[: FRONT[-1]]
    top = [m.weight for m in top_m]
    return {
        "total_weight": float(sum(m.weight for m in st.members)),
        "front_weight": float(sum(top)),
        "front_power": float(sum(m.weight + 0.5 * m.level for m in top_m)),
        "total_power": float(sum(m.weight + 0.5 * m.level for m in st.members)),
        "shards_left": float(st.shards),
        "replacements": float(st.replacements),
        "decomposed": float(st.decomposed_cards),
        "upgrades": float(st.upgrades),
        "tier1_front": plane_front[0],
        "tier5_front": plane_front[4],
    }


def main(n: int = 30000) -> None:
    results = {p.name: [] for p in POLICIES}
    for seed in range(n):
        for p in POLICIES:
            results[p.name].append(run_one(seed, p))
    print(f"n={n}  (假设: 前期权重偏低/后期偏高, 残片收入 {SHARD_INCOME}, 容量 {CAP})")
    header = (
        f"{'policy':36} {'total_w':>7} {'front_w':>7} {'front_pw':>8} {'shards':>6} "
        f"{'replace':>7} {'decomp':>6} {'upgrade':>7} {'T1_front':>8} {'T5_front':>8}"
    )
    print(header)
    for p in POLICIES:
        rows = results[p.name]

        def mean(k: str, rows: list[dict[str, float]] = rows) -> float:
            return statistics.mean(r[k] for r in rows)

        print(
            f"{p.name:36} {mean('total_weight'):7.2f} {mean('front_weight'):7.2f} "
            f"{mean('front_power'):8.2f} {mean('shards_left'):6.2f} "
            f"{mean('replacements'):7.2f} {mean('decomposed'):6.2f} {mean('upgrades'):7.2f} "
            f"{mean('tier1_front'):8.2f} {mean('tier5_front'):8.2f}"
        )

if __name__ == "__main__":
    main()
