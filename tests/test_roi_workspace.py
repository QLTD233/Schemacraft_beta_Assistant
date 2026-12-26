"""Per-image workspace helpers and registry discovery."""

from __future__ import annotations

from pathlib import Path

from schemacraft_assistant.tools.roi import workspace_dir, workspace_sidecar
from schemacraft_assistant.tools.roi_registry import (
    ParentBox,
    ParentBoxRegistry,
    discover_registries,
    load_merged_registry,
)


def test_workspace_sidecar_groups_by_image_stem(tmp_path: Path) -> None:
    image = tmp_path / "shots" / "foo.png"
    assert workspace_dir(image) == tmp_path / "shots" / "foo"
    assert workspace_sidecar(image) == tmp_path / "shots" / "foo" / "foo.png.roi.json"


def test_workspace_sidecar_does_not_nest_again(tmp_path: Path) -> None:
    image = tmp_path / "shots" / "foo" / "foo.png"
    assert workspace_dir(image) == tmp_path / "shots" / "foo"
    assert workspace_sidecar(image) == tmp_path / "shots" / "foo" / "foo.png.roi.json"


def test_discover_registries_finds_root_and_siblings(tmp_path: Path) -> None:
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    box = ParentBox(name="card", box=(0, 0, 10, 10), image="a")
    ParentBoxRegistry(path=tmp_path / "a" / "parent_boxes.json", boxes=[box]).save()
    ParentBoxRegistry(path=tmp_path / "b" / "parent_boxes.json", boxes=[box]).save()
    ParentBoxRegistry(path=tmp_path / "parent_boxes.json", boxes=[box]).save()

    found = discover_registries(tmp_path)
    assert [path.relative_to(tmp_path).as_posix() for path in found] == [
        "parent_boxes.json",
        "a/parent_boxes.json",
        "b/parent_boxes.json",
    ]


def test_load_merged_registry_keeps_source(tmp_path: Path) -> None:
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    ParentBoxRegistry(
        path=tmp_path / "a" / "parent_boxes.json",
        boxes=[ParentBox(name="card_1", box=(0, 0, 10, 10), image="a")],
    ).save()
    ParentBoxRegistry(
        path=tmp_path / "b" / "parent_boxes.json",
        boxes=[ParentBox(name="card_4", box=(0, 0, 10, 10), image="b")],
    ).save()

    merged = load_merged_registry(discover_registries(tmp_path))
    assert {box.name for box in merged.boxes} == {"card_1", "card_4"}
    assert {box.source for box in merged.boxes} == {
        str(tmp_path / "a" / "parent_boxes.json"),
        str(tmp_path / "b" / "parent_boxes.json"),
    }
