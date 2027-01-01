"""Mouse control for the game window (click / drag / wheel).

The Schemacraft map is a pannable canvas: dragging moves the node layer about
2.9x the pointer distance (measured on the beta client), and the mouse wheel
zooms out after the window has focus.  These helpers do the Win32 plumbing so
the perception layer can scroll a plane into view and later click nodes.
"""

from __future__ import annotations

import ctypes
import time
from ctypes import wintypes
from typing import TYPE_CHECKING

from .recovery import current_guard, protected
from .windows import IS_WINDOWS

if TYPE_CHECKING:  # pragma: no cover - typing only
    from .windows import Window

#: Map pixels moved per pointer pixel while dragging (measured: -300 px -> -881 px).
PAN_RATIO = 2.0
#: Longest single drag between two captures (keeps the canvas comfortably on screen).
MAX_PAN_STEP = 260

class InputError(RuntimeError):
    """Raised when the target window or the platform is not usable."""


def _user32() -> ctypes.WinDLL:
    if not IS_WINDOWS:
        raise InputError("mouse control is only implemented on Windows")
    return ctypes.windll.user32


def _target(window: Window) -> int:
    api = _user32()
    info = window.info
    pid = wintypes.DWORD()
    api.GetWindowThreadProcessId(info.hwnd, ctypes.byref(pid))
    if not pid.value or pid.value != info.pid or api.IsIconic(info.hwnd):
        raise InputError("游戏窗口已更换或最小化，停止输入")
    return info.hwnd


def _post(window: Window, message: int, flags: int, x: int, y: int) -> None:
    packed = (x & 65535) | ((y & 65535) << 16)
    if not _user32().PostMessageW(_target(window), message, flags, ctypes.c_int32(packed)):
        raise InputError("无法投递游戏窗口消息")


def focus(window: Window) -> None:
    # Unity 后台输入，仅通知目标窗口，不切换系统前台。
    _post(window, 6, 1, 0, 0)


def _cursor() -> tuple[int, int]:
    point = wintypes.POINT()
    if not _user32().GetCursorPos(ctypes.byref(point)):
        raise InputError("无法取得鼠标位置")
    return point.x, point.y


def to_screen(window: Window, x: float, y: float) -> tuple[int, int]:
    """Convert client coordinates to screen coordinates."""
    point = wintypes.POINT(round(x), round(y))
    if not _user32().ClientToScreen(window.info.hwnd, ctypes.byref(point)):
        raise InputError("ClientToScreen failed")
    return point.x, point.y


def _move(window: Window, x: float, y: float, held: bool = False) -> tuple[int, int]:
    api = _user32()
    _target(window)
    previous = window.info.client_size
    info = window.refresh()
    if info.client_size != previous:
        raise InputError("窗口尺寸发生变化，取消操作")
    if not (0 <= round(x) < info.client_width and 0 <= round(y) < info.client_height):
        raise InputError("操作点超出游戏客户区")
    pos = to_screen(window, x, y)
    if not api.SetCursorPos(*pos):
        raise InputError("游戏操作点位于可用屏幕外")
    _post(window, 0x200, int(held), round(x), round(y))
    return pos


class _MouseBusy(InputError):
    """按下消息尚未发送，可重新等待鼠标空闲。"""


def _position(window: Window, x: float, y: float, *, attempts: int = 40) -> tuple[int, int]:
    api = _user32()
    for _ in range(attempts):
        if not any(api.GetAsyncKeyState(k) & 0x8000 for k in (1, 2, 4, 16, 17, 18)):
            pos = _move(window, x, y)
            time.sleep(.06)
            now = to_screen(window, x, y)
            if max(abs(now[0]-pos[0]), abs(now[1]-pos[1])) <= 32:
                return pos
        time.sleep(.25)
    raise _MouseBusy("鼠标持续被占用，未发送操作")


def client_point(window: Window, x: float, y: float) -> tuple[float, float]:
    """仅实机流程使用基准坐标。重试记录也保留基准坐标，发送时只换算一次。"""
    if current_guard() is None:
        return x, y
    w, h = window.info.client_size
    if not (0 <= x < 2560 and 0 <= y < 1440):
        raise InputError("操作点超出基准画面")
    return min(w - 1, x * w / 2560), min(h - 1, y * h / 1440)


@protected
def move_to(window: Window, x: float, y: float) -> None:
    x, y = client_point(window, x, y)
    _post(window, 0x200, 0, round(x), round(y))


@protected
def click(window: Window, x: float, y: float, *, button: str = "left", hold: float = 0.04,
          managed: bool = False) -> None:
    _raw_click(window, x, y, button=button, hold=hold)


def formation_click(window: Window, x: float, y: float, *, managed: bool = False) -> None:
    click(window, x, y, managed=managed)


def _park(window: Window, old: tuple[int, int], pos: tuple[int, int]) -> None:
    """仅在鼠标仍停在脚本操作点时归位，游戏外的位置保持原样。"""
    if _cursor() != pos:
        return
    api = _user32()
    try:
        w, h = window.info.client_size
        x, y = round(w * .9), round(h * .1)
        left, top = to_screen(window, 0, 0)
        inside = left <= old[0] < left + w and top <= old[1] < top + h
        dest = to_screen(window, x, y)
        if (not inside or api.WindowFromPoint(wintypes.POINT(*dest)) != window.info.hwnd
                or api.WindowFromPoint(wintypes.POINT(*old)) != window.info.hwnd):
            dest = old
        if _cursor() == pos:
            api.SetCursorPos(*dest)
            _post(window, 0x200, 0, x, y)
    except (InputError, OSError):
        # 归位失败不应导致已完成的点击被重复执行。
        if _cursor() == pos:
            api.SetCursorPos(*old)


def _gesture(window: Window, x: float, y: float, *, hold: float = .05,
             end: tuple[float, float] | None = None, steps: int = 14, delay: float = .012) -> None:
    old = _cursor()
    focus(window)
    pos = _position(window, x, y)
    try:
        _post(window, 0x201, 1, round(x), round(y))
        try:
            time.sleep(max(.06, hold))
            if end:
                x0, y0 = x, y
                for i in range(1, steps+1):
                    x = x0 + (end[0]-x0)*i/steps
                    y = y0 + (end[1]-y0)*i/steps
                    pos = _move(window, x, y, True)
                    time.sleep(delay)
                time.sleep(.05)
        finally:
            _post(window, 0x202, 0, round(x), round(y))
        time.sleep(.25 if end else .08)
    finally:
        _park(window, old, pos)


def _raw_click(window: Window, x: float, y: float, *, button: str = "left", hold: float = 0.04) -> None:
    if button != "left":
        raise InputError(f"unsupported button {button!r}")
    x, y = client_point(window, x, y)
    for attempt in range(3):
        try:
            _gesture(window, x, y, hold=hold)
            return
        except _MouseBusy:
            if attempt == 2:
                raise
            time.sleep(0.5)


@protected
def wheel(window: Window, notches: int, *, x: float | None = None, y: float | None = None) -> None:
    if not notches:
        return
    api = _user32()
    hwnd = _target(window)
    previous = api.GetForegroundWindow()
    if previous != hwnd:
        api.SetForegroundWindow(hwnd)
        time.sleep(.25)
    try:
        for attempt in range(3):
            if api.GetForegroundWindow() == hwnd:
                break
            # 首次请求可能被 Windows 的前台锁拒绝。沿用原助手的 Alt 激活，
            # 仅空闲且没有按住鼠标或修饰键时尝试一次。
            if attempt == 1 and not any(api.GetAsyncKeyState(k) & 0x8000
                                        for k in (1, 2, 4, 16, 17, 18, 91, 92)):
                _target(window)
                api.keybd_event(0x12, 0, 0, 0)
                try:
                    api.SetForegroundWindow(hwnd)
                finally:
                    api.keybd_event(0x12, 0, 2, 0)
            time.sleep(.5)
        else:
            raise InputError("滚轮暂未取得游戏焦点")
        info = window.refresh()
        if current_guard() is not None:
            x, y = client_point(window, 1280 if x is None else x, 720 if y is None else y)
        cx = info.client_width // 2 if x is None else round(x)
        cy = info.client_height // 2 if y is None else round(y)
        old = _cursor()
        pos = _position(window, cx, cy, attempts=1)
        try:
            for _ in range(abs(notches)):
                for _retry in range(2):
                    px, py = _cursor()
                    if (api.GetForegroundWindow() == _target(window)
                            and to_screen(window, cx, cy) == pos
                            and api.WindowFromPoint(wintypes.POINT(px, py)) == hwnd
                            and not any(api.GetAsyncKeyState(k) & 0x8000 for k in (1, 2, 4, 16, 17, 18))):
                        break
                    time.sleep(.25)
                    if api.GetForegroundWindow() == hwnd:
                        pos = _position(window, cx, cy, attempts=1)
                else:
                    raise InputError("未能确认滚轮目标为游戏窗口")
                api.mouse_event(0x0800, 0, 0, 120 if notches > 0 else -120, 0)
                time.sleep(.10)
            time.sleep(.2)
        finally:
            _park(window, old, pos)
    finally:
        if previous and previous != hwnd and api.GetForegroundWindow() == hwnd and api.IsWindow(previous):
            api.SetForegroundWindow(previous)


@protected
def drag(window: Window, x0: float, y0: float, x1: float, y1: float, *,
         steps: int = 14, delay: float = .012) -> None:
    _gesture(window, *client_point(window, x0, y0), end=client_point(window, x1, y1), steps=steps, delay=delay)


def pan_delta(map_dx: float, map_dy: float, *, ratio: float = PAN_RATIO) -> tuple[float, float]:
    """Pointer delta that moves the *view* by ``(map_dx, map_dy)`` screen px.

    The game moves the canvas in the *same* direction as the pointer, roughly
    ``ratio`` canvas pixels per pointer pixel (measured 1.8..2.1 for moderate
    drags; fast drags can reach ~2.9 because of inertia, so closed-loop
    re-measurement is safer for long pans).
    """
    return map_dx / ratio, map_dy / ratio


def pan_view(
    window: Window,
    map_dx: float,
    map_dy: float,
    *,
    ratio: float = PAN_RATIO,
    chunk: float = MAX_PAN_STEP,
) -> int:
    """Pan the view by ``(map_dx, map_dy)`` map pixels in safe chunks.

    Returns the number of drags performed.
    """
    info = window.info
    cx = info.client_width / 2
    cy = info.client_height / 2
    if current_guard() is not None:
        cx, cy = 1280, 720
    remaining_x, remaining_y = map_dx, map_dy
    drags = 0
    while abs(remaining_x) > 1 or abs(remaining_y) > 1:
        step_x = max(-chunk, min(chunk, remaining_x))
        step_y = max(-chunk, min(chunk, remaining_y))
        remaining_x -= step_x
        remaining_y -= step_y
        px, py = pan_delta(step_x, step_y, ratio=ratio)
        drag(window, cx, cy, cx + px, cy + py)
        drags += 1
    return drags


__all__ = [
    "MAX_PAN_STEP",
    "PAN_RATIO",
    "InputError",
    "click",
    "drag",
    "focus",
    "pan_delta",
    "pan_view",
    "to_screen",
    "wheel",
]
