"""Windows OCR adapter (``Windows.Media.Ocr`` via WinRT).

Only used by the reward screen reader; the import is lazy so the rest of the
project keeps working on machines without the WinRT packages or without the
``zh-Hans`` OCR language pack.

Install (Anaconda on this machine already has it)::

    pip install winrt-runtime winrt-Windows.Media.Ocr winrt-Windows.Globalization \
                winrt-Windows.Graphics.Imaging winrt-Windows.Storage \
                winrt-Windows.Storage.Streams winrt-Windows.Foundation

The engine is created once per process and reused; recognition calls are
serialised because the WinRT async API does not like concurrent use.
"""

from __future__ import annotations

import asyncio
import threading
from typing import Any

DEFAULT_LANGUAGE = "zh-Hans"
UPSCALE = 2.0
"""Windows OCR does noticeably better on 2x upscaled UI text."""


class OcrUnavailable(RuntimeError):
    """Raised when the WinRT OCR packages or the language pack are missing."""


_engine: Any = None
_lock = threading.Lock()


def _load() -> Any:
    global _engine
    if _engine is not None:
        return _engine
    try:
        import winrt.windows.media.ocr as ocr
        from winrt.windows.globalization import Language
    except ImportError as exc:  # pragma: no cover - depends on the machine
        raise OcrUnavailable(
            "需要 WinRT OCR：pip install winrt-runtime winrt-Windows.Media.Ocr "
            "winrt-Windows.Globalization winrt-Windows.Graphics.Imaging "
            "winrt-Windows.Storage winrt-Windows.Storage.Streams winrt-Windows.Foundation"
        ) from exc
    engine = ocr.OcrEngine.try_create_from_language(Language(DEFAULT_LANGUAGE))
    if engine is None:  # pragma: no cover - depends on the machine
        raise OcrUnavailable("系统没有安装 zh-Hans 的 Windows OCR 语言包")
    _engine = engine
    return engine


def available() -> bool:
    try:
        _load()
    except OcrUnavailable:
        return False
    return True


def _png_bytes(image: Any) -> bytes:
    import cv2

    if image.ndim == 3:
        image = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    if UPSCALE != 1.0:
        image = cv2.resize(image, None, fx=UPSCALE, fy=UPSCALE, interpolation=cv2.INTER_CUBIC)
    ok, buffer = cv2.imencode(".png", image)
    if not ok:  # pragma: no cover - cv2 failure
        raise OcrUnavailable("PNG 编码失败")
    return bytes(buffer.tobytes())


async def _recognize(png: bytes) -> Any:
    from winrt.windows.graphics.imaging import BitmapDecoder
    from winrt.windows.storage.streams import (
        DataWriter,
        InMemoryRandomAccessStream,
    )

    stream = InMemoryRandomAccessStream()
    writer = DataWriter(stream)
    writer.write_bytes(png)
    await writer.store_async()
    await writer.flush_async()
    stream.seek(0)
    decoder = await BitmapDecoder.create_async(stream)
    bitmap = await decoder.get_software_bitmap_async()
    engine = _load()
    return await engine.recognize_async(bitmap)


def read_lines(image: Any) -> list[tuple[str, int, int, int, int]]:
    """OCR one image and return ``(text, x0, y0, x1, y1)`` in original pixels."""
    png = _png_bytes(image)
    with _lock:
        result = asyncio.run(_recognize(png))
    lines: list[tuple[str, int, int, int, int]] = []
    for line in result.lines:
        words = list(line.words)
        if not words:
            continue
        rects = [word.bounding_rect for word in words]
        x0 = min(rect.x for rect in rects) / UPSCALE
        y0 = min(rect.y for rect in rects) / UPSCALE
        x1 = max(rect.x + rect.width for rect in rects) / UPSCALE
        y1 = max(rect.y + rect.height for rect in rects) / UPSCALE
        lines.append((line.text, int(x0), int(y0), int(x1), int(y1)))
    return lines


def read_text(image: Any) -> str:
    """OCR one image and return the plain text (lines joined with ``\\n``)."""
    return "\n".join(text for text, *_ in read_lines(image))


__all__ = ["DEFAULT_LANGUAGE", "OcrUnavailable", "available", "read_lines", "read_text"]
