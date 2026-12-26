"""Icon templates for node-type classification.

The map icons pulse between an opaque and a semi-transparent phase (about 0.5 s
period on the live client), so a template built from raw pixels is fragile: its
brightness depends on the capture moment and its edges carry the blue splash
behind the icon.  Measurements on the 1206 sample pair showed:

* the dim phase keeps only 60-75% of the stroke contrast (75 vs 105);
* a whole-patch ``TM_CCOEFF_NORMED`` match fails (0.02-0.51) because the
  splash and the city behind it dominate the correlation;
* the *line art* of the icon is stable — a tight-bounding-box, top-hat
  normalised stroke mask scored 0.67-0.88 for the right type and at most 0.24
  for the wrong ones, even when the template came from the other blink phase
  or from a different zoom level.

Templates are therefore stored as normalised stroke images: the thin bright
lines are isolated with a morphological top-hat, the intensity is normalised by
its 99.5th percentile (kill the alpha), and the result is cropped to the stroke
bounding box and resampled to a fixed square (kill the scale).  Comparing two
such images with a mean-centred correlation is insensitive to both the blink
phase and the backdrop.

Templates are PNG files named after the node type, e.g. ``battle.png``,
``event.png`` or ``elite.png``; any ordinary crop of the icon works.  Game art
is not shipped with this repository: point ``directory`` at your own captures
(the ROI/template GUI writes them into ``templates/``).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ..model.enums import NodeState, NodeType, parse_node_type

if TYPE_CHECKING:  # pragma: no cover - typing only
    from .mapscan import MapNode

#: Side of the crop around a node centre, as a fraction of the splash size.
_ICON_RATIO = 0.62
_PATCH_RATIOS = (0.5, 0.62, 0.75, 0.9)
#: Side of the normalised stroke image.
_NORMALISED = 96
#: Top-hat kernel used to isolate thin bright strokes.
_STROKE_KERNEL = 11
#: A top-hat pixel counts as stroke when above this fraction of the peak.
_MASK_RATIO = 0.28
#: Fewer stroke pixels than this means "no icon visible in this frame".
_MIN_MASK_PIXELS = 40
#: Gaussian blur applied before correlation (absorbs anti-aliasing).
_BLUR_SIGMA = 2.0
#: Default acceptance threshold for the stroke correlation.
DEFAULT_THRESHOLD = 0.45
#: File-name prefixes that record which node *state* a template came from.
STATE_PREFIXES: dict[str, str] = {"blue_": "blue", "gray_": "gray"}


@dataclass(frozen=True, slots=True)
class Template:
    """A node icon stored as a normalised stroke image."""

    name: str
    node_type: NodeType
    stroke: Any  # numpy array, 96x96 float32
    state: str = "any"

    def to_dict(self) -> dict[str, object]:
        return {"name": self.name, "type": self.node_type.value, "state": self.state}


class IconTemplates:
    """A directory of ``<type>.png`` icon templates.

    Files may carry a ``blue_`` or ``gray_`` prefix (``blue_battle.png``); the
    prefix records the state the template was captured from and is kept in
    :attr:`Template.state`, so ``IconTemplates(dir, state="blue")`` can load a
    state-specific set without renaming anything.
    """

    def __init__(
        self,
        directory: str | Path,
        *,
        threshold: float = DEFAULT_THRESHOLD,
        state: str | None = None,
    ) -> None:
        self.directory = Path(directory)
        self.threshold = threshold
        self.state = state
        self._items: list[Template] | None = None

    @property
    def items(self) -> list[Template]:
        if self._items is None:
            self._items = self._load()
        return self._items

    def _load(self) -> list[Template]:
        cv2 = _cv2()
        np = _np()
        items: list[Template] = []
        if not self.directory.is_dir():
            return items
        for path in sorted(self.directory.glob("*.png")):
            if path.name.endswith((".mask.png", ".stroke.png")):
                continue
            stem = path.stem
            state = "any"
            for prefix, prefix_state in STATE_PREFIXES.items():
                if stem.startswith(prefix):
                    state = prefix_state
                    stem = stem[len(prefix) :]
                    break
            if self.state is not None and state not in ("any", self.state):
                continue
            try:
                node_type = parse_node_type(stem)
            except ValueError:
                continue
            image = _imread_gray(cv2, path)
            if image is None:
                continue
            stroke = _canonical(cv2, np, image)
            if stroke is None:
                continue
            items.append(Template(path.stem, node_type, stroke, state))
        return items

    def templates_for(self, state: NodeState) -> list[Template]:
        """Templates valid for a node state: blue icons for reachable nodes, etc."""
        wanted = "blue" if state is NodeState.REACHABLE else "gray"
        return [t for t in self.items if t.state in ("any", wanted)]

    def classify_patch(
        self, cv2: Any, np: Any, patch: Any, *, state: NodeState | None = None
    ) -> tuple[str | None, NodeType | None, float]:
        """Classify one node patch; ``(None, None, 0.0)`` when it is unreadable."""
        if patch is None or not self.items:
            return None, None, 0.0
        stroke = _canonical(cv2, np, patch)
        if stroke is None:
            return None, None, 0.0
        templates = self.templates_for(state) if state is not None else self.items
        best: tuple[float, str, NodeType] | None = None
        for template in templates:
            score = _ncc(np, template.stroke, stroke)
            if best is None or score > best[0]:
                best = (score, template.name, template.node_type)
        if best is None or best[0] < self.threshold:
            return None, None, max(0.0, best[0] if best else 0.0)
        return best[1], best[2], best[0]

    def classify_nodes(
        self, cv2: Any, np: Any, bgr: Any, nodes: list[MapNode]
    ) -> list[MapNode]:
        """Classify nodes from a single frame."""
        if not self.items:
            return nodes
        gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
        return self.classify_gray(cv2, np, gray, nodes)

    def classify_gray(
        self, cv2: Any, np: Any, gray: Any, nodes: list[MapNode]
    ) -> list[MapNode]:
        if not self.items:
            return nodes
        out: list[MapNode] = []
        for node in nodes:
            if node.state is NodeState.COMPLETED:
                out.append(node)
                continue
            out.append(_with_icon(node, *self._best_over_ratios(cv2, np, gray, node)))
        return out

    def _best_over_ratios(
        self, cv2: Any, np: Any, gray: Any, node: Any
    ) -> tuple[str | None, NodeType | None, float]:
        """Try several icon/splash ratios; the icon size varies by node type."""
        best: tuple[float, str | None, NodeType | None] = (0.0, None, None)
        for ratio in _PATCH_RATIOS:
            patch = patch_for_node(np, gray, node, ratio=ratio)
            name, node_type, score = self.classify_patch(cv2, np, patch)
            if score > best[0]:
                best = (score, name, node_type)
        return best[1], best[2], best[0]

    def classify_frames(
        self, cv2: Any, np: Any, frames: Sequence[Any], nodes: list[MapNode]
    ) -> list[MapNode]:
        """Classify nodes using the best of several frames (blink-safe).

        Each ``frames`` item is a BGR image of the same map.  The icons pulse
        independently per node, so the best frame is chosen per node, not
        globally.
        """
        if not self.items or not frames:
            return nodes
        grays = [cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY) for frame in frames]
        out: list[MapNode] = []
        for node in nodes:
            if node.state is NodeState.COMPLETED:
                out.append(node)
                continue
            best: tuple[float, str | None, NodeType | None] = (0.0, None, None)
            for gray in grays:
                name, node_type, score = self._best_over_ratios(cv2, np, gray, node)
                if score > best[0]:
                    best = (score, name, node_type)
            out.append(_with_icon(node, best[1], best[2], best[0]))
        return out


def patch_for_node(np: Any, gray: Any, node: Any, *, ratio: float = _ICON_RATIO) -> Any:
    """Crop the icon area around a node centre (clamped to the image)."""
    half = max(12, round(float(node.size) * ratio / 2.0))
    height, width = gray.shape[:2]
    x0, x1 = max(0, int(node.x) - half), min(width, int(node.x) + half)
    y0, y1 = max(0, int(node.y) - half), min(height, int(node.y) + half)
    if x1 - x0 < 16 or y1 - y0 < 16:
        return None
    return gray[y0:y1, x0:x1]


def _with_icon(
    node: Any, name: str | None, node_type: NodeType | None, score: float
) -> Any:
    from .mapscan import MapNode as _MapNode

    if node_type is None:
        return node
    return _MapNode(node.id, node.x, node.y, node.size, node.state, node_type.value, score)


def _stroke_image(cv2: Any, np: Any, gray: Any, *, kernel: int = _STROKE_KERNEL) -> Any:
    """Isolate thin bright lines and normalise their intensity."""
    element = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (kernel, kernel))
    top_hat = cv2.morphologyEx(gray, cv2.MORPH_TOPHAT, element).astype(np.float32)
    if top_hat.size == 0:
        return None
    peak = float(np.percentile(top_hat, 99.5))
    if peak < 4.0:
        return None
    return top_hat / peak


def _canonical(cv2: Any, np: Any, gray: Any, *, kernel: int = _STROKE_KERNEL) -> Any:
    """Stroke image cropped to its bounding box and resampled to a square."""
    strokes = _stroke_image(cv2, np, gray, kernel=kernel)
    if strokes is None:
        return None
    mask = strokes > _MASK_RATIO
    if int(mask.sum()) < _MIN_MASK_PIXELS:
        return None
    ys, xs = np.nonzero(mask)
    y0, y1 = int(ys.min()), int(ys.max()) + 1
    x0, x1 = int(xs.min()), int(xs.max()) + 1
    crop = strokes[y0:y1, x0:x1]
    if min(crop.shape) < 6:
        return None
    out = cv2.resize(crop, (_NORMALISED, _NORMALISED), interpolation=cv2.INTER_AREA)
    return cv2.GaussianBlur(out, (0, 0), _BLUR_SIGMA)


def _ncc(np: Any, left: Any, right: Any) -> float:
    """Mean-centred normalised correlation of two stroke images."""
    if left is None or right is None:
        return 0.0
    a = (left - left.mean()).ravel()
    b = (right - right.mean()).ravel()
    denominator = float(np.linalg.norm(a) * np.linalg.norm(b))
    if denominator <= 0:
        return 0.0
    return float(a @ b / denominator)


def _imread_gray(cv2: Any, path: Path) -> Any:
    """Read a PNG with a non-ASCII-safe path (cv2.imread fails on Chinese names).

    Template files saved by the mask GUI are RGBA; the transparent part is the
    map background the user explicitly cut away, so it is zeroed instead of
    being fed to the stroke detector.
    """
    import numpy as np

    try:
        data = np.fromfile(str(path), dtype=np.uint8)
    except OSError:
        return None
    if data.size == 0:
        return None
    image = cv2.imdecode(data, cv2.IMREAD_UNCHANGED)
    if image is None:
        return None
    if image.ndim == 3 and image.shape[2] == 4:
        alpha = image[:, :, 3]
        gray = cv2.cvtColor(image[:, :, :3], cv2.COLOR_BGR2GRAY)
        # Premultiply: the transparent part is background the user cut away, so
        # it must not survive as a (dimmer) stroke of the splash.
        gray = (gray.astype(np.float32) * (alpha.astype(np.float32) / 255.0)).astype(np.uint8)
        gray[alpha < 16] = 0
        return gray
    if image.ndim == 3:
        return cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    return image


def _cv2() -> Any:
    import cv2

    return cv2


def _np() -> Any:
    import numpy as np

    return np


def glyph_box(
    cv2: Any,
    np: Any,
    gray: Any,
    *,
    kernel: int = _STROKE_KERNEL,
    ratio: float = _MASK_RATIO,
    margin: float = 0.12,
    max_share: float = 0.85,
) -> tuple[int, int, int, int] | None:
    """Bounding box of the brightest line-art inside *gray*, with a margin.

    Used when saving templates: dragging a generous box around a node keeps
    splash and map texture inside the crop, which inflates the stroke bounding
    box and shrinks the glyph during normalisation.  Trimming to the glyph
    first makes the saved template match patches directly.

    Returns integer ``(left, top, right, bottom)`` in *gray* coordinates, or
    ``None`` when no plausible glyph was found.
    """
    strokes = _stroke_image(cv2, np, gray, kernel=kernel)
    if strokes is None:
        return None
    mask = strokes > ratio
    share = float(mask.mean())
    if not (0.01 <= share <= max_share):
        return None
    # Drop one-pixel speckles (brush texture and city noise) so the box does
    # not span the whole crop just because a few bright dots sit at the border.
    count, labels, stats, _ = cv2.connectedComponentsWithStats(mask.astype(np.uint8), 8)
    keep = np.zeros_like(mask, dtype=bool)
    for index in range(1, count):
        if int(stats[index, cv2.CC_STAT_AREA]) >= 24:
            keep |= labels == index
    if not keep.any():
        return None
    ys, xs = np.nonzero(keep)
    left, top = int(xs.min()), int(ys.min())
    right, bottom = int(xs.max()) + 1, int(ys.max()) + 1
    pad = round(margin * max(right - left, bottom - top))
    height, width = gray.shape[:2]
    return (
        max(0, left - pad),
        max(0, top - pad),
        min(width, right + pad),
        min(height, bottom + pad),
    )
