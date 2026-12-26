from __future__ import annotations

from pathlib import Path

import pytest

from schemacraft_assistant.capture.frame import image_from_file
from schemacraft_assistant.capture.png import (
    PNG_SIGNATURE,
    decode_png,
    encode_rgb_png,
    write_rgb_png,
)


def gradient(width: int = 5, height: int = 3) -> bytes:
    rows = bytearray()
    for y in range(height):
        for x in range(width):
            rows += bytes((x * 37 % 256, y * 51 % 256, (x + y) * 13 % 256))
    return bytes(rows)


def test_roundtrip_is_lossless() -> None:
    pixels = gradient()
    data = encode_rgb_png(5, 3, pixels)

    assert data.startswith(PNG_SIGNATURE)
    assert decode_png(data) == (5, 3, pixels)


def test_write_and_read_back(tmp_path: Path) -> None:
    pixels = gradient(9, 4)
    path = write_rgb_png(tmp_path / "nested" / "sample.png", 9, 4, pixels)

    assert path.exists()
    decoded = decode_png(path.read_bytes())
    assert decoded == (9, 4, pixels)

    frame = image_from_file(path)
    assert frame.size == (9, 4)
    assert frame.pixels == pixels


def test_rejects_bad_input() -> None:
    pixels = gradient(2, 2)
    with pytest.raises(ValueError):
        encode_rgb_png(2, 2, pixels[:-1])
    with pytest.raises(ValueError):
        decode_png(b"not a png at all")
    with pytest.raises(ValueError):
        decode_png(encode_rgb_png(2, 2, pixels)[:20])
