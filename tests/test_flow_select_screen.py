from __future__ import annotations

import json
from pathlib import Path

from schemacraft_assistant.flow.screens import ScreenBook


def _step(root: Path, scenario: str, stem: str, regions: list[dict[str, object]]) -> None:
    folder = root / scenario / stem
    folder.mkdir(parents=True)
    (folder / f"{stem}.png.roi.json").write_text(
        json.dumps({"width": 100, "height": 50, "regions": regions}), "utf-8"
    )
    (root / scenario / f"{stem}.png").write_bytes(b"\x89PNG")


def test_image_in_parent_folder_is_found(tmp_path: Path) -> None:
    # The ROI sidecar lives in a per-image workspace; the PNG stays one level up.
    scenario = tmp_path / "入口+初始"
    folder = scenario / "4_1"
    folder.mkdir(parents=True)
    (folder / "4_1.png.roi.json").write_text(
        json.dumps(
            {
                "width": 100,
                "height": 50,
                "regions": [
                    {"name": "sign_ocr_1", "points": [[1, 1], [10, 1], [10, 10], [1, 10]], "bbox": [1, 1, 9, 9]},
                ],
            }
        ),
        "utf-8",
    )
    (scenario / "4_1.png").write_bytes(b"\x89PNG")
    book = ScreenBook.load(tmp_path)
    assert book.spec("入口+初始/4_1") is not None


def test_unnumbered_ocr_names_are_texts(tmp_path: Path) -> None:
    _step(
        tmp_path,
        "入口+初始",
        "4_1",
        [
            {"name": "sign_ocr1", "points": [[1, 1], [10, 1], [10, 10], [1, 10]], "bbox": [1, 1, 9, 9]},
            {"name": "sign_ocr6", "points": [[20, 1], [30, 1], [30, 10], [20, 10]], "bbox": [20, 1, 10, 9]},
            {"name": "sinner_sign_3", "points": [[40, 1], [50, 1], [50, 10], [40, 10]], "bbox": [40, 1, 10, 9]},
        ],
    )
    spec = ScreenBook.load(tmp_path).spec_like("入口+初始/4_1")
    assert [text.name for text in spec.texts] == ["sign_ocr1", "sign_ocr6"]
    assert [sign.name for sign in spec.signs] == ["sinner_sign_3"]
