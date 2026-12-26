"""寻路界面（最小缩放）的“颜色掩膜”扫描。

按 12/13 的界面：

* 蓝格：``B - max(G, R)`` 高的 splash，用距离变换取峰；
* 红块：五层提示（最暗的那团红）和真首领格都红，先按亮度粗分，
  首领格再用“必须挂一条蓝线”确认；
* 连线：两节点之间的直线采样，蓝像素占比够高就有边。

灰格 / 已走格暂不在这里判（等 ``--highlight`` 模板补进来）。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

try:  # pragma: no cover
    import cv2
except Exception:  # pragma: no cover
    cv2 = None  # type: ignore[assignment]
cv: Any = cv2


class MapScanError(ValueError):
    """扫描失败。"""


@dataclass
class MapNode:
    x: int
    y: int
    size: int
    kind: str = "blue"
    score: float = 0.0


@dataclass
class MapScan:
    nodes: list[MapNode] = field(default_factory=list)
    edges: list[tuple[int, int]] = field(default_factory=list)
    hint: MapNode | None = None
    boss: MapNode | None = None
    step: float = 0.0

    def describe(self) -> str:
        parts = [f"{len(self.nodes)} 节点 / {len(self.edges)} 连线"]
        if self.step:
            parts.append(f"格距 {self.step:.0f}px")
        if self.hint is not None:
            parts.append(f"五层提示 ({self.hint.x},{self.hint.y})")
        if self.boss is not None:
            parts.append(f"首领格 ({self.boss.x},{self.boss.y})")
        return "，".join(parts)


def _masks(bgr: Any, *, relaxed: bool = False) -> tuple[Any, Any]:
    b = bgr[:, :, 0].astype(np.int16)
    g = bgr[:, :, 1].astype(np.int16)
    r = bgr[:, :, 2].astype(np.int16)
    blue_thr, blue_min = (15, 50) if relaxed else (35, 90)
    blue = (b - np.maximum(g, r) > blue_thr) & (b > blue_min)
    red = (r - np.maximum(g, b) > 50) & (r > 60)
    return blue.astype(np.uint8), red.astype(np.uint8)


MAP_ROI = (120, 120, 1980, 1160)  # x0, y0, x1, y1：不含右上角 HUD 与右下角骰子条


def _blue_nodes(blue: Any) -> list[MapNode]:
    assert cv is not None
    x0, y0, x1, y1 = MAP_ROI
    roi = blue[y0:y1, x0:x1]
    dist = cv.distanceTransform(roi, cv.DIST_L2, 5)
    if dist.max() <= 0:
        return []
    peaks = (dist > max(10.0, dist.max() * 0.45)).astype(np.uint8)
    count, _lab, stats, cents = cv.connectedComponentsWithStats(peaks, 8)
    raw: list[MapNode] = []
    for i in range(1, count):
        area = float(stats[i, cv2.CC_STAT_AREA])
        if area < 120:
            continue
        cx = float(cents[i][0]) + x0
        cy = float(cents[i][1]) + y0
        if cy < 120 or cy > 1160:
            continue
        if cx > 1980:
            continue
        raw.append(MapNode(int(cx), int(cy), int(np.sqrt(area / 3.14) * 2.4)))
    raw.sort(key=lambda node: node.size, reverse=True)
    nodes: list[MapNode] = []
    for node in raw:
        if all(np.hypot(node.x - kept.x, node.y - kept.y) > 80 for kept in nodes):
            nodes.append(node)
    return nodes


def _red_blobs(red: Any, bgr: Any) -> list[MapNode]:
    assert cv is not None
    count, _lab, stats, cents = cv.connectedComponentsWithStats(red, 8)
    blobs: list[MapNode] = []
    for i in range(1, count):
        area = int(stats[i, cv2.CC_STAT_AREA])
        if area < 800:
            continue
        cx, cy = float(cents[i][0]), float(cents[i][1])
        x0 = max(0, int(cx) - 20)
        y0 = max(0, int(cy) - 20)
        patch = bgr[y0 : int(cy) + 20, x0 : int(cx) + 20]
        mean_r = float(patch[:, :, 2].mean()) if patch.size else 0.0
        blobs.append(MapNode(int(cx), int(cy), max(stats[i, 2], stats[i, 3]), "red", mean_r))
    return blobs


def _edge_score(blue: Any, a: MapNode, b: MapNode) -> float:
    steps = max(12, int(np.hypot(b.x - a.x, b.y - a.y) / 6))
    hits = 0
    for i in range(steps + 1):
        t = 0.15 + 0.7 * i / steps
        x = int(a.x + (b.x - a.x) * t)
        y = int(a.y + (b.y - a.y) * t)
        inside = 0 <= y < blue.shape[0] and 0 <= x < blue.shape[1]
        if inside and blue[max(0, y - 10) : y + 11, max(0, x - 10) : x + 11].any():
            hits += 1
    return hits / (steps + 1)


def scan_map(bgr: Any, *, relaxed: bool | None = None) -> MapScan:
    """从最小缩放的寻路截图读蓝格、红提示/首领与蓝线。

    ``relaxed=None`` 时先用严格阈值，节点不足 3 个再自动放宽一次。
    """

    if cv is None:  # pragma: no cover
        raise MapScanError("需要 opencv-python")
    if relaxed is None:
        strict = scan_map(bgr, relaxed=False)
        if len([n for n in strict.nodes if n.kind == "blue"]) >= 5:
            return strict
        loose = scan_map(bgr, relaxed=True)
        if len(loose.nodes) > len(strict.nodes):
            return loose
        return strict
    blue, red = _masks(bgr, relaxed=relaxed)
    nodes = _blue_nodes(blue)
    blues = list(nodes)
    blobs = _red_blobs(red, bgr)

    hint: MapNode | None = None
    boss: MapNode | None = None
    for blob in blobs:
        attached = any(_edge_score(blue, blob, other) >= 0.75 for other in blues)
        if attached:
            blob.kind = "boss"
            if boss is None or blob.score > boss.score:
                boss = blob
        else:
            blob.kind = "hint"
            if hint is None or blob.score < hint.score:
                hint = blob

    edges: list[tuple[int, int]] = []
    index_of = {id(node): idx for idx, node in enumerate(nodes)}
    step_hint = _estimate_step(blues)
    edges.extend(
        (index_of[id(blues[i])], index_of[id(blues[j])])
        for i in range(len(blues))
        for j in range(i + 1, len(blues))
        if _edge_score(blue, blues[i], blues[j]) >= 0.75
        and _near_one_step(blues[i], blues[j], step_hint)
    )

    if hint is not None:
        nodes.append(hint)
    if boss is not None:
        nodes.append(boss)
        boss_idx = len(nodes) - 1
        edges.extend(
            (boss_idx, index_of[id(other)])
            for other in blues
            if _edge_score(blue, boss, other) >= 0.75
        )

    return MapScan(nodes=nodes, edges=edges, hint=hint, boss=boss, step=_estimate_step(blues))


def _near_one_step(a: MapNode, b: MapNode, step: float) -> bool:
    if step <= 0:
        return True
    distance = float(np.hypot(a.x - b.x, a.y - b.y))
    return 0.6 * step <= distance <= 1.5 * step


def _estimate_step(blues: list[MapNode]) -> float:
    if len(blues) < 2:
        return 0.0
    gaps: list[float] = []
    for a in range(len(blues)):
        for b in range(a + 1, len(blues)):
            dist = float(np.hypot(blues[a].x - blues[b].x, blues[a].y - blues[b].y))
            if dist >= 80:
                gaps.append(dist)
    if not gaps:
        return 0.0
    gaps.sort()
    close = gaps[: max(1, len(gaps) // 3)]
    return float(np.median(close))


def load_bgr(path: str | Path) -> Any:
    if cv is None:  # pragma: no cover
        raise MapScanError("需要 opencv-python")
    img = cv.imdecode(np.fromfile(str(path), np.uint8), cv.IMREAD_COLOR)
    if img is None:
        raise MapScanError(f"读不了图片：{path}")
    return img


def blue_state(bgr: Any) -> dict[str, float]:
    """统计当前帧的蓝色强度（用来挑「最蓝」的帧做模板）。"""
    b = bgr[:, :, 0].astype(np.int16)
    g = bgr[:, :, 1].astype(np.int16)
    r = bgr[:, :, 2].astype(np.int16)
    depth = b - np.maximum(g, r)
    mask = (depth > 20) & (b > 60)
    count = int(mask.sum())
    if not count:
        return {"share": 0.0, "mean_b": 0.0, "mean_g": 0.0, "mean_r": 0.0, "deep": 0.0}
    pixels = bgr[mask]
    return {
        "share": round(100.0 * count / mask.size, 2),
        "mean_b": round(float(pixels[:, 0].mean()), 1),
        "mean_g": round(float(pixels[:, 1].mean()), 1),
        "mean_r": round(float(pixels[:, 2].mean()), 1),
        "deep": float(depth[mask].max()),
    }


def classify_node(
    gray: Any,
    node: MapNode,
    templates: Any,
    *,
    halves: tuple[int, ...] = (36, 40, 48, 56),
    offsets: tuple[int, ...] = tuple(range(-60, 61, 10)),
) -> tuple[str | None, float]:
    """在节点附近做小范围平移+多尺寸搜索，抵消峰值质心的几像素偏差。"""
    from ..perception.icons import _canonical, _ncc

    best: tuple[str | None, float] = (None, -9.0)
    for half in halves:
        for dx in offsets:
            for dy in offsets:
                x = node.x + dx
                y = node.y + dy
                if y - half < 0 or x - half < 0:
                    continue
                patch = gray[y - half : y + half, x - half : x + half]
                if patch.shape[0] != 2 * half or patch.shape[1] != 2 * half:
                    continue
                stroke = _canonical(cv, np, patch)
                if stroke is None:
                    continue
                for template in templates.items:
                    score = _ncc(np, template.stroke, stroke)
                    if score > best[1]:
                        best = (template.name, float(score))
    return best
