"""游戏网络错误。监测线程与脚本共用窗口锁，重试不覆盖上一次业务点击。"""
from __future__ import annotations

import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, replace
from functools import wraps
from typing import Any, ParamSpec, cast

from .frame import CaptureError, Frame

P = ParamSpec("P")


def analysis_frame(frame: Frame) -> Frame:
    """运行中的所有识别和重试使用同一坐标系，开发工具仍可读取原图。"""
    if frame.size == (2560, 1440) or not frame.pixels:
        return frame
    if frame.width < 640 or frame.height < 360 or abs(frame.width / frame.height * 9 / 16 - 1) > .06:
        raise CaptureError(f"游戏画面尺寸异常 {frame.width}×{frame.height}")
    import cv2
    import numpy as np

    rgb = np.frombuffer(frame.pixels, np.uint8).reshape(frame.height, frame.width, 3)
    scaled = cv2.resize(rgb, (2560, 1440), interpolation=cv2.INTER_LINEAR)
    return replace(frame, width=2560, height=1440, pixels=scaled.tobytes())


def _pixels(frame: Frame) -> Any:
    import numpy as np

    if frame.width != 2560 or frame.height not in range(1438, 1441) or not frame.pixels:
        return None
    return np.frombuffer(frame.pixels, np.uint8).reshape(frame.height, frame.width, 3)


def server_error(frame: Frame) -> bool:
    import cv2

    from ..flow.rewardpick import _card_template, _ocr_any

    img = _pixels(frame)
    if img is None:
        return False
    from ..flow import japanese
    if japanese.enabled():
        return bool(japanese.fixed(img[600:735, 900:1660]))
    crop = img[606:734, 1099:1421]
    tpl = _card_template("server_error")
    if tpl is not None:
        gray = cv2.cvtColor(crop, cv2.COLOR_RGB2GRAY)
        score = cv2.matchTemplate(gray, tpl, cv2.TM_CCOEFF_NORMED)[0, 0]
        if score >= 0.86:
            return True
        if score < 0.42:
            return False
    text = _ocr_any(cv2.cvtColor(crop, cv2.COLOR_RGB2BGR))
    return "服务器发生错误" in text and "请稍后再试" in text


@dataclass
class Previous:
    frame: Frame
    x: int
    y: int
    when: float
    managed: bool = False
    attempts: int = 0

    def progressed(self, frame: Frame) -> bool:
        """弹窗前已经观察到页面切换或按钮状态变化时，作废补点。"""
        import cv2

        a, b = _pixels(self.frame), _pixels(frame)
        if a is None or b is None or a.shape != b.shape:
            return True
        sample = cv2.absdiff(a[::10, ::10], b[::10, ::10])
        return bool((sample > 45).mean() > 0.10)

    def unchanged(self, frame: Frame) -> bool:
        import cv2
        import numpy as np

        a, b = _pixels(self.frame), _pixels(frame)
        if a is None or b is None or a.shape != b.shape:
            return False
        if not (0 <= self.x < frame.width and 0 <= self.y < frame.height):
            return False
        # 兼顾整页切换、小范围高亮、数字变化。动态画面不确定时交回原流程复核。
        if a[::12, ::12].std() < 8:
            return False
        diff = cv2.absdiff(a, b).max(axis=2)
        local = diff[max(0, self.y-65):self.y+66, max(0, self.x-120):self.x+121]
        if (diff > 35).mean() > 0.008 or (local > 30).mean() > 0.02:
            return False
        # 右下角领取名额、刷新余量、编队人数及入局经费可能仅改变一个字。
        for x, y, w, h in ((2320, 1260, 210, 120), (420, 1090, 360, 115),
                           (1050, 40, 560, 130), (710, 1240, 690, 185), (1240, 1240, 550, 185)):
            if np.count_nonzero(diff[y:y+h, x:x+w] > 45) > 90:
                return False
        return True


class Recovery:
    def __init__(self, log: Callable[[str], None]) -> None:
        self.log = log
        self.lock = threading.RLock()
        self.stop = threading.Event()
        self.thread: threading.Thread | None = None
        self.previous: Previous | None = None
        self.paused = 0.0
        self.hwnd: int | None = None

        self.native_frame: Frame | None = None
        self.capture_timeout = False

    def read_frame(self, window: Any) -> Frame:
        start = time.monotonic()
        attempts = 0
        notified = False
        try:
            while True:
                try:
                    frame: Frame = window._grab_raw()
                    if isinstance(frame, Frame) and (not frame.pixels or frame.width <= 0 or frame.height <= 0):
                        raise CaptureError("游戏客户区为空")
                    if isinstance(frame, Frame) and current_guard() is self:
                        self.native_frame = frame
                        frame = analysis_frame(frame)
                    if notified:
                        self.log("已重新获取游戏画面，继续运行")
                    self.capture_timeout = False
                    return frame
                except (CaptureError, OSError) as exc:
                    elapsed = time.monotonic() - start
                    remaining = 60 - elapsed
                    if self.capture_timeout or remaining <= 0:
                        self.capture_timeout = True
                        raise CaptureError(f"等待 60 秒仍无法获取游戏画面，{exc}") from exc
                    attempts += 1
                    if attempts == 1:
                        try:
                            restore = getattr(window, "restore_capture", None)
                            if restore:
                                restore()
                        except (CaptureError, OSError):
                            pass
                        continue
                    if not notified and elapsed > 5:
                        notified = True
                        self.log(f"重新抓取未成功（{exc}），已等待 {elapsed:.0f} 秒，最多等待 60 秒")
                    if self.stop.wait(min(1., remaining)):
                        raise CaptureError("抓取已停止") from exc
        finally:
            if attempts:
                self.paused += time.monotonic() - start

    def watch(self, window: Any) -> None:
        while not self.stop.wait(0.45):
            try:
                with self.lock:
                    if not self.stop.is_set():
                        self.clean(window)
            except (CaptureError, OSError, RuntimeError) as exc:
                if not self.stop.is_set():
                    self.log(f"网络监测暂时无法读取游戏窗口，{exc}")
                    self.stop.wait(1)

    def attach(self, window: Any) -> None:
        with self.lock:
            if self.thread is None:
                self.hwnd = window.info.hwnd
                self.thread = threading.Thread(target=self.watch, args=(window,), daemon=True)
                self.thread.start()
            elif window.info.hwnd != self.hwnd:
                raise CaptureError("游戏窗口已切换，停止向旧窗口发送输入")

    def clean(self, window: Any) -> Frame:
        from .input import _raw_click

        frame = self.read_frame(window)
        if not server_error(frame):
            if self.previous:
                age = time.monotonic() - self.previous.when
                if age > 10 or (age > 0.35 and self.previous.progressed(frame)):
                    self.previous = None
            return frame
        start = time.monotonic()
        prev, self.previous = self.previous, None
        if prev and start - prev.when > 10:
            prev = None
        self.log("检测到服务器错误，暂停流程，每隔两秒重试")
        try:
            due = start
            center_due = start + 10
            while not self.stop.is_set():
                if server_error(frame):
                    now = time.monotonic()
                    if now >= center_due:
                        _raw_click(window, 1280, 934)
                        center_due = now + 10
                        # 重新抓帧确认弹窗还在，再执行右侧重试。
                        self.stop.wait(0.25)
                        frame = self.read_frame(window)
                        continue
                    if now >= due:
                        _raw_click(window, 1476, 934)
                        due = now + 2
                    self.stop.wait(0.25)
                    frame = self.read_frame(window)
                    continue
                # 弹窗可能在重试过程中短暂消失。两次确认并等待服务器回包。
                first = frame
                if self.stop.wait(0.95):
                    break
                frame = self.read_frame(window)
                if server_error(frame):
                    continue
                if prev and prev.unchanged(first) and prev.unchanged(frame):
                    self.log(f"恢复后页面和操作区均未变化，补点一次 ({prev.x}, {prev.y})")
                    _raw_click(window, prev.x, prev.y)
                    prev = None
                    self.stop.wait(0.8)
                    frame = self.read_frame(window)
                    if server_error(frame):
                        continue
                else:
                    self.log("网络恢复，未确认上一步失效，交回原流程核对")
                return frame
            raise CaptureError("网络重试已停止")
        finally:
            self.paused += time.monotonic() - start


_active: Recovery | None = None


def current_guard() -> Recovery | None:
    return _active


@contextmanager
def monitoring(log: Callable[[str], None]) -> Iterator[None]:
    global _active
    if _active is not None:
        yield
        return
    guard = Recovery(log)
    _active = guard
    try:
        yield
    finally:
        guard.stop.set()
        if guard.thread:
            guard.thread.join()
        _active = None


@contextmanager
def progress_lock() -> Iterator[None]:
    """写盘与网络恢复串行，避免重试时提前提交或回滚。"""
    guard = _active
    if guard is None:
        yield
        return
    with guard.lock:
        yield


def active_time() -> float:
    guard = _active
    if guard is None:
        return time.monotonic()
    with guard.lock:
        return time.monotonic() - guard.paused


def capture(window: Any) -> Frame:
    guard = _active
    if guard is None:
        return cast(Frame, window._grab_raw())
    guard.attach(window)
    with guard.lock:
        frame = guard.clean(window)
        prev = guard.previous
        # 只在主流程仍在取帧时重试。每次换页、新操作或暂停都会终止旧点击。
        if (prev and not prev.managed and prev.attempts < 3 and time.monotonic() - prev.when >= 5):
            from ..flow.session import connecting
            from .input import _raw_click

            current = _pixels(frame)
            if current is not None and connecting(current[:, :, ::-1]):
                prev.when = time.monotonic()
                return frame
            guard.previous = None
            if prev.unchanged(frame):
                time.sleep(.16)
                check = guard.clean(window)
                pixels = _pixels(check)
                if pixels is not None and prev.unchanged(check):
                    if connecting(pixels[:, :, ::-1]):
                        # 连接中延后复核，不丢失上一步，也不在连接中点击。
                        prev.when = time.monotonic()
                        guard.previous = prev
                        return check
                    guard.log(f"页面和操作区未变化，重试点击 ({prev.x}, {prev.y}) 第 {prev.attempts+1} 次")
                    _raw_click(window, prev.x, prev.y)
                    prev.when = time.monotonic()
                    prev.attempts += 1
                    guard.previous = prev
                    time.sleep(.3)
                    return guard.clean(window)
                return check
        return frame


def protected(fn: Callable[P, None]) -> Callable[P, None]:
    @wraps(fn)
    def call(*args: P.args, **kwargs: P.kwargs) -> None:
        guard = _active
        if guard is None:
            return fn(*args, **kwargs)
        window = args[0] if args else kwargs["window"]
        guard.attach(window)
        with guard.lock:
            frame = guard.clean(window)
            fn(*args, **kwargs)
            if fn.__name__ == "click":
                x: Any = args[1] if len(args) > 1 else kwargs["x"]
                y: Any = args[2] if len(args) > 2 else kwargs["y"]
                guard.previous = Previous(frame, round(x), round(y), time.monotonic(), bool(kwargs.get("managed")))
            elif fn.__name__ != "move_to":
                guard.previous = None
    return call
