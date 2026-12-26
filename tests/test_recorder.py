from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from schemacraft_assistant.capture.frame import Frame
from schemacraft_assistant.capture.recorder import Recorder

pytest.importorskip("cv2")


class FakeWindow:
    """Duck-typed stand-in for :class:`schemacraft_assistant.capture.windows.Window`."""

    seq = 0
    info = type("FakeInfo", (), {"client_size": (16, 12)})()

    def grab(self) -> Frame:
        FakeWindow.seq += 1
        width, height = 16, 12
        base = FakeWindow.seq * 5 % 200
        pixels = bytearray()
        for index in range(width * height):
            pixels += bytes(((base + index) % 256, (base * 2 + index) % 256, 128))
        return Frame(width, height, bytes(pixels), seq=FakeWindow.seq, backend="fake")


def make_recorder(**kwargs: Any) -> Recorder:
    return Recorder(FakeWindow(), **kwargs)


def test_ring_mode_writes_the_last_seconds(tmp_path: Path) -> None:
    recorder = make_recorder(fps=10, quality=60)
    clip = tmp_path / "clip.mp4"

    result = recorder.record(clip, last=0.5, duration=0.3)

    assert result.mode == "ring"
    assert result.path == clip
    assert clip.exists() and clip.stat().st_size > 0
    assert 1 <= result.frames <= 5  # the deque holds at most last * fps frames
    assert result.seconds == pytest.approx(result.frames / 10)
    assert result.actual_fps == pytest.approx(10)


def test_bad_arguments() -> None:
    recorder = make_recorder()
    with pytest.raises(ValueError):
        recorder.record("clip.mp4")
    with pytest.raises(ValueError):
        recorder.record("clip.mp4", last=0)
    with pytest.raises(ValueError):
        make_recorder(fps=0)
    with pytest.raises(ValueError):
        make_recorder(region="1,2,3")  # malformed region


def test_png_sequence_fallback(tmp_path: Path) -> None:
    recorder = make_recorder(fps=20)
    target = tmp_path / "sequence.png"

    result = recorder.record(target, duration=0.15)

    assert result.mode == "png"
    assert result.path == target
    assert target.is_dir()
    frames = sorted(target.glob("frame_*.png"))
    assert frames and len(frames) == result.frames
    assert result.width == 16 and result.height == 12


def test_stop_event_ends_continuous_recording(tmp_path: Path) -> None:
    from threading import Event, Thread

    recorder = make_recorder(fps=10)
    stop = Event()
    clip = tmp_path / "clip.mp4"
    seen: list[int] = []

    def run() -> None:
        seen.append(recorder.record(clip, stop_event=stop, on_frame=lambda frame: None).frames)

    thread = Thread(target=run, daemon=True)
    thread.start()
    import time

    time.sleep(0.35)
    stop.set()
    thread.join(15)
    assert not thread.is_alive(), "record() ignored stop_event"
    assert seen and seen[0] > 0
    assert clip.exists() and clip.stat().st_size > 0


def test_stop_event_combines_with_ring(tmp_path: Path) -> None:
    from threading import Event, Thread

    recorder = make_recorder(fps=10)
    stop = Event()
    clip = tmp_path / "ring.mp4"

    def run() -> None:
        recorder.record(clip, last=0.4, stop_event=stop)

    thread = Thread(target=run, daemon=True)
    thread.start()
    import time

    time.sleep(0.3)
    stop.set()
    thread.join(15)
    assert not thread.is_alive()
    assert clip.exists()
