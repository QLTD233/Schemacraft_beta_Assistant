"""本地地图模型：把一次扫描变成网格图，并按骰子点数推可达/已知/未测。"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from pathlib import Path

import cv2
import numpy as np

from .mapscan2 import MapScan, find_boss_around, load_bgr  # noqa: F401

_MAP_TEMPLATES = Path(__file__).resolve().parent / "assets" / "map"
CURRENT_TEMPLATE = _MAP_TEMPLATES / "current.png"
CURRENT_BOSS_TEMPLATE = _MAP_TEMPLATES / "current_boss.png"
CURRENT_SPECIAL_TEMPLATE = _MAP_TEMPLATES / "current_special.png"
DEFAULT_SCALES = (0.5, 0.6, 0.7, 0.8, 0.9, 1.0, 1.1, 1.2, 1.3, 1.4)
CURRENT_THRESHOLD = 0.58


@dataclass
class GridNode:
    index: int
    kind: str
    x: int
    y: int
    size: int
    col: int
    row: int


@dataclass
class MapModel:
    step: int
    nodes: list[GridNode] = field(default_factory=list)
    edges: set[tuple[int, int]] = field(default_factory=set)
    current: int | None = None
    boss: int | None = None

    def neighbours(self, index: int) -> list[int]:
        out: list[int] = []
        for a, b in self.edges:
            if a == index:
                out.append(b)
            elif b == index:
                out.append(a)
        return out

    def distance_map(self, start: int) -> dict[int, int]:
        dist = {start: 0}
        queue = deque([start])
        while queue:
            node = queue.popleft()
            for neighbour in self.neighbours(node):
                if neighbour not in dist:
                    dist[neighbour] = dist[node] + 1
                    queue.append(neighbour)
        return dist

    def reachable(self, roll: int) -> list[int]:
        if self.current is None:
            return []
        dist = self.distance_map(self.current)
        return [i for i, d in dist.items() if 0 < d <= roll]

    def describe(self) -> str:
        return (
            f"{len(self.nodes)} 节点 / {len(self.edges)} 连线，格距 {self.step}px，"
            f"当前位置 {'未识别' if self.current is None else self.nodes[self.current].kind}"
        )


def locate_current(
    bgr: np.ndarray[tuple[int, ...], np.dtype[np.uint8]],
    templates: tuple[Path, ...] = (CURRENT_TEMPLATE, CURRENT_BOSS_TEMPLATE, CURRENT_SPECIAL_TEMPLATE),
    threshold: float = CURRENT_THRESHOLD,
) -> tuple[str, int, int, float] | None:
    """在当前位置模板里取最高分，返回 (kind,x,y,score)。"""
    # 优先检查原尺寸，低置信时回退到原有的多尺寸定位。
    for scales, limit in (((1.0,), max(.73, threshold)), (DEFAULT_SCALES, threshold)):
        best: tuple[str, int, int, float] | None = None
        for path in templates:
            hit = find_current(bgr, path, limit, scales=scales)
            if hit and (best is None or hit[2] > best[3]):
                best = (path.stem, *hit)
        if best is not None:
            return best
    return None


def find_current(
    bgr: np.ndarray[tuple[int, ...], np.dtype[np.uint8]],
    template_path: Path = CURRENT_TEMPLATE,
    threshold: float = CURRENT_THRESHOLD,
    *, scales: tuple[float, ...] = DEFAULT_SCALES,
) -> tuple[int, int, float] | None:
    if not template_path.exists():
        return None
    tpl = cv2.imdecode(np.fromfile(str(template_path), np.uint8), cv2.IMREAD_GRAYSCALE)
    if tpl is None:
        return None
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    best: tuple[int, int, float] | None = None
    for scale in scales:
        tw = max(16, int(tpl.shape[1] * scale))
        th = max(16, int(tpl.shape[0] * scale))
        if tw >= gray.shape[1] or th >= gray.shape[0]:
            continue
        res = cv2.matchTemplate(gray, cv2.resize(tpl, (tw, th)), cv2.TM_CCOEFF_NORMED)
        _, score, _, loc = cv2.minMaxLoc(res)
        if score >= threshold and (best is None or score > best[2]):
            best = (loc[0] + tw // 2, loc[1] + th // 2, float(score))
    return best


def snap_boss(model: MapModel) -> int | None:
    """无蓝格时：首领必定在当前位置“一个节点”的距离上，用红块方向吸附。"""
    if model.boss is None or model.current is None:
        return model.boss
    boss = model.nodes[model.boss]
    cur = model.nodes[model.current]
    dx, dy = boss.x - cur.x, boss.y - cur.y
    dist = float(np.hypot(dx, dy))
    if dist <= 0:
        return model.boss
    if 0.8 * model.step < dist < 1.25 * model.step:
        ux, uy = dx / dist, dy / dist
        boss.x = round(cur.x + ux * model.step)
        boss.y = round(cur.y + uy * model.step)
    return model.boss


def infer_boss(model: MapModel) -> int | None:
    """首领格必定且只与休息格相连：休息格唯一的叶子邻居就是首领。"""
    for node in model.nodes:
        if node.kind != "rest":
            continue
        leaves = [
            neighbour
            for neighbour in model.neighbours(node.index)
            if neighbour != model.current
            and len(model.neighbours(neighbour)) == 1
        ]
        if len(leaves) == 1:
            model.boss = leaves[0]
            model.nodes[leaves[0]].kind = "boss"
            return model.boss
    return None


def build_model(
    scan: MapScan,
    current: tuple[int, int] | None = None,
    bgr: cv2.typing.MatLike | None = None,
) -> MapModel:
    step = int(scan.step or 196)
    model = MapModel(step=step)
    base_x = min(node.x for node in scan.nodes)
    base_y = min(node.y for node in scan.nodes)
    for index, node in enumerate(scan.nodes):
        model.nodes.append(
            GridNode(
                index=index,
                kind=node.kind,
                x=node.x,
                y=node.y,
                size=node.size,
                col=round((node.x - base_x) / step),
                row=round((node.y - base_y) / step),
            )
        )
    model.edges = {(min(edge), max(edge)) for edge in scan.edges}
    if current is not None:
        cx, cy = current
        best = min(model.nodes, key=lambda n: (n.x - cx) ** 2 + (n.y - cy) ** 2)
        model.current = best.index
    for grid_node in model.nodes:
        if grid_node.kind == "boss":
            model.boss = grid_node.index
            break
    if model.boss is None and model.current is not None and bgr is not None:
        cur = model.nodes[model.current]
        existing = [(n.x, n.y) for n in model.nodes]
        hit = find_boss_around(bgr, (cur.x, cur.y), step, existing)
        if hit is not None:
            x, y, _score = hit
            model.nodes.append(
                GridNode(
                    index=len(model.nodes),
                    kind="boss",
                    x=x,
                    y=y,
                    size=55,
                    col=round((x - base_x) / step),
                    row=round((y - base_y) / step),
                )
            )
            model.boss = len(model.nodes) - 1
    if model.boss is None:
        infer_boss(model)
    return model
