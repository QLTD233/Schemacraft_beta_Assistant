"""Detecting the dark node states: grey (revealed, not reachable) and passed.

Blue nodes are found by :mod:`schemacraft_assistant.perception.mapscan` through
their bright blue splash.  Grey nodes and passed nodes have no blue splash:

* a **grey** node (revealed but out of reach) is a dull splash with a crisp
  white line-art icon -- the same glyph as the blue state, so a glyph template
  still matches, only its colour is washed out;
* a **passed** node is a black diamond with a thin white frame and a ``clear``
  stamp; its icon is almost invisible.  The frame alone matches the whole city
  background too, so the detector requires **both** the frame ring and the
  ``clear`` stamp, which keeps false positives out.

Both states are static in game (no blink), which is why template matching from
a screenshot is enough.  The detector returns :class:`MapNode` objects so the
scanner can merge them with the blue ones.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from ..model.enums import NodeState, NodeType, parse_node_type
from .mapscan import MAP_SCAN_ERROR_HINT, MapNode, MapScanError

DIAMOND_SIZE = 130
DEFAULT_RING_THRESHOLD = 0.88
DEFAULT_STAMP_THRESHOLD = 0.50
DEFAULT_GLYPH_THRESHOLD = 0.60
MAP_BOUNDS = (200, 120, 1950, 1150)  # left, top, right, bottom of the map canvas
DIAMOND_SCALES = (0.9, 1.0, 1.1, 1.25, 1.4, 1.6, 1.8)
GLYPH_SCALES = (0.85, 1.0, 1.15)
LATTICE_TOLERANCE = 0.35
STAMP_OFFSET = (-2, 8)  # stamp centre relative to the diamond centre, at scale 1
STAMP_SEARCH = 2
STAMP_MARGIN = 0.68  # size of a passed node relative to the diamond template
MERGE_DISTANCE = 45.0
# 第五层首领只是屏幕上的方位提示，没有连线；真正的首领格一定连着线
BOSS_HINT_LINE = 0.30


def _cv2_np() -> tuple[Any, Any]:
    try:
        import cv2
        import numpy as np
    except ImportError as exc:  # pragma: no cover - depends on the environment
        raise MapScanError(MAP_SCAN_ERROR_HINT) from exc
    import cv2
    import numpy as np

    return cv2, np


@dataclass(frozen=True, slots=True)
class Glyph:
    """One raw icon template used for the grey nodes."""

    name: str
    node_type: NodeType
    state: str
    gray: Any


class GlyphTemplates:
    """All ``<state>_<type>.png`` icon templates in one directory."""

    def __init__(self, directory: str | Path) -> None:
        self.directory = Path(directory)
        self._items: list[Glyph] | None = None

    def _load(self, cv2: Any, np: Any) -> list[Glyph]:
        items: list[Glyph] = []
        if not self.directory.is_dir():
            return items
        for path in sorted(self.directory.glob("*.png")):
            if path.stem.endswith(".mask"):
                continue
            state = "any"
            stem = path.stem
            for prefix in ("blue_", "gray_"):
                if stem.startswith(prefix):
                    state = prefix[:-1]
                    stem = stem[len(prefix) :]
                    break
            try:
                node_type = parse_node_type(stem)
            except ValueError:
                continue
            raw = np.fromfile(str(path), np.uint8)
            gray = cv2.imdecode(raw, cv2.IMREAD_GRAYSCALE)
            if gray is not None:
                items.append(Glyph(path.name, node_type, state, gray))
        return items

    def items(self, cv2: Any, np: Any) -> list[Glyph]:
        if self._items is None:
            self._items = self._load(cv2, np)
        return self._items

    def names(self) -> tuple[str, ...]:
        return tuple(glyph.name for glyph in (self._items or ()))

    def __bool__(self) -> bool:
        return bool(self._items)


def _nms(hits: list[tuple[float, MapNode]], distance: float) -> list[MapNode]:
    hits.sort(key=lambda item: -item[0])
    kept: list[tuple[float, MapNode]] = []
    for score, node in hits:
        if all((node.x - other.x) ** 2 + (node.y - other.y) ** 2 > distance * distance for _, other in kept):
            kept.append((score, node))
    return [node for _, node in kept]


def _lattice_ok(node: MapNode, anchor: tuple[float, float] | None, step: float | None, tolerance: float) -> bool:
    if anchor is None or not step:
        return True
    dx = node.x - anchor[0]
    dy = node.y - anchor[1]
    rest_x = abs(dx - round(dx / step) * step)
    rest_y = abs(dy - round(dy / step) * step)
    return rest_x <= tolerance * step and rest_y <= tolerance * step


def _ring_mask(cv2: Any, np: Any, size: int) -> Any:
    """A thin rhombus ring: the static outline of a passed diamond."""

    half = size // 2
    yy, xx = np.mgrid[0:size, 0:size]
    distance = np.abs(xx - half) + np.abs(yy - half)
    ring = ((distance > half - 9) & (distance < half - 1)).astype(np.uint8) * 255
    return cv2.dilate(ring, np.ones((3, 3), np.uint8))


def _edge_score(np: Any, cv2: Any, bgr: Any, node: MapNode, step: float) -> float:
    """Best fraction of blue line pixels along the four lattice directions."""
    hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
    height, width = bgr.shape[:2]
    best = 0.0
    for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
        hits = 0
        total = 0
        for t in np.linspace(0.35, 0.65, 13):
            px = int(node.x + dx * step * t + 0.5)
            py = int(node.y + dy * step * t + 0.5)
            if not (0 <= py < height and 0 <= px < width):
                continue
            total += 1
            b, g, r = (int(v) for v in bgr[py, px])
            if b - max(g, r) > 40 and int(hsv[py, px, 2]) > 90:
                hits += 1
        if total:
            best = max(best, hits / total)
    return best


def drop_boss_hints(
    np: Any,
    cv2: Any,
    bgr: Any,
    nodes: list[MapNode],
    *,
    step: float | None,
    threshold: float = BOSS_HINT_LINE,
) -> list[MapNode]:
    """Drop ``boss`` hits that are not connected to the lattice (fifth-plane hint)."""
    if not step:
        return nodes
    kept: list[MapNode] = []
    for node in nodes:
        if node.icon == "boss" and _edge_score(np, cv2, bgr, node, step) < threshold:
            continue
        kept.append(node)
    return kept


def _inside_map(node: MapNode) -> bool:
    left, top, right, bottom = MAP_BOUNDS
    return left <= node.x <= right and top <= node.y <= bottom


def _stamp_score(np: Any, cv2: Any, gray: Any, x: float, y: float, scale: float, stamp: Any, stamp_mask: Any) -> float:
    if stamp is None or stamp_mask is None:
        return 0.0
    width = max(8, round(stamp.shape[1] * scale))
    height = max(6, round(stamp.shape[0] * scale))
    template = cv2.resize(stamp, (width, height), interpolation=cv2.INTER_AREA)
    mask = cv2.resize(stamp_mask, (width, height), interpolation=cv2.INTER_NEAREST)
    mask_bool = mask > 0
    if int(mask_bool.sum()) < 20:
        return 0.0
    offset_x = STAMP_OFFSET[0] * scale
    offset_y = STAMP_OFFSET[1] * scale
    best = -1.0
    a = template.astype("float32")[mask_bool]
    a = a - a.mean()
    norm_a = float((a * a).sum())
    if norm_a <= 1e-6:
        return 0.0
    for dy in range(-STAMP_SEARCH, STAMP_SEARCH + 1):
        for dx in range(-STAMP_SEARCH, STAMP_SEARCH + 1):
            left = round(x + offset_x + dx - width / 2)
            top = round(y + offset_y + dy - height / 2)
            patch = gray[top : top + height, left : left + width]
            if patch.shape != template.shape:
                continue
            b = patch.astype("float32")[mask_bool]
            b = b - b.mean()
            norm_b = float((b * b).sum())
            if norm_b <= 1e-6:
                continue
            score = float((a * b).sum() / ((norm_a * norm_b) ** 0.5))
            best = max(best, score)
    return best


def find_passed_nodes(
    np: Any,
    cv2: Any,
    gray: Any,
    *,
    template: Any = None,
    mask: Any = None,
    stamp: Any = None,
    stamp_mask: Any = None,
    scales: tuple[float, ...] = DIAMOND_SCALES,
    threshold: float = DEFAULT_RING_THRESHOLD,
    stamp_threshold: float = DEFAULT_STAMP_THRESHOLD,
    anchor: tuple[float, float] | None = None,
    step: float | None = None,
    lattice_tolerance: float = LATTICE_TOLERANCE,
) -> list[MapNode]:
    """Locate passed nodes: white diamond frame **and** a ``clear`` stamp."""

    if template is None or mask is None or stamp is None or stamp_mask is None:
        loaded = load_diamond_template(cv2, np)
        template = template if template is not None else loaded[0]
        mask = mask if mask is not None else loaded[1]
        stamp = stamp if stamp is not None else loaded[2]
        stamp_mask = stamp_mask if stamp_mask is not None else loaded[3]
    hits: list[tuple[float, MapNode]] = []
    for scale in scales:
        scaled = cv2.resize(template, None, fx=scale, fy=scale)
        scaled_mask = cv2.resize(mask, None, fx=scale, fy=scale, interpolation=cv2.INTER_NEAREST)
        response = cv2.matchTemplate(gray, scaled, cv2.TM_CCORR_NORMED, mask=scaled_mask)
        response = np.nan_to_num(response, nan=0.0, posinf=0.0, neginf=0.0)
        response[response > 1.5] = 0.0
        height, width = scaled.shape[:2]
        for _ in range(40):
            _, value, _, location = cv2.minMaxLoc(response)
            if value < threshold:
                break
            x = float(location[0] + width / 2)
            y = float(location[1] + height / 2)
            node = MapNode(
                id=0,
                x=x,
                y=y,
                size=round(DIAMOND_SIZE * scale * STAMP_MARGIN),
                state=NodeState.COMPLETED,
                confidence=float(value),
            )
            if _inside_map(node) and _lattice_ok(node, anchor, step, lattice_tolerance):
                score = _stamp_score(np, cv2, gray, x, y, scale, stamp, stamp_mask)
                if score >= stamp_threshold:
                    hits.append((float(value), replace(node, confidence=score)))
            response[max(0, location[1] - 70) : location[1] + 70, max(0, location[0] - 70) : location[0] + 70] = 0.0
    return _nms(hits, 55.0)


def _splash_state(np: Any, cv2: Any, bgr: Any, node: MapNode) -> NodeState:
    radius = max(4, int(node.size * 0.5))
    left = max(0, int(node.x) - radius)
    top = max(0, int(node.y) - radius)
    patch = bgr[top : top + 2 * radius, left : left + 2 * radius]
    if patch.size == 0:
        return NodeState.KNOWN
    mean = patch.reshape(-1, 3).mean(axis=0)
    blue, green, red = float(mean[0]), float(mean[1]), float(mean[2])
    if blue - max(green, red) > 35 and blue > 110:
        return NodeState.REACHABLE
    return NodeState.KNOWN


def find_gray_nodes(
    np: Any,
    cv2: Any,
    bgr: Any,
    glyphs: GlyphTemplates,
    *,
    scales: tuple[float, ...] = GLYPH_SCALES,
    threshold: float = DEFAULT_GLYPH_THRESHOLD,
    anchor: tuple[float, float] | None = None,
    step: float | None = None,
    lattice_tolerance: float = LATTICE_TOLERANCE,
) -> list[MapNode]:
    """Locate grey/dull nodes by sliding their icon glyph over the frame."""

    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    hits: list[tuple[float, MapNode]] = []
    for glyph in glyphs.items(cv2, np):
        for scale in scales:
            scaled = cv2.resize(glyph.gray, None, fx=scale, fy=scale)
            if scaled.shape[0] >= gray.shape[0] or scaled.shape[1] >= gray.shape[1]:
                continue
            response = cv2.matchTemplate(gray, scaled, cv2.TM_CCOEFF_NORMED)
            response = np.nan_to_num(response, nan=0.0, posinf=0.0, neginf=0.0)
            height, width = scaled.shape[:2]
            for _ in range(30):
                _, value, _, location = cv2.minMaxLoc(response)
                if value < threshold:
                    break
                x = float(location[0] + width / 2)
                y = float(location[1] + height / 2)
                node = MapNode(
                    id=0,
                    x=x,
                    y=y,
                    size=round(max(width, height) * 0.9),
                    state=NodeState.KNOWN,
                    icon=glyph.node_type.value,
                    confidence=float(value),
                )
                if _inside_map(node) and _lattice_ok(node, anchor, step, lattice_tolerance):
                    hits.append((float(value), replace(node, state=_splash_state(np, cv2, bgr, node))))
                response[
                    max(0, location[1] - height // 2) : location[1] + height // 2,
                    max(0, location[0] - width // 2) : location[0] + width // 2,
                ] = 0.0
    return _nms(hits, MERGE_DISTANCE)


def find_dark_nodes(
    np: Any,
    cv2: Any,
    bgr: Any,
    glyphs: GlyphTemplates,
    *,
    anchor: tuple[float, float] | None = None,
    step: float | None = None,
    ring_threshold: float = DEFAULT_RING_THRESHOLD,
    stamp_threshold: float = DEFAULT_STAMP_THRESHOLD,
    glyph_threshold: float = DEFAULT_GLYPH_THRESHOLD,
) -> list[MapNode]:
    """Passed nodes first, then any grey glyph hit that is not on a passed node."""

    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    passed = find_passed_nodes(
        np,
        cv2,
        gray,
        threshold=ring_threshold,
        stamp_threshold=stamp_threshold,
        anchor=anchor,
        step=step,
    )
    found: list[MapNode] = list(passed)
    for node in find_gray_nodes(
        np,
        cv2,
        bgr,
        glyphs,
        threshold=glyph_threshold,
        anchor=anchor,
        step=step,
    ):
        if all((node.x - other.x) ** 2 + (node.y - other.y) ** 2 > MERGE_DISTANCE**2 for other in found):
            found.append(node)
    found = drop_boss_hints(np, cv2, bgr, found, step=step)
    return sorted(found, key=lambda node: (round(node.y / 40), node.x))


def load_diamond_template(cv2: Any, np: Any) -> tuple[Any, Any, Any, Any]:
    """Return (diamond, ring mask, stamp, stamp mask) from the packaged assets."""

    base = Path(__file__).resolve().parent / "assets" / "frames"
    template_path = base / "passed_diamond.png"
    stamp_path = base / "passed_stamp.png"
    stamp_mask_path = base / "passed_stamp.mask.png"
    raw = np.fromfile(str(template_path), np.uint8)
    template = cv2.imdecode(raw, cv2.IMREAD_GRAYSCALE)
    if template is None:
        raise MapScanError(f"could not load the diamond template from {base}")
    stamp = None
    post = None
    if stamp_path.exists():
        stamp = cv2.imdecode(np.fromfile(str(stamp_path), np.uint8), cv2.IMREAD_GRAYSCALE)
    if stamp_mask_path.exists() and stamp is not None:
        post = cv2.imdecode(np.fromfile(str(stamp_mask_path), np.uint8), cv2.IMREAD_GRAYSCALE)
        if post is not None and post.shape != stamp.shape:
            post = cv2.resize(post, (stamp.shape[1], stamp.shape[0]), interpolation=cv2.INTER_NEAREST)
    mask = _ring_mask(cv2, np, template.shape[0])
    return template, mask, stamp, post


class DarkNodeDetector:
    """Cached detector for grey and passed nodes."""

    def __init__(self, glyph_dir: str | Path | None = None) -> None:
        self.glyphs = GlyphTemplates(glyph_dir) if glyph_dir else None
        self._templates: tuple[Any, Any, Any, Any] | None = None

    def _load(self, cv2: Any, np: Any) -> tuple[Any, Any, Any, Any]:
        if self._templates is None:
            self._templates = load_diamond_template(cv2, np)
        return self._templates

    def run(
        self,
        bgr: Any,
        *,
        anchor: tuple[float, float] | None = None,
        step: float | None = None,
    ) -> list[MapNode]:
        cv2, np = _cv2_np()
        if bgr is None:
            return []
        template, mask, stamp, stamp_mask = self._load(cv2, np)
        found = find_passed_nodes(
            np,
            cv2,
            cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY),
            template=template,
            mask=mask,
            stamp=stamp,
            stamp_mask=stamp_mask,
            anchor=anchor,
            step=step,
        )
        if self.glyphs is not None:
            gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
            for node in find_gray_nodes(np, cv2, bgr, self.glyphs, anchor=anchor, step=step):
                if all((node.x - other.x) ** 2 + (node.y - other.y) ** 2 > MERGE_DISTANCE**2 for other in found):
                    found.append(node)
            del gray
        found = drop_boss_hints(np, cv2, bgr, found, step=step)
        return sorted(found, key=lambda node: (round(node.y / 40), node.x))
