"""寻路界面的三个读数：骰子、剩余投掷次数、额外投掷次数。

数字模板在 ``flow/assets/map``：最小缩放下逐位截取，二值化后缩放到 32×48，
用 IoU 比对（版面固定，字形一致）。
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import cv2
import numpy as np

ASSETS = Path(__file__).with_name("assets") / "map"

DICE_BOX = (2113, 1040, 48, 82)
THROWS_BOX = (2353, 1037, 38, 82)
EXTRA_BOX = (2378, 1128, 57, 44)

GLYPH_SIZE = (32, 48)
THRESHOLD = 0.72
DICE_VALUES = ("?", "1", "2", "3")
THROWS_VALUES = (0, 1, 2, 3, 4, 5)


@dataclass(frozen=True)
class MapReading:
    dice: str | None
    throws: int | None
    extra: int | None
    dice_score: float = 0.0
    throws_score: float = 0.0
    extra_score: float = 0.0

    def describe(self) -> str:
        return (
            f"骰子 {self.dice or '?'} · 剩余投掷 {self.throws if self.throws is not None else '?'}"
            f" · 额外投掷 {self.extra if self.extra is not None else '未检出'}"
        )


def _load(name: str) -> Any:
    path = ASSETS / f"{name}.png"
    image = cv2.imdecode(np.fromfile(str(path), np.uint8), cv2.IMREAD_GRAYSCALE)
    if image is None:
        raise FileNotFoundError(path)
    _, binary = cv2.threshold(image, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    return cv2.resize(binary, GLYPH_SIZE, interpolation=cv2.INTER_NEAREST)


_TEMPLATES: dict[str, Any] = {}


def template(name: str) -> Any:
    if name not in _TEMPLATES:
        _TEMPLATES[name] = _load(name)
    return _TEMPLATES[name]


def glyph(crop: Any) -> Any | None:
    """裁掉数字周围的背景，缩放到统一尺寸。"""
    if crop is None or crop.size == 0:
        return None
    gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY) if crop.ndim == 3 else crop
    _, binary = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    ys, xs = np.where(binary > 0)
    if len(xs) < 20:
        return None
    sub = binary[ys.min() : ys.max() + 1, xs.min() : xs.max() + 1]
    return cv2.resize(sub, GLYPH_SIZE, interpolation=cv2.INTER_NEAREST)


def _iou(a: Any, b: Any) -> float:
    union = int(np.logical_or(a > 0, b > 0).sum())
    if not union:
        return 0.0
    return float(np.logical_and(a > 0, b > 0).sum()) / union


def _best(shape: Any, names: list[str]) -> tuple[str | None, float]:
    best_name: str | None = None
    best_score = 0.0
    for name in names:
        if not (ASSETS / f"{name}.png").exists():
            continue
        score = _iou(shape, template(name))
        if score > best_score:
            best_name, best_score = name, score
    return best_name, best_score


def _region(bgr: Any, box: tuple[int, int, int, int]) -> Any:
    x, y, w, h = box
    return bgr[y : y + h, x : x + w]


def read_dice(bgr: Any) -> tuple[str | None, float]:
    shape = glyph(_region(bgr, DICE_BOX))
    if shape is None:
        return None, 0.0
    name, score = _best(shape, [f"dice_{v.replace('?', 'q')}" for v in DICE_VALUES])
    if name is None or score < THRESHOLD:
        return None, score
    return name.removeprefix("dice_").replace("q", "?"), score


def read_throws(bgr: Any) -> tuple[int | None, float]:
    shape = glyph(_region(bgr, THROWS_BOX))
    if shape is None:
        return None, 0.0
    name, score = _best(shape, [f"throws_{v}" for v in THROWS_VALUES])
    if name is None or score < THRESHOLD:
        return None, score
    return int(name.removeprefix("throws_")), score


def read_extra(bgr: Any) -> tuple[int | None, float]:
    """Require a blue plus and a separate numeral; never infer spent rolls from plane."""
    from .pack import _band, _match_digit

    crop = _band(bgr, 0, EXTRA_BOX)
    if crop is None:
        return None, 0.0
    blue, _, red = cv2.split(crop.astype(np.int16))
    mask = ((blue - red > 60) & (blue > 148)).astype(np.uint8)
    n, labels, stats, _ = cv2.connectedComponentsWithStats(mask)
    parts = sorted((tuple(map(int, stats[k][:4])), k) for k in range(1, n) if stats[k, 3] >= 15)
    if len(parts) != 2:
        return None, 0.0
    ((x, y, w, h), k), ((dx, dy, dw, dh), dk) = parts
    plus = labels[y:y+h, x:x+w] == k
    if not (14 <= w <= 25 and h <= 25 and dh >= 24 and dx >= x + w - 1):
        return None, 0.0
    if plus[h//2, :].mean() < 0.6 or plus[:, w//2].mean() < 0.6:
        return None, 0.0
    part = labels[dy:dy+dh, dx:dx+dw] == dk
    digit, score = _match_digit(cv2.resize(part.astype(np.uint8), GLYPH_SIZE, interpolation=cv2.INTER_NEAREST) > 0)
    return (digit if score >= THRESHOLD and digit else None), score


def visible_panel(bgr: Any) -> bool:
    """剩余投掷次数的蓝底。事件页有时仍会读出背景中的数字。"""
    h, w = bgr.shape[:2]
    region = bgr[round(1040*h/1440):round(1110*h/1440), round(2220*w/2560):round(2340*w/2560)]
    if not region.size:
        return False
    blue, _, red = cv2.split(region.astype(np.int16))
    return bool(np.mean((blue > 145) & (blue - red > 50)) > 0.60)


def read_map_state(bgr: Any) -> MapReading:
    from ..capture.frame import Frame
    from ..perception.hud import read_hud

    h, w = bgr.shape[:2]
    hud = read_hud(Frame(width=w, height=h, pixels=cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB).tobytes()))
    dice, dice_score = hud.roll_glyph, hud.roll_score
    if dice == "q":
        dice = "?"
    throws, throws_score = hud.throws, hud.throws_score
    if (w, h) == (2560, 1440):
        if dice is None:
            dice, dice_score = read_dice(bgr)
        if throws is None:
            throws, throws_score = read_throws(bgr)
    return MapReading(dice, throws, hud.extra, dice_score, throws_score, hud.extra_score)
