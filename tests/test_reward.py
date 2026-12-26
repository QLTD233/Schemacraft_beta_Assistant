"""Reward screen parsing (geometry + OCR line bookkeeping)."""

from __future__ import annotations

import numpy as np
import pytest

from schemacraft_assistant.perception.reward import (
    CARD_RECTS,
    card_present,
    read_reward_screen,
    scaled_rects,
)


def _ocr_stub(lines: list[tuple[str, int, int, int, int]]):
    def run(_image):
        return lines

    return run


def _screen_image(width: int = 2560, height: int = 1440) -> np.ndarray:
    """Dark frame with noisy (present) card areas."""
    image = np.full((height, width, 3), 12, dtype=np.uint8)
    rng = np.random.default_rng(3)
    for rect in scaled_rects(width, height):
        x0, y0, x1, y1 = rect
        image[y0:y1, x0:x1] = rng.integers(40, 200, size=(y1 - y0, x1 - x0, 3), dtype=np.uint8)
    return image


def test_scaled_rects_halve_on_720p() -> None:
    full = scaled_rects(2560, 1440)
    half = scaled_rects(1280, 720)
    assert full == CARD_RECTS
    for exact, scaled in zip(full, half, strict=True):
        assert scaled[0] == pytest.approx(exact[0] / 2, abs=1)
        assert scaled[1] == pytest.approx(exact[1] / 2, abs=1)
        assert scaled[2] == pytest.approx(exact[2] / 2, abs=1)
        assert scaled[3] == pytest.approx(exact[3] / 2, abs=1)


def test_card_present_rejects_flat_slot() -> None:
    gray = np.full((1440, 2560), 10, dtype=np.uint8)
    rect = scaled_rects(2560, 1440)[0]
    assert card_present(gray, rect) is False


def test_read_reward_screen_reads_names_and_shards() -> None:
    image = _screen_image()
    rects = scaled_rects(2560, 1440)
    lines: list[tuple[str, int, int, int, int]] = []
    names = ["裴廓德号大副", "N公司中锤", "裴廓德号鱼叉手", "LCCB 系长", "环指 点彩派 学徒"]
    for index, name in enumerate(names):
        x0, y0, x1, _y1 = rects[index]
        center_x = (x0 + x1) // 2
        lines.append((f"残 片 + {index % 3 + 1}", x0 + 20, y0 + 20, x0 + 120, y0 + 45))
        lines.append((name, center_x - 60, y0 + 465, center_x + 60, y0 + 495))
    screen = read_reward_screen(image, ocr=_ocr_stub(lines))
    assert len(screen.cards) == 7
    assert [card.name for card in screen.cards[:5]] == [
        "裴廓德号大副",
        "N公司中锤",
        "裴廓德号鱼叉手",
        "LCCB系长",
        "环指点彩派学徒",
    ]
    assert [card.shard for card in screen.cards[:5]] == [1, 2, 3, 1, 2]
    assert screen.cards[0].kind == "identity"
    assert screen.cards[5].kind == "ego"


def test_status_note_below_the_card_is_kept() -> None:
    image = _screen_image()
    rects = scaled_rects(2560, 1440)
    x0, _y0, _x1, y1 = rects[3]
    lines = [("已 达 编 队 上 限", x0 + 10, y1 + 90, x0 + 150, y1 + 115)]
    screen = read_reward_screen(image, ocr=_ocr_stub(lines))
    assert screen.cards[3].status == "已达编队上限"
