"""Two small JSON registries that remember boxes across images.

* ``parent_boxes.json`` — whole-image / parent boxes, one entry per
  ``(image, name)``.
* ``child_boxes.json`` — child boxes **relative to their parent**, keyed by
  ``(parent, name)`` so a parent imported from another image brings its
  children along even if the image differs.

The annotator writes both on every save; child boxes never leak into the
parent file and vice versa.
"""

from __future__ import annotations

import json
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from .roi import Box, Region, bbox_of

PARENT_SCHEMA = "schemacraft.parent-boxes/2"
CHILD_SCHEMA = "schemacraft.child-boxes/1"
PARENT_FILE = "parent_boxes.json"
CHILD_FILE = "child_boxes.json"


class RegistryError(ValueError):
    """Raised when a registry file cannot be parsed."""


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _parse_box(raw: object) -> Box:
    if not isinstance(raw, (list, tuple)) or len(raw) != 4:
        raise RegistryError(f"invalid box: {raw!r}")
    return (int(raw[0]), int(raw[1]), int(raw[2]), int(raw[3]))


@dataclass
class ParentBox:
    name: str
    box: Box
    image: str = ""
    width: int = 0
    height: int = 0
    kind: str = "rect"
    note: str = ""
    created: str = ""
    source: str = ""

    def to_dict(self) -> dict[str, Any]:
        x, y, w, h = self.box
        return {
            "name": self.name,
            "box": [x, y, w, h],
            "image": self.image,
            "width": self.width,
            "height": self.height,
            "kind": self.kind,
            "note": self.note,
            "created": self.created,
            "source": self.source,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ParentBox:
        return cls(
            name=str(data.get("name") or ""),
            box=_parse_box(data.get("box")),
            image=str(data.get("image") or ""),
            width=int(data.get("width") or 0),
            height=int(data.get("height") or 0),
            kind=str(data.get("kind") or "rect"),
            note=str(data.get("note") or ""),
            created=str(data.get("created") or ""),
            source=str(data.get("source") or ""),
        )


@dataclass
class ChildBox:
    """A child box, stored relative to the parent's top-left corner."""

    parent: str
    name: str
    box: Box
    kind: str = "rect"
    note: str = ""
    created: str = ""

    def absolute(self, parent_origin: tuple[int, int]) -> Box:
        px, py = parent_origin
        x, y, w, h = self.box
        return (px + x, py + y, w, h)

    def to_dict(self) -> dict[str, Any]:
        x, y, w, h = self.box
        return {
            "parent": self.parent,
            "name": self.name,
            "box": [x, y, w, h],
            "kind": self.kind,
            "note": self.note,
            "created": self.created,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ChildBox:
        return cls(
            parent=str(data.get("parent") or ""),
            name=str(data.get("name") or ""),
            box=_parse_box(data.get("box")),
            kind=str(data.get("kind") or "rect"),
            note=str(data.get("note") or ""),
            created=str(data.get("created") or ""),
        )


def registry_path(sidecar: str | Path) -> Path:
    return Path(sidecar).parent / PARENT_FILE


def discover_registries(root: str | Path) -> list[Path]:
    """Every ``parent_boxes.json`` at *root* or one level below it.

    One folder per screenshot is the default layout, so an import dialog opened
    from ``shots/<stamp>/`` finds the registries of sibling shots as well.
    """
    base = Path(root)
    candidates: list[Path] = [base / PARENT_FILE]
    try:
        candidates.extend(sorted(base.glob(f"*/{PARENT_FILE}")))
    except OSError:  # pragma: no cover - unreadable folder
        candidates = [base / PARENT_FILE]
    seen: set[Path] = set()
    found: list[Path] = []
    for path in candidates:
        resolved = path.resolve()
        if path.exists() and resolved not in seen:
            seen.add(resolved)
            found.append(path)
    return found


def load_merged_registry(
    paths: Iterable[str | Path],
    *,
    base: str | Path | None = None,
) -> ParentBoxRegistry:
    """Merge several parent registries for one import dialog (read only).

    Each box keeps ``source`` pointing at the file it came from so the matching
    ``child_boxes.json`` can be loaded from the same folder.
    """
    sources = [Path(path) for path in paths]
    if not sources:
        return ParentBoxRegistry(path=Path(base) if base else Path(PARENT_FILE))
    merged: list[ParentBox] = []
    for path in sources:
        try:
            registry = ParentBoxRegistry.load(path)
        except RegistryError:
            continue
        for box in registry.boxes:
            box.source = str(path)
            merged.append(box)
    primary = Path(base) if base else sources[0]
    return ParentBoxRegistry(path=primary, boxes=merged)


def child_registry_path(sidecar: str | Path) -> Path:
    return Path(sidecar).parent / CHILD_FILE


@dataclass
class ParentBoxRegistry:
    path: Path
    boxes: list[ParentBox] = field(default_factory=list)

    @classmethod
    def load(cls, path: str | Path) -> ParentBoxRegistry:
        target = Path(path)
        if not target.exists():
            return cls(path=target)
        try:
            payload = json.loads(target.read_text("utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise RegistryError(f"cannot read {target}: {exc}") from exc
        raw = payload.get("boxes") if isinstance(payload, dict) else None
        if not isinstance(raw, list):
            raise RegistryError(f"{target} has no 'boxes' list")
        return cls(path=target, boxes=[ParentBox.from_dict(item) for item in raw if isinstance(item, dict)])

    def save(self) -> Path:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"schema": PARENT_SCHEMA, "boxes": [box.to_dict() for box in self.boxes]}
        self.path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), "utf-8")
        return self.path

    def upsert(self, entry: ParentBox) -> ParentBox:
        for index, existing in enumerate(self.boxes):
            if existing.image == entry.image and existing.name == entry.name:
                if not entry.created:
                    entry.created = existing.created
                self.boxes[index] = entry
                return entry
        if not entry.created:
            entry.created = _now()
        self.boxes.append(entry)
        return entry

    def remove(self, image: str, name: str) -> bool:
        before = len(self.boxes)
        self.boxes = [box for box in self.boxes if not (box.image == image and box.name == name)]
        return len(self.boxes) != before

    def find(self, image: str, name: str) -> ParentBox | None:
        for box in self.boxes:
            if box.image == image and box.name == name:
                return box
        return None

    def for_image(self, image: str) -> list[ParentBox]:
        return [box for box in self.boxes if box.image == image]

    def names(self) -> list[str]:
        return [box.name for box in self.boxes]

    def by_name(self, name: str) -> list[ParentBox]:
        return [box for box in self.boxes if box.name == name]


@dataclass
class ChildBoxRegistry:
    path: Path
    children: list[ChildBox] = field(default_factory=list)

    @classmethod
    def load(cls, path: str | Path) -> ChildBoxRegistry:
        target = Path(path)
        if not target.exists():
            return cls(path=target)
        try:
            payload = json.loads(target.read_text("utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise RegistryError(f"cannot read {target}: {exc}") from exc
        raw = payload.get("children") if isinstance(payload, dict) else None
        if not isinstance(raw, list):
            raise RegistryError(f"{target} has no 'children' list")
        return cls(path=target, children=[ChildBox.from_dict(item) for item in raw if isinstance(item, dict)])

    def save(self) -> Path:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"schema": CHILD_SCHEMA, "children": [child.to_dict() for child in self.children]}
        self.path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), "utf-8")
        return self.path

    def upsert(self, entry: ChildBox) -> ChildBox:
        for index, existing in enumerate(self.children):
            if existing.parent == entry.parent and existing.name == entry.name:
                if not entry.created:
                    entry.created = existing.created
                self.children[index] = entry
                return entry
        if not entry.created:
            entry.created = _now()
        self.children.append(entry)
        return entry

    def remove(self, parent: str, name: str) -> bool:
        before = len(self.children)
        self.children = [c for c in self.children if not (c.parent == parent and c.name == name)]
        return len(self.children) != before

    def for_parent(self, parent: str) -> list[ChildBox]:
        return [child for child in self.children if child.parent == parent]

    def find(self, parent: str, name: str) -> ChildBox | None:
        for child in self.children:
            if child.parent == parent and child.name == name:
                return child
        return None

    def parents(self) -> list[str]:
        seen: list[str] = []
        for child in self.children:
            if child.parent not in seen:
                seen.append(child.parent)
        return seen


def entry_from_region(
    region: Region,
    *,
    image: str = "",
    width: int = 0,
    height: int = 0,
    created: str | None = None,
) -> ParentBox:
    box = region.bbox if region.kind == "rect" else bbox_of(region.points)
    return ParentBox(
        name=region.name,
        box=box,
        image=image,
        width=width,
        height=height,
        kind=region.kind,
        note=region.note,
        created=created or _now(),
    )


def sync_registry(
    registry: ParentBoxRegistry,
    regions: list[Region],
    *,
    image: str,
    width: int,
    height: int,
) -> int:
    """Record every root region of *image*; drop stale roots for that image."""
    roots = [region for region in regions if not region.parent]
    keep = {region.name for region in roots}
    registry.boxes = [box for box in registry.boxes if not (box.image == image and box.name not in keep)]
    for region in roots:
        registry.upsert(entry_from_region(region, image=image, width=width, height=height))
    return len(roots)


def sync_children(
    registry: ChildBoxRegistry,
    regions: list[Region],
    *,
    image: str = "",
) -> int:
    """Record child regions relative to their parent; drop stale children."""
    by_name = {region.name: region for region in regions}
    parents = {region.name for region in regions if not region.parent}
    touched: set[str] = set()
    count = 0
    for region in regions:
        if not region.parent:
            continue
        parent = by_name.get(region.parent)
        if parent is None:
            continue
        px, py, _pw, _ph = parent.bbox
        x, y, w, h = region.bbox
        entry = ChildBox(
            parent=parent.name,
            name=region.name,
            box=(x - px, y - py, w, h),
            kind=region.kind,
            note=region.note,
        )
        registry.upsert(entry)
        touched.add(parent.name)
        count += 1
    for parent_name in parents:
        keep = {
            region.name
            for region in regions
            if region.parent == parent_name
        }
        registry.children = [
            child
            for child in registry.children
            if not (child.parent == parent_name and child.name not in keep)
        ]
    return count


def imported_regions(
    parent: ParentBox,
    children: list[ChildBox],
    *,
    target_width: int,
    target_height: int,
    name: str | None = None,
    with_children: bool = True,
) -> list[Region]:
    """Build regions for inserting an imported parent (and optionally children)."""
    sx = target_width / parent.width if parent.width else 1.0
    sy = target_height / parent.height if parent.height else 1.0
    if abs(sx - 1.0) < 1e-6 and abs(sy - 1.0) < 1e-6:
        sx = sy = 1.0
    px, py, pw, ph = parent.box
    box = (round(px * sx), round(py * sy), max(1, round(pw * sx)), max(1, round(ph * sy)))
    target_name = name or parent.name
    regions = [
        Region(
            name=target_name,
            points=(
                (box[0], box[1]),
                (box[0] + box[2], box[1]),
                (box[0] + box[2], box[1] + box[3]),
                (box[0], box[1] + box[3]),
            ),
            kind="rect",
            note=parent.note,
        )
    ]
    if with_children:
        for child in children:
            x, y, w, h = child.box
            cx = round((px + x) * sx)
            cy = round((py + y) * sy)
            cw = max(1, round(w * sx))
            ch = max(1, round(h * sy))
            regions.append(
                Region(
                    name=child.name,
                    points=((cx, cy), (cx + cw, cy), (cx + cw, cy + ch), (cx, cy + ch)),
                    kind="rect",
                    note=child.note,
                    parent=target_name,
                )
            )
    return regions


__all__ = [
    "CHILD_FILE",
    "CHILD_SCHEMA",
    "PARENT_FILE",
    "PARENT_SCHEMA",
    "ChildBox",
    "ChildBoxRegistry",
    "ParentBox",
    "ParentBoxRegistry",
    "RegistryError",
    "child_registry_path",
    "discover_registries",
    "entry_from_region",
    "imported_regions",
    "load_merged_registry",
    "registry_path",
    "sync_children",
    "sync_registry",
]
