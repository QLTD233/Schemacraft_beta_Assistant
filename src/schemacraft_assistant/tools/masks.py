"""Background masks for template extraction (LCWA ``roi_tool`` style).

After you frame a region you often want the *icon* without the noisy map behind
it.  The workflow borrowed from LCWA is:

1. click a few pixels on the border/background of the region;
2. flood fill outward from those seeds within a colour tolerance;
3. everything the fill reached becomes transparent, the rest is the template.

OpenCV is used when available (fast and exact); otherwise a small pure-Python
BFS produces the same result, so the tool still works on a bare installation.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Iterable, Sequence
from typing import Any

#: Default colour tolerance, same value LCWA's roi_tool uses.
DEFAULT_TOLERANCE = 18

#: Neighbourhood used by the flood fill (4 = up/down/left/right).
_CONNECTIVITY = 4

Point = tuple[int, int]


def _cv2() -> Any | None:
    try:
        import cv2
    except ImportError:  # pragma: no cover - depends on install
        return None
    return cv2


def _numpy() -> Any | None:
    try:
        import numpy
    except ImportError:  # pragma: no cover - depends on install
        return None
    return numpy


def default_border_seeds(width: int, height: int) -> list[Point]:
    """Four corners plus edge midpoints, nudged inside the region."""
    if width <= 0 or height <= 0:
        return []
    x0, x1 = min(2, width - 1), max(0, width - 3)
    y0, y1 = min(2, height - 1), max(0, height - 3)
    return [
        (x0, y0),
        (x1, y0),
        (x0, y1),
        (x1, y1),
        (width // 2, y0),
        (width // 2, y1),
        (x0, height // 2),
        (x1, height // 2),
    ]


def _clamp_seeds(seeds: Iterable[Point], width: int, height: int) -> list[Point]:
    out: list[Point] = []
    for x, y in seeds:
        ix, iy = int(x), int(y)
        if 0 <= ix < width and 0 <= iy < height:
            out.append((ix, iy))
    return out


def _build_mask_cv2(
    pixels: bytes, width: int, height: int, seeds: Sequence[Point], tolerance: int
) -> bytes:
    cv2 = _cv2()
    numpy = _numpy()
    assert cv2 is not None and numpy is not None
    image = numpy.frombuffer(pixels, numpy.uint8).reshape(height, width, 3).copy()
    mask = numpy.zeros((height + 2, width + 2), numpy.uint8)
    flags = (
        _CONNECTIVITY
        | cv2.FLOODFILL_FIXED_RANGE
        | cv2.FLOODFILL_MASK_ONLY
        | (255 << 8)
    )
    diff = (tolerance, tolerance, tolerance)
    for x, y in seeds:
        cv2.floodFill(image, mask, (x, y), 0, diff, diff, flags)
    background = mask[1:-1, 1:-1] != 0
    alpha = numpy.where(background, 0, 255).astype(numpy.uint8)
    return bytes(alpha.tobytes())


def _build_mask_py(
    pixels: bytes, width: int, height: int, seeds: Sequence[Point], tolerance: int
) -> bytes:
    # Per-channel max difference, matching OpenCV's FIXED_RANGE comparison.
    alpha = bytearray(b"\xff" * (width * height))
    visited = bytearray(width * height)
    offsets = ((1, 0), (-1, 0), (0, 1), (0, -1))

    def pixel(x: int, y: int) -> tuple[int, int, int]:
        base = (y * width + x) * 3
        return pixels[base], pixels[base + 1], pixels[base + 2]

    queue: deque[Point] = deque()
    for sx, sy in seeds:
        seed_color = pixel(sx, sy)
        queue.clear()
        queue.append((sx, sy))
        while queue:
            x, y = queue.popleft()
            index = y * width + x
            if visited[index]:
                continue
            visited[index] = 1
            r, g, b = pixel(x, y)
            if (
                abs(r - seed_color[0]) > tolerance
                or abs(g - seed_color[1]) > tolerance
                or abs(b - seed_color[2]) > tolerance
            ):
                continue
            alpha[index] = 0
            for dx, dy in offsets:
                nx, ny = x + dx, y + dy
                if 0 <= nx < width and 0 <= ny < height and not visited[ny * width + nx]:
                    queue.append((nx, ny))
    return bytes(alpha)


def build_mask(
    pixels: bytes,
    width: int,
    height: int,
    seeds: Iterable[Point],
    tolerance: int = DEFAULT_TOLERANCE,
) -> bytes:
    """Return one alpha byte per pixel: ``255`` keep, ``0`` make transparent.

    *pixels* is packed RGB (``width * height * 3`` bytes), the same layout as
    :class:`~schemacraft_assistant.capture.frame.Frame`.  *seeds* are pixels in
    the same coordinate space as the image; seeds outside are ignored.
    """
    if len(pixels) != width * height * 3:
        raise ValueError(
            f"pixel buffer holds {len(pixels)} bytes, expected {width * height * 3}"
        )
    if width <= 0 or height <= 0:
        return b""
    clamped = _clamp_seeds(seeds, width, height)
    if not clamped:
        return b"\xff" * (width * height)
    tolerance = max(0, int(tolerance))
    if _cv2() is not None and _numpy() is not None:
        return _build_mask_cv2(pixels, width, height, clamped, tolerance)
    return _build_mask_py(pixels, width, height, clamped, tolerance)
