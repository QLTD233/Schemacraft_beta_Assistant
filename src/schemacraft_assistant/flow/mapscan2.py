"""寻路界面（最小缩放）的“颜色掩膜”扫描。

按 12/13 的界面：

* 蓝格：``B - max(G, R)`` 高的 splash，用距离变换取峰；
* 红块：五层提示（最暗的那团红）和真首领格都红，先按亮度粗分，
  首领格再用“必须挂一条蓝线”确认；
* 连线：两节点之间的直线采样，蓝像素占比够高就有边。

已走格在投骰后按当前格、格距、已走记录及蓝线补入。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from functools import lru_cache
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
    special: MapNode | None = None
    reds: list[MapNode] = field(default_factory=list)
    step: float = 0.0

    def describe(self) -> str:
        parts = [f"{len(self.nodes)} 节点 / {len(self.edges)} 连线"]
        if self.step:
            parts.append(f"格距 {self.step:.0f}px")
        if self.hint is not None:
            parts.append(f"五层提示 ({self.hint.x},{self.hint.y})")
        if self.boss is not None:
            parts.append(f"首领格 ({self.boss.x},{self.boss.y})")
        if self.special is not None:
            parts.append(f"特殊事件格 ({self.special.x},{self.special.y})")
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
    # 精锐面具和诱惑眼睛切开蓝色光团，峰值低于普通格。限制全图最亮格对阈值的影响。
    peaks = (dist > min(14.0, max(10.0, dist.max() * 0.45))).astype(np.uint8)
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
    # 红 splash 会被中间的 “?”/beast 图标切成多块，先闭运算把同一格的红块接起来。
    kernel = cv.getStructuringElement(cv.MORPH_ELLIPSE, (21, 21))
    red = cv.morphologyEx(red, cv.MORPH_CLOSE, kernel)
    count, _lab, stats, cents = cv.connectedComponentsWithStats(red, 8)
    blobs: list[MapNode] = []
    for i in range(1, count):
        area = int(stats[i, cv2.CC_STAT_AREA])
        if area < 800:
            continue
        cx, cy = float(cents[i][0]), float(cents[i][1])
        if not (600 <= cx <= 2450 and 120 <= cy <= 1150):
            continue
        x0 = max(0, int(cx) - 20)
        y0 = max(0, int(cy) - 20)
        patch = bgr[y0 : int(cy) + 20, x0 : int(cx) + 20]
        mean_r = float(patch[:, :, 2].mean()) if patch.size else 0.0
        w_box, h_box = int(stats[i, 2]), int(stats[i, 3])
        if w_box < 70 or h_box < 70 or mean_r > 175:
            continue
        blobs.append(MapNode(int(cx), int(cy), max(w_box, h_box), "red", mean_r))
    blobs.sort(key=lambda node: node.size, reverse=True)
    merged: list[MapNode] = []
    for blob in blobs:
        if all(np.hypot(blob.x - kept.x, blob.y - kept.y) > 120 for kept in merged):
            merged.append(blob)
    return merged


MAP_TEMPLATE_DIR = Path(__file__).resolve().parent / "assets" / "map"
RED_TEMPLATE_DIR = MAP_TEMPLATE_DIR
SPECIAL_TEMPLATE_NAME = "special.png"
BOSS_TEMPLATE_NAME = "boss.png"
BOSS_TEMPLATES = (BOSS_TEMPLATE_NAME, "boss_sp.png", "boss_f5_sp.png")
BOSS_KEYS = frozenset(Path(name).stem for name in BOSS_TEMPLATES)
_red_templates_cache: dict[str, Any] | None = None


def _red_templates() -> dict[str, Any]:
    """加载“首领/特殊事件”红底图标模板（缺失则跳过）。"""
    global _red_templates_cache
    if _red_templates_cache is not None:
        return _red_templates_cache
    cache: dict[str, Any] = {}
    if cv is not None:
        for filename in (SPECIAL_TEMPLATE_NAME, *BOSS_TEMPLATES):
            path = RED_TEMPLATE_DIR / filename
            if not path.is_file():
                path = MAP_TEMPLATE_DIR / filename
            if path.is_file():
                cache[path.stem] = load_gray(path)
    _red_templates_cache = cache
    return cache


def _red_kind(bgr: Any, blob: MapNode) -> tuple[str, int, int]:
    """按图标模板区分“首领 / 特殊事件”红块，返回 (kind, x, y)。

    红块质心会被红色 splash 拖偏，所以在质心附近 ±80px 窗口内做模板匹配；
    匹配不到时回退为 boss（保持旧行为）。
    """
    templates = _red_templates()
    if not templates or cv is None:
        return "boss", blob.x, blob.y
    gray = cv.cvtColor(bgr, cv.COLOR_BGR2GRAY)
    x0, y0 = max(0, blob.x - 120), max(0, blob.y - 120)
    x1, y1 = min(gray.shape[1], blob.x + 120), min(gray.shape[0], blob.y + 120)
    win = gray[y0:y1, x0:x1]
    best_name, best_score, best_pos = "boss", 0.0, (blob.x, blob.y)
    for name, tpl in templates.items():
        if win.shape[0] < tpl.shape[0] or win.shape[1] < tpl.shape[1]:
            continue
        res = cv.matchTemplate(win, tpl, cv.TM_CCOEFF_NORMED)
        _, mx, _, loc = cv.minMaxLoc(res)
        if mx > best_score:
            best_name = "boss" if name in BOSS_KEYS else name
            best_score = float(mx)
            best_pos = (x0 + loc[0] + tpl.shape[1] // 2, y0 + loc[1] + tpl.shape[0] // 2)
    if best_score < 0.5:
        return "boss", blob.x, blob.y
    return best_name, best_pos[0], best_pos[1]


def _ring_blue(blue: Any, node: MapNode, r0: int = 45, r1: int = 95) -> int:
    """节点中心到 r0..r1 的环带里有多少蓝线像素。"""
    h, w = blue.shape[:2]
    x0, x1 = max(0, node.x - r1), min(w, node.x + r1)
    y0, y1 = max(0, node.y - r1), min(h, node.y + r1)
    if x1 <= x0 or y1 <= y0:
        return 0
    yy, xx = np.mgrid[y0:y1, x0:x1]
    d = np.hypot(xx - node.x, yy - node.y)
    band = (d > r0) & (d < r1)
    sub = blue[y0:y1, x0:x1]
    return int((sub > 0)[band].sum())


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
    special: MapNode | None = None
    for blob in blobs:
        attached = _ring_blue(blue, blob) > 0
        kind, tx, ty = _red_kind(bgr, blob)
        if kind == "boss":
            blob.x, blob.y = tx, ty
        if attached:
            if kind == "special":
                blob.kind = "special"
                x, y = tx, ty
                if special is None or blob.score < special.score:
                    special = MapNode(x, y, blob.size, "special", blob.score)
                blob.x, blob.y = x, y
            else:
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
    if special is not None:
        nodes.append(special)
        special_idx = len(nodes) - 1
        edges.extend(
            (special_idx, index_of[id(other)])
            for other in blues
            if _edge_score(blue, special, other) >= 0.75
        )

    return MapScan(
        nodes=nodes,
        edges=edges,
        hint=hint,
        boss=boss,
        special=special,
        reds=blobs,
        step=_estimate_step(blues),
    )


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


LANTERN_DY = -47  # 灯徽中心比格心低约 47px（实机标定，2560 宽）
def _red_ratio(bgr: cv2.typing.MatLike, x: int, y: int, half: int = 27) -> float:
    crop = bgr[max(0, y - half): y + half, max(0, x - half): x + half]
    b = crop[:, :, 0].astype(np.int16)
    g = crop[:, :, 1].astype(np.int16)
    r = crop[:, :, 2].astype(np.int16)
    mask = (r - np.maximum(g, b) > 50) & (r > 60)
    return float(mask.mean())


def find_boss_around(
    bgr: cv2.typing.MatLike,
    current: tuple[int, int],
    step: float,
    existing: list[tuple[int, int]],
    *,
    template_dir: Path | None = None,
    red_min: float = 0.35,
) -> tuple[int, int, float] | None:
    """按“首领与当前相距一格”搜索：以格心为圆心、0.85~1.2 step 环扫红块。

    返回 (x, y, score)。没有候选返回 None。
    """
    cx, cy = current[0], current[1] + LANTERN_DY
    paths = [(template_dir or MAP_TEMPLATE_DIR) / filename for filename in BOSS_TEMPLATES]
    templates = [load_gray(path) for path in paths if path.is_file()]
    best: tuple[int, int, float] | None = None
    for ang in range(0, 360, 5):
        rad_a = np.deg2rad(ang)
        for rad in np.arange(0.85 * step, 1.2 * step, 4.0):
            x = int(cx + np.cos(rad_a) * rad)
            y = int(cy + np.sin(rad_a) * rad)
            if not (600 < x < min(2300, bgr.shape[1]) and 120 < y < min(1150, bgr.shape[0])):
                continue
            if any(abs(x - ex) < 45 and abs(y - ey) < 45 for ex, ey in existing):
                continue
            red = _red_ratio(bgr, x, y)
            if red < red_min:
                continue
            ncc = max((_ncc_at(bgr, tpl, x, y) for tpl in templates), default=0.0)
            score = 0.5 * red + 0.5 * max(0.0, ncc)
            if best is None or score > best[2]:
                best = (x, y, round(score, 3))
    if best is None or not templates:
        return best
    rx, ry, nv = max(
        (_refine(bgr, tpl, best[0], best[1]) for tpl in templates), key=lambda hit: hit[2]
    )
    if nv >= 0.5:
        return (rx, ry, round(max(best[2], nv), 3))
    return best


def load_gray(path: str | Path) -> Any:
    data = np.fromfile(str(path), dtype=np.uint8)
    return cv2.imdecode(data, cv2.IMREAD_GRAYSCALE)


def _refine(bgr: cv2.typing.MatLike, tpl: cv2.typing.MatLike, x: int, y: int, half: int = 50) -> tuple[int, int, float]:
    x0, y0 = max(0, x - half), max(0, y - half)
    win = bgr[y0: y + half, x0: x + half]
    if win.shape[0] < tpl.shape[0] or win.shape[1] < tpl.shape[1]:
        return (x, y, 0.0)
    res = cv2.matchTemplate(cv2.cvtColor(win, cv2.COLOR_BGR2GRAY), tpl, cv2.TM_CCOEFF_NORMED)
    _, mx, _, loc = cv2.minMaxLoc(res)
    return (x0 + loc[0] + tpl.shape[1] // 2, y0 + loc[1] + tpl.shape[0] // 2, float(mx))


def _ncc_at(bgr: cv2.typing.MatLike, tpl: cv2.typing.MatLike, x: int, y: int, half: int = 30) -> float:
    x0, y0 = max(0, x - half), max(0, y - half)
    win = bgr[y0: y + half, x0: x + half]
    if win.shape[0] < tpl.shape[0] or win.shape[1] < tpl.shape[1]:
        return 0.0
    res = cv2.matchTemplate(cv2.cvtColor(win, cv2.COLOR_BGR2GRAY), tpl, cv2.TM_CCOEFF_NORMED)
    return float(res.max())


def _special_line(bgr: Any, a: MapNode, b: MapNode, step: float) -> bool:
    """特殊事件红光遮挡线端时，只复核相邻格之间的蓝色实线中段。"""
    if "special" not in (a.kind, b.kind):
        return False
    dx, dy = abs(a.x - b.x), abs(a.y - b.y)
    if min(dx, dy) > step * .10 or not .85 * step <= max(dx, dy) <= 1.15 * step:
        return False
    x, y = (a.x + b.x) // 2, (a.y + b.y) // 2
    length, width = round(.10 * step), round(.04 * step)
    w, h = (length, width) if dx > dy else (width, length)
    if min(x-w, y-h) < 0 or x+w >= bgr.shape[1] or y+h >= bgr.shape[0]:
        return False
    # 沿用地图严格蓝色掩膜，要求同一窄带内连续有线，排除零星蓝点。
    strip = _masks(bgr[y-h:y+h+1, x-w:x+w+1])[0]
    if dx > dy:
        strip = strip.T
    return any(float((strip[:, i:i+5].sum(axis=1) >= 2).mean()) >= .90
               for i in range(strip.shape[1] - 4))


def _grid_links(bgr: Any, scan: MapScan, index: int, step: float) -> None:
    """以灯徽为原点校准偏移的蓝格，并用校准后的格心复查漏掉的相邻连线。"""
    here = scan.nodes[index]
    cells = {index: (0, 0)}
    for i, node in enumerate(scan.nodes):
        if i == index or node.kind in {"hint", "boss"}:
            continue
        col, row = round((node.x - here.x) / step), round((node.y - here.y) / step)
        if not 1 <= abs(col) + abs(row) <= 3:
            continue
        x, y = round(here.x + col * step), round(here.y + row * step)
        if max(abs(node.x - x), abs(node.y - y)) > 0.20 * step:
            continue
        cells[i] = (col, row)
        if node.kind == "blue":
            node.x, node.y = x, y

    # 红格扫描可能把穿过中间格的长直线也接到首领。起点只能连接相邻格。
    previous = {tuple(sorted(edge)) for edge in scan.edges}
    scan.edges = [(a, b) for a, b in scan.edges if index not in (a, b)]
    blue = _masks(bgr, relaxed=True)[0]
    for i, (col, row) in cells.items():
        for j, (u, v) in cells.items():
            if i >= j or abs(col - u) + abs(row - v) != 1:
                continue
            if (i, j) in previous:
                if index in (i, j):
                    scan.edges.append((i, j))
            else:
                score = _edge_score(blue, scan.nodes[i], scan.nodes[j])
                if score >= .75 or (score >= .50 and _special_line(bgr, scan.nodes[i], scan.nodes[j], step)):
                    scan.edges.append((i, j))
    if any(index in edge for edge in scan.edges):
        scan.step = step


def _detail(gray: Any) -> Any:
    # 去掉缓慢变化的蓝光和底图，保留眼睛的轮廓、精锐面具和剑的笔画。
    patch = gray.astype(np.float32)
    return patch - cv2.GaussianBlur(patch, (0, 0), 2.5)


@lru_cache(maxsize=4)
def _blue_details(width: int) -> dict[str, list[Any]]:
    result: dict[str, list[Any]] = {}
    for kind in ("temptation", "elite", "battle", "event", "rest"):
        path = MAP_TEMPLATE_DIR / f"blue_{kind}.png"
        if not path.is_file():
            continue
        icon = load_gray(path)
        size = round(icon.shape[0] * width / 2560)
        result[kind] = [_detail(cv2.resize(icon, (sz, sz))) for sz in (size, size-2, size+2) if sz > 4]
    return result


def _blue_detail_match(gray: Any, node: MapNode) -> bool:
    scale = gray.shape[1] / 2560
    half = round(82 * scale)
    x0, y0 = max(0, node.x - half), max(0, node.y - half)
    patch = _detail(gray[y0:node.y + half, x0:node.x + half])
    scores = []
    for kind, icons in _blue_details(gray.shape[1]).items():
        best = (0.0, 0, 0)
        for icon in icons:
            h, w = icon.shape
            if h > patch.shape[0] or w > patch.shape[1]:
                continue
            _, score, _, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(patch, icon, cv2.TM_CCOEFF_NORMED))
            cx, cy = x0 + x + w // 2, y0 + y + h // 2
            if score > best[0] and np.hypot(cx-node.x, cy-node.y) <= 49 * scale:
                best = score, cx, cy
        scores.append((*best, kind))
    if not scores:
        return False
    scores.sort(reverse=True)
    score, x, y, kind = scores[0]
    if score < (0.28 if kind == "elite" else 0.34) or (len(scores) > 1 and score - scores[1][0] < 0.09):
        return False
    node.x, node.y, node.kind, node.score = x, y, kind, score
    return True


# 最小缩放时，正常蓝格在 120×120 范围内约有 8000 个蓝色像素。
MIN_BLUE_AREA = 4000


def _enough_blue(bgr: Any, node: MapNode) -> bool:
    x, y = node.x, node.y
    crop = bgr[max(0, y-60):y+60, max(0, x-60):x+60].astype(np.int16)
    blue = crop[:, :, 0]
    # 放宽亮度以保留暗色菱形格，排除背景的青色灯光。
    mask = (blue > 50) & (blue - np.maximum(crop[:, :, 1], crop[:, :, 2]) > 25)
    return bool(np.count_nonzero(mask) >= MIN_BLUE_AREA)


def _filter_blue_area(bgr: Any, scan: MapScan) -> None:
    # 只复核没有匹配到图标的候选，避免遮挡、动画令真实图标被误删。
    keep = [i for i, n in enumerate(scan.nodes) if n.kind != "blue" or _enough_blue(bgr, n)]
    if len(keep) == len(scan.nodes):
        return
    remap = {old: new for new, old in enumerate(keep)}
    scan.nodes = [scan.nodes[i] for i in keep]
    scan.edges = [(remap[a], remap[b]) for a, b in scan.edges if a in remap and b in remap]


def prepare_route_scan(
    bgr: Any, scan: MapScan, current: tuple[int, int] | None
) -> None:
    """给规划用的扫描结果补上蓝格类型和被灯徽遮住的当前节点。仅适用最小缩放。"""
    from ..perception.icons import IconTemplates

    icons = IconTemplates(RED_TEMPLATE_DIR, state="blue")
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    for node in scan.nodes:
        if node.kind != "blue" or _blue_detail_match(gray, node):
            continue
        if not icons.items:
            continue
        name, score = classify_node(gray, node, icons)
        if name in {"blue_rest", "blue_event", "blue_battle", "blue_elite"} and score >= 0.60:
            node.kind = str(name).removeprefix("blue_")
            # 发光区域的质心可能偏离图案中心。仅在最小缩放模板吻合时微调。
            template = RED_TEMPLATE_DIR / f"{name}.png"
            if template.is_file() and bgr.shape[1] == 2560:
                tx, ty, confidence = _refine(bgr, load_gray(template), node.x, node.y, half=60)
                if confidence >= 0.45 and np.hypot(tx - node.x, ty - node.y) <= 30:
                    node.x, node.y = tx, ty
    _filter_blue_area(bgr, scan)
    if current is None:
        return
    x, y = current
    # 色块质心受图标遮挡会漂移。用最小缩放的格距校验，不让跨两格的蓝线变成捷径。
    step = 197 * bgr.shape[1] / 2560
    for i, node in enumerate(scan.nodes):
        if node.kind in {"boss", "hint", "special"} and np.hypot(node.x - x, node.y - y) < step * 0.45:
            if scan.boss is node:
                scan.boss = None
            if scan.hint is node:
                scan.hint = None
            if scan.special is node:
                scan.special = None
            node.kind, node.x, node.y = "current", x, y
            _grid_links(bgr, scan, i, step)
            return
    if any(np.hypot(n.x - x, n.y - y) < step * 0.45 for n in scan.nodes):
        return
    blue, _ = _masks(bgr, relaxed=True)
    here = MapNode(x, y, 55, "current")
    index = len(scan.nodes)
    for i, node in enumerate(scan.nodes):
        if node.kind == "hint":
            continue
        dx, dy = abs(node.x - x), abs(node.y - y)
        if min(dx, dy) > step * 0.30 or not 0.7 * step <= max(dx, dy) <= 1.3 * step:
            continue
        score = _edge_score(blue, here, node)
        if score < .75 and (score < .50 or not _special_line(bgr, here, node, step)):
            continue
        if node.kind == "boss":
            # 首领只与休整格相连。已在其相邻格时，休整已完成。
            here.kind = "rest"
            scan.step = float(max(dx, dy))
            scan.edges = [(a, b) for a, b in scan.edges if i not in (a, b)]
        scan.edges.append((index, i))
    scan.nodes.append(here)
    if scan.boss is not None and here.kind != "rest":
        # 首领只连休整。红色扫描可能把跨多格的直线也当成首领边，先核实相邻格。
        boss = scan.boss
        neighbours = []
        for a, b in scan.edges:
            if scan.nodes[a] is boss or scan.nodes[b] is boss:
                other = scan.nodes[b] if scan.nodes[a] is boss else scan.nodes[a]
                dx, dy = abs(boss.x - other.x), abs(boss.y - other.y)
                if min(dx, dy) <= 0.25 * step and 0.75 * step <= max(dx, dy) <= 1.25 * step:
                    neighbours.append(other)
        if len(neighbours) == 1 and neighbours[0].kind in {"blue", "rest"}:
            neighbours[0].kind = "rest"
            scan.edges = [(a, b) for a, b in scan.edges if
                          (scan.nodes[a] is not boss and scan.nodes[b] is not boss)
                          or neighbours[0] in (scan.nodes[a], scan.nodes[b])]
    if any(n.kind in {"rest", "elite", "temptation"} for n in scan.nodes[:-1]):
        _grid_links(bgr, scan, index, step)
    # 单出口时背景蓝点会把估计格距拉大到数倍。只采信与当前位置有实线的邻格。
    if len(scan.edges) == 1 and scan.edges[0][0] == index and (not scan.step or scan.step > step * 1.5):
        neighbor = scan.nodes[scan.edges[0][1]]
        scan.step = float(max(abs(neighbor.x - x), abs(neighbor.y - y)))

def add_passed_nodes(
    bgr: Any, scan: MapScan, current: tuple[int, int], visited: set[tuple[int, int]], roll: int,
) -> None:
    """只补入骰程内、有蓝色连线的旧格。已知坐标不依赖黑色图案的亮度。"""
    if bgr is None or not scan.nodes:
        return
    step = 197 * bgr.shape[1] / 2560
    cx, cy = current
    blue = _masks(bgr, relaxed=True)[0]
    path = MAP_TEMPLATE_DIR / "passed.png"
    template = load_gray(path) if path.is_file() else None
    cells = {}
    for index, node in enumerate(scan.nodes):
        if node.kind == "hint":
            continue
        col, row = round((node.x - cx) / step), round((node.y - cy) / step)
        if max(abs(node.x - cx - col * step), abs(node.y - cy - row * step)) < step * 0.30:
            cells[col, row] = index
    if (0, 0) not in cells:
        return
    added = set()
    for col in range(-roll, roll + 1):
        for row in range(-roll, roll + 1):
            if abs(col) + abs(row) > roll or (col, row) in cells:
                continue
            x, y = round(cx + col * step), round(cy + row * step)
            if not (120 <= x <= 1980 and 110 <= y <= 1160):
                continue
            score = _ncc_at(bgr, template, x, y, half=70) if template is not None else 0.0
            if (col, row) not in visited and score < 0.67:
                continue
            node = MapNode(x, y, 107, "passed", score)
            # 单看图标不足以证明当前可走。仅允许网格邻居之间有实线的落点。
            if not any(_edge_score(blue, node, MapNode(round(x + dx * step), round(y + dy * step), 55))
                       >= 0.75 for dx, dy in ((1, 0), (0, 1), (-1, 0), (0, -1))):
                continue
            cells[col, row] = len(scan.nodes)
            added.add(len(scan.nodes))
            scan.nodes.append(node)
    for (col, row), i in cells.items():
        for neighbor in ((col+1, row), (col, row+1)):
            j = cells.get(neighbor)
            if j is None or (i not in added and j not in added):
                continue
            if _edge_score(blue, scan.nodes[i], scan.nodes[j]) >= 0.75:
                scan.edges.append((i, j))
                scan.step = step
