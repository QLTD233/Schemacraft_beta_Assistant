"""寻路地图的 chamfer 图标定位 + 网格吸附（在 mapscan2 的颜色掩膜基础上）。

定位思路：

1. 颜色掩膜得到「蓝格候选」（沿用 mapscan2，质心只当粗定位）；
2. 对每个候选，在 ±60px 内用模板笔画做 **chamfer 匹配**（笔画点到最近边缘的距离），
   取距离最小的位置作为图标中心——不再依赖 splash 质心；
3. 用候选中心拟合等距格点（x0/step），把中心吸附到格点；
4. 分类分数 = 1 - 平均距离/(step/2)，阈值默认 0.62。

旧逻辑保留在 ``mapscan2_legacy.py`` / ``mapscan2.py``，本模块不替换它们。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import cv2
import numpy as np

from .mapscan2 import MapNode, MapScan, _blue_nodes, _masks, _red_blobs, load_bgr  # noqa: F401

ICON_SCALES = (0.5, 0.58, 0.66, 0.74, 0.82, 0.9)
OFFSETS = tuple(range(-40, 41, 8))
DEFAULT_THRESHOLD = 0.62


@dataclass
class IconHit:
    x: int
    y: int
    name: str | None
    score: float
    kind: str = "blue"


@dataclass
class IconScan:
    hits: list[IconHit] = field(default_factory=list)
    step: float = 0.0
    origin: tuple[float, float] = (0.0, 0.0)
    edges: list[tuple[int, int]] = field(default_factory=list)

    def describe(self) -> str:
        parts = [f"{len(self.hits)} 图标 / {len(self.edges)} 连线"]
        if self.step:
            parts.append(f"格距 {self.step:.0f}px")
        return "，".join(parts)


def _stroke_points(stroke: Any, size: int) -> tuple[Any, Any]:
    """把 96×96 的模板笔画换算成「以中心为原点」的坐标点。"""
    ys, xs = np.where(stroke > 0.35)
    if not len(xs):
        return np.zeros(0), np.zeros(0)
    px = (xs / stroke.shape[1] - 0.5) * size
    py = (ys / stroke.shape[0] - 0.5) * size
    return px, py


def _edges(gray: Any) -> Any:
    g = gray.astype(np.float32)
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (9, 9))
    top = cv2.morphologyEx(g, cv2.MORPH_TOPHAT, kernel)
    _, binary = cv2.threshold(top, max(18.0, float(top.max()) * 0.35), 255, cv2.THRESH_BINARY)
    return binary


def _distance(binary: Any) -> Any:
    return cv2.distanceTransform((binary == 0).astype(np.uint8), cv2.DIST_L2, 5)


def _chamfer(
    dist: Any, px: Any, py: Any, cx: float, cy: float, size: int = 1
) -> tuple[float, float]:
    """返回 (命中覆盖率, 平均距离)；覆盖率 = 3px 内的模板点占比。"""
    xs = (px * size + cx).astype(np.int32)
    ys = (py * size + cy).astype(np.int32)
    h, w = dist.shape
    inside = (xs >= 0) & (xs < w) & (ys >= 0) & (ys < h)
    if inside.sum() < 0.6 * len(xs):
        return 0.0, 1e9
    values = dist[ys[inside], xs[inside]]
    coverage = float((values <= 3.0).mean())
    return coverage, float(values.mean())


def _best_at(dist: Any, stroke: Any, cx: float, cy: float, step: float) -> tuple[float, int, int, int]:
    best = (-1.0, 0, 0, 0)
    for size in (int(step * s) for s in ICON_SCALES):
        px, py = _stroke_points(stroke, size)
        if not len(px):
            continue
        for dx in OFFSETS:
            for dy in OFFSETS:
                coverage, _mean = _chamfer(dist, px, py, cx + dx, cy + dy)
                if coverage > best[0]:
                    best = (coverage, dx, dy, size)
    return best


def fit_grid(points: list[tuple[int, int]], step: float) -> tuple[float, float]:
    """返回格点原点 (ox, oy)，用于把中心吸附到格点。"""
    if not points or step <= 0:
        return 0.0, 0.0
    xs = np.array([p[0] for p in points], float)
    ys = np.array([p[1] for p in points], float)
    ox = float(np.median(xs - np.round(xs / step) * step))
    oy = float(np.median(ys - np.round(ys / step) * step))
    return ox, oy


def scan_icons(
    bgr: Any,
    templates: Any,
    *,
    threshold: float = DEFAULT_THRESHOLD,
    snap: bool = True,
) -> IconScan:
    """颜色掩膜出候选 → chamfer 定位 → 网格吸附 → 分类型。"""
    blue, _red = _masks(bgr)
    candidates = _blue_nodes(blue)
    if len(candidates) < 2:
        blue, _red = _masks(bgr, relaxed=True)
        candidates = _blue_nodes(blue)
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    dist = _distance(_edges(gray))

    hits: list[IconHit] = []
    for node in candidates:
        best_name: str | None = None
        best_score = 0.0
        best_xy = (node.x, node.y)
        for template in templates.items:
            score, dx, dy, _size = _best_at(dist, template.stroke, node.x, node.y, step=196)
            if score > best_score:
                best_name, best_score = template.name, score
                best_xy = (node.x + dx, node.y + dy)
        hits.append(IconHit(best_xy[0], best_xy[1], best_name, round(best_score, 3)))

    step = 0.0
    if len(hits) >= 2:
        gaps = sorted(
            float(np.hypot(hits[i].x - hits[j].x, hits[i].y - hits[j].y))
            for i in range(len(hits))
            for j in range(i + 1, len(hits))
        )
        gaps = [g for g in gaps if g >= 80]
        step = float(np.median(gaps[: max(1, len(gaps) // 3)])) if gaps else 0.0

    origin = (0.0, 0.0)
    if snap and step > 0:
        origin = fit_grid([(h.x, h.y) for h in hits], step)
        ox, oy = origin
        for hit in hits:
            hit.x = int(round((hit.x - ox) / step) * step + ox)
            hit.y = int(round((hit.y - oy) / step) * step + oy)

    return IconScan(hits=hits, step=step, origin=origin)
