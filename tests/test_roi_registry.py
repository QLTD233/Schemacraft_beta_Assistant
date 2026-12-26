"""Parent-box registry: records root regions only, one JSON per folder."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from schemacraft_assistant.tools import roi_tree
from schemacraft_assistant.tools.roi import Region
from schemacraft_assistant.tools.roi_registry import (
    ParentBox,
    ParentBoxRegistry,
    RegistryError,
    entry_from_region,
    registry_path,
    sync_registry,
)


def test_missing_file_starts_empty(tmp_path: Path) -> None:
    registry = ParentBoxRegistry.load(tmp_path / "parent_boxes.json")
    assert registry.boxes == []


def test_upsert_remove_roundtrip(tmp_path: Path) -> None:
    path = tmp_path / "parent_boxes.json"
    registry = ParentBoxRegistry.load(path)
    registry.upsert(ParentBox(image="a.png", name="card", box=(1, 2, 3, 4), width=100, height=80))
    registry.save()

    loaded = ParentBoxRegistry.load(path)
    assert loaded.names() == ["card"]
    assert loaded.find("a.png", "card").box == (1, 2, 3, 4)

    loaded.upsert(ParentBox(image="a.png", name="card", box=(5, 6, 7, 8), width=100, height=80))
    assert loaded.find("a.png", "card").box == (5, 6, 7, 8)
    assert loaded.remove("a.png", "card")
    assert not loaded.remove("a.png", "card")


def test_sync_records_roots_only(tmp_path: Path) -> None:
    registry = ParentBoxRegistry.load(tmp_path / "parent_boxes.json")
    regions = [
        Region("card", roi_tree.rect_points((10, 20, 100, 60)), kind="rect"),
        Region("badge", roi_tree.rect_points((20, 30, 30, 20)), kind="rect", parent="card"),
    ]
    assert sync_registry(registry, regions, image="a.png", width=200, height=200) == 1
    assert registry.names() == ["card"]

    sync_registry(
        registry,
        [Region("other", ((0, 0), (50, 0), (50, 50), (0, 50)))],
        image="a.png",
        width=200,
        height=200,
    )
    assert registry.names() == ["other"]


def test_entry_from_polygon_uses_bbox() -> None:
    entry = entry_from_region(Region("shape", ((10, 10), (60, 10), (60, 40))), image="a.png", width=100, height=100)
    assert entry.box == (10, 10, 50, 30)
    assert entry.kind == "polygon"


def test_bad_json_raises(tmp_path: Path) -> None:
    path = tmp_path / "parent_boxes.json"
    path.write_text(json.dumps({"schema": "x"}), "utf-8")
    with pytest.raises(RegistryError):
        ParentBoxRegistry.load(path)


def test_registry_path_next_to_sidecar(tmp_path: Path) -> None:
    assert registry_path(tmp_path / "shots" / "a.png.roi.json").name == "parent_boxes.json"


def test_children_relative_and_separate(tmp_path: Path) -> None:
    from schemacraft_assistant.tools.roi_registry import ChildBox, ChildBoxRegistry, sync_children

    parents = ParentBoxRegistry.load(tmp_path / "parent_boxes.json")
    children = ChildBoxRegistry.load(tmp_path / "child_boxes.json")
    regions = [
        Region("card", roi_tree.rect_points((100, 50, 200, 120)), kind="rect"),
        Region("persona", roi_tree.rect_points((120, 70, 40, 30)), kind="rect", note="persona", parent="card"),
        Region("ego", roi_tree.rect_points((180, 70, 40, 30)), kind="rect", note="ego", parent="card"),
    ]
    sync_registry(parents, regions, image="a.png", width=2560, height=1440)
    assert sync_children(children, regions) == 2
    persona = children.find("card", "persona")
    assert persona.box == (20, 20, 40, 30)
    assert persona.absolute((100, 50)) == (120, 70, 40, 30)

    children.upsert(ChildBox(parent="card", name="persona", box=(25, 25, 40, 30)))
    assert children.find("card", "persona").box == (25, 25, 40, 30)


def test_import_parent_scales(tmp_path: Path) -> None:
    from schemacraft_assistant.tools.roi_registry import ChildBox, imported_regions

    parent = ParentBox(name="card", box=(100, 50, 200, 120), image="a.png", width=2560, height=1440)
    child = ChildBox(parent="card", name="persona", box=(20, 20, 40, 30))
    regions = imported_regions(parent, [child], target_width=1280, target_height=720, with_children=True)
    assert regions[0].bbox == (50, 25, 100, 60)
    assert regions[1].bbox == (60, 35, 20, 15)
    assert regions[1].parent == "card"

    only_parent = imported_regions(parent, [child], target_width=1280, target_height=720, with_children=False)
    assert len(only_parent) == 1


def test_child_registry_roundtrip(tmp_path: Path) -> None:
    from schemacraft_assistant.tools.roi_registry import ChildBox, ChildBoxRegistry

    registry = ChildBoxRegistry.load(tmp_path / "child_boxes.json")
    registry.upsert(ChildBox(parent="card", name="badge", box=(4, 5, 6, 7), note="badge"))
    registry.save()

    loaded = ChildBoxRegistry.load(tmp_path / "child_boxes.json")
    assert loaded.parents() == ["card"]
    assert loaded.find("card", "badge").box == (4, 5, 6, 7)
