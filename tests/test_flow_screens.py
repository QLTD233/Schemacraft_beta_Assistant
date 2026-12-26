from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

cv2 = pytest.importorskip("cv2")

from schemacraft_assistant.capture.frame import image_from_file  # noqa: E402
from schemacraft_assistant.flow.screens import ScreenBook, load_book  # noqa: E402
from schemacraft_assistant.tools.roi import Region, RoiSet  # noqa: E402
from schemacraft_assistant.tools.roi_tree import rect_points  # noqa: E402


def _screen(root: Path, scenario: str, step: str, color: tuple[int, int, int], offset: int) -> Path:
    folder = root / scenario / step
    folder.mkdir(parents=True, exist_ok=True)
    img = np.full((720, 1280, 3), 30, np.uint8)
    cv2.circle(img, (200 + offset, 120), 40, color, -1)
    # 全屏相关匹配会忽略位置和亮度，第二页标记还需有不同形状。
    if step == "2":
        cv2.circle(img, (200 + offset, 120), 22, (30, 30, 30), -1)
    cv2.rectangle(img, (600 + offset, 400), (860 + offset, 470), color, -1)
    png = folder / f"{step}.png"
    cv2.imencode(".png", img)[1].tofile(str(png))
    roiset = RoiSet(
        image=str(png),
        width=1280,
        height=720,
        regions=[
            Region(name="sign_1", points=tuple(rect_points((160 + offset, 80, 80, 80)))),
            Region(name="sign_ocr_1", points=tuple(rect_points((600 + offset, 400, 260, 70)))),
        ],
    )
    roiset.save(folder / f"{step}.png.roi.json")
    return png


def test_book_loads_steps_and_matches(tmp_path: Path) -> None:
    root = tmp_path / "flow"
    first = _screen(root, "entry", "1", (200, 60, 60), 0)
    second = _screen(root, "entry", "2", (60, 200, 60), 500)

    book = load_book(root)
    assert book.keys() == ["entry/1", "entry/2"]

    match = book.match(image_from_file(first), threshold=0.6)
    assert match is not None
    assert match.spec.key == "entry/1"
    assert match.score > 0.9

    match2 = book.match(image_from_file(second), threshold=0.6)
    assert match2 is not None
    assert match2.spec.key == "entry/2"


def test_book_rejects_unknown_screen(tmp_path: Path) -> None:
    root = tmp_path / "flow"
    _screen(root, "entry", "1", (200, 60, 60), 0)
    book = ScreenBook.load(root)
    book.prepare()
    blank = np.full((720, 1280, 3), 15, np.uint8)
    png = tmp_path / "blank.png"
    cv2.imencode(".png", blank)[1].tofile(str(png))
    assert book.match(image_from_file(png), threshold=0.6) is None


def test_missing_directory_raises(tmp_path: Path) -> None:
    from schemacraft_assistant.flow.screens import FlowError

    with pytest.raises(FlowError):
        ScreenBook.load(tmp_path / "nope")
