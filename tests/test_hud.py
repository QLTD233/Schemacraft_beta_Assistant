"""Reading the dice / throws digits from the two fixed HUD ROIs."""

from __future__ import annotations

from pathlib import Path

import pytest

pytest.importorskip("cv2")

import cv2
import numpy as np

from schemacraft_assistant.capture.frame import Frame
from schemacraft_assistant.perception import hud
from schemacraft_assistant.perception.hud import DICE_ROI, THROWS_ROI, HudReader, read_hud

ASSETS = Path(hud.__file__).with_name("assets") / "hud"


def _digit(label: str) -> np.ndarray:
    raw = np.fromfile(str(ASSETS / f"{label}.png"), np.uint8)
    gray = cv2.imdecode(raw, cv2.IMREAD_GRAYSCALE)
    assert gray is not None
    return gray


def _frame(
    width: int = 2560,
    height: int = 1440,
    *,
    dice: str | None = None,
    throws: str | None = None,
) -> Frame:
    bgr = np.zeros((height, width, 3), np.uint8)
    bgr[:, :] = (200, 110, 100)  # a banner-like background: only blue is strong
    scale = height / 1440
    for box, label in ((DICE_ROI, dice), (THROWS_ROI, throws)):
        if label is None:
            continue
        glyph = _digit(label)
        target_h = max(8, round(glyph.shape[0] * scale))
        target_w = max(4, round(glyph.shape[1] * scale))
        resized = cv2.resize(glyph, (target_w, target_h), interpolation=cv2.INTER_AREA)
        left, top = round(box[0] * scale), round(box[1] * scale)
        cx = left + (round((box[2] - box[0]) * scale) - target_w) // 2
        cy = top + (round((box[3] - box[1]) * scale) - target_h) // 2
        bgr[cy : cy + target_h, cx : cx + target_w] = np.maximum(
            bgr[cy : cy + target_h, cx : cx + target_w], resized[:, :, None]
        )
    rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
    return Frame(width, height, rgb.tobytes())


def test_reads_dice_and_remaining_throws() -> None:
    hud = read_hud(_frame(dice="3", throws="4"))
    assert hud.roll == 3
    assert hud.throws == 4
    assert hud.roll_score > hud.MIN_CONFIDENCE if hasattr(hud, "MIN_CONFIDENCE") else hud.roll_score > 0.8
    assert hud.throws_score > 0.8


def test_question_mark_is_not_a_number() -> None:
    hud = read_hud(_frame(dice="q"))
    assert hud.roll is None
    assert hud.roll_glyph == "q"
    assert hud.rolled is False


def test_blank_hud_has_no_numbers() -> None:
    hud = read_hud(_frame())
    assert hud.roll is None
    assert hud.throws is None
    assert hud.describe() == "骰子 ? · 剩余投掷 ?"


def test_roi_is_scaled_for_other_window_sizes() -> None:
    hud = read_hud(_frame(1280, 720, dice="5", throws="2"))
    assert hud.roll == 5
    assert hud.throws == 2


def test_reader_can_use_a_custom_template_directory(tmp_path: Path) -> None:
    raw = np.fromfile(str(ASSETS / "3.png"), np.uint8)
    (tmp_path / "3.png").write_bytes(raw.tobytes())
    reader = HudReader(tmp_path)
    assert reader.labels == ("3",)
    hud = read_hud(_frame(dice="3"), reader=reader)
    assert hud.roll == 3


def test_duplicate_digit_templates_share_a_label(tmp_path: Path) -> None:
    raw = np.fromfile(str(ASSETS / "0.png"), np.uint8)
    for stem in ("0", "0_white"):
        (tmp_path / f"{stem}.png").write_bytes(raw.tobytes())
    reader = HudReader(tmp_path)
    assert reader.labels == ("0", "0")


def test_dice_centre_ignores_bright_map_fragment():
    rgb = np.zeros((1440, 2560, 3), dtype=np.uint8)
    rgb[1048:1096, 2121:2153] = _digit("2")[:, :, None]
    rgb[1050:1110, 2010:2040] = 255
    result = read_hud(Frame(2560, 1440, rgb.tobytes()))
    assert result.roll == 2
