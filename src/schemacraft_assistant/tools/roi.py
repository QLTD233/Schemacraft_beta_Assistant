"""ROI shapes for the screen: the model behind the interactive picker.

A *region* is a polygon in image pixels (``x`` right, ``y`` down, origin at the
top-left of the game window).  A :class:`RoiSet` is the whole annotation of one
screenshot: the image it was made on, the regions, and where their template
crops live.

The sidecar file is JSON next to the screenshot (``roi.png.roi.json``), the same
convention the user's LCWA tooling uses, and it can read LCWA's older
``{"shapes": [...]}`` files too.

Example
-------
>>> roiset = RoiSet(image="shots/plane1.png", width=2560, height=1440)
>>> region = Region(name="node_event_1", points=((100, 200), (180, 260), (100, 320)))
>>> roiset.add(region)
>>> roiset.save()                       # -> shots/plane1.png.roi.json
>>> export_templates(roiset, frame)     # -> shots/templates/node_event_1.png
"""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, cast

from ..capture.frame import CANONICAL_HEIGHT, CANONICAL_WIDTH, Frame

SCHEMA = "schemacraft.roi/1"
MAX_POINTS = 64
MIN_POINTS = 3

#: Suggested name prefixes; the picker offers these, any name is allowed.
NAME_PRESETS: tuple[tuple[str, str], ...] = (
    ("node_battle", "战斗格图标"),
    ("node_elite", "精英格图标"),
    ("node_event", "事件格图标"),
    ("node_rest", "休息格图标"),
    ("node_boss", "首领格图标"),
    ("node_current", "当前位置图标"),
    ("node_empty", "未知/空节点"),
    ("edge", "连线"),
    ("hud_throws", "剩余投掷次数"),
    ("hud_roll", "骰子点数"),
    ("hud_plane", "图式编号"),
    ("plane", "整张地图区域"),
)

Point = tuple[int, int]
Box = tuple[int, int, int, int]


# -- geometry ------------------------------------------------------------ #


def clamp_point(x: float, y: float, width: int, height: int) -> Point:
    """Clamp *x*, *y* into ``0..width-1``, ``0..height-1``."""
    return (
        max(0, min(width - 1, round(x))),
        max(0, min(height - 1, round(y))),
    )


def bbox_of(points: list[Point] | tuple[Point, ...]) -> Box:
    """``(x, y, width, height)`` of a point list."""
    if not points:
        raise ValueError("cannot take the bounding box of no points")
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    x0, y0 = min(xs), min(ys)
    x1, y1 = max(xs), max(ys)
    return (x0, y0, max(1, x1 - x0), max(1, y1 - y0))


def polygon_contains(points: list[Point] | tuple[Point, ...], x: float, y: float) -> bool:
    """Ray-casting point-in-polygon test; the boundary counts as inside."""
    count = len(points)
    if count < MIN_POINTS:
        return False
    inside = False
    j = count - 1
    for i in range(count):
        xi, yi = points[i]
        xj, yj = points[j]
        if _on_segment(xi, yi, xj, yj, x, y):
            return True
        if (yi > y) != (yj > y):
            t = (x - xi) * (yj - yi) - (xj - xi) * (y - yi)
            if (yj > yi and t < 0) or (yj < yi and t > 0):
                inside = not inside
        j = i
    return inside


def _on_segment(x1: float, y1: float, x2: float, y2: float, x: float, y: float) -> bool:
    cross = (x2 - x1) * (y - y1) - (y2 - y1) * (x - x1)
    if abs(cross) > 1e-9:
        return False
    return min(x1, x2) - 1e-9 <= x <= max(x1, x2) + 1e-9 and (
        min(y1, y2) - 1e-9 <= y <= max(y1, y2) + 1e-9
    )


def fit_scale(
    image_w: int, image_h: int, view_w: int, view_h: int, *, margin: float = 0.98
) -> float:
    """Scale that fits the whole image into a view, leaving a small margin."""
    if image_w <= 0 or image_h <= 0 or view_w <= 0 or view_h <= 0:
        raise ValueError("sizes must be positive")
    return min(view_w / image_w, view_h / image_h) * margin


def image_to_view(x: float, y: float, scale: float, offset: tuple[float, float]) -> tuple[float, float]:
    return (x * scale + offset[0], y * scale + offset[1])


def view_to_image(x: float, y: float, scale: float, offset: tuple[float, float]) -> tuple[float, float]:
    if scale <= 0:
        raise ValueError("scale must be positive")
    return ((x - offset[0]) / scale, (y - offset[1]) / scale)


def next_free_name(existing: set[str] | list[str], prefix: str = "region") -> str:
    """``prefix_1``, ``prefix_2``, ... skipping names already taken."""
    taken = set(existing)
    index = 1
    while f"{prefix}_{index}" in taken:
        index += 1
    return f"{prefix}_{index}"


# -- model --------------------------------------------------------------- #


@dataclass(slots=True)
class Region:
    """One polygon on the screenshot."""

    name: str
    points: tuple[Point, ...]
    kind: str = "polygon"
    note: str = ""
    template: str = ""
    parent: str = ""

    def __post_init__(self) -> None:
        self.points = tuple((int(x), int(y)) for x, y in self.points)
        if not self.name:
            raise ValueError("region needs a name")
        if len(self.points) < MIN_POINTS:
            raise ValueError(f"region {self.name!r} needs at least {MIN_POINTS} points")
        if len(self.points) > MAX_POINTS:
            raise ValueError(f"region {self.name!r} has too many points (max {MAX_POINTS})")

    @property
    def bbox(self) -> Box:
        return bbox_of(self.points)

    @property
    def width(self) -> int:
        return self.bbox[2]

    @property
    def height(self) -> int:
        return self.bbox[3]

    def contains(self, x: float, y: float) -> bool:
        return polygon_contains(self.points, x, y)

    def translated(self, dx: int, dy: int) -> Region:
        return Region(
            name=self.name,
            points=tuple((x + dx, y + dy) for x, y in self.points),
            kind=self.kind,
            note=self.note,
            template=self.template,
            parent=self.parent,
        )

    def to_dict(self) -> dict[str, object]:
        return {
            "name": self.name,
            "kind": self.kind,
            "points": [[x, y] for x, y in self.points],
            "bbox": list(self.bbox),
            "note": self.note,
            "template": self.template,
            "parent": self.parent,
        }

    @classmethod
    def from_dict(cls, data: dict[str, object]) -> Region:
        name = str(data.get("name") or "region")
        raw_points = cast(list[list[int]], data.get("points") or [])
        points = tuple((int(p[0]), int(p[1])) for p in raw_points)
        return cls(
            name=name,
            points=points,
            kind=str(data.get("kind") or "polygon"),
            note=str(data.get("note") or ""),
            template=str(data.get("template") or ""),
            parent=str(data.get("parent") or ""),
        )


@dataclass(slots=True)
class RoiSet:
    """All regions of one screenshot, plus where they were made."""

    image: str
    width: int
    height: int
    regions: list[Region] = field(default_factory=list)
    canonical: tuple[int, int] = (CANONICAL_WIDTH, CANONICAL_HEIGHT)
    source: dict[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.width <= 0 or self.height <= 0:
            raise ValueError("roi set needs positive image size")
        seen: set[str] = set()
        for region in self.regions:
            if region.name in seen:
                raise ValueError(f"duplicate region name: {region.name!r}")
            seen.add(region.name)

    # -- collection ----------------------------------------------------- #

    def names(self) -> list[str]:
        return [region.name for region in self.regions]

    def get(self, name: str) -> Region | None:
        for region in self.regions:
            if region.name == name:
                return region
        return None

    def add(self, region: Region) -> Region:
        if self.get(region.name) is not None:
            raise ValueError(f"region name already exists: {region.name!r}")
        self.regions.append(region)
        return region

    def remove(self, name: str) -> bool:
        region = self.get(name)
        if region is None:
            return False
        self.regions.remove(region)
        return True

    def rename(self, old: str, new: str) -> None:
        new = _slug(new)
        if not new:
            raise ValueError("region name cannot be empty")
        if old == new:
            return
        if self.get(new) is not None:
            raise ValueError(f"region name already exists: {new!r}")
        region = self.get(old)
        if region is None:
            raise KeyError(old)
        region.name = new

    def next_name(self, prefix: str = "region") -> str:
        return next_free_name(self.names(), _slug(prefix) or "region")

    def region_at(self, x: float, y: float) -> Region | None:
        """Topmost region under a point (last drawn wins)."""
        for region in reversed(self.regions):
            if region.contains(x, y):
                return region
        return None

    # -- io ------------------------------------------------------------- #

    def to_dict(self) -> dict[str, object]:
        return {
            "schema": SCHEMA,
            "image": self.image,
            "width": self.width,
            "height": self.height,
            "canonical_size": list(self.canonical),
            "source": dict(self.source),
            "regions": [region.to_dict() for region in self.regions],
        }

    @classmethod
    def from_dict(cls, data: dict[str, object]) -> RoiSet:
        payload: dict[str, Any] = cast(dict[str, Any], data)
        raw_regions = cast(list[dict[str, object]], payload.get("regions") or payload.get("shapes") or [])
        regions = [Region.from_dict(item) for item in raw_regions]
        canonical = cast(list[int], payload.get("canonical_size") or [CANONICAL_WIDTH, CANONICAL_HEIGHT])
        raw_source = payload.get("source")
        if isinstance(raw_source, dict):
            source: dict[str, object] = {str(key): value for key, value in raw_source.items()}
        elif isinstance(raw_source, str) and raw_source:
            source = {"image": raw_source}
        else:
            source = {}
        return cls(
            image=str(payload.get("image") or ""),
            width=int(payload["width"]),
            height=int(payload["height"]),
            regions=regions,
            canonical=(canonical[0], canonical[1]),
            source=source,
        )

    def save(self, path: str | Path | None = None) -> Path:
        target = Path(path) if path is not None else sidecar_path(self.image)
        target.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(self.to_dict(), ensure_ascii=False, indent=2) + "\n"
        target.write_text(payload, encoding="utf-8", newline="\n")
        return target.resolve()

    @classmethod
    def load(cls, path: str | Path, *, default_image: str = "") -> RoiSet:
        data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
        if not isinstance(data, dict):
            raise ValueError(f"roi sidecar is not an object: {path}")
        if not data.get("image") and default_image:
            data["image"] = default_image
        if "width" not in data or "height" not in data:
            raise ValueError(f"roi sidecar missing width/height: {path}")
        return cls.from_dict(data)


def _slug(text: str) -> str:
    """Whitespace and punctuation become ``_``; CJK letters are kept as-is."""
    cleaned = re.sub(r"[^\w\-]+", "_", text.strip(), flags=re.UNICODE)
    return re.sub(r"_+", "_", cleaned).strip("_-")


def sidecar_path(image: str | Path) -> Path:
    """``shot.png`` -> ``shot.png.roi.json`` (LCWA convention)."""
    return Path(f"{image}.roi.json")


def workspace_dir(image: str | Path) -> Path:
    """Per-image folder that keeps the sidecar, templates and registries together.

    ``shots/foo.png`` -> ``shots/foo/``；already inside ``shots/foo/foo.png``
    returns ``shots/foo`` so running twice never nests further.
    """
    path = Path(image)
    if path.parent.name == path.stem:
        return path.parent
    return path.parent / path.stem


def workspace_sidecar(image: str | Path) -> Path:
    """Default sidecar inside the per-image workspace."""
    folder = workspace_dir(image)
    return folder / f"{Path(image).name}.roi.json"


def template_dir(sidecar: str | Path) -> Path:
    return Path(sidecar).parent / "templates"


def template_relpath(name: str) -> str:
    return f"templates/{_slug(name) or 'region'}.png"


def export_template(
    frame: Frame,
    region: Region,
    directory: str | Path,
    *,
    sidecar: str | Path | None = None,
) -> Path:
    """Crop *region* out of *frame* and save it as a template PNG."""
    if frame.pixels is None:
        raise ValueError("frame has no pixels to crop")
    x, y, w, h = region.bbox
    if x < 0 or y < 0 or x + w > frame.width or y + h > frame.height:
        raise ValueError(f"region {region.name!r} lies outside the frame")
    crop = frame.crop(x, y, x + w, y + h)
    target = Path(directory) / f"{_slug(region.name) or 'region'}.png"
    crop.save(target)
    if sidecar is not None:
        relative = target.resolve().relative_to(Path(sidecar).resolve().parent)
        region.template = relative.as_posix()
    return target.resolve()


def export_templates(
    roiset: RoiSet,
    frame: Frame,
    *,
    sidecar: str | Path | None = None,
    names: list[str] | None = None,
) -> list[Path]:
    """Export templates for every region (or just *names*)."""
    target_sidecar = Path(sidecar) if sidecar is not None else sidecar_path(roiset.image)
    directory = template_dir(target_sidecar)
    directory.mkdir(parents=True, exist_ok=True)
    exported: list[Path] = []
    wanted = set(names) if names is not None else None
    for region in roiset.regions:
        if wanted is not None and region.name not in wanted:
            continue
        exported.append(export_template(frame, region, directory, sidecar=target_sidecar))
    return exported


def rotations(points: tuple[Point, ...], *, square: bool = False) -> list[tuple[Point, ...]]:
    """Points rotated 90/180/270 degrees around the bbox centre (template aug)."""
    if square:
        x, y, w, h = bbox_of(points)
        if w != h:
            side = max(w, h)
            x -= (side - w) // 2
            y -= (side - h) // 2
            w = h = side
    else:
        x, y, w, h = bbox_of(points)
    cx, cy = x + w / 2, y + h / 2
    result = [tuple(points)]
    for _ in range(3):
        previous = result[-1]
        result.append(
            tuple(
                (round(cx + (cy - py)), round(cy - (cx - px))) for px, py in previous
            )
        )
    return result


def angle_of(points: tuple[Point, ...]) -> float:
    """Rough polygon orientation in degrees, useful as a debug column."""
    _x, _y, w, h = bbox_of(points)
    if w == 0 or h == 0:
        return 0.0
    return math.degrees(math.atan2(h, w))
