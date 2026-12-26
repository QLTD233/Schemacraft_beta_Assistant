"""A tiny PNG codec: RGB write, and read for 8-bit non-interlaced files.

The capture / annotation path mostly *writes* PNGs (a frame, a template crop).
Doing that with zlib and struct keeps the core dependency-free: no Pillow, no
OpenCV, and the same code on every platform. The reader covers the common
8-bit, non-interlaced cases (RGB / RGBA / palette / gray) so ``--image`` works
without Pillow too; Pillow stays the fast path when it is installed.
"""

from __future__ import annotations

import struct
import zlib
from pathlib import Path

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


def _chunk(kind: bytes, payload: bytes) -> bytes:
    crc = zlib.crc32(kind + payload) & 0xFFFFFFFF
    return struct.pack(">I", len(payload)) + kind + payload + struct.pack(">I", crc)


def encode_rgb_png(width: int, height: int, pixels: bytes) -> bytes:
    """Encode tightly packed RGB pixels (top-down rows) as a PNG byte string."""
    if width <= 0 or height <= 0:
        raise ValueError(f"invalid image size {width}x{height}")
    expected = width * height * 3
    if len(pixels) != expected:
        raise ValueError(f"expected {expected} bytes, got {len(pixels)}")
    stride = width * 3
    raw = bytearray((stride + 1) * height)
    for row in range(height):
        source = row * stride
        target = row * (stride + 1)
        raw[target] = 0  # filter type 0: None
        raw[target + 1 : target + 1 + stride] = pixels[source : source + stride]
    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (
        PNG_SIGNATURE
        + _chunk(b"IHDR", header)
        + _chunk(b"IDAT", zlib.compress(bytes(raw), 6))
        + _chunk(b"IEND", b"")
    )


def write_rgb_png(path: str | Path, width: int, height: int, pixels: bytes) -> Path:
    """Write *pixels* to *path* and return the resolved path."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(encode_rgb_png(width, height, pixels))
    return target.resolve()


# -- reading ------------------------------------------------------------- #

_PNG_CHANNELS = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}


def decode_png(data: bytes) -> tuple[int, int, bytes]:
    """Decode an 8-bit, non-interlaced PNG into ``(width, height, rgb_bytes)``."""
    if not data.startswith(PNG_SIGNATURE):
        raise ValueError("not a PNG file")
    position = len(PNG_SIGNATURE)
    width = height = 0
    bit_depth = 8
    color_type = 2
    interlace = 0
    palette = b""
    idat = bytearray()
    while position + 8 <= len(data):
        (length,) = struct.unpack(">I", data[position : position + 4])
        kind = data[position + 4 : position + 8]
        start = position + 8
        end = start + length
        if end > len(data):
            raise ValueError("truncated PNG chunk")
        payload = data[start:end]
        position = end + 4  # skip CRC
        if kind == b"IHDR":
            if length != 13:
                raise ValueError("broken PNG header chunk")
            width, height, bit_depth, color_type, _compression, _filter, interlace = struct.unpack(
                ">IIBBBBB", payload
            )
        elif kind == b"PLTE":
            palette = payload
        elif kind == b"IDAT":
            idat += payload
        elif kind == b"IEND":
            break
    if width <= 0 or height <= 0:
        raise ValueError("PNG has no IHDR")
    if bit_depth != 8:
        raise ValueError(f"unsupported PNG bit depth {bit_depth} (need 8)")
    if interlace != 0:
        raise ValueError("interlaced PNG is not supported")
    channels = _PNG_CHANNELS.get(color_type)
    if channels is None:
        raise ValueError(f"unsupported PNG color type {color_type}")
    if not idat:
        raise ValueError("PNG has no image data")
    try:
        raw = zlib.decompress(bytes(idat))
    except zlib.error as exc:
        raise ValueError(f"corrupt PNG image data: {exc}") from exc
    stride = width * channels
    rows = _unfilter(raw, height, stride, channels)
    rgb = bytearray(width * height * 3)
    if color_type == 2:
        rgb[:] = rows
    elif color_type == 6:
        for index in range(width * height):
            src = index * 4
            dst = index * 3
            rgb[dst : dst + 3] = rows[src : src + 3]
    elif color_type == 0:
        for index in range(width * height):
            value = rows[index]
            dst = index * 3
            rgb[dst] = rgb[dst + 1] = rgb[dst + 2] = value
    elif color_type == 4:
        for index in range(width * height):
            value = rows[index * 2]
            dst = index * 3
            rgb[dst] = rgb[dst + 1] = rgb[dst + 2] = value
    else:  # color_type == 3, palette
        if not palette:
            raise ValueError("palette PNG without PLTE")
        for index in range(width * height):
            entry = rows[index] * 3
            dst = index * 3
            rgb[dst : dst + 3] = palette[entry : entry + 3]
    return width, height, bytes(rgb)


def _paeth(a: int, b: int, c: int) -> int:
    p = a + b - c
    pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    if pb <= pc:
        return b
    return c


def _unfilter(raw: bytes, height: int, stride: int, bpp: int) -> bytes:
    expected = (stride + 1) * height
    if len(raw) < expected:
        raise ValueError(f"truncated PNG data: {len(raw)} < {expected}")
    out = bytearray(stride * height)
    previous = bytearray(stride)
    for row in range(height):
        offset = row * (stride + 1)
        filter_type = raw[offset]
        line = bytearray(raw[offset + 1 : offset + 1 + stride])
        if filter_type == 1:  # Sub
            for i in range(bpp, stride):
                line[i] = (line[i] + line[i - bpp]) & 0xFF
        elif filter_type == 2:  # Up
            for i in range(stride):
                line[i] = (line[i] + previous[i]) & 0xFF
        elif filter_type == 3:  # Average
            for i in range(stride):
                left = line[i - bpp] if i >= bpp else 0
                line[i] = (line[i] + ((left + previous[i]) >> 1)) & 0xFF
        elif filter_type == 4:  # Paeth
            for i in range(stride):
                left = line[i - bpp] if i >= bpp else 0
                up_left = previous[i - bpp] if i >= bpp else 0
                line[i] = (line[i] + _paeth(left, previous[i], up_left)) & 0xFF
        elif filter_type != 0:
            raise ValueError(f"unknown PNG filter type {filter_type}")
        out[row * stride : (row + 1) * stride] = line
        previous = line
    return bytes(out)
