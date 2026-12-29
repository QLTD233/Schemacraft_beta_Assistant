"""OCR helpers for flow steps: read a small text strip from a screen."""

from __future__ import annotations

from typing import Any

import numpy as np

from ..tools.windows_ocr import OcrUnavailable, available, read_lines
from . import japanese
from .labels import label_key

SCALES = (1.0, 1.5, 2.0, 2.5, 3.0)


def _overlap(text: str, expected: str) -> int:
    compact = label_key(text)
    expected = label_key(expected)
    return sum(1 for ch in expected if ch in compact)


def read_region(rgb: np.ndarray[Any, Any], *, min_chars: int = 1, expected: str = "") -> str:
    """Read one RGB crop (``(h, w, 3)``) with the Windows OCR engine.

    Windows OCR is scale sensitive: the same strip may read at 2x but not 3x.
    Several upscales are tried and the candidate that best matches ``expected``
    (or, without ``expected``, the longest one) wins.
    """

    if rgb.ndim != 3 or rgb.shape[2] != 3:
        raise ValueError("read_region expects an (h, w, 3) RGB array")
    if japanese.enabled():
        result = japanese.read(rgb[:, :, ::-1], expected)
        return result if len(result) >= min_chars else ""
    if not available():
        raise OcrUnavailable("Windows OCR is not available (install the winrt packages)")
    import cv2

    best = ""
    best_score = -1
    for scale in SCALES:
        crop = (
            rgb
            if scale == 1.0
            else cv2.resize(rgb, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
        )
        lines = read_lines(crop)
        parts = [text.strip() for text, _x, _y, _w, _h in lines if text.strip()]
        text = " ".join(parts)
        if len(text) < min_chars:
            continue
        score = _overlap(text, expected) if expected else len(text)
        if score > best_score:
            best, best_score = text, score
    return best


__all__ = ["OcrUnavailable", "available", "read_lines", "read_region"]
