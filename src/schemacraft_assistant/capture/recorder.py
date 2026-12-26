"""Record only the game window - the replacement for NVIDIA Instant Replay.

Instant Replay records a display output, so a windowed game on a secondary
monitor falls outside what it captures, and desktop capture is off by default.
This recorder asks Windows for the window's own pixels (``PrintWindow`` via
:mod:`schemacraft_assistant.capture.windows`), so it works on any monitor, with
any window layout, without focus and while covered.

Two modes:

``--out clip.mp4 --duration 60``
    Record continuously to a video file. Needs OpenCV (``pip install -e
    ".[record]"``); without it the frames are written as a PNG sequence into a
    directory, which the tool says up front.

``--last 20 --out clip.mp4``
    Keep a rolling buffer of the last 20 seconds in memory and write the clip
    when recording stops (``Ctrl+C`` or ``--duration``). This is the "instant
    replay" behaviour: start it once, press stop after the moment you want.

The capture layer is read-only: no input injection, no game memory, no files
written into the game directory.
"""

from __future__ import annotations

import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from threading import Event
from typing import Any

from .frame import CaptureError, Frame, region_from_text
from .windows import Window

#: A 2560x1440 JPEG frame at quality 85 is roughly 0.3 MB; warn above ~512 MB.
MAX_BUFFER_MB = 512
VIDEO_SUFFIXES = frozenset({".mp4", ".avi", ".mkv", ".mov"})


def _cv2() -> Any:
    try:
        import cv2
    except ImportError as exc:  # pragma: no cover - depends on install
        raise CaptureError(
            "录制视频需要 opencv-python：pip install -e \".[record]\""
        ) from exc
    return cv2


@dataclass(slots=True)
class RecordResult:
    """What a completed recording did."""

    path: Path
    frames: int
    requested_fps: float
    actual_fps: float
    seconds: float
    mode: str
    backend: str
    width: int
    height: int
    stopped_by_user: bool = False

    def summary(self) -> str:
        stop = " (Ctrl+C 停止)" if self.stopped_by_user else ""
        return (
            f"{self.mode} -> {self.path}{stop} | {self.frames} 帧, "
            f"{self.seconds:.1f}s, 实际 {self.actual_fps:.1f}fps "
            f"(请求 {self.requested_fps:g}fps), {self.width}x{self.height}, "
            f"backend={self.backend}"
        )


class _VideoSink:
    """Writes frames to a video file via OpenCV."""

    def __init__(self, path: Path, width: int, height: int, fps: float) -> None:
        cv2 = _cv2()
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        fourcc = cv2.VideoWriter_fourcc(*"mp4v")
        self.writer = cv2.VideoWriter(str(path), fourcc, fps, (width, height))
        if not self.writer.isOpened():
            raise CaptureError(f"OpenCV 无法创建视频文件: {path}")
        self.frames = 0

    def write(self, frame: Frame) -> None:
        self.writer.write(frame.array_bgr())
        self.frames += 1

    def close(self) -> None:
        self.writer.release()


class _PngSequenceSink:
    """Writes frames as numbered PNGs into a directory (no OpenCV needed)."""

    def __init__(self, directory: Path) -> None:
        directory.mkdir(parents=True, exist_ok=True)
        self.directory = directory
        self.frames = 0

    def write(self, frame: Frame) -> None:
        self.frames += 1
        frame.save(self.directory / f"frame_{self.frames:06d}.png")

    def close(self) -> None:
        return


Sink = _VideoSink | _PngSequenceSink


class Recorder:
    """Grab frames from one window at a target rate."""

    def __init__(
        self,
        window: Window,
        *,
        fps: float = 20.0,
        region: tuple[int, int, int, int] | str | None = None,
        quality: int = 85,
    ) -> None:
        if fps <= 0:
            raise ValueError(f"fps must be positive, got {fps}")
        self.window = window
        self.fps = float(fps)
        self.quality = quality
        self.region = (
            region_from_text(region, *window.info.client_size)
            if isinstance(region, str)
            else region
        )

    # -- helpers -------------------------------------------------------- #

    def _crop(self, frame: Frame) -> Frame:
        if self.region is None:
            return frame
        return frame.crop(*self.region)

    def _encode_jpeg(self, frame: Frame) -> bytes:
        cv2 = _cv2()
        ok, buffer = cv2.imencode(
            ".jpg", frame.array_bgr(), [int(cv2.IMWRITE_JPEG_QUALITY), int(self.quality)]
        )
        if not ok:  # pragma: no cover - cv2 internals
            raise CaptureError("JPEG 编码失败")
        return bytes(buffer.tobytes())

    def _decode_jpeg(self, data: bytes) -> Frame:
        cv2 = _cv2()
        import numpy

        array = cv2.imdecode(numpy.frombuffer(data, numpy.uint8), cv2.IMREAD_COLOR)
        if array is None:  # pragma: no cover - cv2 internals
            raise CaptureError("JPEG 解码失败")
        rgb = array[:, :, ::-1]
        height, width = rgb.shape[:2]
        return Frame(width=width, height=height, pixels=rgb.tobytes())

    def _open_sink(self, target: Path, frame: Frame) -> Sink:
        if target.suffix.lower() in VIDEO_SUFFIXES:
            try:
                return _VideoSink(target, frame.width, frame.height, self.fps)
            except CaptureError:
                # OpenCV missing: fall back to a PNG sequence, next to the target.
                return _PngSequenceSink(target.with_suffix(""))
        return _PngSequenceSink(target)

    # -- modes ---------------------------------------------------------- #

    def record(
        self,
        out: str | Path,
        *,
        duration: float | None = None,
        last: float | None = None,
        progress: Callable[[str], None] | None = None,
        stop_event: Event | None = None,
        on_frame: Callable[[Frame], None] | None = None,
    ) -> RecordResult:
        """Record until *duration* elapses, *stop_event* is set, or Ctrl+C.

        ``on_frame`` receives every captured frame (cropped when a region is
        configured) and may drive a live preview; it must not block.
        """
        if duration is not None and duration <= 0:
            raise ValueError(f"duration must be positive, got {duration}")
        if last is not None and last <= 0:
            raise ValueError(f"last must be positive, got {last}")
        if duration is None and last is None and stop_event is None:
            raise ValueError("record needs --duration, --last or a stop control")
        notify = progress
        target = Path(out)

        ring: deque[bytes] | None = None
        if last is not None:
            capacity = max(1, round(last * self.fps))
            estimate_mb = capacity * 0.35
            if estimate_mb > MAX_BUFFER_MB:
                raise CaptureError(
                    f"--last {last:g}s 约需 {estimate_mb:.0f} MB 内存（上限 {MAX_BUFFER_MB} MB）；"
                    "请降低 --last 或 --fps"
                )
            _cv2()  # fail fast with the install hint
            ring = deque(maxlen=capacity)

        started = time.perf_counter()
        frames = 0
        width = height = 0
        backend = ""
        sink: Sink | None = None
        stopped_by_user = False
        last_progress = 0.0
        try:
            while True:
                frame = self._crop(self.window.grab())
                if not frame.ok:
                    raise CaptureError(f"截图失败：{frame.error or 'unknown error'}")
                frames += 1
                width, height = frame.size
                backend = frame.backend
                if on_frame is not None:
                    on_frame(frame)
                if ring is not None:
                    ring.append(self._encode_jpeg(frame))
                else:
                    if sink is None:
                        sink = self._open_sink(target, frame)
                        fell_back = isinstance(sink, _PngSequenceSink) and target.suffix.lower() in VIDEO_SUFFIXES
                        if fell_back and notify is not None:
                            assert isinstance(sink, _PngSequenceSink)
                            notify(
                                "未安装 opencv-python，已切换为 PNG 序列："
                                f"{sink.directory}（安装：pip install -e \".[record]\"）"
                            )
                    sink.write(frame)

                if stop_event is not None and stop_event.is_set():
                    stopped_by_user = True
                    break
                elapsed = time.perf_counter() - started
                if notify is not None and elapsed - last_progress >= 1.0:
                    last_progress = elapsed
                    notify(
                        f"{frames} 帧 / {elapsed:.1f}s / 实际 {frames / elapsed:.1f}fps "
                        f"/ backend={backend}"
                    )
                if duration is not None and elapsed >= duration:
                    break
                wait = started + frames / self.fps - time.perf_counter()
                if wait > 0:
                    time.sleep(wait)
        except KeyboardInterrupt:
            stopped_by_user = True
        finally:
            if sink is not None:
                sink.close()

        elapsed = max(1e-9, time.perf_counter() - started)
        result_path = target
        if ring is not None:
            if not ring:
                raise CaptureError("没有录到任何帧")
            first = self._decode_jpeg(ring[0])
            width, height = first.size
            sink = self._open_sink(target, first)
            result_path = sink.directory if isinstance(sink, _PngSequenceSink) else sink.path
            for payload in ring:
                sink.write(self._decode_jpeg(payload))
            sink.close()
            frames = len(ring)

        kind = "ring" if ring is not None else ("video" if isinstance(sink, _VideoSink) else "png")
        clip_seconds = frames / self.fps if ring is not None else elapsed
        return RecordResult(
            path=result_path,
            frames=frames,
            requested_fps=self.fps,
            actual_fps=frames / max(1e-9, clip_seconds),
            seconds=clip_seconds,
            mode=kind,
            backend=backend,
            width=width,
            height=height,
            stopped_by_user=stopped_by_user,
        )
