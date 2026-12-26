"""两套寻路策略：全清（full）与尽量不超额（balanced）。

图结构来自 `flow.mapscan2`/`mapmodel`：节点有类型、相邻边、当前位置与首领格；
每次投掷给出 1~3 步的可达范围，选一个落点。
"""

from __future__ import annotations

import json
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

BATTLE_KINDS = frozenset({"battle", "elite"})
AVOID_RANK = {"temptation": 1, "event": 2, "special": 2}
DEAD_END_DEPTH_CAP = 12


@dataclass
class Graph:
    kinds: dict[int, str] = field(default_factory=dict)
    edges: dict[int, set[int]] = field(default_factory=dict)
    boss: int | None = None
    hint_distances: dict[int, int] = field(default_factory=dict)

    def add_node(self, node: int, kind: str) -> None:
        self.kinds[node] = kind
        self.edges.setdefault(node, set())

    def link(self, a: int, b: int) -> None:
        self.edges.setdefault(a, set()).add(b)
        self.edges.setdefault(b, set()).add(a)

    def neighbours(self, node: int) -> set[int]:
        return self.edges.get(node, set())

    def distance_map(self, start: int, *, stop_at_boss: bool = False) -> dict[int, int]:
        dist = {start: 0}
        queue = deque([start])
        while queue:
            node = queue.popleft()
            if stop_at_boss and node == self.boss:
                continue
            for neighbour in self.neighbours(node):
                if neighbour not in dist:
                    dist[neighbour] = dist[node] + 1
                    queue.append(neighbour)
        return dist

    def kind(self, node: int) -> str:
        return self.kinds.get(node, "unknown")


@dataclass
class State:
    graph: Graph
    current: int
    visited: set[int] = field(default_factory=set)
    throws_left: int = 5
    extra_throws: int = 0
    rest_done: bool = False
    slack: int = 0
    rest_distances: dict[int, int] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.visited = self.visited | {self.current}
        if any(self.graph.kind(n) == "rest" for n in self.visited):
            self.rest_done = True

    def advance(self, node: int) -> None:
        self.current = node
        self.visited.add(node)
        if self.graph.kind(node) == "rest":
            self.rest_done = True
        if self.throws_left > 0:
            self.throws_left -= 1
        elif self.extra_throws > 0:
            self.extra_throws -= 1

    @property
    def total_throws(self) -> int:
        return self.throws_left + self.extra_throws

    def distance_to_boss(self, from_node: int | None = None) -> int | None:
        boss = self.graph.boss
        if boss is None:
            return None
        if from_node is None:
            from_node = self.current
        return self.graph.distance_map(boss).get(from_node)


def _dead_end_depth(graph: Graph, node: int, visited: set[int]) -> int:
    seen = set(visited)
    seen.add(node)
    stack = [(node, 0)]
    best = 0
    while stack:
        current, depth = stack.pop()
        best = max(best, depth)
        for neighbour in graph.neighbours(current):
            if neighbour in seen or graph.kind(neighbour) == "boss":
                continue
            seen.add(neighbour)
            stack.append((neighbour, min(DEAD_END_DEPTH_CAP, depth + 1)))
    return best


def _path_bonus(graph: Graph, node: int, visited: set[int]) -> float:
    """死路深度：<=2 视为死路（按深度给少量分），>2 记作正确道路。"""
    depth = _dead_end_depth(graph, node, visited)
    if depth > 2:
        return 6.0
    return 1.5 * depth


def _value(state: State, node: int) -> float:
    kind = state.graph.kind(node)
    if kind == "boss":
        return 8.0
    if kind == "rest":
        return 5.0 if not state.rest_done else 0.0
    if kind == "elite":
        return 3.0
    if kind == "battle":
        return 2.0
    if kind in AVOID_RANK:
        return -4.0
    return 0.0


def _back_to_junction(state: State, choices: list[int], distances: dict[int, int]) -> int | None:
    # 无可见目标时只折返到出口更多的岔口，防止零余量时在两个旧格之间反复超投。
    graph = state.graph
    back = [n for n in choices if n in state.visited and n != graph.boss
            and len(graph.neighbours(n)) > len(graph.neighbours(state.current))]
    if not back:
        return None
    return min(back, key=lambda n: (-len(graph.neighbours(n)), distances[n], n))


def _towards_rest(state: State, choices: list[int]) -> int | None:
    rest = next((n for n, kind in state.graph.kinds.items() if kind == "rest"), None)
    depth = state.graph.distance_map(rest, stop_at_boss=True) if rest is not None else state.rest_distances
    if state.current not in depth:
        return None
    back = [n for n in choices if n in depth and depth[n] < depth[state.current] and n in state.visited]
    return min(back, key=lambda n: (depth[n], n)) if back else None


def choose_full(state: State, roll: int) -> int | None:
    """前三层清完已知可达的非事件格再进首领。事件可跨过，不作为清图目标。"""
    graph = state.graph
    distances = graph.distance_map(state.current, stop_at_boss=True)
    reachable = [n for n, d in distances.items() if 0 < d <= roll and graph.kind(n) != "hint"]
    pending = {
        n for n in distances if n not in state.visited and n != graph.boss
        and (graph.kind(n) in BATTLE_KINDS or (graph.kind(n) == "rest" and not state.rest_done))
    }
    direct = [n for n in reachable if n in pending]
    if direct:
        # 休整岔路由外向内清理。深度相同才比较精锐、战斗等价值。
        rest = next((n for n in distances if graph.kind(n) == "rest"), None)
        depth = graph.distance_map(rest, stop_at_boss=True) if rest is not None else state.rest_distances

        near_rest = rest is not None and distances[rest] <= roll

        def rank(n: int) -> tuple[int, bool, float, bool, int]:
            bonus = _path_bonus(graph, n, state.visited) if graph.kind(n) in BATTLE_KINDS else 0.0
            leaf = graph.kind(n) in BATTLE_KINDS and len(graph.neighbours(n)) == 1 and distances[n] == 1
            # 从岔路内部折返时，去近端战斗格不经过休整格。只要仍有可达战斗，
            # 休整就排在最后。接近岔口或已进入岔路时，按距休整格由远到近清理。
            branch = depth.get(n, 0) if state.rest_done or near_rest or rest is None else 0
            # 休整岔路同深度时，精锐先于普通战斗，不受格子编号及叶节点加分影响。
            elite = graph.kind(n) == "elite"
            if branch:
                return branch, elite, bonus - distances[n] * 0.5, leaf, -n
            return branch, leaf, bonus - distances[n] * 0.5, elite, -n

        return max(direct, key=rank)

    # 回到已访问过的岔口，或跨事件格接近未清目标。不能穿过首领抄近路。
    if not pending and state.rest_done and graph.boss in distances:
        if graph.boss in reachable:
            return graph.boss
        pending.add(graph.boss)
    if pending:
        nearest = min(distances[t] for t in pending)
        progress = []
        for n in reachable:
            if n == graph.boss:
                continue
            dist = graph.distance_map(n, stop_at_boss=True)
            remaining = min(dist[t] for t in pending if t in dist)
            if remaining < nearest:
                progress.append((AVOID_RANK.get(graph.kind(n), 0), remaining, n))
        if progress:
            return min(progress)[2]
        return None

    if state.rest_done:
        back = _towards_rest(state, reachable)
        if back is not None:
            return back
    # 视野中没有首领或可清目标时，保留探索未知区域的能力。
    unexplored = [n for n in reachable if n not in state.visited and n != graph.boss]
    if not unexplored:
        # 死路可能只显示来路，优先沿已知连线折返，不能把首领当作中转。
        return _back_to_junction(state, reachable, distances)
    return min(unexplored, key=lambda n: (AVOID_RANK.get(graph.kind(n), 0), distances[n], n))


def choose_balanced(state: State, roll: int) -> int | None:
    """先定位休整，安全余量用于探索，休整后直达首领。"""
    graph = state.graph
    distances = graph.distance_map(state.current, stop_at_boss=True)
    choices = [n for n, d in distances.items() if 0 < d <= roll and graph.kind(n) != "hint"
               and (n != graph.boss or state.rest_done)]
    if not choices:
        return None
    if graph.boss in choices:
        return graph.boss

    # 未休整时必须落在休整格，不能把跨过休整直达首领算成一次投掷。
    rests = [n for n in distances if graph.kind(n) == "rest" and not state.rest_done]
    boss = graph.boss if graph.boss in distances else None
    to_boss = graph.distance_map(boss) if boss is not None else {}
    # total_throws 含本次已经投出的骰子。之后的每次只按一步预留。
    remaining = max(0, state.total_throws - 1)
    if rests:
        target = min(rests, key=lambda n: (distances[n], n))
        to_target = graph.distance_map(target, stop_at_boss=True)
        tail = to_boss.get(target, 1)
        if state.rest_distances:
            for n, d in state.rest_distances.items():
                to_target[n] = min(d, to_target.get(n, d))
    elif not state.rest_done and state.current in state.rest_distances:
        to_target = state.rest_distances
        tail = 1
    else:
        to_target = to_boss
        tail = 0

    if state.current in to_target:
        known = [n for n in choices if n in to_target]
        if tail:
            # 已定位休整后，比较安全落点。后续骰子全为 1 时也能走完的
            # 新战斗格越多越好。同收益优先精锐，避免为绕路进入事件格。
            budget = remaining - tail
            safe = [n for n in known if to_target[n] <= budget]
            if safe:
                def explore(node: int, left: int, seen: set[int]) -> tuple[int, int]:
                    fresh = node not in state.visited and graph.kind(node) in BATTLE_KINDS
                    score = (int(fresh), int(fresh and graph.kind(node) == "elite"))
                    if not left or to_target[node] == 0:
                        return score
                    future = max((explore(v, left-1, seen | {node}) for v in graph.neighbours(node)
                                  if v != graph.boss and v in to_target and to_target[v] < left
                                  and graph.kind(v) not in AVOID_RANK and v not in seen),
                                 default=(0, 0))
                    return score[0]+future[0], score[1]+future[1]

                def gain(n: int) -> tuple[int, ...]:
                    count, elites = explore(n, min(budget, 10), set())
                    return (count, elites, int(n not in state.visited), int(graph.kind(n) == "elite"),
                            -to_target[n], -n)

                useful = [n for n in safe if graph.kind(n) in BATTLE_KINDS or n in state.visited]
                if useful:
                    score, node = max((gain(n), n) for n in useful)
                    if score[0]:
                        return node
                if rests and target in safe:
                    return target
        progress = [n for n in known if to_target[n] < to_target[state.current]]
        if not progress:
            return None
        safe_progress = [n for n in progress if to_target[n] + tail <= remaining]
        if safe_progress:
            return min(safe_progress, key=lambda n: (AVOID_RANK.get(graph.kind(n), 0),
                                                     to_target[n], -_value(state, n), n))
        return min(progress, key=lambda n: (to_target[n], AVOID_RANK.get(graph.kind(n), 0),
                                            -_value(state, n), n))

    # 首领尚未连入可见地图，只用方向提示排序，不把提示本身当作落点。
    if state.rest_done:
        back = _towards_rest(state, choices)
        if back is not None:
            return back
    hints = graph.hint_distances
    fresh = [n for n in choices if n not in state.visited]
    if state.current in hints:
        closer = [n for n in choices if n in hints and hints[n] < hints[state.current]]
        if closer:
            return min(closer, key=lambda n: (AVOID_RANK.get(graph.kind(n), 0), hints[n],
                                              n in state.visited, -_value(state, n), n))
    if not fresh:
        return _back_to_junction(state, choices, distances)
    return min(fresh, key=lambda n: (
        AVOID_RANK.get(graph.kind(n), 0), len(graph.neighbours(n)) <= 1,
        -distances[n], -_value(state, n), n,
    ))


STRATEGIES = {"full": choose_full, "balanced": choose_balanced}


def plan_path(graph: Graph, current: int, strategy: str, roll: int = 3, rounds: int = 6) -> list[int]:
    strategy_fn = STRATEGIES[strategy]
    state = State(graph=graph, current=current)
    order: list[int] = []
    for _ in range(rounds):
        node = strategy_fn(state, roll)
        if node is None:
            break
        order.append(node)
        state.advance(node)
        if node == graph.boss:
            break
    return order


def load_scan(path: Path) -> tuple[Graph, int | None]:
    """从 flow-mapscan 的 JSON 读图；boss 节点由 kind=boss 决定。"""
    return parse_scan(json.loads(path.read_text("utf-8")))


def parse_scan(data: dict[str, Any]) -> tuple[Graph, int | None]:
    graph = Graph()
    kind_map = {"blue": "battle", "hint": "hint", "boss": "boss"}
    for node in data.get("nodes", []):
        raw = str(node.get("kind", "blue"))
        index = int(node["i"])
        if raw == "boss":
            # 旧扫描文件也可能把上一层的首领图标标在本层起点。
            if index == data.get("current"):
                raw = "current"
            else:
                graph.boss = index
        graph.add_node(index, kind_map.get(raw, raw))
    for a, b in data.get("edges", []):
        graph.link(int(a), int(b))
    target = data.get("plane5_target")
    if target and graph.boss is None:
        for node in data["nodes"]:
            col = round((node["x"] - target["current_x"]) / target["step"])
            row = round((node["y"] - target["current_y"]) / target["step"])
            graph.hint_distances[node["i"]] = abs(col - target["dcol"]) + abs(row - target["drow"])
    return graph, data.get("current")
