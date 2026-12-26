"""图式通关奖励页（首领战后）的离线测试。"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import cv2
import numpy as np
import pytest

from schemacraft_assistant.flow import clearance


def _img(path: Path) -> np.ndarray[Any, Any]:
    if not path.exists():
        pytest.skip(f"缺少截图 {path}")
    return cv2.imdecode(np.fromfile(str(path), np.uint8), cv2.IMREAD_COLOR)


def test_plane_choice_mapping() -> None:
    assert clearance.choice_card_for_plane(1) == 2
    assert clearance.choice_card_for_plane(2) == 1
    assert clearance.choice_card_for_plane(3) == 1
    assert clearance.choice_card_for_plane(4) == 2
    assert clearance.choice_card_for_plane(5) is None


def test_card_and_confirm_centers() -> None:
    for card in (1, 2):
        x, y, w, h = clearance.CARD_BOXES[card]
        cx, cy = clearance.card_center(card)
        assert x < cx < x + w
        assert y < cy < y + h
    x, y, w, h = clearance.CONFIRM_BOX
    cx, cy = clearance.confirm_center()
    assert x < cx < x + w
    assert y < cy < y + h
    # 缩放
    assert clearance.card_center(1, 0.5) == (186, 379)


@pytest.mark.parametrize("name", ["基础/1.png", "基础/第4层.png"])
def test_read_clearance_screens(name: str) -> None:
    base = Path(".agent_work/tools/shots/流程/首领流程/图式通关奖励")
    bgr = _img(base / name)
    screen = clearance.read_clearance_screen(bgr)
    assert screen.page_ok
    assert "图式通关奖励" in screen.title
    assert "确认" in screen.confirm_text
    assert screen.confirm_blue is False


def test_confirm_blue_detection() -> None:
    img = np.zeros((1440, 2560, 3), np.uint8)
    x, y, w, h = clearance.CONFIRM_BOX
    # BGR 中蓝色按钮：B 高、R/G 低
    img[y:y + h, x:x + w] = (230, 90, 60)
    blue, depth, frac = clearance.read_confirm_blue(img, 1.0)
    assert blue is True
    assert depth > 30
    assert frac > 0.2
    blue2, _, _ = clearance.read_confirm_blue(np.zeros((1440, 2560, 3), np.uint8), 1.0)
    assert blue2 is False
