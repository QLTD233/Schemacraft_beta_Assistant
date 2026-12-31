"""第五层首领定位。对齐同一位置平移得到的连续地图截图，按本局保存相对偏移。"""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from statistics import median
from typing import Any

DEFAULT_STEP = 197.0
PLANE5_TITLE_BOX = (71, 77, 318, 92)
Plane5Hint = "dict[str, Any]"


@dataclass
class Plane5Offset:
    current_x: int
    current_y: int
    boss_x: int
    boss_y: int
    step: float
    dx: int
    dy: int
    dcol: int
    drow: int
    boss_rel_kind: str  # "hint"（五层首领标记，未连线）或 "boss"（已连线首领格）

    def describe(self) -> str:
        side = "右" if self.dcol >= 0 else "左"
        horiz = f"{side}{abs(self.dcol)}" if self.dcol else "同列"
        vert = "下" if self.drow >= 0 else "上"
        vertical = f"{vert}{abs(self.drow)}" if self.drow else "同行"
        return (
            f"首领格相对当前：{horiz}、{vertical} 格 "
            f"(dx={self.dx}px, dy={self.dy}px, step={self.step:.0f}px)"
        )

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def estimate_step_from_nodes(
    current_xy: tuple[float, float],
    node_xy: Sequence[tuple[float, float]],
    *,
    fallback: float = DEFAULT_STEP,
) -> float:
    """从“当前 + 蓝格”的中心距估计格距。

    只取水平或竖直对齐的格对（地图格是正交网格，避免把斜向/跨两格的
    距离当成格距）；没有可用格对时退回 fixed fallback（最小缩放下 197px）。
    """

    pts: list[tuple[float, float]] = [(float(current_xy[0]), float(current_xy[1]))]
    pts.extend((float(x), float(y)) for x, y in node_xy)
    aligned: list[float] = []
    for i in range(len(pts)):
        for j in range(i + 1, len(pts)):
            dx = abs(pts[i][0] - pts[j][0])
            dy = abs(pts[i][1] - pts[j][1])
            dist = (dx * dx + dy * dy) ** 0.5
            if dist < 80 or dist > 420:
                continue
            if min(dx, dy) <= 0.2 * dist:  # 同一行/同一列
                aligned.append(dist)
    if not aligned:
        return float(fallback)
    aligned.sort()
    # 取最小的一簇（同一格距的若干相邻格对），排除“跨两格/三格”的距离
    dmin = aligned[0]
    cluster = [d for d in aligned if d <= 1.35 * dmin]
    return float(sum(cluster) / len(cluster))


def offset_from_centroids(
    current_xy: tuple[float, float],
    boss_xy: tuple[float, float],
    step: float = DEFAULT_STEP,
    *,
    boss_rel_kind: str = "hint",
) -> Plane5Offset:
    """质心差 → 网格偏移（round 到最近的整格）。"""

    cx, cy = float(current_xy[0]), float(current_xy[1])
    bx, by = float(boss_xy[0]), float(boss_xy[1])
    step = float(step) if step and step > 1 else DEFAULT_STEP
    dx = bx - cx
    dy = by - cy
    return Plane5Offset(
        current_x=round(cx),
        current_y=round(cy),
        boss_x=round(bx),
        boss_y=round(by),
        step=step,
        dx=round(dx),
        dy=round(dy),
        dcol=round(dx / step),
        drow=round(dy / step),
        boss_rel_kind=boss_rel_kind,
    )


def boss_grid_position(current_col: int, current_row: int, offset: Plane5Offset) -> tuple[int, int]:
    """当前格 (col,row) + 偏移 → 首领格网格坐标（给本地寻路模型用）。"""

    return int(current_col) + offset.dcol, int(current_row) + offset.drow


def plane_title_is_five(text: str) -> bool:
    compact = "".join(str(text).split())
    return "5图" in compact or ("5" in compact and "图式" in compact)


def align_views(first: Any, second: Any, step: float) -> tuple[int, int] | None:
    """仅接受至少三枚非共线蓝格一致支持的唯一平移，拒绝重复布局。"""
    def points(scan: Any) -> list[tuple[int, int]]:
        return [(n.x, n.y) for n in scan.nodes if n.kind == "blue"]

    before, after = points(first), points(second)
    tolerance = step * 0.14
    votes: dict[tuple[int, int], int] = {}
    for x, y in before:
        for u, v in after:
            dx, dy = u - x, v - y
            pairs = [(a, b, c-a, d-b) for a, b in before for c, d in after
                     if max(abs(c-a-dx), abs(d-b-dy)) < tolerance]
            if len(pairs) < 3:
                continue
            a, b = pairs[0][:2]
            if not any(abs((c-a)*(f-b)-(d-b)*(e-a)) > step**2 * 0.45
                       for c, d, *_ in pairs for e, f, *_ in pairs):
                continue
            shift = (round(median(p[2] for p in pairs)), round(median(p[3] for p in pairs)))
            votes[shift] = len(pairs)
    if not votes:
        return None
    best = max(votes, key=lambda k: votes[k])
    if any(count == votes[best] and max(abs(x-best[0]), abs(y-best[1])) > tolerance
           for (x, y), count in votes.items()):
        return None
    return best


def _verified_boss(frame: Any, scan: Any) -> Any:
    import cv2

    from .mapscan2 import BOSS_KEYS, _red_templates

    h, w = frame.shape[:2]
    for node in (scan.boss, scan.hint):
        if node is None or not (64 <= node.x < w-64 and 64 <= node.y < h-64):
            continue
        # 未连线的远处首领会放大显示。仅用于估计方向，不将红块作为可点击节点。
        crop = cv2.cvtColor(frame[node.y-64:node.y+65, node.x-64:node.x+65], cv2.COLOR_BGR2GRAY)
        for key, template in _red_templates().items():
            if key in BOSS_KEYS and cv2.matchTemplate(crop, template, cv2.TM_CCOEFF_NORMED).max() >= 0.5:
                return node
    return None


def measure_plane5(
    bgr: Any,
    *,
    reader: Any = None,
    step: float | None = None,
    current: tuple[float, float] | None = None,
    views: Sequence[Any] = (),
) -> tuple[Plane5Offset | None, str]:
    """从地图截图测量第 5 层首领相对当前格偏移。返回 (offset, 说明)。

    当前格与首领可分处同一位置的不同平移视图。必须通过标题、重叠格和首领模板校验。
    """

    import cv2

    from .mapmodel import find_current
    from .mapscan2 import scan_map

    if bgr is None or getattr(bgr, "size", 0) == 0:
        return None, "空图片"
    x, y, w, h = PLANE5_TITLE_BOX
    title_crop = cv2.cvtColor(bgr[y : y + h, x : x + w], cv2.COLOR_BGR2RGB)
    title_crop = cv2.resize(title_crop, None, fx=2.0, fy=2.0, interpolation=cv2.INTER_CUBIC)
    title = ""
    if reader is not None:
        try:
            title = str(reader(title_crop))
        except Exception:
            title = ""
    else:
        try:
            from ..tools.windows_ocr import read_text

            title = read_text(title_crop)
        except Exception:
            title = ""
    if title and not plane_title_is_five(title):
        return None, f"当前不是第5图式（标题={title!r}）"
    if not title:
        return None, "标题 OCR 失败，无法确认第5图式"
    scan = scan_map(bgr)
    cur = current
    if cur is None:
        found = find_current(bgr)
        if found is None:
            return None, "未找到当前位置标记"
        cur = (found[0], found[1])
    if step and step > 1:
        eff_step = float(step)
    else:
        blues = [(n.x, n.y) for n in scan.nodes if n.kind == "blue"]
        eff_step = estimate_step_from_nodes(cur, blues, fallback=DEFAULT_STEP)
    if not step and not DEFAULT_STEP * 0.85 <= eff_step <= DEFAULT_STEP * 1.15:
        eff_step = DEFAULT_STEP
    dx = dy = 0
    boss_node = _verified_boss(bgr, scan)
    for view in views:
        if boss_node is not None:
            break
        if view is None or view.shape != bgr.shape:
            return None, "地图视图尺寸不同"
        other = scan_map(view)
        shift = align_views(scan, other, eff_step)
        if shift is None:
            return None, "重叠格不足或存在多个对齐方案，等待再次扫描"
        dx += shift[0]
        dy += shift[1]
        scan = other
        boss_node = _verified_boss(view, scan)
    if boss_node is None:
        return None, "首领未入镜或图标不明确，等待再次扫描"
    off = offset_from_centroids(cur, (boss_node.x-dx, boss_node.y-dy), eff_step,
                                boss_rel_kind=boss_node.kind)
    if ((off.dcol, off.drow) == (0, 0) or
            max(abs(off.dx-off.dcol*eff_step), abs(off.dy-off.drow*eff_step)) > eff_step * 0.22):
        return None, "首领标记偏离网格，跳过本次定位"
    return off, "ok"


def load_plane5_hint(state_path: Path, *, run_id: str | None = None) -> dict[str, Any] | None:
    try:
        data = json.loads(Path(state_path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if isinstance(data, dict) and all(type(data.get(k)) is int for k in ("dcol", "drow")):
        return data if run_id is None or data.get("run_id") == run_id else None
    return None


def record_plane5_hint(
    state_path: Path,
    offset: Plane5Offset,
    *,
    force: bool = False,
    plane: int = 5,
    run_id: str | None = None,
) -> tuple[bool, dict[str, Any]]:
    """仅记录一次：已有记录且 force=False 时直接返回旧记录 (False, old)。"""

    existing = load_plane5_hint(state_path, run_id=run_id)
    if existing is not None and not force:
        return False, existing
    data = offset.to_dict()
    data["run_id"] = run_id
    data["plane"] = plane
    data["recorded_at"] = datetime.now().isoformat(timespec="seconds")
    path = Path(state_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return True, data


__all__ = [
    "DEFAULT_STEP",
    "PLANE5_TITLE_BOX",
    "Plane5Offset",
    "boss_grid_position",
    "estimate_step_from_nodes",
    "load_plane5_hint",
    "measure_plane5",
    "offset_from_centroids",
    "plane_title_is_five",
    "record_plane5_hint",
]
