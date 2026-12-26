"""Template matching driven by a :class:`~schemacraft_assistant.tools.roi.RoiSet`.

One ROI may nest several child ROIs (``parent``): the parent is matched first
and each child is scored inside the hit, so a reward card can be found once and
classified as 人格 / E.G.O by its sub-template.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

from ..tools.roi import Box, Region, RoiSet, sidecar_path, template_dir

try:  # pragma: no cover - optional dependency
    import cv2
except ImportError:  # pragma: no cover
    cv2 = None  # type: ignore[assignment]

DEFAULT_SCALES: tuple[float, ...] = (0.8, 0.85, 0.9, 0.95, 1.0, 1.05, 1.1, 1.15, 1.2, 1.25, 1.3, 1.4, 1.5, 1.6)
DEFAULT_THRESHOLD = 0.75
CHILD_THRESHOLD = 0.55


class RoiMatchError(RuntimeError):
    """Raised when the ROI sidecar or its templates cannot be used."""


@dataclass(frozen=True)
class RoiMatch:
    parent: str
    label: str
    box: Box
    score: float
    child_score: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        x, y, w, h = self.box
        return {
            "parent": self.parent,
            "label": self.label,
            "box": [x, y, w, h],
            "score": round(self.score, 4),
            "child_score": round(self.child_score, 4),
        }


@dataclass
class _Entry:
    region: Region
    image: np.ndarray[Any, Any]
    mask: np.ndarray[Any, Any] | None = None


@dataclass
class RoiTemplates:
    roiset: RoiSet
    roots: list[_Entry] = field(default_factory=list)
    children: dict[str, list[_Entry]] = field(default_factory=dict)

    @classmethod
    def load(
        cls,
        sidecar: str | Path,
        *,
        templates: str | Path | None = None,
        gray: bool = True,
    ) -> RoiTemplates:
        if cv2 is None:
            raise RoiMatchError("需要安装 opencv-python 才能做模板匹配")
        path = Path(sidecar)
        roiset = RoiSet.load(path)
        base = Path(templates) if templates is not None else template_dir(path)
        loaded: dict[str, _Entry] = {}
        for region in roiset.regions:
            region_path = base / f"{_slug(region.name)}.png"
            if not region_path.exists() and region.template:
                region_path = path.parent / region.template
            if not region_path.exists():
                continue
            image = _read_image(region_path, gray=gray)
            if image is not None:
                loaded[region.name] = _Entry(region=region, image=image)
        roots: dict[str, _Entry] = {}
        children: dict[str, list[_Entry]] = {}
        for name, entry in loaded.items():
            parent = entry.region.parent
            if parent and parent in loaded:
                children.setdefault(parent, []).append(entry)
            else:
                roots[name] = entry
        if not roots:
            raise RoiMatchError(f"{path} 里没有可匹配的父模板")
        for entry in roots.values():
            entry.mask = _layout_mask(entry, children.get(entry.region.name, []))
        return cls(roiset=roiset, roots=list(roots.values()), children=children)

    def match(
        self,
        image: np.ndarray[Any, Any],
        *,
        scales: tuple[float, ...] = DEFAULT_SCALES,
        threshold: float = DEFAULT_THRESHOLD,
        max_results: int = 64,
        allow_unknown: bool = False,
        min_child_score: float = 0.0,
    ) -> list[RoiMatch]:
        if cv2 is None:
            raise RoiMatchError("需要安装 opencv-python 才能做模板匹配")
        gray = image if image.ndim == 2 else cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        hits: list[RoiMatch] = []
        for entry in self.roots:
            hits.extend(self._match_root(entry, gray, scales, threshold))
        hits.sort(key=lambda item: item.score, reverse=True)
        kept: list[RoiMatch] = []
        for hit in hits:
            if not allow_unknown and hit.label == "unknown":
                continue
            if hit.child_score < min_child_score:
                continue
            if any(_overlap(hit.box, other.box) > 0.55 for other in kept):
                continue
            kept.append(hit)
            if len(kept) >= max_results:
                break
        return kept

    def _match_root(
        self,
        entry: _Entry,
        gray: np.ndarray[Any, Any],
        scales: tuple[float, ...],
        threshold: float,
    ) -> list[RoiMatch]:
        assert cv2 is not None
        template = entry.image
        hits: list[RoiMatch] = []
        for scale in scales:
            width = max(8, round(template.shape[1] * scale))
            height = max(8, round(template.shape[0] * scale))
            if width > gray.shape[1] or height > gray.shape[0]:
                continue
            resized = cv2.resize(template, (width, height), interpolation=cv2.INTER_AREA)
            if entry.mask is not None and entry.mask.any() and (entry.mask == 0).any():
                mask = cv2.resize(entry.mask, (width, height), interpolation=cv2.INTER_NEAREST)
                scores = cv2.matchTemplate(gray, resized, cv2.TM_CCORR_NORMED, mask=mask)
                scores = np.nan_to_num(scores, nan=0.0, posinf=0.0, neginf=0.0)
                radius = max(10, int(min(width, height) * 0.45))
                for x, y, value in _peaks(scores, threshold, 12, radius):
                    hits.append(self._classify(entry, gray, (x, y, width, height), value))
            else:
                scores = cv2.matchTemplate(gray, resized, cv2.TM_CCOEFF_NORMED)
                _, maximum, _, location = cv2.minMaxLoc(scores)
                if maximum >= threshold:
                    hits.append(
                        self._classify(
                            entry, gray, (int(location[0]), int(location[1]), width, height), float(maximum)
                        )
                    )
        return hits

    def _classify(self, entry: _Entry, gray: np.ndarray[Any, Any], box: Box, score: float) -> RoiMatch:
        assert cv2 is not None
        x, y, w, h = box
        rx, ry, rw, rh = entry.region.bbox
        labels = self.children.get(entry.region.name, [])
        best_label = entry.region.note or entry.region.name
        best_child = 0.0
        if labels:
            ratio_x = w / max(1, rw)
            ratio_y = h / max(1, rh)
            best_label = "unknown"
            for child in labels:
                cx, cy, cw, ch = child.region.bbox
                tx = round(x + (cx - rx) * ratio_x)
                ty = round(y + (cy - ry) * ratio_y)
                tw = max(4, round(cw * ratio_x))
                th = max(4, round(ch * ratio_y))
                if tx < 0 or ty < 0 or tx + tw > gray.shape[1] or ty + th > gray.shape[0]:
                    continue
                crop = gray[ty:ty + th, tx:tx + tw]
                tpl = cv2.resize(child.image, (tw, th), interpolation=cv2.INTER_AREA)
                if crop.std() < 1e-6 or tpl.std() < 1e-6:
                    continue
                value = float(cv2.matchTemplate(crop, tpl, cv2.TM_CCOEFF_NORMED)[0, 0])
                if value > best_child:
                    best_child = value
                    best_label = child.region.note or child.region.name
            if best_child < CHILD_THRESHOLD:
                best_label = "unknown"
        return RoiMatch(
            parent=entry.region.name,
            label=best_label,
            box=box,
            score=score,
            child_score=best_child,
        )


def _slug(name: str) -> str:
    return "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in name).strip("_") or "region"


def _layout_mask(entry: _Entry, children: list[_Entry]) -> np.ndarray[Any, Any] | None:
    """Mask that ignores the child areas (art/name/icons) and keeps the frame.

    Cards of the same layout share the outer frame and static strips, while the
    portrait and the name band change per identity.  Zeroing the child boxes
    lets one card template find every card of that layout.
    """
    if not children:
        return None
    rx, ry, rw, rh = entry.region.bbox
    height, width = entry.image.shape[:2]
    if rw <= 0 or rh <= 0:
        return None
    mask = np.full((height, width), 255, np.uint8)
    scale_x = width / float(rw)
    scale_y = height / float(rh)
    painted = False
    for child in children:
        cx, cy, cw, ch = child.region.bbox
        x0 = round((cx - rx) * scale_x)
        y0 = round((cy - ry) * scale_y)
        x1 = round((cx + cw - rx) * scale_x)
        y1 = round((cy + ch - ry) * scale_y)
        x0, y0 = max(0, x0), max(0, y0)
        x1, y1 = min(width, x1), min(height, y1)
        if x1 > x0 and y1 > y0:
            mask[y0:y1, x0:x1] = 0
            painted = True
    if not painted or mask.min() == 255:
        return None
    if float((mask > 0).mean()) < 0.05:
        return None
    return mask


def _peaks(
    scores: np.ndarray[Any, Any],
    threshold: float,
    count: int,
    radius: int,
) -> list[tuple[int, int, float]]:
    """Top *count* local maxima of a score map, suppressed inside *radius*."""
    assert cv2 is not None
    work = scores.copy()
    results: list[tuple[int, int, float]] = []
    height, width = work.shape[:2]
    for _ in range(count):
        _, maximum, _, location = cv2.minMaxLoc(work)
        if maximum < threshold:
            break
        x, y = int(location[0]), int(location[1])
        results.append((x, y, float(maximum)))
        x0, x1 = max(0, x - radius), min(width, x + radius + 1)
        y0, y1 = max(0, y - radius), min(height, y + radius + 1)
        work[y0:y1, x0:x1] = -1.0
    return results


def _read_image(path: Path, *, gray: bool) -> np.ndarray[Any, Any] | None:
    assert cv2 is not None
    data = np.fromfile(str(path), dtype=np.uint8)
    if data.size == 0:
        return None
    flags = cv2.IMREAD_GRAYSCALE if gray else cv2.IMREAD_COLOR
    image = cv2.imdecode(data, flags)
    return image


def _overlap(a: Box, b: Box) -> float:
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    left = max(ax, bx)
    top = max(ay, by)
    right = min(ax + aw, bx + bw)
    bottom = min(ay + ah, by + bh)
    if right <= left or bottom <= top:
        return 0.0
    inter = (right - left) * (bottom - top)
    return inter / float(min(aw * ah, bw * bh))


def load_roi_templates(sidecar: str | Path, *, templates: str | Path | None = None) -> RoiTemplates:
    return RoiTemplates.load(sidecar, templates=templates)


__all__ = [
    "CHILD_THRESHOLD",
    "DEFAULT_SCALES",
    "DEFAULT_THRESHOLD",
    "RoiMatch",
    "RoiMatchError",
    "RoiTemplates",
    "load_roi_templates",
    "sidecar_path",
]
