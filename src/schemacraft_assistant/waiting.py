"""界面等待按有效运行时间计时。网络错误处理期间暂停计时。"""
from __future__ import annotations

import time
from collections.abc import Callable, Iterator
from typing import Any

from .capture.recovery import active_time

PAGE_TIMEOUT = 60.0


def polls(interval: float = 0.5) -> Iterator[int]:
    deadline = active_time() + PAGE_TIMEOUT
    for i in range(int(PAGE_TIMEOUT / interval) + 1):
        remaining = deadline - active_time()
        if remaining <= 0:
            return
        time.sleep(min(interval, remaining))
        yield i


def wait_frame(grab: Callable[[], Any], ready: Callable[[Any], bool]) -> Any:
    for _ in polls():
        frame = grab()
        if frame is not None and ready(frame):
            return frame
    return None
