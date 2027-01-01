"""寻路主循环：投骰 → 缩放 → 扫描/决策 → 落点点击 → 记忆回写。

由 :func:`schemacraft_assistant.flow.session.monitor` 在 ``page == "map"`` 时驱动。
本模块只负责地图界面本身；节点进入后的编队、战斗、奖励等仍由 session 既有逻辑处理。
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field, replace
from typing import Any

from ..capture.input import InputError, click, wheel
from ..capture.recovery import active_time
from ..waiting import PAGE_TIMEOUT
from . import plane5, route
from .mapmodel import locate_current
from .mapread import read_map_state
from .mapscan2 import add_passed_nodes, prepare_route_scan, scan_map

Cell = tuple[int, int]
DICE_CLICK = (2135, 1110)
DEFAULT_STEP = 197.0
ROLL_TIMEOUT = PAGE_TIMEOUT
MOVE_TIMEOUT = PAGE_TIMEOUT
ZOOM_TIMEOUT = 60.0
ZOOM_RETRY_DELAY = 5.0


def strategy_for(plane: int, route_mode: str = "recommended") -> str:
    """1~3 图式全清；4~5 图式尽量不超额。自定义模式暂按推荐策略。"""

    return "full" if plane <= 3 else "balanced"


def local_step(scan: Any, current: tuple[int, int], expected: float = DEFAULT_STEP) -> float:
    """优先用当前位置有实线的轴向邻格核对最小缩放，远处图标不参与。"""
    cx, cy = current
    for a, b in scan.edges:
        first, other = scan.nodes[a], scan.nodes[b]
        if max(abs(first.x-cx), abs(first.y-cy)) > expected * 0.2:
            first, other = other, first
        if max(abs(first.x-cx), abs(first.y-cy)) > expected * 0.2 or other.kind == "hint":
            continue
        dx, dy = sorted((abs(other.x-cx), abs(other.y-cy)))
        if dx <= expected * 0.15 and abs(dy-expected) <= expected * 0.12:
            return expected
    return float(scan.step or expected)


def cell_offset(node: Any, current: tuple[float, float], step: float) -> tuple[int, int]:
    step = step if step > 0 else DEFAULT_STEP
    return (
        round((node.x - current[0]) / step),
        round((node.y - current[1]) / step),
    )


def on_grid(node: Any, current: tuple[int, int], step: float, offset: tuple[int, int]) -> bool:
    dx, dy = offset
    return bool(max(abs(node.x-current[0]-dx*step), abs(node.y-current[1]-dy*step)) <= step * 0.24)


def filter_grid(scan: Any, current: tuple[int, int], step: float) -> None:
    """背景蓝光可能连续数帧形成假格，先剔除再计算路线和记忆连线。"""
    indices = [i for i, node in enumerate(scan.nodes)
               if node.kind not in ("blue", "battle", "elite", "event", "temptation", "rest")
               or on_grid(node, current, step, cell_offset(node, current, step))]
    if len(indices) == len(scan.nodes):
        return
    mapping = {old: new for new, old in enumerate(indices)}
    scan.nodes = [scan.nodes[i] for i in indices]
    scan.edges = [(mapping[i], mapping[j]) for i, j in scan.edges if i in mapping and j in mapping]


def shift_visited(
    visited: set[tuple[int, int]], target_offset: tuple[int, int]
) -> set[tuple[int, int]]:
    """落点后把“相对旧当前”的已访问集合重定位到“相对新当前”。"""

    dc, dr = target_offset
    out = {(c - dc, r - dr) for c, r in visited}
    out.add((0, 0))
    return out


@dataclass
class MoveDecision:
    index: int
    x: int
    y: int
    kind: str
    offset: tuple[int, int]
    roll: int
    strategy: str
    reason: str = ""


@dataclass
class MapLoop:
    route_mode: str = "recommended"
    # 注入点（测试用；默认就是生产实现）
    clock: Callable[[], float] = active_time
    click_fn: Callable[..., Any] = click
    wheel_fn: Callable[..., Any] = wheel
    locate_fn: Callable[..., Any] = locate_current
    scan_fn: Callable[..., Any] = scan_map
    prepare_fn: Callable[..., Any] = prepare_route_scan
    read_hud_fn: Callable[..., Any] = read_map_state
    measure_fn: Callable[..., Any] | None = None

    _plane: int | None = None
    _visited: set[tuple[int, int]] = field(default_factory=lambda: {(0, 0)})
    _rest_done: bool = False
    _rest_cell: Cell | None = None
    _links: set[tuple[Cell, Cell]] = field(default_factory=set)
    _last_roll_click: float | None = None
    _last_zoom: float | None = None
    _pending_move: dict[str, Any] | None = None
    _replan: tuple[float, str, int] | None = None
    _candidate: dict[str, Any] | None = None
    _roll_kinds: dict[Cell, str] = field(default_factory=dict)
    _before_roll: int | None = None
    _roll_retry_at: float = 0
    _zoom_count: int = 0
    _zoom_since: float | None = None
    _zoom_error: str = ""
    _attempts: int = 0
    _hint_shift: tuple[int, int] = (0, 0)
    _log_times: dict[str, float] = field(default_factory=dict)

    # ---- 内存与日志 ----
    def reset_plane(self, plane: int) -> None:
        self._plane = plane
        self._visited = {(0, 0)}
        self._rest_done = False
        self._rest_cell = None
        self._links.clear()
        self._replan = None
        self._roll_kinds.clear()
        self._candidate = None
        self._pending_move = None
        self._last_roll_click = self._last_zoom = None
        self._before_roll = None
        self._attempts = self._zoom_count = 0
        self._zoom_since = None
        self._hint_shift = (0, 0)

    def _log(self, log: Callable[[str], None] | None, message: str, *, every: float = 3.0) -> None:
        if log is None:
            return
        now = self.clock()
        if now - self._log_times.get(message, -1e9) < every:
            return
        self._log_times[message] = now
        log(message)

    def note_page(self, page: str) -> None:
        """确认进入节点后才平移已访问格和第五层的方向提示。"""
        if page == "map":
            return
        self._candidate = None
        if not page:
            return
        self._replan = None
        self._roll_kinds.clear()
        self._attempts = self._zoom_count = 0
        self._zoom_since = None
        self._last_roll_click = self._before_roll = None
        if page == "rest":
            self._rest_done = True
        pending = self._pending_move
        if pending is not None:
            if pending["kind"] == "rest":
                self._rest_done = True
            dc, dr = pending["offset"]
            self._visited = shift_visited(self._visited, (dc, dr))
            self._links = {((x-dc, y-dr), (u-dc, v-dr)) for (x, y), (u, v) in self._links}
            if self._rest_cell is not None:
                self._rest_cell = (self._rest_cell[0]-dc, self._rest_cell[1]-dr)
            self._hint_shift = (self._hint_shift[0] + dc, self._hint_shift[1] + dr)
            self._pending_move = None
        if page == "rest" or (pending and pending["kind"] == "rest"):
            self._rest_cell = (0, 0)

    def snapshot(self) -> dict[str, Any]:
        return {**self.state_dict(), "move": self._pending_move, "shift": self._hint_shift,
                "before_roll": self._before_roll, "links": sorted(self._links), "rest_cell": self._rest_cell}

    def resume(self, data: dict[str, Any], plane: int) -> None:
        self.reset_plane(plane)
        if data.get("plane") != plane:
            return
        self._visited = {(int(c), int(r)) for c, r in data["visited"]}
        self._rest_done = bool(data["rest_done"])
        self._links = {((x, y), (u, v)) for (x, y), (u, v) in data.get("links", [])}
        if data.get("rest_cell") is not None:
            self._rest_cell = (data["rest_cell"][0], data["rest_cell"][1])
        self._hint_shift = (int(data["shift"][0]), int(data["shift"][1]))
        self._before_roll = data.get("before_roll")
        if self._before_roll is not None:
            self._last_roll_click = self.clock()
        if data.get("move"):
            self._pending_move = dict(data["move"], at=self.clock(), retry_at=self.clock())

    def state_dict(self) -> dict[str, Any]:
        return {
            "plane": self._plane,
            "visited": sorted(self._visited),
            "rest_done": self._rest_done,
            "pending": None if self._pending_move is None else self._pending_move["kind"],
        }

    def _rest_distances(self, cells: list[Cell]) -> dict[int, int]:
        if self._rest_cell is None:
            return {}
        return self._known_distances(cells, {self._rest_cell})

    def _known_distances(self, cells: list[Cell], targets: set[Cell]) -> dict[int, int]:
        adjacent: dict[Cell, set[Cell]] = {}
        for a, b in self._links:
            adjacent.setdefault(a, set()).add(b)
            adjacent.setdefault(b, set()).add(a)
        queue = list(targets)
        distances = dict.fromkeys(targets, 0)
        for cell in queue:
            for other in adjacent.get(cell, set()):
                if other not in distances:
                    distances[other] = distances[cell] + 1
                    queue.append(other)
        return {i: distances[c] for i, c in enumerate(cells) if c in distances}

    # ---- 记录可见连线并选择落点 ----
    def decide(
        self,
        bgr: Any,
        *,
        plane: int,
        roll: int,
        throws_left: int,
        extra: int,
        current: tuple[int, int],
        step: float,
        plane5_target: dict[str, Any] | None,
        scan: Any | None = None,
    ) -> MoveDecision | None:
        if scan is None:
            scan = self.scan_fn(bgr)
            self.prepare_fn(bgr, scan, current)
            add_passed_nodes(bgr, scan, current, self._visited, roll)
        filter_grid(scan, current, step)
        nodes = list(scan.nodes)
        if not nodes:
            return None
        cx, cy = int(current[0]), int(current[1])
        current_index = min(
            range(len(nodes)), key=lambda i: (nodes[i].x - cx) ** 2 + (nodes[i].y - cy) ** 2
        )
        data: dict[str, Any] = {
            "nodes": [
                {"i": i, "kind": n.kind, "x": int(n.x), "y": int(n.y), "size": int(n.size)}
                for i, n in enumerate(nodes)
            ],
            "edges": [[int(a), int(b)] for a, b in scan.edges],
            "current": int(current_index),
            "step": round(step),
            "plane5_target": plane5_target,
        }
        graph, current_node = route.parse_scan(data)
        if current_node is None:
            return None
        cells = [cell_offset(n, (cx, cy), step) for n in nodes]
        # 休整与首领之间的短线会被当前位置图标遮挡。只补同轴相邻的一格。
        if plane >= 4 and graph.boss is not None and not graph.neighbours(graph.boss):
            boss = nodes[graph.boss]
            for i, node in enumerate(nodes):
                if graph.kind(i) != "rest" and cells[i] != self._rest_cell:
                    continue
                dx, dy = sorted((abs(node.x - boss.x), abs(node.y - boss.y)))
                if dx < 0.15 * step and 0.85 * step <= dy <= 1.15 * step:
                    graph.link(i, graph.boss)
        visited = {int(current_node)}
        live = graph.distance_map(current_node, stop_at_boss=True)
        for i in live:
            cell = cells[i]
            if graph.kind(i) == "passed":
                self._visited.add(cell)
            if cell in self._visited:
                visited.add(i)
            if graph.kind(i) == "rest":
                self._rest_cell = cell
                if i in visited:
                    self._rest_done = True
            if cell == self._rest_cell and (i in visited or nodes[i].kind == "blue"):
                graph.kinds[i] = "rest"
        for a, b in scan.edges:
            if a in live and b in live and graph.boss not in (a, b):
                u, v = cells[a], cells[b]
                if abs(u[0]-v[0]) + abs(u[1]-v[1]) == 1:
                    self._links.add((min(u, v), max(u, v)))
        # 骰面已是 1..3 时 HUD 显示的是投掷后的剩余次数：本次投掷本身也计入 State，
        # advance() 时才减掉（见 docs/ROUTE.md 与 verify_handoff 的扣次约定）。
        state = route.State(
            graph=graph,
            current=int(current_node),
            visited=visited,
            throws_left=max(0, int(throws_left)),
            extra_throws=max(0, int(extra)),
            rest_done=self._rest_done,
            rest_distances=self._rest_distances(cells),
        )
        strategy = strategy_for(plane, self.route_mode)
        node_index = route.STRATEGIES[strategy](state, int(roll))
        if strategy == "full" and (node_index is None or node_index in visited):
            # 短骰程下岔口可能完全变灰。用先前连线指路，只回踩本帧可达的旧格。
            targets = {c for edge in self._links for c in edge if c not in self._visited}
            depth = self._known_distances(cells, targets)
            if current_node in depth:
                back = [i for i, d in live.items() if 0 < d <= roll and i in visited
                        and i != graph.boss and depth.get(i, depth[current_node]) < depth[current_node]]
                if back:
                    node_index = min(back, key=lambda i: (depth[i], live[i], i))
        probe = False
        if node_index is None:
            # 只在本帧临时图中补一条边，不向本局记忆写入推测的连线。
            missing = []
            for i, cell in enumerate(cells):
                if i in live or abs(cell[0]) + abs(cell[1]) != 1 or nodes[i].kind == "hint":
                    continue
                if not on_grid(nodes[i], current, step, cell):
                    continue
                edge = (min((0, 0), cell), max((0, 0), cell))
                if i == graph.boss:
                    if self._rest_done and self._rest_cell == (0, 0):
                        missing.append(i)
                elif edge in self._links or cell == self._rest_cell:
                    missing.append(i)
            if len(missing) == 1:
                i = missing[0]
                graph.link(current_node, i)
                trial = replace(state, visited=visited | {j for j, c in enumerate(cells) if c in self._visited})
                node_index = route.STRATEGIES[strategy](trial, int(roll))
                probe = node_index is not None
        if node_index is None:
            return None
        node = nodes[node_index]
        return MoveDecision(
            index=int(node_index),
            x=int(node.x),
            y=int(node.y),
            kind="rest" if graph.kind(node_index) == "rest" else str(node.kind),
            offset=cell_offset(node, (cx, cy), step),
            roll=int(roll),
            strategy=strategy,
            reason="probe" if probe else "",
        )

    # ---- 第5图式首领方向（仅进入第5层后记录一次）----
    def _boss_target(
        self, bgr: Any, plane: int, current: tuple[int, int], step: float,
        scan: Any, log: Callable[[str], None] | None,
    ) -> dict[str, Any] | None:
        """仅在点数确定后使用本次扫描，首次看清首领时以当下位置为基准。"""
        from ..run.state import RunState, default_dir

        path = default_dir() / f"plane{plane}_hint.json"
        try:
            state = RunState.load()
            if state.plane != plane:
                return None
            offset = plane5.load_plane5_hint(path, run_id=state.run_id)
            if offset is None:
                if self.measure_fn:
                    result, _ = self.measure_fn(bgr, step=step, current=current)
                else:
                    if not hasattr(bgr, "shape"):
                        return None
                    boss = plane5._verified_boss(bgr, scan)
                    if boss is None:
                        return None
                    # 放大首领提示比普通格更宽，要求整个图标位于画面内。
                    margin = 84 if boss is scan.hint else 64
                    h, w = bgr.shape[:2]
                    if not (margin <= boss.x < w-margin and margin <= boss.y < h-margin):
                        return None
                    result = plane5.offset_from_centroids(current, (boss.x, boss.y), step,
                                                          boss_rel_kind=boss.kind)
                if result is None or not (result.dcol or result.drow):
                    return None
                if max(abs(result.dx-result.dcol*step), abs(result.dy-result.drow*step)) > step * 0.22:
                    return None
                saved, offset = plane5.record_plane5_hint(path, result, plane=plane, run_id=state.run_id)
                if saved:
                    self._hint_shift = (0, 0)
                    self._log(log, f"第{plane}层投骰后首领方向已记录：{result.describe()}", every=0.0)
        except Exception as exc:
            self._log(log, f"首领提示暂不可用，继续寻路（{exc}）")
            return None
        return {
            "current_x": int(current[0]),
            "current_y": int(current[1]),
            "step": float(step if step > 1 else DEFAULT_STEP),
            "dcol": int(offset.get("dcol", 0)) - self._hint_shift[0],
            "drow": int(offset.get("drow", 0)) - self._hint_shift[1],
        }

    def zoom_out(self, window: Any) -> None:
        """wheel 默认先把鼠标移到实际客户区中心，再逐格发送滚轮事件。"""
        self._candidate = None
        self._zoom_since = self.clock()
        self._zoom_count = 0
        self._send_zoom(window, -3)

    def _send_zoom(self, window: Any, notches: int) -> None:
        self._last_zoom = self.clock()
        self._zoom_count += 1
        self._attempts = 0
        self._zoom_error = ""
        try:
            self.wheel_fn(window, notches)
        except InputError as exc:
            self._zoom_error = str(exc)

    def _zoom_retry(self, window: Any, now: float, log: Callable[[str], None] | None, reason: str) -> int:
        self._candidate = None
        if self._zoom_since is None:
            self._zoom_since = now
        if now - self._zoom_since >= ZOOM_TIMEOUT:
            self._log(log, f"地图缩放等待 60 秒仍未确认，停止。{self._zoom_error or reason}", every=0)
            return 1
        if self._last_zoom is not None and now - self._last_zoom < ZOOM_RETRY_DELAY:
            return 0
        self._log(log, f"{self._zoom_error or reason}，重新居中缩放（第 {self._zoom_count+1} 次）", every=0)
        self._send_zoom(window, -3 if self._zoom_count else -1)
        return 0

    # ---- 每帧入口 ----
    def step(self, window: Any, bgr: Any, plane: int, log: Callable[[str], None] | None = None) -> int:
        """处理一帧地图画面。返回 0 继续，非 0 表示应让 monitor 停止。"""

        if self._plane != plane:
            zoom_start = self._zoom_since
            last_zoom = self._last_zoom
            self.reset_plane(plane)
            self._zoom_since, self._last_zoom = zoom_start, last_zoom
        now = self.clock()
        located = None
        if self._zoom_since is not None:
            # 只匹配最小比例的当前位置，避免在放大画面读取首领或提前投骰。
            located = self.locate_fn(bgr)
            if not located:
                return self._zoom_retry(window, now, log, "未确认地图缩小")
            self._zoom_error = ""

        if self._pending_move is not None:
            # 回踩已探索的岔口可能不打开节点页面。连续两帧骰面复位才更新相对坐标。
            pending = self._pending_move
            if tuple(pending["offset"]) in self._visited:
                hud = self.read_hud_fn(bgr)
                reset = hud.dice == "?" and hud.throws is not None
                pending["reset_frames"] = pending.get("reset_frames", 0) + 1 if reset else 0
                if pending["reset_frames"] >= 2:
                    self.note_page("revisited")
                    self._log(log, "已回到探索过的节点，骰子复位，继续寻路")
                    return 0
            if now - self._pending_move["at"] > MOVE_TIMEOUT:
                self._pending_move = None
                self._log(log, "落点重试超时，保留地图现场")
                return 1
            if now - pending.get("retry_at", pending["at"]) >= 5:
                pending["retry_at"] = now
                hud = self.read_hud_fn(bgr)
                if hud.throws is None or hud.dice not in ("1", "2", "3"):
                    return 0
                if "dice" in pending and (hud.dice != pending["dice"] or
                        hud.throws + (hud.extra or 0) != pending["budget"]):
                    return 0
                if pending.get("probe"):
                    self._log(log, "试点后未出现进入页，重新读取地图并按原骰面寻路")
                    self._pending_move = self._candidate = None
                    self._replan = (pending["at"], hud.dice, hud.throws + (hud.extra or 0))
                    self._attempts = 0
                    return 0
                here = self.locate_fn(bgr)
                if not here:
                    return 0
                current = (int(here[1]), int(here[2]))
                scan = self.scan_fn(bgr)
                self.prepare_fn(bgr, scan, current)
                add_passed_nodes(bgr, scan, current, self._visited, int(hud.dice))
                step = local_step(scan, current)
                if abs(step - DEFAULT_STEP) > 25:
                    return 0
                dx, dy = pending["offset"]
                for node in scan.nodes:
                    if node.kind != pending["kind"] and {node.kind, pending["kind"]} != {"battle", "blue"}:
                        continue
                    if not on_grid(node, current, step, (dx, dy)):
                        continue
                    self._log(log, f"骰面未变，重新定位并重试落点 ({node.x},{node.y})")
                    pending["misses"] = 0
                    self.click_fn(window, int(node.x), int(node.y))
                    break
                else:
                    pending["misses"] = pending.get("misses", 0) + 1
                    if pending["misses"] >= 2:
                        self._log(log, "骰面和余量未变，连续两次无法复核原落点，按当前骰面重新寻路")
                        self._pending_move = self._candidate = None
                        self._replan = (pending["at"], hud.dice, hud.throws + (hud.extra or 0))
                        self._last_roll_click = now
                        self._attempts = 0
                    else:
                        self._log(log, "原落点未通过网格或类型校验，5 秒后复核")
            return 0
        self._attempts += 1
        if self._last_roll_click is not None and now - self._last_roll_click > ROLL_TIMEOUT:
            self._log(log, "投骰后 60 秒未确认落点，停止以免重复投骰")
            return 1
        if self._attempts > 15 and self._last_roll_click is None:
            self._log(log, "连续 15 帧地图未能完成选点，停止")
            return 1
        hud = self.read_hud_fn(bgr)
        if hud.throws is None:
            self._candidate = None
            self._log(log, "地图读数不稳定，等待下一帧")
            return 0
        throws = max(0, int(hud.throws))
        extra = int(hud.extra or 0)
        total = throws + extra
        dice = hud.dice
        if self._replan is not None:
            started, previous_dice, budget = self._replan
            if now - started > MOVE_TIMEOUT:
                self._log(log, "重新寻路超时，保留地图现场")
                return 1
            if (dice, total) != (previous_dice, budget):
                self._candidate = None
                return 0
        if dice == "?":
            self._zoom_since = None
            self._candidate = None
            if self._last_roll_click is not None:
                if total == self._before_roll and now - max(self._roll_retry_at, self._last_roll_click) >= 5:
                    self._roll_retry_at = now
                    self._log(log, "骰面仍为问号且余量未变，重试投骰")
                    self.click_fn(window, *DICE_CLICK)
                return 0
            if total == 0:
                reason = "继续探索未清节点" if plane <= 3 else "常规和额外次数已用尽，继续向休整或首领推进"
                self._log(log, f"第 {plane} 层超额投掷，{reason}", every=0.0)
            self._last_roll_click = now
            self._before_roll = total
            log and log(f"投掷骰子（剩余投掷 {throws}，额外 {extra}）")
            self.click_fn(window, *DICE_CLICK)
            return 0
        if dice not in ("1", "2", "3"):
            self._candidate = None
            return 0
        roll = int(dice)
        if self._before_roll is not None and total != max(0, self._before_roll - 1):
            self._candidate = None
            self._log(log, f"等待投骰次数更新，投前 {self._before_roll}，当前 {total}")
            return 0

        found = located or self.locate_fn(bgr)
        if found is None:
            return self._zoom_retry(window, now, log, "未找到当前位置标记，缩小地图")
        _kind, cx, cy, _score = found
        scan = self.scan_fn(bgr)
        self.prepare_fn(bgr, scan, (int(cx), int(cy)))
        add_passed_nodes(bgr, scan, (int(cx), int(cy)), self._visited, roll)
        step = local_step(scan, (int(cx), int(cy)))
        if step == DEFAULT_STEP and scan.step and scan.step > DEFAULT_STEP * 1.15:
            self._log(log, f"全图估计格距 {scan.step:.0f}px，已按当前位置相邻连线校准为 {step:.0f}px")
        if step > DEFAULT_STEP * 1.15:
            return self._zoom_retry(window, now, log, f"地图格距 {step:.0f}px 偏大，继续缩小")
        # 地图已经稳定，重置缩放尝试计数，避免把之前的重试带到后续投掷。
        self._zoom_count = 0
        self._zoom_since = None
        self._attempts = 0
        # 同一骰面蓝光不断变化。曾识别出的诱惑和事件不能在下一帧被当成普通战斗。
        for node in scan.nodes:
            cell = cell_offset(node, (cx, cy), DEFAULT_STEP)
            if cell == (0, 0) or node.kind not in {"blue", "battle", "elite", "temptation", "event"}:
                continue
            known = self._roll_kinds.get(cell)
            if known in ("temptation", "event") or (known and node.kind == "blue"):
                node.kind = known
            elif node.kind != "blue":
                self._roll_kinds[cell] = node.kind
        target = self._boss_target(bgr, plane, (int(cx), int(cy)), step, scan, log)
        decision = self.decide(
            bgr,
            plane=plane,
            roll=roll,
            throws_left=throws + 1,
            extra=extra,
            current=(int(cx), int(cy)),
            step=step,
            plane5_target=target,
            scan=scan,
        )
        if decision is None:
            self._candidate = None
            self._log(log, f"骰子 {roll}：当前没有满足策略的落点，等待下一帧。"
                      f"定位 {_kind} ({cx},{cy})，{scan.describe()}")
            return 0
        # 蓝色发光强度变化时同一战斗格可能在 blue / battle 间切换，与路由分类保持一致。
        kind = "battle" if decision.kind == "blue" else decision.kind
        probe = decision.reason == "probe"
        if probe:
            decision.x = round(cx + decision.offset[0] * step)
            decision.y = round(cy + decision.offset[1] * step)
            if not (32 <= decision.x < 2528 and 32 <= decision.y < 1408):
                self._candidate = None
                return 0
        key = (decision.offset, kind, roll, throws, extra, probe)
        if (
            self._candidate is None
            or self._candidate["key"] != key
            or abs(self._candidate["x"] - decision.x) > step * 0.15
            or abs(self._candidate["y"] - decision.y) > step * 0.15
        ):
            self._candidate = {"key": key, "x": decision.x, "y": decision.y}
            return 0
        # 连续两帧同一决策才点击，避免过渡帧/OCR 抖动造成误点。
        if decision.offset in self._visited:
            self._log(log, f"回踩已走格 {decision.offset}，等待进入表象或骰子复位")
        if log:
            nodes = [(i, n.kind, cell_offset(n, (cx, cy), step)) for i, n in enumerate(scan.nodes)]
            log(f"地图节点（编号、类型、偏移）{nodes}，连线 {scan.edges}，休整 {self._rest_cell}")
        if probe:
            self._log(log, "缺少一条连线，按本局记录试点，等待进入表象")
        self.click_fn(window, decision.x, decision.y)
        log and log(
            f"骰子 {roll}（剩余投掷 {throws} + 额外 {extra}，策略 {decision.strategy}）→ "
            f"前往 {decision.kind} 节点 ({decision.x},{decision.y}) 偏移 {decision.offset}"
        )
        self._pending_move = {
            "offset": decision.offset,
            "kind": decision.kind, "probe": probe,
            "dice": dice, "budget": total,
            "x": decision.x,
            "y": decision.y,
            "at": self._replan[0] if self._replan else self.clock(),
        }
        self._replan = None
        self._candidate = None
        return 0


__all__ = [
    "DEFAULT_STEP",
    "DICE_CLICK",
    "MapLoop",
    "MoveDecision",
    "cell_offset",
    "shift_visited",
    "strategy_for",
]

