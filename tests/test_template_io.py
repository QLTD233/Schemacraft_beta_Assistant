"""Template extraction: crop, mask, metadata and coordinate bookkeeping."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from schemacraft_assistant.capture.frame import Frame
from schemacraft_assistant.tools.template_io import (
    TemplateSaved,
    load_template_meta,
    save_template,
)


def _frame() -> Frame:
    width, height = 40, 30
    pixels = bytearray()
    for y in range(height):
        for x in range(width):
            if 10 <= x < 30 and 5 <= y < 25:
                pixels.extend((180, 40, 90))
            else:
                pixels.extend((20, 20, 20))
    return Frame(width, height, bytes(pixels))


def test_save_unmasked_template_and_metadata(tmp_path: Path) -> None:
    saved: TemplateSaved = save_template(
        _frame(), (10, 5, 30, 25), name="node_battle_1", directory=tmp_path, source="shot.png"
    )
    assert saved.template.exists() and saved.template.name == "node_battle_1.png"
    assert saved.masked is False and saved.box == (10, 5, 30, 25)
    meta = json.loads(saved.meta.read_text(encoding="utf-8"))
    assert meta["schema"] == "schemacraft.template/1"
    assert meta["box"] == [10, 5, 30, 25]
    assert meta["size"] == [20, 20]
    assert meta["masked"] is False
    assert meta["files"]["template"] == "node_battle_1.png"
    assert load_template_meta(saved.meta)["name"] == "node_battle_1"


def test_masked_template_uses_border_seeds_in_local_coordinates(tmp_path: Path) -> None:
    saved = save_template(
        _frame(),
        (10, 5, 30, 25),
        name="node_elite_1",
        directory=tmp_path,
        seeds=((10, 5), (29, 24)),
        tolerance=12,
        masked=True,
    )
    assert saved.mask is not None and saved.mask.exists()
    meta = json.loads(saved.meta.read_text(encoding="utf-8"))
    assert meta["masked"] is True
    assert meta["seeds"] == [[0, 0], [19, 19]]
    assert meta["tolerance"] == 12


def test_default_seeds_are_used_when_masked_without_seeds(tmp_path: Path) -> None:
    saved = save_template(
        _frame(), (10, 5, 30, 25), name="node_event_1", directory=tmp_path, masked=True
    )
    meta = json.loads(saved.meta.read_text(encoding="utf-8"))
    assert len(meta["seeds"]) == 8


def test_box_is_clipped_to_the_frame(tmp_path: Path) -> None:
    saved = save_template(_frame(), (-5, -5, 99, 99), name="clipped", directory=tmp_path)
    assert saved.box == (0, 0, 40, 30)


def test_empty_box_raises(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        save_template(_frame(), (10, 10, 10, 10), name="empty", directory=tmp_path)


def test_templates_can_use_chinese_names(tmp_path: Path) -> None:
    saved = save_template(_frame(), (0, 0, 20, 20), name="事件格_1", directory=tmp_path)
    assert saved.template.is_file()
    assert saved.template.name.startswith("事件格_1")


def test_manual_alpha_overrides_seeds(tmp_path: Path) -> None:
    pytest.importorskip("PIL")
    from PIL import Image

    alpha = bytes([255, 255, 0, 0] * 100)  # 20x20
    saved = save_template(
        _frame(),
        (10, 5, 30, 25),
        name="blue_battle",
        directory=tmp_path,
        seeds=((10, 5),),
        masked=True,
        alpha=alpha,
    )
    meta = json.loads(saved.meta.read_text(encoding="utf-8"))
    assert meta["masked"] is True
    assert meta["mask_source"] == "manual"
    with Image.open(saved.template) as image:
        assert image.mode == "RGBA"
    with Image.open(saved.mask) as mask:
        assert mask.getpixel((0, 0)) == 255
        assert mask.getpixel((2, 0)) == 0


def test_manual_alpha_size_mismatch_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        save_template(
            _frame(), (10, 5, 30, 25), name="bad", directory=tmp_path, alpha=b"\x00\x00"
        )
