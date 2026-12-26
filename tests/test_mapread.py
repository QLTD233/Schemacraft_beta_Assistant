"""读数模块的最小用例（用实机帧裁出的片段）。"""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np

from schemacraft_assistant.flow.mapread import MapReading, glyph, read_extra, read_map_state


def _frame() -> np.ndarray:
    path = Path(".agent_work/t60_live.png")
    return cv2.imdecode(np.fromfile(str(path), np.uint8), cv2.IMREAD_COLOR)


def test_glyph_normalizes_to_fixed_size() -> None:
    crop = np.zeros((30, 20, 3), np.uint8)
    cv2.rectangle(crop, (4, 4), (16, 26), (255, 255, 255), -1)
    shape = glyph(crop)
    assert shape is not None and shape.shape == (48, 32)


def test_live_frame_reads_dice_and_throws() -> None:
    if not Path(".agent_work/t60_live.png").exists():
        return
    reading = read_map_state(_frame())
    assert reading.dice == "3"
    assert reading.throws == 2
    assert reading.extra is None
    assert isinstance(reading, MapReading)


def test_extra_absent_returns_none() -> None:
    if not Path(".agent_work/t60_live.png").exists():
        return
    value, score = read_extra(_frame())
    assert value is None or score < 0.72
