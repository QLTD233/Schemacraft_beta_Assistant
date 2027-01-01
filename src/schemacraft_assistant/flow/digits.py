"""Read the big numeric labels of the identity screen.

The two labels ("剩余经费 X/6" and "构筑开始 N/4") use a stylised font that
Windows OCR cannot read, so they are matched against small glyph templates
shipped under ``flow/assets/digits``.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import cv2
import numpy as np

DIGIT_DIR = Path(__file__).with_name("assets") / "digits"
GLYPH_W = 32
GLYPH_H = 48
BRIGHT_THRESHOLD = 120
MIN_AREA = 40
MIN_HEIGHT = 14
DEFAULT_SCORE = 0.86
DEFAULT_MARGIN = 0.05


@dataclass(frozen=True, slots=True)
class NumberRead:
    """One ``X/Y`` label; ``None`` means "glyph not in the template set"."""

    first: int | None
    second: int | None
    first_score: float = 0.0
    second_score: float = 0.0

    @property
    def ok(self) -> bool:
        return self.first is not None and self.second is not None

    def describe(self) -> str:
        first = "?" if self.first is None else str(self.first)
        second = "?" if self.second is None else str(self.second)
        return f"{first}/{second}"


def _binary_glyph(rgb: np.ndarray[Any, Any]) -> np.ndarray[Any, Any] | None:
    """Largest bright digit inside one half of a label; binarised 32x48."""

    bright = rgb.max(axis=2).astype(np.uint8)
    mask = (bright > BRIGHT_THRESHOLD).astype(np.uint8)
    count, _labels, stats, _centroids = cv2.connectedComponentsWithStats(mask, 8)  # type: ignore[call-overload]
    _height, width = mask.shape
    best: tuple[int, int, int, int, int] | None = None
    for index in range(1, count):
        x, y, w, h, area = (int(v) for v in stats[index])
        if area < MIN_AREA or h < MIN_HEIGHT or w >= width:
            continue
        if best is None or area > best[0]:
            best = (area, x, y, w, h)
    if best is None:
        return None
    _area, x, y, w, h = best
    if w > width * 0.55:  # digit merged with the slash: keep the digit columns
        columns = mask[y : y + h, x : x + w].sum(axis=0)
        threshold = max(3, int(columns.max() * 0.5))
        runs: list[tuple[int, int]] = []
        start = -1
        for offset, value in enumerate(columns):
            if value >= threshold and start < 0:
                start = offset
            elif value < threshold and start >= 0:
                runs.append((start, offset))
                start = -1
        if start >= 0:
            runs.append((start, len(columns)))
        wide = [run for run in runs if run[1] - run[0] >= max(6, int(columns.max() * 0.3))]
        if wide:
            left, right = wide[0]
            rows = mask[y : y + h, x + left : x + right].any(axis=1)
            if int(rows.sum()) >= MIN_HEIGHT:
                top = int(rows.argmax())
                bottom = int(len(rows) - 1 - rows[::-1].argmax())
                x, y, w, h = x + left, y + top, right - left, bottom - top + 1
    grey = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)[y : y + h, x : x + w]
    glyph = cv2.resize(grey, (GLYPH_W, GLYPH_H), interpolation=cv2.INTER_AREA)
    _ok, binary = cv2.threshold(glyph, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    return binary


def _iou(left: np.ndarray[Any, Any], right: np.ndarray[Any, Any]) -> float:
    a = left > 127
    b = right > 127
    union = int((a | b).sum())
    if union == 0:
        return 0.0
    return float((a & b).sum()) / union


class DigitTemplates:
    """Digit templates for the "剩余经费 / 构筑开始" font."""

    def __init__(self, directory: Path | None = None) -> None:
        self.directory = directory or DIGIT_DIR
        self.templates: dict[int, np.ndarray[Any, Any]] = {}
        if not self.directory.is_dir():
            return
        for path in sorted(self.directory.glob("*.png")):
            if not path.stem.isdigit():
                continue
            image = cv2.imdecode(np.frombuffer(path.read_bytes(), np.uint8), cv2.IMREAD_GRAYSCALE)
            if image is None:
                continue
            _ok, binary = cv2.threshold(image, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
            self.templates[int(path.stem)] = cv2.resize(binary, (GLYPH_W, GLYPH_H))

    def read(self, glyph: np.ndarray[Any, Any]) -> tuple[int | None, float]:
        """Best digit and its IoU; ``None`` when ambiguous or below the score."""

        best_digit: int | None = None
        best_score = 0.0
        runner_up = 0.0
        for digit, template in self.templates.items():
            score = _iou(glyph, template)
            if score > best_score:
                best_digit = digit
                runner_up = best_score
                best_score = score
            elif score > runner_up:
                runner_up = score
        if best_digit is None or best_score < DEFAULT_SCORE:
            return None, best_score
        if best_score - runner_up < DEFAULT_MARGIN:
            return None, best_score
        return best_digit, best_score


def read_number(rgb: np.ndarray[Any, Any], templates: DigitTemplates | None = None) -> NumberRead:
    """Read ``X/Y`` from a label region (RGB crop)."""

    engine = templates or DigitTemplates()
    if rgb.ndim != 3 or rgb.shape[2] != 3:
        raise ValueError("read_number expects an (h, w, 3) RGB array")
    width = rgb.shape[1]
    first_glyph = _binary_glyph(rgb[:, : int(width * 0.55)])
    second_glyph = _binary_glyph(rgb[:, int(width * 0.45) :])
    first, first_score = engine.read(first_glyph) if first_glyph is not None else (None, 0.0)
    second, second_score = engine.read(second_glyph) if second_glyph is not None else (None, 0.0)
    return NumberRead(first, second, first_score, second_score)


__all__ = ["DigitTemplates", "NumberRead", "read_number"]


SLASH_PATH = DIGIT_DIR / "slash.png"


def _load_slash() -> np.ndarray[Any, Any] | None:
    if not SLASH_PATH.is_file():
        return None
    image = cv2.imdecode(np.frombuffer(SLASH_PATH.read_bytes(), np.uint8), cv2.IMREAD_GRAYSCALE)
    if image is None:
        return None
    _ok, binary = cv2.threshold(image, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    return binary


@dataclass(frozen=True, slots=True)
class PairHit:
    first: int
    second: int
    x: int
    score: float


def _glyph_from_mask(mask: np.ndarray[Any, Any], x: int, y: int, w: int, h: int) -> np.ndarray[Any, Any]:
    crop = mask[y : y + h, x : x + w]
    return cv2.resize(crop, (GLYPH_W, GLYPH_H), interpolation=cv2.INTER_AREA)


def _read_blob(
    engine: DigitTemplates,
    binary: np.ndarray[Any, Any],
    box: tuple[int, int, int, int],
) -> tuple[int | None, float]:
    x, y, w, h = box
    crop = binary[y : y + h, x : x + w]
    rows = np.where(crop.any(axis=1))[0]
    cols = np.where(crop.any(axis=0))[0]
    if len(rows) < MIN_HEIGHT or len(cols) < 6:
        return None, 0.0
    crop = crop[rows[0] : rows[-1] + 1, cols[0] : cols[-1] + 1]
    glyph = cv2.resize(crop, (GLYPH_W, GLYPH_H), interpolation=cv2.INTER_AREA)
    return engine.read(glyph)


def _split_merged(
    engine: DigitTemplates,
    binary: np.ndarray[Any, Any],
    box: tuple[int, int, int, int],
) -> tuple[int, int, float] | None:
    """Try every (slash_start, slash_end) pair and keep the best two digits."""

    x, y, w, h = box
    best: tuple[int, int, float] | None = None
    for slash_start in range(6, max(8, int(w * 0.55))):
        for slash_end in range(slash_start + 8, min(w - 4, slash_start + 30)):
            left = (x, y, slash_start, h)
            right = (x + slash_end, y, w - slash_end, h)
            if left[2] < 8 or right[2] < 8:
                continue
            first, fs = _read_blob(engine, binary, left)
            second, ss = _read_blob(engine, binary, right)
            if first is None or second is None:
                continue
            score = min(fs, ss)
            if best is None or score > best[2]:
                best = (first, second, score)
    return best


def find_pairs(
    rgb: np.ndarray[Any, Any],
    templates: DigitTemplates | None = None,
    *,
    band: tuple[int, int] = (1240, 1400),
    threshold: float = 0.82,
) -> list[PairHit]:
    """Find every "X/Y" in a horizontal band, without fixed ROIs.

    The bottom bar shifts as the team fills, so labels are located by grouping
    neighbouring blobs into a small region and splitting it at the point that
    maximises both digit scores (the slash is simply skipped by that split).
    """

    engine = templates or DigitTemplates()
    if rgb.ndim != 3 or rgb.shape[2] != 3:
        raise ValueError("find_pairs expects an (h, w, 3) RGB array")
    if not engine.templates:
        return []
    y0, y1 = max(0, band[0]), min(rgb.shape[0], band[1])
    if y0 >= y1 or not rgb.shape[1]:
        return []
    band_img = rgb[y0:y1]
    bright = band_img.max(axis=2).astype(np.uint8)
    _ok, binary = cv2.threshold(bright, 140, 255, cv2.THRESH_BINARY)
    count, _labels, stats, _centroids = cv2.connectedComponentsWithStats(binary, 8)  # type: ignore[call-overload]
    blobs = [
        (int(stats[i][0]), int(stats[i][1]), int(stats[i][2]), int(stats[i][3]))
        for i in range(1, count)
        if int(stats[i][4]) >= 150 and 30 <= int(stats[i][3]) <= 90 and 10 <= int(stats[i][2]) <= 100
    ]
    blobs.sort()
    hits: list[PairHit] = []
    used: set[tuple[int, int]] = set()
    for index, box in enumerate(blobs):
        if box[:2] in used:
            continue
        if 48 <= box[2] <= 90:  # merged "X/Y" as one blob
            split = _split_merged(engine, binary, box)
            if split is not None and split[2] >= threshold:
                hits.append(PairHit(split[0], split[1], box[0] + box[2] // 2, split[2]))
                used.add(box[:2])
            continue
        for other in blobs[index + 1 : index + 3]:
            gap = other[0] - (box[0] + box[2])
            if gap > 40 or gap < -45:
                continue
            if abs(other[1] - box[1]) > 16:
                continue
            x0 = box[0]
            x1 = other[0] + other[2]
            if x1 - x0 > 110:
                continue
            union = (x0, min(box[1], other[1]), x1 - x0, max(box[3], other[3]))
            split = _split_merged(engine, binary, union)
            if split is None or split[2] < threshold:
                continue
            hits.append(PairHit(split[0], split[1], x0 + (x1 - x0) // 2, split[2]))
            used.add(box[:2])
            used.add(other[:2])
            break
    hits.sort(key=lambda item: item.x)
    unique: list[PairHit] = []
    for hit in hits:
        if unique and abs(hit.x - unique[-1].x) <= 24:
            if hit.score > unique[-1].score:
                unique[-1] = hit
            continue
        unique.append(hit)
    return unique


__all__ += ["PairHit", "find_pairs"]
