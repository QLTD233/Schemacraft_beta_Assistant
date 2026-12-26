from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

cv2 = pytest.importorskip("cv2")

from schemacraft_assistant.tools.layouts import (  # noqa: E402
    LayoutError,
    LayoutMetadata,
    classify_screen,
    composition,
    detect_layouts,
    export_layout,
    find_layouts,
    load_screens,
    register_screen,
    summarize,
)
from schemacraft_assistant.tools.roi import Region, RoiSet  # noqa: E402
from schemacraft_assistant.tools.roi_tree import rect_points  # noqa: E402

CARD = (400, 300, 323, 591)


def _synthetic_screen(path: Path, *, offset: int = 0) -> Path:
    """A fake 2560x1440 reward screen with one card at ``offset``."""

    img = np.full((1440, 2560, 3), 35, np.uint8)
    x, y, w, h = CARD
    x += offset
    cv2.rectangle(img, (x, y), (x + w, y + h), (60, 150, 200), 4)
    cv2.rectangle(img, (x + 12, y + 12), (x + w - 12, y + h - 12), (25, 25, 30), -1)
    # portrait: noisy block
    noise = np.random.default_rng(7).integers(20, 200, (343, 292, 3), dtype=np.uint8)
    img[y + 14:y + 357, x + 14:x + 306] = noise
    # name strip: bright band
    img[y + 358:y + 432, x + 14:x + 306] = (210, 210, 210)
    # icon row: four colored squares
    for i in range(4):
        x0 = x + 81 + i * 40
        cv2.rectangle(img, (x0, y + 448), (x0 + 30, y + 478), (40 + i * 50, 90, 220 - i * 40), -1)
    # cost badge: pale blue diamond at the top right
    cx, cy = x + 241 + 37, y + 5 + 37
    pts = np.array(
        [[cx, cy - 37], [cx + 37, cy], [cx, cy + 37], [cx - 37, cy]], np.int32
    )
    cv2.fillPoly(img, [pts], (170, 160, 120))
    cv2.polylines(img, [pts], True, (220, 220, 220), 2)
    cv2.imencode(".png", img)[1].tofile(str(path))
    return path


def _sidecar(image: Path, path: Path) -> Path:
    x, y, w, h = CARD
    roiset = RoiSet(
        image=str(image),
        width=2560,
        height=1440,
        regions=[
            Region(name="card_1", points=tuple(rect_points((x, y, w, h)))),
            Region(name="card_1_1", points=tuple(rect_points((x + 241, y + 5, 74, 75))), parent="card_1"),
            Region(name="card_1_2", points=tuple(rect_points((x + 14, y + 14, 292, 343))), parent="card_1"),
            Region(name="card_1_3", points=tuple(rect_points((x + 14, y + 358, 292, 74))), parent="card_1"),
            Region(name="card_1_4", points=tuple(rect_points((x + 81, y + 448, 163, 56))), parent="card_1"),
        ],
    )
    roiset.save(path)
    return path


def _export(tmp_path: Path) -> tuple[Path, Path]:
    image = _synthetic_screen(tmp_path / "screen.png")
    sidecar = _sidecar(image, tmp_path / "screen.png.roi.json")
    root = tmp_path / "layouts"
    export_layout(
        sidecar,
        parent="card_1",
        name="persona_card",
        root=root,
        child_names={
            "card_1_1": "persona_badge",
            "card_1_2": "persona_portrait",
            "card_1_3": "persona_name",
            "card_1_4": "persona_icons",
        },
        label="人格卡",
        overwrite=True,
    )
    return root, image


def test_metadata_roundtrip() -> None:
    meta = LayoutMetadata(name="persona_card", label="人格卡", created="2026-01-01 00:00:00")
    again = LayoutMetadata.from_dict(meta.to_dict())
    assert again == meta


def test_find_layouts_lists_exported_cards(tmp_path: Path) -> None:
    root, _image = _export(tmp_path)
    found = find_layouts(root)
    assert [p.name for p in found] == ["persona_card"]


def test_export_and_detect_synthetic_screen(tmp_path: Path) -> None:
    root, image = _export(tmp_path)
    detections = detect_layouts(image, root, threshold=0.55, min_child_score=0.5)
    counts = composition(detections)
    assert counts.get("persona_card") == 1
    hit = detections[0].hits[0]
    assert hit.label.startswith("persona_")
    assert hit.child_score >= 0.5
    assert hit.box == CARD


def test_screen_registry_roundtrip(tmp_path: Path) -> None:
    root = tmp_path / "layouts"
    register_screen(root, name="3p2e", label="3 人格 + 2 E.G.O", counts={"persona_card": 3, "ego_card": 2})
    assert load_screens(root)["screens"]["3p2e"]["label"].startswith("3")
    assert classify_screen(root, {"persona_card": 3, "ego_card": 2})[0] == "3p2e"
    assert classify_screen(root, {"persona_card": 5}) is None
    text = summarize({"persona_card": 3, "ego_card": 2}, root=root)
    assert "3p2e" in text
    assert "3p2e" in (root / "screens.json").read_text(encoding="utf-8")


def test_register_screen_refuses_duplicate(tmp_path: Path) -> None:
    root = tmp_path / "layouts"
    register_screen(root, name="5p", label="5 人格", counts={"persona_card": 5})
    with pytest.raises(LayoutError):
        register_screen(root, name="5p", label="dup", counts={"persona_card": 4})
    register_screen(root, name="5p", label="dup", counts={"persona_card": 4}, overwrite=True)
    data = json.loads((root / "screens.json").read_text(encoding="utf-8"))
    assert data["screens"]["5p"]["counts"] == {"persona_card": 4}
