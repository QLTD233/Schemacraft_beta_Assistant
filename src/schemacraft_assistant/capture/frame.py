"""Frames: the pixels the bot actually looks at.

A :class:`Frame` is tightly packed RGB (3 bytes per pixel, top-down rows) plus
where and when it came from. Keeping bytes as the transport format means the
capture layer itself needs no numpy; the perception layer converts once, in
:meth:`Frame.array`.

The project has **one** design resolution: 2560x1440. The game is expected to
run windowed at exactly that client size, so the coordinates authored in the
ROI tool and matched by templates are plain pixels. When the window is smaller
(the client area is affected by display scaling, and a DPI-unaware process sees
1706x960 for a 2560x1440 game on a 150% display), :meth:`Frame.to_canonical`
rescales and the tools report the mismatch.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .png import decode_png, write_rgb_png

if TYPE_CHECKING:  # pragma: no cover - typing only
    from collections.abc import Iterable

CANONICAL_WIDTH = 2560
CANONICAL_HEIGHT = 1440


class CaptureError(RuntimeError):
    """A capture attempt failed; the message says which backend and why."""


def _numpy() -> Any:
    import numpy

    return numpy


@dataclass(slots=True)
class Frame:
    """One image of the window's client area.

    ``pixels`` is ``None`` when the capture failed, and :attr:`error` says why.
    """

    width: int
    height: int
    pixels: bytes | None = None
    seq: int = 0
    at: float = field(default_factory=time.time)
    backend: str = ""
    error: str = ""

    @property
    def ok(self) -> bool:
        return self.pixels is not None and self.width > 0 and self.height > 0

    @property
    def size(self) -> tuple[int, int]:
        return (self.width, self.height)

    def __post_init__(self) -> None:
        if self.pixels is not None:
            expected = self.width * self.height * 3
            if len(self.pixels) != expected:
                raise ValueError(
                    f"pixel buffer is {len(self.pixels)} bytes, expected {expected} "
                    f"for {self.width}x{self.height}"
                )

    # -- conversions ---------------------------------------------------- #

    def array(self) -> object:
        """The frame as an ``(H, W, 3)`` uint8 RGB numpy array."""
        if self.pixels is None:
            raise CaptureError(f"frame has no pixels: {self.error or 'unknown error'}")
        numpy = _numpy()
        return numpy.frombuffer(self.pixels, dtype=numpy.uint8).reshape(
            self.height, self.width, 3
        )

    def array_bgr(self) -> object:
        """The frame as an ``(H, W, 3)`` uint8 BGR array, which OpenCV expects."""
        if self.pixels is None:
            raise CaptureError(f"frame has no pixels: {self.error or 'unknown error'}")
        numpy = _numpy()
        return numpy.frombuffer(self.pixels, dtype=numpy.uint8).reshape(
            self.height, self.width, 3
        )[:, :, ::-1]

    # -- geometry ------------------------------------------------------- #

    def crop(self, left: int, top: int, right: int, bottom: int) -> Frame:
        """A sub-frame, clamped to the image; never larger than the original."""
        left = max(0, min(int(left), self.width - 1))
        top = max(0, min(int(top), self.height - 1))
        right = max(left + 1, min(int(right), self.width))
        bottom = max(top + 1, min(int(bottom), self.height))
        if self.pixels is None:
            return Frame(
                right - left,
                bottom - top,
                None,
                self.seq,
                self.at,
                self.backend,
                self.error,
            )
        width = right - left
        stride = self.width * 3
        out = bytearray(width * (bottom - top) * 3)
        for row in range(bottom - top):
            start = (top + row) * stride + left * 3
            out[row * width * 3 : (row + 1) * width * 3] = self.pixels[
                start : start + width * 3
            ]
        return Frame(
            width,
            bottom - top,
            bytes(out),
            self.seq,
            self.at,
            self.backend,
            self.error,
        )

    def scaled_to(self, width: int, height: int) -> Frame:
        """Resize to *width* x *height* (Pillow when present, else nearest)."""
        if self.pixels is None:
            raise CaptureError(f"frame has no pixels: {self.error or 'unknown error'}")
        if width <= 0 or height <= 0:
            raise ValueError(f"invalid target size {width}x{height}")
        if (width, height) == self.size:
            return self
        try:
            from PIL import Image
        except ImportError:
            return self._nearest(width, height)
        image = Image.frombytes("RGB", self.size, self.pixels)
        resized = image.resize((width, height), Image.Resampling.BILINEAR)
        return Frame(
            width, height, resized.tobytes(), self.seq, self.at, self.backend, self.error
        )

    def _nearest(self, width: int, height: int) -> Frame:
        if self.pixels is None:
            raise CaptureError("no pixels to resize")
        src_w, src_h, src = self.width, self.height, self.pixels
        out = bytearray(width * height * 3)
        for y in range(height):
            sy = min(src_h - 1, y * src_h // height)
            for x in range(width):
                sx = min(src_w - 1, x * src_w // width)
                source = (sy * src_w + sx) * 3
                target = (y * width + x) * 3
                out[target : target + 3] = src[source : source + 3]
        return Frame(
            width, height, bytes(out), self.seq, self.at, self.backend, self.error
        )

    def to_canonical(self) -> Frame:
        """Rescale to the project's 2560x1440 design resolution."""
        if self.size == (CANONICAL_WIDTH, CANONICAL_HEIGHT):
            return self
        return self.scaled_to(CANONICAL_WIDTH, CANONICAL_HEIGHT)

    def canonical_mismatch(self) -> str | None:
        """A human-readable warning when the frame is not 2560x1440, else None."""
        if self.size == (CANONICAL_WIDTH, CANONICAL_HEIGHT):
            return None
        scale_x = CANONICAL_WIDTH / self.width
        scale_y = CANONICAL_HEIGHT / self.height
        return (
            f"窗口客户区是 {self.width}x{self.height}，不是 2560x1440"
            f"（x{scale_x:.3f}, y{scale_y:.3f}）。请把游戏设为窗口模式并调整到 2560x1440；"
            "工具会按 2560x1440 归一化，但模板匹配置信度会下降。"
        )

    # -- output --------------------------------------------------------- #

    def is_probably_blank(self, threshold: float = 8.0) -> bool:
        """True when the frame is (near) uniformly black.

        The classic failure mode of ``PrintWindow`` on a hardware-overlay game.
        """
        if self.pixels is None:
            return True
        sample = self.pixels[:: max(1, len(self.pixels) // 20000)]
        if not sample:
            return True
        return sum(sample) / len(sample) < threshold

    def save(self, path: str | Path) -> Path:
        """Write the frame as a PNG and return the resolved path.

        Pillow's encoder is used when it is installed (it is roughly 20x faster
        than the dependency-free writer for a full screen); the built-in writer
        keeps the tool usable without it.
        """
        if self.pixels is None:
            raise CaptureError(f"frame has no pixels: {self.error or 'unknown error'}")
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            from PIL import Image
        except ImportError:
            return write_rgb_png(target, self.width, self.height, self.pixels)
        Image.frombytes("RGB", self.size, self.pixels).save(target)
        return target.resolve()

    def to_dict(self) -> dict[str, object]:
        return {
            "width": self.width,
            "height": self.height,
            "seq": self.seq,
            "at": self.at,
            "backend": self.backend,
            "ok": self.ok,
            "error": self.error,
        }


def region_from_text(text: str, width: int, height: int) -> tuple[int, int, int, int]:
    """Parse ``"left,top,right,bottom"`` and clamp it to the frame."""
    parts = [part for part in text.replace(" ", "").split(",") if part]
    if len(parts) != 4:
        raise ValueError(f"expected left,top,right,bottom, got {text!r}")
    left, top, right, bottom = (int(part) for part in parts)
    left = max(0, min(left, width - 1))
    top = max(0, min(top, height - 1))
    right = max(left + 1, min(right, width))
    bottom = max(top + 1, min(bottom, height))
    return left, top, right, bottom


def iter_frames(frame: Frame) -> Iterable[tuple[int, int, tuple[int, int, int]]]:
    """Yield ``(x, y, (r, g, b))`` for every pixel; slow, for tiny crops/tests."""
    if frame.pixels is None:
        return
    stride = frame.width * 3
    for y in range(frame.height):
        row = y * stride
        for x in range(frame.width):
            base = row + x * 3
            yield x, y, (frame.pixels[base], frame.pixels[base + 1], frame.pixels[base + 2])


def image_from_file(path: str | Path) -> Frame:
    """Load a PNG/JPEG screenshot as a :class:`Frame` (Pillow when available)."""
    target = Path(path)
    data = target.read_bytes()
    try:
        from io import BytesIO

        from PIL import Image
    except ImportError:
        width, height, pixels = decode_png(data)
        return Frame(width=width, height=height, pixels=pixels, backend="file")
    with Image.open(BytesIO(data)) as image:
        rgb = image.convert("RGB")
        return Frame(width=rgb.width, height=rgb.height, pixels=rgb.tobytes(), backend="file")
