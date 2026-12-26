from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

from schemacraft_assistant.flow.digits import DigitTemplates, read_number
from schemacraft_assistant.flow.sinners import SINNERS, matches, normalise, sign_region, sinner_name


def _roi(path: Path, *, width: int, height: int, regions: list[dict[str, object]]) -> None:
    path.write_text(json.dumps({"width": width, "height": height, "regions": regions}), "utf-8")


def test_sinner_table_order() -> None:
    assert len(SINNERS) == 12
    assert sinner_name(1) == "李箱"
    assert sinner_name(4) == "良秀"
    assert sinner_name(12) == "格里高尔"
    assert sign_region(7) == "sinner_sign_7"
    with pytest.raises(ValueError):
        sinner_name(13)


@pytest.mark.parametrize(
    ("text", "expected", "ok"),
    [
        ("良 秀", "良秀", True),
        ("李箱", "李箱", True),
        (" 希 斯 克 利 夫 ", "希斯克利夫", True),
        ("浮士德", "良秀", False),
        ("", "良秀", False),
    ],
)
def test_sinner_name_matching(text: str, expected: str, ok: bool) -> None:
    assert matches(text, expected) is ok


def test_normalise_drops_spaces() -> None:
    assert normalise(" 良 秀 · ") == "良秀"


def test_digit_templates_roundtrip(tmp_path: Path) -> None:
    pixel = np.full((48, 32), 255, np.uint8)
    pixel[8:40, 10:22] = 0  # a vertical bar, stands in for a digit
    import cv2

    cv2.imwrite(str(tmp_path / "7.png"), pixel)
    engine = DigitTemplates(tmp_path)
    value, score = engine.read(pixel)
    assert value == 7
    assert score > 0.95


def test_read_number_needs_three_channels() -> None:
    with pytest.raises(ValueError):
        read_number(np.zeros((10, 10), np.uint8))


def test_read_number_blank_is_unknown() -> None:
    blank = np.zeros((62, 85, 3), np.uint8)
    result = read_number(blank)
    assert result.first is None
    assert result.second is None
    assert result.describe() == "?/?"


def test_read_number_on_synthetic_label() -> None:
    digits = DigitTemplates()
    six = digits.templates[6]
    four = digits.templates[4]
    label = np.zeros((62, 120, 3), np.uint8)
    label[8 : 8 + 48, 6 : 6 + 32] = six[..., None]
    label[8 : 8 + 48, 70 : 70 + 32] = four[..., None]
    result = read_number(label)
    assert result.first == 6
    assert result.second == 4
