from __future__ import annotations

from pathlib import Path

import pytest

from schemacraft_assistant.capture.frame import (
    CANONICAL_HEIGHT,
    CANONICAL_WIDTH,
    CaptureError,
    Frame,
    image_from_file,
    iter_frames,
    region_from_text,
)


def solid(width: int, height: int, rgb: tuple[int, int, int] = (10, 20, 30)) -> Frame:
    pixel = bytes(rgb)
    return Frame(width, height, pixel * (width * height), backend="test")


def test_frame_checks_pixel_count() -> None:
    with pytest.raises(ValueError):
        Frame(3, 2, b"\x00" * 5)


def test_failed_frame_is_not_ok() -> None:
    frame = Frame(2560, 1440, None, error="PrintWindow failed")
    assert not frame.ok
    assert frame.size == (2560, 1440)
    with pytest.raises(CaptureError):
        frame.save("out.png")
    with pytest.raises(CaptureError):
        frame.crop(0, 0, 10, 10).array()


def test_crop_clamps_to_image() -> None:
    frame = solid(4, 3)
    cropped = frame.crop(1, 1, 3, 2)
    assert cropped.size == (2, 1)
    assert frame.crop(-5, -5, 99, 99).size == (4, 3)


def test_scaled_and_canonical() -> None:
    frame = solid(2, 2, (1, 2, 3))
    scaled = frame.scaled_to(4, 4)
    assert scaled.size == (4, 4)
    assert scaled.pixels == bytes((1, 2, 3)) * 16

    small = solid(1280, 720, (9, 9, 9))
    assert small.canonical_mismatch() is not None
    canonical = small.to_canonical()
    assert canonical.size == (CANONICAL_WIDTH, CANONICAL_HEIGHT)
    assert canonical.canonical_mismatch() is None


def test_blank_detection() -> None:
    assert solid(8, 8, (0, 0, 0)).is_probably_blank()
    noisy = Frame(2, 2, bytes((0, 0, 0, 200, 0, 0, 0, 200, 0, 0, 0, 200)))
    assert not noisy.is_probably_blank()


def test_region_from_text() -> None:
    assert region_from_text("100,50,300,250", 2560, 1440) == (100, 50, 300, 250)
    assert region_from_text(" -5, 0 , 9999,1440", 2560, 1440) == (0, 0, 2560, 1440)
    with pytest.raises(ValueError):
        region_from_text("1,2,3", 100, 100)
    assert region_from_text("10,10,5,5", 100, 100) == (10, 10, 11, 11)


def test_iter_frames_yields_coordinates() -> None:
    frame = Frame(
        2,
        1,
        bytes((1, 1, 1, 2, 2, 2)),
    )
    assert list(iter_frames(frame)) == [(0, 0, (1, 1, 1)), (1, 0, (2, 2, 2))]


def test_save_and_load(tmp_path: Path) -> None:
    frame = solid(3, 2, (200, 100, 50))
    path = frame.save(tmp_path / "frame.png")
    assert path.exists()
    again = image_from_file(path)
    assert again.size == (3, 2)
    assert again.pixels == frame.pixels
