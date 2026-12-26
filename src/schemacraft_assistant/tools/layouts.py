"""Layout library: reusable card frames exported from an annotated screen.

A *layout* is one card frame (a parent region plus its child regions) and the
templates for those regions.  Layouts live in their own tree, independent of
the screenshot they were drawn on:

    <root>/<layout>/layout.json      metadata
    <root>/<layout>/roi.json         parent + children (canonical coordinates)
    <root>/<layout>/templates/*.png  one template per region

Detecting a reward screen means matching every layout against the frame; the
number of hits per layout tells which screen it is (for example
3 ``persona_card`` + 2 ``ego_card``).  Known screens are registered in
``<root>/screens.json`` so a hit composition can be given a name.
"""

from __future__ import annotations

import json
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from ..capture.frame import CANONICAL_HEIGHT, CANONICAL_WIDTH, Frame, image_from_file
from ..perception.roimatch import RoiTemplates
from .roi import Region, RoiSet, export_template

LAYOUT_SCHEMA = "schemacraft.layout/1"
SCREEN_SCHEMA = "schemacraft.screens/1"


class LayoutError(Exception):
    """Raised when a layout cannot be exported or detected."""


@dataclass(slots=True)
class LayoutMetadata:
    name: str
    label: str = ""
    source_image: str = ""
    width: int = CANONICAL_WIDTH
    height: int = CANONICAL_HEIGHT
    created: str = ""
    note: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema": LAYOUT_SCHEMA,
            "name": self.name,
            "label": self.label,
            "source_image": self.source_image,
            "width": self.width,
            "height": self.height,
            "created": self.created,
            "note": self.note,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> LayoutMetadata:
        return cls(
            name=str(data.get("name", "")),
            label=str(data.get("label", "")),
            source_image=str(data.get("source_image", "")),
            width=int(data.get("width", CANONICAL_WIDTH)),
            height=int(data.get("height", CANONICAL_HEIGHT)),
            created=str(data.get("created", "")),
            note=str(data.get("note", "")),
        )


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _original_image(sidecar: Path, roiset: RoiSet) -> Path | None:
    """Locate the screenshot a sidecar was drawn on."""

    candidates = []
    if roiset.image:
        candidates.append(Path(roiset.image))
    candidates.append(sidecar.parent / sidecar.name.removesuffix(".roi.json"))
    candidates.append(sidecar.parent / "shot_latest.png")
    for candidate in candidates:
        if candidate.is_file():
            return candidate
        resolved = (sidecar.parent / candidate).resolve()
        if resolved.is_file():
            return resolved
    return None


def export_layout(
    sidecar: Path,
    *,
    parent: str,
    name: str,
    root: Path,
    child_names: dict[str, str] | None = None,
    label: str = "",
    note: str = "",
    overwrite: bool = False,
) -> Path:
    """Copy one annotated card (parent + children) into the layout library.

    ``child_names`` renames children, e.g. ``{"card_1_1": "persona_badge"}``.
    Unmapped children are named ``<layout>_<suffix>`` where the suffix is the
    trailing part of the original name (``card_1_2`` -> ``persona_card_2``).
    """

    roiset = RoiSet.load(sidecar)
    by_name = {region.name: region for region in roiset.regions}
    if parent not in by_name:
        raise LayoutError(f"parent region not found in sidecar: {parent}")
    parent_region = by_name[parent]
    children = [region for region in roiset.regions if region.parent == parent]
    if not children:
        raise LayoutError(f"parent region has no children: {parent}")

    layout_dir = root / name
    if layout_dir.exists() and not overwrite:
        raise LayoutError(f"layout already exists: {layout_dir} (use --overwrite)")
    templates_dir = layout_dir / "templates"
    templates_dir.mkdir(parents=True, exist_ok=True)

    image_path = _original_image(sidecar, roiset)
    if image_path is None:
        raise LayoutError(f"cannot find the screenshot for {sidecar}")
    image = image_from_file(image_path)

    rename = dict(child_names or {})
    exported: list[Region] = [
        Region(name=name, points=tuple(parent_region.points), kind="polygon", note=note)
    ]
    for child in children:
        suffix = child.name.rsplit("_", 1)[-1]
        new_name = rename.get(child.name, f"{name}_{suffix}")
        exported.append(
            Region(
                name=new_name,
                points=tuple(child.points),
                kind=child.kind,
                note=child.note,
                parent=name,
            )
        )

    names = {region.name for region in exported}
    if len(names) != len(exported):
        raise LayoutError("duplicate region names after renaming")
    if not rename:
        raise LayoutError("no child renames given; pass child_names to label the slots")

    exported_paths: list[Path] = []
    for region in exported:
        try:
            exported_paths.append(export_template(image, region, templates_dir))
        except ValueError as exc:
            raise LayoutError(str(exc)) from exc
        path = templates_dir / f"{region.name}.png"
        if not path.exists():
            raise LayoutError(f"template was not written: {path}")

    library = RoiSet(
        image=str(sidecar),
        width=roiset.width,
        height=roiset.height,
        regions=exported,
        canonical=roiset.canonical,
    )
    library.save(layout_dir / "roi.json")
    metadata = LayoutMetadata(
        name=name,
        label=label or name,
        source_image=str(sidecar),
        width=roiset.width,
        height=roiset.height,
        created=_now(),
        note=note,
    )
    (layout_dir / "layout.json").write_text(
        json.dumps(metadata.to_dict(), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return layout_dir


def find_layouts(root: Path) -> list[Path]:
    """Every directory under ``root`` that has a ``layout.json``."""

    if not root.is_dir():
        raise LayoutError(f"layout root is not a directory: {root}")
    return [
        meta.parent
        for meta in sorted(root.rglob("layout.json"))
        if (meta.parent / "roi.json").is_file()
    ]


@dataclass(slots=True)
class LayoutHit:
    layout: str
    box: tuple[int, int, int, int]
    score: float
    child_score: float
    label: str

    def to_dict(self) -> dict[str, Any]:
        x, y, w, h = self.box
        return {
            "layout": self.layout,
            "box": [x, y, w, h],
            "score": round(self.score, 4),
            "child_score": round(self.child_score, 4),
            "label": self.label,
        }


@dataclass(slots=True)
class LayoutDetection:
    layout: str
    label: str
    hits: list[LayoutHit] = field(default_factory=list)

    @property
    def count(self) -> int:
        return len(self.hits)

    def to_dict(self) -> dict[str, Any]:
        return {
            "layout": self.layout,
            "label": self.label,
            "count": self.count,
            "hits": [hit.to_dict() for hit in self.hits],
        }


def _read_frame(image: Path) -> Frame:
    return image_from_file(image)


def detect_layouts(
    image: Path,
    root: Path,
    *,
    threshold: float = 0.55,
    min_child_score: float = 0.0,
    allow_unknown: bool = False,
) -> list[LayoutDetection]:
    """Match every layout in the library against one screenshot."""

    frame = _read_frame(image)
    if frame.pixels is None:
        raise LayoutError(f"cannot read image: {image}")
    bgr = np.frombuffer(frame.pixels, dtype=np.uint8).reshape(frame.height, frame.width, 3)
    gray = cv2.cvtColor(bgr, cv2.COLOR_RGB2GRAY)
    detections: list[LayoutDetection] = []
    for layout_dir in find_layouts(root):
        meta = LayoutMetadata.from_dict(
            json.loads((layout_dir / "layout.json").read_text(encoding="utf-8"))
        )
        templates = RoiTemplates.load(layout_dir / "roi.json", templates=layout_dir / "templates")
        matches = templates.match(
            gray,
            threshold=threshold,
            min_child_score=min_child_score,
            allow_unknown=allow_unknown,
        )
        hits = [
            LayoutHit(
                layout=meta.name,
                box=match.box,
                score=float(match.score),
                child_score=float(match.child_score),
                label=match.label,
            )
            for match in matches
        ]
        detections.append(LayoutDetection(layout=meta.name, label=meta.label, hits=hits))
    return detections


def composition(detections: Iterable[LayoutDetection]) -> dict[str, int]:
    """Count hits per layout, skipping empty ones."""

    counts: dict[str, int] = {}
    for detection in detections:
        if detection.count:
            counts[detection.layout] = detection.count
    return counts


def screens_path(root: Path) -> Path:
    return root / "screens.json"


def load_screens(root: Path) -> dict[str, Any]:
    path = screens_path(root)
    if not path.is_file():
        return {"schema": SCREEN_SCHEMA, "screens": {}}
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict):
        raise LayoutError(f"screens file is not an object: {path}")
    data.setdefault("schema", SCREEN_SCHEMA)
    data.setdefault("screens", {})
    return data


def register_screen(
    root: Path,
    *,
    name: str,
    label: str,
    counts: dict[str, int],
    source: str = "",
    overwrite: bool = False,
) -> None:
    data = load_screens(root)
    screens: dict[str, Any] = data["screens"]
    if name in screens and not overwrite:
        raise LayoutError(f"screen already registered: {name} (use --overwrite)")
    screens[name] = {
        "label": label,
        "counts": {key: int(value) for key, value in counts.items() if value},
        "source": source,
    }
    screens_path(root).parent.mkdir(parents=True, exist_ok=True)
    screens_path(root).write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def classify_screen(root: Path, counts: dict[str, int]) -> tuple[str, dict[str, Any]] | None:
    """Return the registered screen whose counts equal ``counts``."""

    normalized = {key: int(value) for key, value in counts.items() if value}
    for name, entry in load_screens(root).get("screens", {}).items():
        expected = {str(key): int(value) for key, value in entry.get("counts", {}).items()}
        if expected == normalized:
            return str(name), dict(entry)
    return None


def summarize(counts: dict[str, int], *, root: Path | None = None) -> str:
    """Human readable one-liner, e.g. ``persona_card×3 + ego_card×2``."""

    if not counts:
        return "未识别到任何布局"
    parts = [f"{name}×{count}" for name, count in sorted(counts.items())]
    text = " + ".join(parts)
    if root is not None:
        registered = classify_screen(root, counts)
        if registered is None:
            text += "（未登记的排布）"
        else:
            text += f"（对应排布 {registered[0]}：{registered[1].get('label', '')}）"
    return text


__all__ = [
    "LAYOUT_SCHEMA",
    "SCREEN_SCHEMA",
    "LayoutDetection",
    "LayoutError",
    "LayoutHit",
    "LayoutMetadata",
    "classify_screen",
    "composition",
    "detect_layouts",
    "export_layout",
    "find_layouts",
    "load_screens",
    "register_screen",
    "screens_path",
    "summarize",
]
