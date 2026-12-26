"""Hand-drawn masks and the auto/manual combination rule.

The template tool can derive a mask from *border seeds* (LCWA's flood-fill
trick) or let you paint one yourself.  Painted masks live in the same layout as
:func:`schemacraft_assistant.tools.masks.build_mask` output: one byte per pixel,
``255`` keeps the pixel, ``0`` makes it transparent.

The rule is deliberately simple and predictable: **a manual mask wins whenever
it exists**.  Painting is the most explicit instruction the user can give, so
an accidental brush stroke should never be silently merged with the flood fill.
Call :func:`compose` with both inputs to get the final alpha, or use
:func:`paint_circle` / :func:`invert` / :func:`crop` while editing.
"""

from __future__ import annotations

from collections.abc import Sequence

Point = tuple[int, int]
Box = tuple[int, int, int, int]

KEEP = 255
CLEAR = 0

#: C-speed byte translation table used by :func:`invert`.
_INVERT_TABLE = bytes(255 - value for value in range(256))


def _check_size(width: int, height: int) -> None:
    if width <= 0 or height <= 0:
        raise ValueError(f"mask size must be positive, got {width}x{height}")


def blank_mask(width: int, height: int) -> bytearray:
    """A fully transparent mask (every pixel erased)."""
    _check_size(width, height)
    return bytearray(width * height)


def filled_mask(width: int, height: int) -> bytearray:
    """A fully opaque mask (every pixel kept)."""
    _check_size(width, height)
    return bytearray(b"\xff" * (width * height))


def validate(mask: bytes | bytearray, width: int, height: int) -> None:
    if len(mask) != width * height:
        raise ValueError(f"mask holds {len(mask)} bytes, expected {width * height}")


def paint_circle(
    mask: bytearray,
    width: int,
    height: int,
    center: tuple[float, float],
    radius: float,
    *,
    value: int = KEEP,
) -> None:
    """Paint a filled circle into *mask* (image coordinates)."""
    validate(mask, width, height)
    cx, cy = center
    radius = max(0.0, float(radius))
    if radius == 0.0:
        if 0 <= cx < width and 0 <= cy < height:
            mask[int(cy) * width + int(cx)] = value
        return
    left = max(0, int(cx - radius))
    right = min(width - 1, int(cx + radius))
    top = max(0, int(cy - radius))
    bottom = min(height - 1, int(cy + radius))
    limit = radius * radius
    for y in range(top, bottom + 1):
        dy = y - cy
        row = y * width
        for x in range(left, right + 1):
            dx = x - cx
            if dx * dx + dy * dy <= limit:
                mask[row + x] = value


def invert(mask: bytes) -> bytes:
    """Swap kept and erased pixels."""
    return bytes(mask).translate(_INVERT_TABLE)


def crop(mask: bytes, width: int, height: int, box: Box) -> bytes:
    """Crop *mask* to *box* and return packed rows."""
    validate(mask, width, height)
    left, top, right, bottom = box
    left = max(0, min(left, width))
    right = max(left, min(right, width))
    top = max(0, min(top, height))
    bottom = max(top, min(bottom, height))
    return b"".join(mask[y * width + left : y * width + right] for y in range(top, bottom))


def compose(
    *,
    auto: bytes | None,
    manual: bytes | None,
    width: int,
    height: int,
) -> bytes | None:
    """Final alpha: manual when present, otherwise the auto mask."""
    if manual is not None:
        validate(manual, width, height)
        return bytes(manual)
    if auto is not None:
        validate(auto, width, height)
        return bytes(auto)
    return None


def paint_polygon(
    mask: bytearray, width: int, height: int, points: Sequence[Point], *, value: int = KEEP
) -> None:
    """Fill a polygon (useful for scripted masks/tests)."""
    validate(mask, width, height)
    if len(points) < 3:
        return
    xs = [x for x, _ in points]
    ys = [y for _, y in points]
    for y in range(max(0, min(ys)), min(height - 1, max(ys)) + 1):
        for x in range(max(0, min(xs)), min(width - 1, max(xs)) + 1):
            inside = False
            j = len(points) - 1
            for i in range(len(points)):
                xi, yi = points[i]
                xj, yj = points[j]
                if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / (yj - yi) + xi:
                    inside = not inside
                j = i
            if inside:
                mask[y * width + x] = value


def _luma(pixels: bytes, width: int, height: int) -> bytearray:
    """Rec. 601 luma, 8-bit, one byte per pixel (packed RGB in)."""
    if len(pixels) != width * height * 3:
        raise ValueError(
            f"pixel buffer holds {len(pixels)} bytes, expected {width * height * 3}"
        )
    out = bytearray(width * height)
    for index in range(width * height):
        base = index * 3
        out[index] = (
            299 * pixels[base] + 587 * pixels[base + 1] + 114 * pixels[base + 2]
        ) // 1000
    return out


def stroke_mask(
    pixels: bytes,
    width: int,
    height: int,
    *,
    percentile: float = 93.0,
    floor: int = 60,
    dilate: int = 1,
) -> bytes:
    """Keep only the bright line-art of an icon (recommended for map nodes).

    The node glyphs are white strokes drawn over a coloured splash.  A
    brightness percentile isolates them far more reliably than flood-filling the
    splash, whose brush texture stops the flood early and leaves a rim the
    matcher mistakes for part of the shape.

    ``percentile`` is the share of *darker* pixels (``93`` keeps the brightest
    ~7 %); ``floor`` stops a nearly black crop from "keeping" noise; ``dilate``
    grows the kept strokes by that many pixels so anti-aliased edges survive.
    """
    _check_size(width, height)
    luma = _luma(pixels, width, height)
    histogram = [0] * 256
    for value in luma:
        histogram[value] += 1
    total = width * height
    wanted = total * max(0.0, min(percentile, 99.9)) / 100.0
    threshold = 255
    running = 0
    for value in range(256):
        running += histogram[value]
        if running >= wanted:
            threshold = value
            break
    threshold = max(floor, threshold)
    mask = bytearray(1 if value >= threshold else 0 for value in luma)
    if dilate > 0:
        mask = _dilate(mask, width, height, dilate)
    return bytes(value * KEEP for value in mask)


def _dilate(mask: bytearray, width: int, height: int, rounds: int = 1) -> bytearray:
    current = mask
    for _ in range(rounds):
        grown = bytearray(current)
        for y in range(height):
            row = y * width
            for x in range(width):
                if current[row + x]:
                    continue
                if (
                    (x > 0 and current[row + x - 1])
                    or (x + 1 < width and current[row + x + 1])
                    or (y > 0 and current[row + x - width])
                    or (y + 1 < height and current[row + x + width])
                ):
                    grown[row + x] = 1
        current = grown
    return current
