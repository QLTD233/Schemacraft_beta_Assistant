"""Nested ROI helpers: duplicate-and-align, parenting, tree walks.

The picker writes a flat list of :class:`~.roi.Region` objects; nesting is one
``parent`` string.  This module keeps that model small and testable: the GUI
only calls :func:`duplicate`, :func:`set_parent` and the tree walks.
"""

from __future__ import annotations

from .roi import Box, Region, RoiSet, bbox_of

DEFAULT_GAP = 8
DEFAULT_TOLERANCE = 12


def rect_points(box: Box) -> tuple[tuple[int, int], ...]:
    """``(x, y, w, h)`` -> clockwise corner points."""
    x, y, w, h = box
    return ((x, y), (x + w, y), (x + w, y + h), (x, y + h))


def box_inside(inner: Box, outer: Box, *, margin: int = 0) -> bool:
    ix, iy, iw, ih = inner
    ox, oy, ow, oh = outer
    return (
        ix >= ox - margin
        and iy >= oy - margin
        and ix + iw <= ox + ow + margin
        and iy + ih <= oy + oh + margin
    )


def duplicate(
    roi: RoiSet,
    name: str,
    *,
    gap: int = DEFAULT_GAP,
    tolerance: int = DEFAULT_TOLERANCE,
    prefix: str | None = None,
) -> Region:
    """Copy ``name`` next to itself, aligning top/height to the source.

    The copy goes to the right when there is room, otherwise below.  The
    caller then calls :func:`snap` on a dragged box; ``tolerance`` is the
    distance under which a dragged edge is pulled back onto the source edge.
    """
    source = roi.get(name)
    if source is None:
        raise KeyError(name)
    box = source.bbox
    x, y, w, h = box
    nx = x + w + gap
    ny = y
    if nx + w > roi.width:
        nx = x
        ny = y + h + gap
    new_name = roi.next_name(_prefix(prefix, name))
    copy = Region(
        name=new_name,
        points=rect_points((nx, ny, w, h)),
        kind=source.kind,
        note=source.note,
        template="",
        parent=source.parent,
    )
    return roi.add(copy)


def _prefix(prefix: str | None, name: str) -> str:
    if prefix:
        return prefix
    return name.rstrip("0123456789_-") or name


def snap(
    points: tuple[tuple[int, int], ...],
    anchor: Box,
    *,
    tolerance: int = DEFAULT_TOLERANCE,
) -> tuple[tuple[int, int], ...]:
    """Pull a drawn box onto ``anchor`` when its edges are within ``tolerance``."""
    x, y, w, h = bbox_of(points)
    ax, ay, aw, ah = anchor
    if abs(y - ay) <= tolerance:
        y = ay
    if abs((y + h) - (ay + ah)) <= tolerance:
        h = ah
    if abs(x - ax) <= tolerance:
        x = ax
    if abs((x + w) - (ax + aw)) <= tolerance:
        w = aw
    return rect_points((x, y, max(1, w), max(1, h)))


def snap_points(
    points: tuple[tuple[int, int], ...],
    anchor: Box,
    *,
    tolerance: int = DEFAULT_TOLERANCE,
) -> tuple[tuple[int, int], ...]:
    """Nudge individual vertices onto the anchor's edges/centre, keeping the polygon shape."""
    ax, ay, aw, ah = anchor
    targets_x = (ax, ax + aw // 2, ax + aw)
    targets_y = (ay, ay + ah // 2, ay + ah)
    snapped: list[tuple[int, int]] = []
    for x, y in points:
        nx, ny = x, y
        best = tolerance + 1
        for target in targets_x:
            delta = abs(x - target)
            if delta <= tolerance and delta < best:
                best = delta
                nx = target
        best = tolerance + 1
        for target in targets_y:
            delta = abs(y - target)
            if delta <= tolerance and delta < best:
                best = delta
                ny = target
        snapped.append((nx, ny))
    return tuple(snapped)


def set_parent(roi: RoiSet, child: str, parent: str | None) -> Region:
    """Nest ``child`` under ``parent`` (or detach with ``None``)."""
    region = roi.get(child)
    if region is None:
        raise KeyError(child)
    if parent is None:
        region.parent = ""
        return region
    host = roi.get(parent)
    if host is None:
        raise KeyError(parent)
    if host is region:
        raise ValueError("a region cannot be its own parent")
    if host.parent == region.name:
        raise ValueError("a region cannot be parent of its own parent")
    if not box_inside(region.bbox, host.bbox, margin=2):
        raise ValueError(f"{child!r} is not inside {parent!r}")
    region.parent = parent
    return region


def roots(roi: RoiSet) -> list[Region]:
    return [region for region in roi.regions if not region.parent]


def children_of(roi: RoiSet, name: str) -> list[Region]:
    return [region for region in roi.regions if region.parent == name]


def depth(roi: RoiSet, name: str) -> int:
    level = 0
    seen: set[str] = set()
    current = roi.get(name)
    while current is not None and current.parent and current.parent not in seen:
        seen.add(current.parent)
        level += 1
        current = roi.get(current.parent)
    return level


def tree(roi: RoiSet) -> list[tuple[int, Region]]:
    """Roots first, then each subtree depth-first."""
    out: list[tuple[int, Region]] = []

    def walk(region: Region, level: int) -> None:
        out.append((level, region))
        for child in children_of(roi, region.name):
            walk(child, level + 1)

    for region in roots(roi):
        walk(region, 0)
    return out


def descendants(roi: RoiSet, name: str) -> list[Region]:
    """All regions nested under *name*, depth-first (not including *name*)."""
    direct = [region for region in roi.regions if region.parent == name]
    result: list[Region] = []
    for child in direct:
        result.append(child)
        result.extend(descendants(roi, child.name))
    return result


def translate(region: Region, dx: float, dy: float) -> None:
    region.points = tuple((round(x + dx), round(y + dy)) for x, y in region.points)


def move_with_children(roi: RoiSet, name: str, dx: float, dy: float) -> list[str]:
    """Move *name* and everything nested under it; returns the moved names."""
    region = roi.get(name)
    if region is None:
        return []
    moved = [region, *descendants(roi, name)]
    for item in moved:
        translate(item, dx, dy)
    return [item.name for item in moved]


def snap_translation(
    roi: RoiSet,
    name: str,
    dx: float,
    dy: float,
    *,
    tolerance: float = 12.0,
) -> tuple[float, float]:
    """Nudge ``(dx, dy)`` so an edge/centre of *name* aligns with another box."""
    region = roi.get(name)
    if region is None:
        return dx, dy
    x, y, w, h = region.bbox
    moving_x = (x + dx, x + w / 2 + dx, x + w + dx)
    moving_y = (y + dy, y + h / 2 + dy, y + h + dy)
    best_x, best_y = dx, dy
    cost_x = cost_y = tolerance + 1
    skipped = {region.name, *(item.name for item in descendants(roi, name))}
    for other in roi.regions:
        if other.name in skipped:
            continue
        ox, oy, ow, oh = other.bbox
        for target in (ox, ox + ow / 2, ox + ow):
            for source in moving_x:
                adjust = target - source
                if abs(adjust) <= tolerance and abs(adjust) < cost_x:
                    cost_x = abs(adjust)
                    best_x = dx + adjust
        for target in (oy, oy + oh / 2, oy + oh):
            for source in moving_y:
                adjust = target - source
                if abs(adjust) <= tolerance and abs(adjust) < cost_y:
                    cost_y = abs(adjust)
                    best_y = dy + adjust
    return best_x, best_y
