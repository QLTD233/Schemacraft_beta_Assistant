"""Turn a single game frame into a structured map view.

The scanner looks for the blue "reachable" splashes the game paints after a
dice roll.  It is intentionally tolerant about zoom: node size is measured
from the image instead of being hard-coded, and the lattice step is derived
from the detected nodes, so the same code works at native zoom and at the
zoomed-out level.

OpenCV is optional.  Import it lazily so the rest of the package (and the
test suite) keeps working on machines without the vision extra.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ..capture.frame import CaptureError, Frame, image_from_file
from ..model.enums import NodeState

if TYPE_CHECKING:  # pragma: no cover - typing only
    from .icons import IconTemplates

MAP_SCAN_ERROR_HINT = (
    "map scanning needs the vision extra: python -m pip install -e '.[vision]'"
)

#: Splash blobs smaller than this are noise (text, icons, HUD accents).
_MIN_SPLASH_AREA = 1200
#: Morphological opening kernel; wide enough to erase the thin blue wires so
#: splashes that touch each other are separated into one blob per node.
_SPLASH_KERNEL = 21
#: Bounding boxes overlapping the HUD are ignored (dice badge + throw counter).
_HUD_X = 1980
_HUD_Y = 900
#: The party bar starts here; a splash may dip below but not past this line.
_MAP_BOTTOM = 1240


class MapScanError(RuntimeError):
    """Raised when a frame cannot be scanned (missing vision dependency)."""


def _cv2() -> Any:
    try:
        import cv2
    except ImportError as exc:  # pragma: no cover - depends on environment
        raise MapScanError(MAP_SCAN_ERROR_HINT) from exc
    return cv2


def _np() -> Any:
    try:
        import numpy
    except ImportError as exc:  # pragma: no cover - depends on environment
        raise MapScanError(MAP_SCAN_ERROR_HINT) from exc
    return numpy


@dataclass(frozen=True, slots=True)
class MapNode:
    """One node as seen on screen."""

    id: int
    x: float
    y: float
    size: int
    state: NodeState = NodeState.REACHABLE
    icon: str | None = None
    """Short icon name such as ``battle`` / ``event`` / ``rest`` (if matched)."""
    confidence: float = 0.0

    def to_dict(self) -> dict[str, object]:
        return {
            "id": self.id,
            "x": round(self.x, 1),
            "y": round(self.y, 1),
            "size": self.size,
            "state": self.state.value,
            "icon": self.icon,
            "confidence": round(self.confidence, 3),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> MapNode:
        return cls(
            id=data["id"],
            x=float(data["x"]),
            y=float(data["y"]),
            size=int(data.get("size", 100)),
            state=NodeState(data.get("state", NodeState.REACHABLE.value)),
            icon=data.get("icon"),
            confidence=float(data.get("confidence", 0.0)),
        )


@dataclass(frozen=True, slots=True)
class DetectedMap:
    """A map snapshot in screen coordinates."""

    width: int
    height: int
    step: float
    nodes: tuple[MapNode, ...] = ()
    edges: frozenset[tuple[int, int]] = frozenset()
    note: str = ""

    @property
    def node_ids(self) -> tuple[int, ...]:
        return tuple(node.id for node in self.nodes)

    def node(self, node_id: int) -> MapNode:
        for node in self.nodes:
            if node.id == node_id:
                return node
        raise KeyError(node_id)

    def cells(self) -> dict[int, tuple[int, int]]:
        """Quantise node positions onto a lattice ``(col, row)`` grid."""
        if not self.nodes:
            return {}
        x0 = min(node.x for node in self.nodes)
        y0 = min(node.y for node in self.nodes)
        step = self.step or 1.0
        cells: dict[int, tuple[int, int]] = {}
        for node in self.nodes:
            cells[node.id] = (
                round((node.x - x0) / step),
                round((node.y - y0) / step),
            )
        return cells

    def with_nodes(self, nodes: tuple[MapNode, ...]) -> DetectedMap:
        return DetectedMap(self.width, self.height, self.step, nodes, self.edges, self.note)

    def to_dict(self) -> dict[str, object]:
        return {
            "width": self.width,
            "height": self.height,
            "step": round(self.step, 2),
            "note": self.note,
            "nodes": [node.to_dict() for node in self.nodes],
            "edges": sorted([a, b] for a, b in self.edges),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> DetectedMap:
        edges = frozenset((int(a), int(b)) for a, b in data.get("edges", []))
        return cls(
            width=int(data.get("width", 0)),
            height=int(data.get("height", 0)),
            step=float(data.get("step", 0.0)),
            nodes=tuple(MapNode.from_dict(item) for item in data.get("nodes", [])),
            edges=edges,
            note=str(data.get("note", "")),
        )


def scan_path(path: str, **kwargs: Any) -> DetectedMap:
    """Convenience wrapper: load an image file and scan it."""
    try:
        frame = image_from_file(path)
    except (OSError, ValueError, CaptureError) as exc:
        raise MapScanError(f"cannot read image {path!r}: {exc}") from exc
    return scan_frame(frame, **kwargs)


def scan_paths(paths: Sequence[str], **kwargs: Any) -> DetectedMap:
    """Scan several image files; the geometry comes from the richest one.

    Icons are classified per node from every frame, which makes the result
    robust to the icon blink when the burst spans one period.
    """
    frames = []
    for path in paths:
        try:
            frames.append(image_from_file(path))
        except (OSError, ValueError, CaptureError) as exc:
            raise MapScanError(f"cannot read image {path!r}: {exc}") from exc
    return scan_frames(frames, **kwargs)


def scan_frames(
    frames: Sequence[Frame],
    *,
    current_template: Any | None = None,
    icons: IconTemplates | None = None,
    blue_low: tuple[int, int, int] = (100, 90, 90),
    blue_high: tuple[int, int, int] = (135, 255, 255),
    dark: bool = False,
    dark_templates: str | Path | None = None,
) -> DetectedMap:
    """Scan a burst of frames of the same map and classify icons per node.

    Node geometry is taken from the frame with the most blue nodes (the icon
    phase does not change the splash), while each node's type is chosen from
    the frame where that particular icon is brightest.
    """
    if not frames:
        raise MapScanError("no frames to scan")
    scans = [
        scan_frame(
            frame,
            current_template=current_template,
            icons=None,
            blue_low=blue_low,
            blue_high=blue_high,
            dark=dark,
            dark_templates=dark_templates,
        )
        for frame in frames
    ]
    base = max(scans, key=lambda scan: len(scan.nodes))
    if icons is None or not icons.items:
        return base
    cv2 = _cv2()
    np = _np()
    bgrs = [_frame_bgr(cv2, np, frame) for frame in frames]
    nodes = icons.classify_frames(cv2, np, bgrs, list(base.nodes))
    return replace(base, nodes=tuple(nodes))


def _frame_bgr(cv2: Any, np: Any, frame: Frame) -> Any:
    if not frame.ok or frame.pixels is None:
        raise MapScanError("frame has no pixels")
    rgb = np.frombuffer(frame.pixels, dtype=np.uint8).reshape(frame.height, frame.width, 3)
    return cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)


def scan_frame(
    frame: Frame,
    *,
    current_template: Any | None = None,
    icons: IconTemplates | None = None,
    blue_low: tuple[int, int, int] = (100, 90, 90),
    blue_high: tuple[int, int, int] = (135, 255, 255),
    dark: bool = False,
    dark_templates: str | Path | None = None,
) -> DetectedMap:
    """Detect blue reachable nodes and the edges between them.

    ``current_template`` is a BGR/grayscale numpy array (the lantern emblem).
    When given, it is matched at several scales and reported as a ``CURRENT``
    node, since the current marker is not painted in the blue reachable colour.
    """
    if not frame.ok or frame.pixels is None:
        raise MapScanError("frame has no pixels")
    cv2 = _cv2()
    np = _np()
    bgr = _frame_bgr(cv2, np, frame)

    mask = _blue_mask(cv2, bgr, blue_low, blue_high)
    nodes, raw_max = _find_blue_nodes(cv2, np, mask, frame.width, frame.height)

    if len(nodes) >= 2:
        step = _lattice_step(nodes)
    elif nodes:
        step = max(64.0, nodes[0].size * 2.9)
    else:
        step = 0.0

    if current_template is not None:
        match = _find_current(cv2, bgr, current_template)
        if match is not None:
            cx, cy, conf, size = match
            nearest = _nearest(nodes, cx, cy)
            if nearest is not None and abs(nearest.x - cx) + abs(nearest.y - cy) < step * 0.55:
                idx = nodes.index(nearest)
                nodes[idx] = MapNode(
                    id=nearest.id,
                    x=nearest.x,
                    y=nearest.y,
                    size=nearest.size,
                    state=NodeState.CURRENT,
                    icon=nearest.icon,
                    confidence=max(nearest.confidence, conf),
                )
            else:
                next_id = max((node.id for node in nodes), default=-1) + 1
                nodes.append(
                    MapNode(next_id, float(cx), float(cy), size, NodeState.CURRENT, None, conf)
                )

    edges = _detect_edges(cv2, bgr, mask, nodes, step)
    nodes, edges = _prune_outliers(nodes, edges, step)

    if icons is not None:
        nodes = icons.classify_nodes(cv2, np, bgr, nodes)

    if dark:
        from .darknodes import DarkNodeDetector

        anchor = (nodes[0].x, nodes[0].y) if len(nodes) >= 2 else None
        offset = max((node.id for node in nodes), default=-1) + 1
        for extra in DarkNodeDetector(dark_templates).run(bgr, anchor=anchor, step=step or None):
            if all(
                (extra.x - other.x) ** 2 + (extra.y - other.y) ** 2 > (step * 0.45) ** 2
                for other in nodes
            ):
                nodes.append(replace(extra, id=offset + extra.id))
                offset += 1

    nodes.sort(key=lambda node: (round(node.y / 40), node.x))
    remap = {node.id: index for index, node in enumerate(nodes)}
    nodes = _renumber(nodes)
    clean_edges = frozenset(
        (min(remap[a], remap[b]), max(remap[a], remap[b]))
        for a, b in edges
        if a in remap and b in remap and remap[a] != remap[b]
    )
    return DetectedMap(
        width=frame.width,
        height=frame.height,
        step=step,
        nodes=tuple(nodes),
        edges=clean_edges,
        note=f"blue_max={raw_max:.1f}",
    )


def _blue_mask(cv2: Any, bgr: Any, low: tuple[int, int, int], high: tuple[int, int, int]) -> Any:
    hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
    mask = cv2.inRange(hsv, low, high)
    # close small holes inside the splash, keep the thin connector lines
    return cv2.morphologyEx(mask, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (7, 7)))


def _find_blue_nodes(
    cv2: Any, np: Any, mask: Any, width: int, height: int
) -> tuple[list[MapNode], float]:
    """Find one blob per reachable node.

    Opening the blue mask with a disk as wide as the wires removes the wires
    while keeping the splashes, so touching nodes (which the wires join into a
    single component) are separated again.
    """
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (_SPLASH_KERNEL, _SPLASH_KERNEL))
    opened = cv2.morphologyEx(mask, cv2.MORPH_OPEN, kernel)
    count, _labels, stats, centroids = cv2.connectedComponentsWithStats(opened, 8)
    nodes: list[MapNode] = []
    biggest = 0.0
    for idx in range(1, count):
        _x, _y, w, h, area = (int(v) for v in stats[idx])
        if area < _MIN_SPLASH_AREA:
            continue
        cx, cy = (float(v) for v in centroids[idx])
        if cy >= _MAP_BOTTOM or cx > width - 12:
            continue
        if cx > _HUD_X and cy > _HUD_Y:  # dice badge / throw counter
            continue
        if w < 60 and h < 60:  # HUD text fragments
            continue
        size = max(w, h)
        biggest = max(biggest, float(size))
        nodes.append(MapNode(len(nodes), cx, cy, int(size), NodeState.REACHABLE))
    return nodes, biggest


def _prune_outliers(
    nodes: list[MapNode], edges: set[tuple[int, int]], step: float
) -> tuple[list[MapNode], set[tuple[int, int]]]:
    """Drop tiny fragments and nodes that no detected wire reaches."""
    if not nodes:
        return nodes, edges
    sizes = sorted(node.size for node in nodes)
    median = sizes[len(sizes) // 2]
    keep = {node.id for node in nodes if node.size >= median * 0.55 or node.state is NodeState.CURRENT}
    wired = {node_id for edge in edges for node_id in edge}
    kept: list[MapNode] = []
    for node in nodes:
        if node.id not in keep:
            continue
        if node.id in wired or node.state is NodeState.CURRENT:
            kept.append(node)
            continue
        if step > 0:
            nearest = min(
                (
                    ((node.x - other.x) ** 2 + (node.y - other.y) ** 2) ** 0.5
                    for other in nodes
                    if other.id != node.id
                ),
                default=0.0,
            )
            if nearest <= step * 1.4:
                kept.append(node)
    alive = {node.id for node in kept}
    return kept, {edge for edge in edges if edge[0] in alive and edge[1] in alive}


def _lattice_step(nodes: list[MapNode]) -> float:
    """Lattice spacing, estimated from each node's nearest neighbour."""
    nearest: list[float] = []
    for a in nodes:
        distances = [
            ((a.x - b.x) ** 2 + (a.y - b.y) ** 2) ** 0.5 for b in nodes if b is not a and b.id != a.id
        ]
        distances = [d for d in distances if d > 1]
        if distances:
            nearest.append(min(distances))
    if not nearest:
        return 0.0
    nearest.sort()
    middle = len(nearest) // 2
    if len(nearest) % 2:
        return nearest[middle]
    return (nearest[middle - 1] + nearest[middle]) / 2


def _detect_edges(
    cv2: Any,
    bgr: Any,
    mask: Any,
    nodes: list[MapNode],
    step: float,
    *,
    limit: float = 1.35,
    samples: int = 48,
) -> set[tuple[int, int]]:
    if step <= 0 or len(nodes) < 2:
        return set()
    edges: set[tuple[int, int]] = set()
    for i, a in enumerate(nodes):
        for b in nodes[i + 1 :]:
            dx, dy = b.x - a.x, b.y - a.y
            distance = (dx * dx + dy * dy) ** 0.5
            if distance > step * limit or distance < step * 0.5:
                continue
            # the game only joins neighbours along a row or a column
            aligned = abs(dx) < step * 0.4 or abs(dy) < step * 0.4
            if not aligned:
                continue
            hits = 0
            total = 0
            for t in _frange(0.24, 0.76, samples):
                px = round(a.x + dx * t)
                py = round(a.y + dy * t)
                patch = mask[max(0, py - 5) : py + 6, max(0, px - 5) : px + 6]
                if patch.size == 0:
                    continue
                total += 1
                if float((patch > 0).mean()) > 0.45:
                    hits += 1
            if total and hits / total > 0.5:
                edges.add((a.id, b.id) if a.id < b.id else (b.id, a.id))
    return edges


def _find_current(cv2: Any, bgr: Any, template: Any) -> tuple[float, float, float, int] | None:
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    base = template if len(template.shape) == 2 else cv2.cvtColor(template, cv2.COLOR_BGR2GRAY)
    best: tuple[float, tuple[int, int], int] | None = None
    for scale in (0.5, 0.55, 0.6, 0.65, 0.7, 0.8, 0.9, 1.0):
        resized = cv2.resize(base, None, fx=scale, fy=scale)
        if resized.shape[0] >= gray.shape[0] or resized.shape[1] >= gray.shape[1]:
            continue
        result = cv2.matchTemplate(gray, resized, cv2.TM_CCOEFF_NORMED)
        _min, max_val, _min_loc, max_loc = cv2.minMaxLoc(result)
        if best is None or max_val > best[0]:
            best = (float(max_val), max_loc, resized.shape[0])
    if best is None or best[0] < 0.5:
        return None
    score, loc, size = best
    return loc[0] + size / 2, loc[1] + size / 2, score, size


def _nearest(nodes: list[MapNode], x: float, y: float) -> MapNode | None:
    if not nodes:
        return None
    return min(nodes, key=lambda node: (node.x - x) ** 2 + (node.y - y) ** 2)


def _frange(start: float, stop: float, count: int) -> list[float]:
    return [start + (stop - start) * i / (count - 1) for i in range(count)]


def _renumber(nodes: list[MapNode]) -> list[MapNode]:
    return [
        MapNode(i, node.x, node.y, node.size, node.state, node.icon, node.confidence)
        for i, node in enumerate(nodes)
    ]


