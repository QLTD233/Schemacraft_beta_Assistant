"""Keep the game client at a fixed resolution while the script runs.

The lock is a small daemon thread: it polls the window's client size and
calls :meth:`Window.set_client_size` when the player drags the border, changes
fullscreen/windowed mode, or the game restores itself to another size.
"""

from __future__ import annotations

import contextlib
import re
import threading
from collections.abc import Callable
from typing import Any

DEFAULT_RESOLUTION = (2560, 1440)
POLL_SECONDS = 0.6


def parse_resolution(text: str) -> tuple[int, int]:
    """Parse ``2560x1440`` / ``2560×1440`` into ``(2560, 1440)``."""

    match = re.fullmatch(r"\s*(\d{3,5})\s*[xX×*]\s*(\d{3,5})\s*", str(text))
    if not match:
        raise ValueError(f"无法识别的分辨率：{text!r}")
    width, height = int(match.group(1)), int(match.group(2))
    if width < 640 or height < 360:
        raise ValueError(f"分辨率过小：{text!r}")
    return (width, height)


class ResolutionLocker(threading.Thread):
    """Background thread that resizes the game window back to the target size."""

    def __init__(
        self,
        window: Any,
        width: int,
        height: int,
        *,
        interval: float = POLL_SECONDS,
        log: Callable[[str], None] | None = None,
    ) -> None:
        super().__init__(name="schemacraft-resolution-lock", daemon=True)
        self.window = window
        self.width = int(width)
        self.height = int(height)
        self.interval = float(interval)
        self._log = log
        self._stop_event = threading.Event()
        self._last_error = ""
        self._last_size: tuple[int, int] | None = None
        self.fixes = 0

    def _say(self, message: str) -> None:
        if self._log is not None:
            with contextlib.suppress(Exception):
                self._log(message)

    def check_once(self) -> bool:
        """Return True when the client area is at the target size."""

        target = (self.width, self.height)
        try:
            info = self.window.refresh() if hasattr(type(self.window), "refresh") else self.window.info
            size = (int(getattr(info, "client_width", 0) or 0), int(getattr(info, "client_height", 0) or 0))
            if size != target:
                size = tuple(self.window.set_client_size(*target))
                if tuple(size) == target:
                    self.fixes += 1
                    self._say(f"已自动锁定游戏画面尺寸为 {self.width}×{self.height}")
                else:
                    self._say(f"尝试锁定画面尺寸为 {self.width}×{self.height}，当前仍为 {size[0]}×{size[1]}")
            if self._last_size != target and tuple(size) == target:
                self._last_size = target
                self._last_error = ""
            return tuple(size) == target
        except Exception as exc:  # window disappeared / minimized / DPI race
            message = str(exc)
            if message != self._last_error:
                self._last_error = message
                self._say(f"自动锁定画面尺寸暂未成功：{message}")
            return False

    def run(self) -> None:
        while not self._stop_event.is_set():
            self.check_once()
            self._stop_event.wait(self.interval)

    def stop(self, timeout: float = 2.0) -> None:
        self._stop_event.set()
        if self.is_alive():
            self.join(timeout)


def start_resolution_lock(
    window: Any,
    width: int,
    height: int,
    *,
    interval: float = POLL_SECONDS,
    log: Callable[[str], None] | None = None,
) -> ResolutionLocker:
    """Apply the target size immediately and keep watching it in a daemon thread."""

    locker = ResolutionLocker(window, width, height, interval=interval, log=log)
    locker.check_once()
    locker.start()
    return locker
