from __future__ import annotations

import sys
from pathlib import Path

import pytest

from schemacraft_assistant.capture.frame import image_from_file
from schemacraft_assistant.capture.png import write_rgb_png


def test_no_pillow_still_reads(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = write_rgb_png(tmp_path / "plain.png", 2, 2, bytes(range(12)))

    monkeypatch.setitem(sys.modules, "PIL", None)
    frame = image_from_file(path)
    assert frame.size == (2, 2)
    assert frame.pixels == bytes(range(12))
