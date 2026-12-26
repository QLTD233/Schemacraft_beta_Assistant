"""Exact-state checks for text-like UI values (``6/6``, ``0/4``, ...).

Template NCC on the raw gray patch is too forgiving (bold digits look alike), so
the patch and the template are both reduced to a tight binary glyph and compared
with an intersection-over-union score.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, cast

import cv2
import numpy as np

STATE_THRESHOLD = 0.90
GLYPH_SIZE = (64, 48)


def _channel_max(image: np.ndarray[Any, Any]) -> np.ndarray[Any, Any]:
    array = np.asarray(image)
    if array.ndim == 2:
        return array
    return cast("np.ndarray[Any, Any]", array.max(axis=2))


def glyph(image: Any) -> np.ndarray[Any, Any] | None:
    """Binarise, crop to the glyph and normalise to ``GLYPH_SIZE``."""

    gray = _channel_max(np.asarray(image))
    _, bw = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    ys, xs = np.where(bw > 0)
    if len(xs) == 0 or (ys.max() - ys.min()) < 6:
        return None
    crop = bw[ys.min() : ys.max() + 1, xs.min() : xs.max() + 1]
    return cv2.resize(crop, GLYPH_SIZE, interpolation=cv2.INTER_AREA).astype(np.float32) / 255.0


def _half_mad(left: np.ndarray[Any, Any], right: np.ndarray[Any, Any]) -> float:
    total = float(left.sum()) + 1e-6
    return float(np.abs(left - right).sum() / total)


def state_score(template: np.ndarray[Any, Any] | None, patch: Any) -> float:
    """Similarity of a state glyph and a live patch (0..1, higher = same value).

    The glyph is split into its left/right halves (``6/6`` vs ``0/6`` differs
    only on the left, ``6/4`` vs ``6/6`` only on the right) and the *worst* half
    decides, so one matching half cannot hide the other.
    """

    if template is None:
        return 0.0
    live = glyph(patch)
    if live is None:
        return 0.0
    width = template.shape[1]
    cut = int(width * 0.40)
    left = _half_mad(template[:, :cut], live[:, :cut])
    right = _half_mad(template[:, int(width * 0.60) :], live[:, int(width * 0.60) :])
    worst = max(left, right)
    return float(max(0.0, 1.0 - worst))


def load_state_template(path: str | Path) -> np.ndarray[Any, Any] | None:
    path = Path(path)
    if not path.is_file():
        return None
    image: np.ndarray[Any, Any] | None = cv2.imread(str(path), cv2.IMREAD_GRAYSCALE)
    if image is None:
        return None
    return glyph(image)


__all__ = ["GLYPH_SIZE", "STATE_THRESHOLD", "glyph", "load_state_template", "state_score"]
